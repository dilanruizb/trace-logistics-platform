"""Lot and serial number rules.

Lots only for products tracked by LOT, serials only for SERIAL; both need an active product.
Codes are unique per product (case-insensitive) and never edited. No physical deletion.

Reactivation (lot BLOCKED/QUARANTINE -> ACTIVE, serial BLOCKED -> ACTIVE) requires an internal
user (403 ``internal_user_required``), the ``lots.release`` permission on the customer (403
``forbidden``) and a ``status_reason`` (422); it is audited as ``lot.reactivated`` /
``serial.reactivated``. Leaving a hold status for any other non-hold status (e.g. BLOCKED ->
INACTIVE) follows the same rules, so a hold cannot be bypassed via INACTIVE -> ACTIVE.
"""

from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa

from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
    register_constraint_error,
)
from app.core.events import EventStore
from app.core.permissions import AuthContext
from app.core.schemas import like_pattern, paginate
from app.core.tenancy import (
    apply_customer_filter,
    require_internal,
    resolve_target_customer,
    scope_violation,
)
from app.extensions import db
from app.modules.lots.models import Lot, Serial
from app.modules.lots.schemas import today_utc
from app.modules.products.models import Product
from app.modules.products.services import READ, resolve_product_for_operation

MANAGE = "lots.manage"
RELEASE = "lots.release"
LOT_REACTIVATION_FROM = ("BLOCKED", "QUARANTINE")
SERIAL_REACTIVATION_FROM = ("BLOCKED",)
LOT_NOT_FOUND = "El lote no existe."
SERIAL_NOT_FOUND = "El número de serie no existe."
LOT_TAKEN = "El producto ya tiene un lote con ese código."
SERIAL_TAKEN = "El producto ya tiene ese número de serie."
NOT_LOT_TRACKED = "El producto no se controla por lote."
NOT_SERIAL_TRACKED = "El producto no se controla por número de serie."
DATES = "El vencimiento no puede ser anterior a la fabricación."

EVENT_LOT_CREATED = "lot.created"
EVENT_LOT_UPDATED = "lot.updated"
EVENT_SERIAL_CREATED = "serial.created"
EVENT_SERIAL_UPDATED = "serial.updated"
EVENT_LOT_REACTIVATED = "lot.reactivated"
EVENT_SERIAL_REACTIVATED = "serial.reactivated"


def _field_error(field: str, message: str) -> dict[str, Any]:
    return {"errors": {"json": {field: [message]}}}


register_constraint_error(
    "uq_product_lots_product_code", 409, "lot_already_exists", LOT_TAKEN, field="lot_code"
)
register_constraint_error(
    "uq_product_serials_product_number",
    409,
    "serial_already_exists",
    SERIAL_TAKEN,
    field="serial_number",
)
register_constraint_error(
    "trg_product_lots_tracking", 409, "product_not_lot_tracked", NOT_LOT_TRACKED, field="product_id"
)
register_constraint_error(
    "trg_product_serials_tracking",
    409,
    "product_not_serial_tracked",
    NOT_SERIAL_TRACKED,
    field="product_id",
)
register_constraint_error(
    "ck_product_lots_expires_after_manufactured", 422, "validation_error", DATES, field="expires_on"
)


def _search(stmt: Any, args: dict[str, Any], model: Any, code_column: Any, ctx: AuthContext) -> Any:
    stmt = apply_customer_filter(stmt, model.customer_id, ctx, READ)
    if args.get("customer_id") is not None:
        stmt = stmt.where(
            model.customer_id == resolve_target_customer(ctx, READ, args["customer_id"])
        )
    if args.get("product_id") is not None:
        stmt = stmt.where(model.product_id == args["product_id"])
    if args.get("status"):
        stmt = stmt.where(model.status == args["status"])
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.join(Product, Product.id == model.product_id).where(
            sa.or_(
                code_column.ilike(pattern, escape="\\"),
                Product.sku.ilike(pattern, escape="\\"),
                Product.name.ilike(pattern, escape="\\"),
            )
        )
    return stmt


def _check_dates(manufactured_on: Any, expires_on: Any, requires_expiration: bool) -> None:
    if requires_expiration and expires_on is None:
        message = "El producto exige fecha de vencimiento."
        raise ValidationError(message, details=_field_error("expires_on", message))
    if manufactured_on and expires_on and expires_on < manufactured_on:
        raise ValidationError(DATES, details=_field_error("expires_on", DATES))


def _load(ctx: AuthContext, model: Any, record_id: uuid.UUID, not_found: str) -> Any:
    record = db.session.get(model, record_id)
    if record is None or not ctx.can_access(READ, record.customer_id):
        raise NotFoundError(not_found)
    return record


