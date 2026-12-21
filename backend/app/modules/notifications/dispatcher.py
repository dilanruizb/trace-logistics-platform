"""Outbox dispatcher (``flask notifications dispatch``).

``process_batch()`` is idempotent and safe to run from several workers at once:

1. Fan-out: unprocessed outbox rows are locked ``FOR UPDATE SKIP LOCKED``; in ONE transaction each
   becomes notifications + deliveries (in-app is delivered by being stored; email PENDING) and
   PENDING webhook deliveries, and is marked processed. A crash rolls everything back.
2. Delivery (email, webhooks): due PENDING rows are claimed ``FOR UPDATE SKIP LOCKED`` and leased
   (``attempts += 1``, ``next_attempt_at = now + lease``) in a short transaction, the network call
   happens OUTSIDE any lock, then the result is stored: SENT, SKIPPED (channel not configured:
   never reported as sent), PENDING again with exponential backoff, or FAILED after
   ``NOTIFY_MAX_ATTEMPTS``. A worker that dies mid-send is retried when the lease expires
   (at-least-once; receivers dedupe by ``X-Trace-Event-Id``).
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import timedelta
from typing import Any

import sqlalchemy as sa
from flask import current_app

from app.extensions import db
from app.modules.integrations import outbound
from app.modules.integrations import services as integration_services
from app.modules.integrations.models import IntegrationDelivery, IntegrationEndpoint
from app.modules.notifications import services
from app.modules.notifications.channels import (
    EmailMessageData,
    EmailNotConfigured,
    get_email_channel,
)
from app.modules.notifications.models import (
    Notification,
    NotificationDelivery,
    NotificationOutbox,
)
from app.modules.users.models import User

logger = logging.getLogger(__name__)

LEASE_SECONDS = 300
BACKOFF_BASE_SECONDS = 30
BACKOFF_MAX_SECONDS = 3600
ERROR_MAX_LENGTH = 500


def backoff_seconds(attempts: int) -> int:
    """Delay before the next try after ``attempts`` failed tries: 30 s, 60 s, 120 s ... <= 1 h."""
    return min(BACKOFF_BASE_SECONDS * (2 ** max(attempts - 1, 0)), BACKOFF_MAX_SECONDS)


def _now() -> Any:
    return sa.func.now()


def _next_try(seconds: int) -> Any:
    return sa.func.now() + timedelta(seconds=seconds)


def _short(error: str | None) -> str | None:
    return None if error is None else error[:ERROR_MAX_LENGTH]


# --------------------------------------------------------------------------- 1. fan-out
def fan_out_batch(batch_size: int) -> dict[str, int]:
    rows = db.session.scalars(
        sa.select(NotificationOutbox)
        .where(NotificationOutbox.processed_at.is_(None))
        .order_by(NotificationOutbox.created_at, NotificationOutbox.id)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    ).all()
    events = notifications = webhooks = 0
    for outbox in rows:
        try:
            with db.session.begin_nested():
                notifications += services.fan_out(outbox)
                webhooks += integration_services.enqueue_webhooks(outbox)
                outbox.processed_at = _now()
            events += 1
        except Exception:
            # Left unprocessed (retried in the next round); never blocks the other events.
            logger.exception("Outbox fan-out failed", extra={"outbox_id": str(outbox.id)})
    db.session.commit()
    return {"events": events, "notifications": notifications, "webhook_deliveries": webhooks}


# --------------------------------------------------------------------------- 2. delivery
def _claim(
    model: Any, extra_where: tuple[Any, ...], batch_size: int
) -> list[tuple[uuid.UUID, int]]:
    rows = db.session.scalars(
        sa.select(model)
        .where(model.status == "PENDING", model.next_attempt_at <= _now(), *extra_where)
        .order_by(model.next_attempt_at, model.id)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    ).all()
    claimed = []
    for row in rows:
        row.attempts = row.attempts + 1
        row.next_attempt_at = _next_try(LEASE_SECONDS)
        claimed.append((row.id, row.attempts))
    db.session.commit()
    return claimed


def _failure_update(attempts: int, error: str | None) -> dict[str, Any]:
    if attempts >= current_app.config["NOTIFY_MAX_ATTEMPTS"]:
        return {"status": "FAILED", "next_attempt_at": None, "last_error": _short(error)}
    return {
        "status": "PENDING",
        "next_attempt_at": _next_try(backoff_seconds(attempts)),
        "last_error": _short(error),
    }


def deliver_emails(batch_size: int) -> dict[str, int]:
    channel = get_email_channel()
    counts = {"sent": 0, "skipped": 0, "retry": 0, "failed": 0}
    if not channel.configured:
        rows = db.session.scalars(
            sa.select(NotificationDelivery)
            .where(
                NotificationDelivery.channel == "email",
                NotificationDelivery.status == "PENDING",
            )
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        ).all()
        for row in rows:
            row.status = "SKIPPED"
            row.next_attempt_at = None
            row.last_error = "SMTP no configurado: el correo no se envió."
        db.session.commit()
        counts["skipped"] = len(rows)
        return counts

    for delivery_id, attempts in _claim(
        NotificationDelivery, (NotificationDelivery.channel == "email",), batch_size
    ):
        row = db.session.execute(
            sa.select(Notification.title, Notification.body, User.email, User.is_active)
            .join(NotificationDelivery, NotificationDelivery.notification_id == Notification.id)
            .join(User, User.id == Notification.user_id)
            .where(NotificationDelivery.id == delivery_id)
        ).first()
        if row is None or not row.is_active:
            update: dict[str, Any] = {
                "status": "SKIPPED",
                "next_attempt_at": None,
                "last_error": "Destinatario inexistente o inactivo.",
            }
            outcome = "skipped"
        else:
            try:
                channel.send(EmailMessageData(row.email, row.title, row.body))
                update = {
                    "status": "SENT",
                    "sent_at": _now(),
                    "next_attempt_at": None,
                    "last_error": None,
                }
                outcome = "sent"
            except EmailNotConfigured as exc:
                update = {"status": "SKIPPED", "next_attempt_at": None, "last_error": str(exc)}
                outcome = "skipped"
            except Exception as exc:
                update = _failure_update(attempts, f"{type(exc).__name__}: {exc}")
                outcome = "failed" if update["status"] == "FAILED" else "retry"
                logger.warning("Email delivery failed", extra={"delivery_id": str(delivery_id)})
        db.session.execute(
            sa.update(NotificationDelivery)
            .where(NotificationDelivery.id == delivery_id, NotificationDelivery.status == "PENDING")
            .values(**update)
        )
        db.session.commit()
        counts[outcome] += 1
    return counts


def _webhook_body(outbox: NotificationOutbox) -> bytes:
    return json.dumps(
        {
            "id": str(outbox.id),
            "event_type": outbox.event_type,
            "occurred_at": outbox.created_at.isoformat(),
            "customer_id": str(outbox.customer_id) if outbox.customer_id else None,
            "entity": {"type": outbox.entity_type, "id": str(outbox.entity_id)},
            "data": outbox.payload,
        },
        separators=(",", ":"),
    ).encode()


def deliver_webhooks(batch_size: int) -> dict[str, int]:
    counts = {"sent": 0, "skipped": 0, "retry": 0, "failed": 0}
    for delivery_id, attempts in _claim(IntegrationDelivery, (), batch_size):
        delivery = db.session.get(IntegrationDelivery, delivery_id)
        endpoint = db.session.get(IntegrationEndpoint, delivery.endpoint_id)  # type: ignore[union-attr]
        outbox = db.session.get(NotificationOutbox, delivery.outbox_id)  # type: ignore[union-attr]
        status_code: int | None = None
        # Tenant guard: an endpoint only ever receives events of its own customer.
        if (
            endpoint is None
            or outbox is None
            or endpoint.customer_id != outbox.customer_id
            or endpoint.customer_id != delivery.customer_id  # type: ignore[union-attr]
        ):
            update: dict[str, Any] = {
                "status": "SKIPPED",
                "next_attempt_at": None,
                "last_error": "Endpoint o evento inconsistente con el cliente.",
            }
            outcome = "skipped"
        elif not endpoint.is_active:
            update = {
                "status": "SKIPPED",
                "next_attempt_at": None,
                "last_error": "El endpoint está inactivo.",
            }
            outcome = "skipped"
        else:
            secret = outbound.read_secret(endpoint.secret_env)
            if secret is None:
                result = outbound.SendResult(
                    False, None, "El secreto (secret_env) no está definido en el servidor.", 0
                )
            else:
                result = outbound.post_signed(
                    endpoint.url,
                    _webhook_body(outbox),
                    secret=secret,
                    event_id=str(outbox.id),
                    event_type=outbox.event_type,
                )
            integration_services.record_log(
                endpoint, str(outbox.id), outbox.event_type, result, attempt=attempts
            )
            status_code = result.status_code
            if result.ok:
                update = {"status": "SENT", "next_attempt_at": None, "last_error": None}
                outcome = "sent"
            else:
                update = _failure_update(attempts, result.error)
                outcome = "failed" if update["status"] == "FAILED" else "retry"
        update["last_status_code"] = status_code
        db.session.execute(
            sa.update(IntegrationDelivery)
            .where(IntegrationDelivery.id == delivery_id, IntegrationDelivery.status == "PENDING")
            .values(**update)
        )
        db.session.commit()
        counts[outcome] += 1
    return counts


# --------------------------------------------------------------------------- entry point
def process_batch(batch_size: int | None = None) -> dict[str, Any]:
    """One dispatcher round (see the module docstring). Returns counters per step."""
    size = batch_size or current_app.config["NOTIFY_BATCH_SIZE"]
    return {
        "fan_out": fan_out_batch(size),
        "email": deliver_emails(size),
        "webhooks": deliver_webhooks(size),
    }
