"""Outbound integrations: webhook endpoints per customer, deliveries, retries and status.

Isolation: every endpoint/delivery belongs to a customer and every query is filtered by the
caller's ``integrations.manage`` scope (out of scope -> 404). Only internal users manage them.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from app.core.errors import ConflictError, NotFoundError, ValidationError, field_error
from app.core.events import EventStore, IntegrationLogStore
from app.core.permissions import AuthContext
from app.core.schemas import paginate
from app.core.tenancy import apply_customer_filter, resolve_target_customer
from app.extensions import db
from app.modules.customers.models import Customer
from app.modules.integrations import outbound
from app.modules.integrations.models import IntegrationDelivery, IntegrationEndpoint
from app.modules.notifications.models import NotificationDelivery, NotificationOutbox

MANAGE = "integrations.manage"
ENDPOINT_NOT_FOUND = "El endpoint de integración no existe."
DELIVERY_NOT_FOUND = "La entrega de integración no existe."

EVENT_ENDPOINT_CREATED = "integration_endpoint.created"
EVENT_ENDPOINT_UPDATED = "integration_endpoint.updated"
EVENT_ENDPOINT_TESTED = "integration_endpoint.tested"
EVENT_DELIVERY_RETRY = "integration_delivery.retry_requested"


# --------------------------------------------------------------------------- helpers
def _visible_endpoint(ctx: AuthContext, endpoint_id: uuid.UUID, *, lock: bool = False) -> Any:
    stmt = apply_customer_filter(
        sa.select(IntegrationEndpoint).where(IntegrationEndpoint.id == endpoint_id),
        IntegrationEndpoint.customer_id,
        ctx,
        MANAGE,
    )
    endpoint = db.session.scalar(stmt.with_for_update() if lock else stmt)
    if endpoint is None:
        raise NotFoundError(ENDPOINT_NOT_FOUND)
    return endpoint


def _decorate_endpoints(endpoints: list[IntegrationEndpoint]) -> list[IntegrationEndpoint]:
    for endpoint in endpoints:
        endpoint.secret_configured = outbound.read_secret(endpoint.secret_env) is not None  # type: ignore[attr-defined]
    return endpoints


def _validate_url(url: str) -> None:
    try:
        outbound.validate_url(url)
    except outbound.UrlRejected as exc:
        raise ValidationError(
            exc.message, code=exc.code, details=field_error("url", exc.message)
        ) from exc


def _require_secret(secret_env: str | None) -> None:
    if not secret_env:
        message = "Un endpoint activo requiere secret_env (variable de entorno con el secreto)."
        raise ValidationError(
            message, code="secret_env_required", details=field_error("secret_env", message)
        )
    if not outbound.secret_env_allowed(secret_env):
        message = "Ese nombre de variable está reservado por la plataforma."
        raise ValidationError(
            message, code="secret_env_reserved", details=field_error("secret_env", message)
        )
    if outbound.read_secret(secret_env) is None:
        message = f"La variable de entorno {secret_env} no está definida en el servidor."
        raise ValidationError(
            message, code="secret_env_not_set", details=field_error("secret_env", message)
        )


def _endpoint_payload(endpoint: IntegrationEndpoint) -> dict[str, Any]:
    parts = urlsplit(endpoint.url)
    return {
        "endpoint_id": endpoint.id,
        "customer_id": endpoint.customer_id,
        "name": endpoint.name,
        "host": parts.hostname,
        "event_types": list(endpoint.event_types),
        "secret_env": endpoint.secret_env,
        "is_active": endpoint.is_active,
    }


# --------------------------------------------------------------------------- endpoints
def list_endpoints(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    stmt = apply_customer_filter(
        sa.select(IntegrationEndpoint), IntegrationEndpoint.customer_id, ctx, MANAGE
    )
    if args.get("customer_id") is not None:
        resolve_target_customer(ctx, MANAGE, args["customer_id"])
        stmt = stmt.where(IntegrationEndpoint.customer_id == args["customer_id"])
    if args.get("is_active") is not None:
        stmt = stmt.where(IntegrationEndpoint.is_active.is_(args["is_active"]))
    stmt = stmt.order_by(IntegrationEndpoint.created_at.desc(), IntegrationEndpoint.id)
    page = paginate(stmt, args["page"], args["page_size"])
    _decorate_endpoints(page["items"])
    return page


def get_endpoint(ctx: AuthContext, endpoint_id: uuid.UUID) -> IntegrationEndpoint:
    endpoint = _visible_endpoint(ctx, endpoint_id)
    _decorate_endpoints([endpoint])
    return endpoint


def create_endpoint(ctx: AuthContext, data: dict[str, Any]) -> IntegrationEndpoint:
    customer_id = resolve_target_customer(ctx, MANAGE, data["customer_id"])
    customer = db.session.get(Customer, customer_id)
    if customer is None or not customer.is_active:
        raise ValidationError(
            "El cliente no existe o está inactivo.",
            code="customer_inactive",
            details=field_error("customer_id", "El cliente no existe o está inactivo."),
        )
    _validate_url(data["url"])
    if data["is_active"]:
        _require_secret(data.get("secret_env"))
    endpoint = IntegrationEndpoint(
        id=uuid.uuid4(),
        customer_id=customer_id,
        name=data["name"],
        url=data["url"],
        event_types=sorted(set(data["event_types"])),
        secret_env=data.get("secret_env"),
        is_active=data["is_active"],
    )
    db.session.add(endpoint)
    try:
        db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        if "uq_integration_endpoints_customer_name" in str(exc.orig):
            raise ConflictError(
                "Ya existe un endpoint con ese nombre para el cliente.",
                code="integration_endpoint_name_exists",
            ) from exc
        raise
    endpoint_id, payload = endpoint.id, _endpoint_payload(endpoint)
    db.session.commit()
    EventStore.record(
        EVENT_ENDPOINT_CREATED,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload=payload,
    )
    return get_endpoint(ctx, endpoint_id)


def update_endpoint(
    ctx: AuthContext, endpoint_id: uuid.UUID, data: dict[str, Any]
) -> IntegrationEndpoint:
    endpoint = _visible_endpoint(ctx, endpoint_id, lock=True)
    if "url" in data and data["url"] != endpoint.url:
        _validate_url(data["url"])
    for field in ("name", "url", "secret_env", "is_active"):
        if field in data:
            setattr(endpoint, field, data[field])
    if "event_types" in data:
        endpoint.event_types = sorted(set(data["event_types"]))
    # Re-checked whenever the endpoint is (or stays) active and something relevant changes.
    if endpoint.is_active and {"is_active", "secret_env", "url"} & data.keys():
        _validate_url(endpoint.url)
        _require_secret(endpoint.secret_env)
    try:
        db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        if "uq_integration_endpoints_customer_name" in str(exc.orig):
            raise ConflictError(
                "Ya existe un endpoint con ese nombre para el cliente.",
                code="integration_endpoint_name_exists",
            ) from exc
        raise
    payload, customer_id = _endpoint_payload(endpoint), endpoint.customer_id
    db.session.commit()
    EventStore.record(
        EVENT_ENDPOINT_UPDATED,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload={**payload, "changed": sorted(data.keys())},
    )
    return get_endpoint(ctx, endpoint_id)


def test_endpoint(ctx: AuthContext, endpoint_id: uuid.UUID) -> dict[str, Any]:
    """Send a REAL signed ``ping`` and report what happened (no simulation, nothing stored as a
    delivery: the ping has no outbox event)."""
    endpoint = _visible_endpoint(ctx, endpoint_id)
    event_id = outbound.new_event_id()
    secret = outbound.read_secret(endpoint.secret_env)
    if secret is None:
        result = outbound.SendResult(
            False, None, "El secreto (secret_env) no está definido en el servidor.", 0
        )
    else:
        body = json.dumps(
            {
                "id": event_id,
                "event_type": "ping",
                "occurred_at": datetime.now(UTC).isoformat(),
                "customer_id": str(endpoint.customer_id),
                "data": {"message": "Prueba de conectividad de TRACE."},
            },
            separators=(",", ":"),
        ).encode()
        result = outbound.post_signed(
            endpoint.url, body, secret=secret, event_id=event_id, event_type="ping"
        )
    record_log(endpoint, event_id, "ping", result, attempt=1)
    EventStore.record(
        EVENT_ENDPOINT_TESTED,
        actor_user_id=ctx.user_id,
        customer_id=endpoint.customer_id,
        payload={"endpoint_id": endpoint.id, "ok": result.ok, "status_code": result.status_code},
    )
    return {
        "ok": result.ok,
        "status_code": result.status_code,
        "error": result.error,
        "duration_ms": result.duration_ms,
        "event_id": event_id,
    }


def record_log(
    endpoint: IntegrationEndpoint,
    event_id: str,
    event_type: str,
    result: outbound.SendResult,
    *,
    attempt: int,
) -> None:
    """Mongo ``integration_logs`` (best effort). Never the body, the signature nor secrets."""
    parts = urlsplit(endpoint.url)
    IntegrationLogStore.record(
        f"webhook:{endpoint.id}",
        "outbound",
        customer_id=endpoint.customer_id,
        payload={
            "event_type": event_type,
            "host": parts.hostname,
            "status_code": result.status_code,
            "error": result.error,
            "duration_ms": result.duration_ms,
            "attempt": attempt,
        },
        status="delivered" if result.ok else "failed",
        correlation_id=event_id,
    )


# --------------------------------------------------------------------------- deliveries
def enqueue_webhooks(outbox: NotificationOutbox) -> int:
    """Create one PENDING delivery per active endpoint of the event's customer that subscribed to
    its type (caller's transaction; idempotent via UNIQUE(endpoint_id, outbox_id))."""
    if outbox.customer_id is None:
        return 0
    endpoints = db.session.execute(
        sa.select(IntegrationEndpoint.id).where(
            IntegrationEndpoint.customer_id == outbox.customer_id,
            IntegrationEndpoint.is_active.is_(True),
            IntegrationEndpoint.event_types.contains([outbox.event_type]),
        )
    ).scalars()
    count = 0
    for endpoint_id in endpoints:
        result = db.session.execute(
            pg_insert(IntegrationDelivery)
            .values(
                id=uuid.uuid4(),
                customer_id=outbox.customer_id,
                endpoint_id=endpoint_id,
                outbox_id=outbox.id,
            )
            .on_conflict_do_nothing(constraint="uq_integration_deliveries_endpoint_outbox")
            .returning(IntegrationDelivery.id)
        )
        count += 1 if result.first() is not None else 0
    return count


def list_deliveries(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    stmt = (
        sa.select(IntegrationDelivery)
        .join(NotificationOutbox, NotificationOutbox.id == IntegrationDelivery.outbox_id)
        .join(
            IntegrationEndpoint,
            sa.and_(
                IntegrationEndpoint.id == IntegrationDelivery.endpoint_id,
                IntegrationEndpoint.customer_id == IntegrationDelivery.customer_id,
            ),
        )
    )
    stmt = apply_customer_filter(stmt, IntegrationDelivery.customer_id, ctx, MANAGE)
    if args.get("customer_id") is not None:
        resolve_target_customer(ctx, MANAGE, args["customer_id"])
        stmt = stmt.where(IntegrationDelivery.customer_id == args["customer_id"])
    if args.get("endpoint_id") is not None:
        stmt = stmt.where(IntegrationDelivery.endpoint_id == args["endpoint_id"])
    if args.get("status"):
        stmt = stmt.where(IntegrationDelivery.status == args["status"])
    if args.get("event_type"):
        stmt = stmt.where(NotificationOutbox.event_type == args["event_type"])
    stmt = stmt.order_by(IntegrationDelivery.created_at.desc(), IntegrationDelivery.id.desc())
    page = paginate(stmt, args["page"], args["page_size"])
    _decorate_deliveries(page["items"])
    return page


def _decorate_deliveries(deliveries: list[IntegrationDelivery]) -> None:
    if not deliveries:
        return
    names = dict(
        db.session.execute(
            sa.select(IntegrationEndpoint.id, IntegrationEndpoint.name).where(
                IntegrationEndpoint.id.in_({d.endpoint_id for d in deliveries})
            )
        ).all()
    )
    types = dict(
        db.session.execute(
            sa.select(NotificationOutbox.id, NotificationOutbox.event_type).where(
                NotificationOutbox.id.in_({d.outbox_id for d in deliveries})
            )
        ).all()
    )
    for delivery in deliveries:
        delivery.endpoint_name = names.get(delivery.endpoint_id, "")  # type: ignore[attr-defined]
        delivery.event_type = types.get(delivery.outbox_id, "")  # type: ignore[attr-defined]


def retry_delivery(ctx: AuthContext, delivery_id: uuid.UUID) -> IntegrationDelivery:
    stmt = apply_customer_filter(
        sa.select(IntegrationDelivery).where(IntegrationDelivery.id == delivery_id),
        IntegrationDelivery.customer_id,
        ctx,
        MANAGE,
    ).with_for_update()
    delivery = db.session.scalar(stmt)
    if delivery is None:
        raise NotFoundError(DELIVERY_NOT_FOUND)
    if delivery.status != "FAILED":
        raise ConflictError(
            "Solo se pueden reintentar las entregas en estado FAILED.",
            code="delivery_not_retryable",
            details={"status": delivery.status},
        )
    delivery.status = "PENDING"
    delivery.attempts = 0
    delivery.next_attempt_at = sa.func.now()
    customer_id = delivery.customer_id
    db.session.commit()
    EventStore.record(
        EVENT_DELIVERY_RETRY,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload={"delivery_id": delivery_id},
    )
    refreshed = db.session.get(IntegrationDelivery, delivery_id, populate_existing=True)
    _decorate_deliveries([refreshed])  # type: ignore[list-item]
    return refreshed  # type: ignore[return-value]


# --------------------------------------------------------------------------- status
def status(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    """Which channels are really configured (no secrets)."""
    from app.modules.notifications.channels import get_email_channel

    customer_id = args.get("customer_id")
    if customer_id is not None:
        resolve_target_customer(ctx, MANAGE, customer_id)

    def scoped(stmt: Any, column: Any) -> Any:
        stmt = apply_customer_filter(stmt, column, ctx, MANAGE)
        return stmt.where(column == customer_id) if customer_id is not None else stmt

    endpoints = dict(
        db.session.execute(
            scoped(
                sa.select(IntegrationEndpoint.is_active, sa.func.count()).group_by(
                    IntegrationEndpoint.is_active
                ),
                IntegrationEndpoint.customer_id,
            )
        ).all()
    )
    deliveries = dict(
        db.session.execute(
            scoped(
                sa.select(IntegrationDelivery.status, sa.func.count()).group_by(
                    IntegrationDelivery.status
                ),
                IntegrationDelivery.customer_id,
            )
        ).all()
    )
    pending_outbox = db.session.scalar(
        scoped(
            sa.select(sa.func.count()).where(NotificationOutbox.processed_at.is_(None)),
            NotificationOutbox.customer_id,
        )
    )
    email_deliveries = (
        dict(
            db.session.execute(
                sa.select(NotificationDelivery.status, sa.func.count())
                .where(NotificationDelivery.channel == "email")
                .group_by(NotificationDelivery.status)
            ).all()
        )
        if ctx.has_global(MANAGE) and customer_id is None
        else {}
    )
    email = get_email_channel()
    return {
        "in_app": {"enabled": True},
        "email": {
            "configured": email.configured,
            "message": None if email.configured else "SMTP no configurado",
            "deliveries": email_deliveries,
        },
        "webhooks": {
            "endpoints_active": int(endpoints.get(True, 0)),
            "endpoints_inactive": int(endpoints.get(False, 0)),
            "deliveries": {key: int(value) for key, value in deliveries.items()},
        },
        "outbox": {"pending": int(pending_outbox or 0)},
    }