def _lock(ctx: AuthContext, model: Any, record_id: uuid.UUID, not_found: str) -> Any:
    _load(ctx, model, record_id, not_found)
    record = db.session.scalar(
        sa.select(model)
        .where(model.id == record_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not ctx.can_access(MANAGE, record.customer_id):
        raise scope_violation()
    return record


def _check_reactivation(
    ctx: AuthContext, record: Any, new_status: Any, from_statuses: tuple[str, ...], reason: Any
) -> bool:
    """Enforce the release rules (internal user, ``lots.release`` on the customer,
    ``status_reason``) whenever the change leaves a hold status for a non-hold one; returns
    whether it is a reactivation (target ACTIVE). Call with the record locked."""
    if new_status is None or record.status not in from_statuses or new_status in from_statuses:
        return False
    require_internal(ctx, "Solo los usuarios internos reactivan lotes y series.")
    if not ctx.can_access(RELEASE, record.customer_id):
        raise ForbiddenError(details={"required_permissions": [RELEASE]})
    if not reason:
        message = "Indique el motivo de la reactivación (5 a 500 caracteres)."
        raise ValidationError(message, details=_field_error("status_reason", message))
    return new_status == "ACTIVE"


# --------------------------------------------------------------------------- lots
def list_lots(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    stmt = _search(sa.select(Lot), args, Lot, Lot.lot_code, ctx)
    today = today_utc()
    if args.get("expired") is True:
        stmt = stmt.where(Lot.expires_on < today)
    elif args.get("expired") is False:
        stmt = stmt.where(sa.or_(Lot.expires_on.is_(None), Lot.expires_on >= today))
    if args.get("expires_before") is not None:
        stmt = stmt.where(Lot.expires_on < args["expires_before"])
    stmt = stmt.order_by(Lot.expires_on.asc().nulls_last(), Lot.lot_code, Lot.id)
    return paginate(stmt, args["page"], args["page_size"])


def get_lot(ctx: AuthContext, lot_id: uuid.UUID) -> Lot:
    return _load(ctx, Lot, lot_id, LOT_NOT_FOUND)


def create_lot(ctx: AuthContext, data: dict[str, Any]) -> Lot:
    product = resolve_product_for_operation(ctx, MANAGE, data["product_id"])
    if product.tracking_type != "LOT":
        raise ConflictError(
            NOT_LOT_TRACKED,
            code="product_not_lot_tracked",
            details=_field_error("product_id", NOT_LOT_TRACKED),
        )
    _check_dates(data.get("manufactured_on"), data.get("expires_on"), product.requires_expiration)
    exists = db.session.scalar(
        sa.select(Lot.id).where(
            Lot.product_id == product.id,
            sa.func.upper(Lot.lot_code) == data["lot_code"].upper(),
        )
    )
    if exists is not None:
        raise ConflictError(
            LOT_TAKEN, code="lot_already_exists", details=_field_error("lot_code", LOT_TAKEN)
        )
    lot = Lot(
        id=uuid.uuid4(),
        product_id=product.id,
        customer_id=product.customer_id,
        lot_code=data["lot_code"],
        manufactured_on=data.get("manufactured_on"),
        expires_on=data.get("expires_on"),
        status=data.get("status", "ACTIVE"),
        notes=data.get("notes"),
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(lot)
    db.session.commit()
    EventStore.record(
        EVENT_LOT_CREATED,
        actor_user_id=ctx.user_id,
        customer_id=lot.customer_id,
        payload={
            "lot_id": lot.id,
            "product_id": product.id,
            "lot_code": lot.lot_code,
            "expires_on": lot.expires_on.isoformat() if lot.expires_on else None,
        },
    )
    return get_lot(ctx, lot.id)


def update_lot(ctx: AuthContext, lot_id: uuid.UUID, data: dict[str, Any]) -> Lot:
    lot = _lock(ctx, Lot, lot_id, LOT_NOT_FOUND)
    changes = {
        field: data[field]
        for field in ("manufactured_on", "expires_on", "status", "notes")
        if field in data and getattr(lot, field) != data[field]
    }
    if not changes:
        db.session.rollback()
        return get_lot(ctx, lot_id)
    previous_status = lot.status
    reason = data.get("status_reason")
    reactivated = _check_reactivation(
        ctx, lot, changes.get("status"), LOT_REACTIVATION_FROM, reason
    )
    _check_dates(
        changes.get("manufactured_on", lot.manufactured_on),
        changes.get("expires_on", lot.expires_on),
        lot.product.requires_expiration,
    )
    for field, value in changes.items():
        setattr(lot, field, value)
    lot.updated_by_id = ctx.user_id
    customer_id, product_id, lot_code = lot.customer_id, lot.product_id, lot.lot_code
    db.session.commit()
    payload: dict[str, Any] = {
        "lot_id": lot_id,
        "changes": {
            k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in changes.items()
        },
    }
    if "status" in changes:
        payload["previous_status"] = previous_status
        payload["status_reason"] = reason
    EventStore.record(
        EVENT_LOT_UPDATED, actor_user_id=ctx.user_id, customer_id=customer_id, payload=payload
    )
    if reactivated:
        EventStore.record(
            EVENT_LOT_REACTIVATED,
            actor_user_id=ctx.user_id,
            customer_id=customer_id,
            payload={
                "lot_id": lot_id,
                "product_id": product_id,
                "lot_code": lot_code,
                "previous_status": previous_status,
                "status": "ACTIVE",
                "reason": reason,
                "actor_user_id": ctx.user_id,
            },
        )
    return get_lot(ctx, lot_id)


# --------------------------------------------------------------------------- serials
def list_serials(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    stmt = _search(sa.select(Serial), args, Serial, Serial.serial_number, ctx)
    stmt = stmt.order_by(Serial.registered_at.desc(), Serial.serial_number, Serial.id)
    return paginate(stmt, args["page"], args["page_size"])


def get_serial(ctx: AuthContext, serial_id: uuid.UUID) -> Serial:
    return _load(ctx, Serial, serial_id, SERIAL_NOT_FOUND)


def create_serial(ctx: AuthContext, data: dict[str, Any]) -> Serial:
    product = resolve_product_for_operation(ctx, MANAGE, data["product_id"])
    if product.tracking_type != "SERIAL":
        raise ConflictError(
            NOT_SERIAL_TRACKED,
            code="product_not_serial_tracked",
            details=_field_error("product_id", NOT_SERIAL_TRACKED),
        )
    exists = db.session.scalar(
        sa.select(Serial.id).where(
            Serial.product_id == product.id,
            sa.func.upper(Serial.serial_number) == data["serial_number"].upper(),
        )
    )
    if exists is not None:
        raise ConflictError(
            SERIAL_TAKEN,
            code="serial_already_exists",
            details=_field_error("serial_number", SERIAL_TAKEN),
        )
    serial = Serial(
        id=uuid.uuid4(),
        product_id=product.id,
        customer_id=product.customer_id,
        serial_number=data["serial_number"],
        status=data.get("status", "ACTIVE"),
        notes=data.get("notes"),
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(serial)
    db.session.commit()
    EventStore.record(
        EVENT_SERIAL_CREATED,
        actor_user_id=ctx.user_id,
        customer_id=serial.customer_id,
        payload={
            "serial_id": serial.id,
            "product_id": product.id,
            "serial_number": serial.serial_number,
        },
    )
    return get_serial(ctx, serial.id)


def update_serial(ctx: AuthContext, serial_id: uuid.UUID, data: dict[str, Any]) -> Serial:
    serial = _lock(ctx, Serial, serial_id, SERIAL_NOT_FOUND)
    changes = {
        field: data[field]
        for field in ("status", "notes")
        if field in data and getattr(serial, field) != data[field]
    }
    if not changes:
        db.session.rollback()
        return get_serial(ctx, serial_id)
    previous_status = serial.status
    reason = data.get("status_reason")
    reactivated = _check_reactivation(
        ctx, serial, changes.get("status"), SERIAL_REACTIVATION_FROM, reason
    )
    for field, value in changes.items():
        setattr(serial, field, value)
    serial.updated_by_id = ctx.user_id
    customer_id, product_id = serial.customer_id, serial.product_id
    serial_number = serial.serial_number
    db.session.commit()
    payload: dict[str, Any] = {"serial_id": serial_id, "changes": changes}
    if "status" in changes:
        payload["previous_status"] = previous_status
        payload["status_reason"] = reason
    EventStore.record(
        EVENT_SERIAL_UPDATED, actor_user_id=ctx.user_id, customer_id=customer_id, payload=payload
    )
    if reactivated:
        EventStore.record(
            EVENT_SERIAL_REACTIVATED,
            actor_user_id=ctx.user_id,
            customer_id=customer_id,
            payload={
                "serial_id": serial_id,
                "product_id": product_id,
                "serial_number": serial_number,
                "previous_status": previous_status,
                "status": "ACTIVE",
                "reason": reason,
                "actor_user_id": ctx.user_id,
            },
        )
    return get_serial(ctx, serial_id)
