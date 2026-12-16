"""Receipt orders, receipts, evidences and discrepancies (Etapa 4).

- A receipt order lists the goods a customer expects at a warehouse. Registering a receipt
  confirms the goods at that moment (RECEIPT movements, in the same transaction as the balances).
- Per line: good units up to what is still expected -> AVAILABLE; good units above it (overage) ->
  INSPECTION + OVERAGE discrepancy; damaged units -> BLOCKED + DAMAGED discrepancy; products not in
  the order -> INSPECTION + UNEXPECTED_PRODUCT discrepancy. Held goods never become available
  until a discrepancy resolution moves them.
- Closing an order with pending quantities records SHORTAGE discrepancies.
- Isolation: reads filtered by ``customer_id`` (``receipts.read``); customer users can create and
  edit their own orders (``receipts.create``, customer forced), but only internal users register
  receipts, close orders, upload evidences or resolve discrepancies (403
  ``internal_user_required``).
- Idempotency: registering a receipt requires an ``Idempotency-Key`` header, unique per customer.
  The same key with the same normalized request (body + order) replays the original receipt
  (200, no new effects); with another request -> 409 ``idempotency_key_conflict``. Concurrent
  requests with the same key are serialized by the order lock (same order) or by
  ``uq_receipts_customer_idempotency_key`` (rollback of everything, then replay / conflict).
- Discrepancy resolution does not depend on the order status (open, received or closed).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from flask import current_app
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from app.core.errors import (
    AppError,
    ConflictError,
    NotFoundError,
    ValidationError,
    field_error,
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
from app.modules.customers.models import Customer
from app.modules.inventory import services as inventory
from app.modules.inventory.models import InventoryBalance
from app.modules.lots.models import Lot, Serial
from app.modules.products.models import Product
from app.modules.receipts.models import (
    EVIDENCE_MAX_BYTES,
    Receipt,
    ReceiptDiscrepancy,
    ReceiptEvidence,
    ReceiptLine,
    ReceiptLineSerial,
    ReceiptOrder,
    ReceiptOrderLine,
)
from app.modules.warehouses import services as warehouses
from app.modules.warehouses.models import Location

READ = "receipts.read"
CREATE = "receipts.create"
RESOLVE = "discrepancies.resolve"

ORDER_NOT_FOUND = "La orden de recepción no existe."
RECEIPT_NOT_FOUND = "La recepción no existe."
EVIDENCE_NOT_FOUND = "La evidencia no existe."
DISCREPANCY_NOT_FOUND = "La discrepancia no existe."
NOT_OPEN = "La orden no admite recepciones (está recibida, cerrada o cancelada)."
DUPLICATE_PRODUCT = "Cada producto puede figurar una sola vez en la orden."
INTERNAL_ONLY = "Solo los usuarios internos registran recepciones."
OPEN_STATUSES = ("OPEN", "PARTIALLY_RECEIVED")
ZERO = Decimal("0.000")

EVENT_ORDER_CREATED = "receipt_order.created"
EVENT_ORDER_UPDATED = "receipt_order.updated"
EVENT_ORDER_CANCELLED = "receipt_order.cancelled"
EVENT_ORDER_CLOSED = "receipt_order.closed"
EVENT_RECEIPT_REGISTERED = "receipt.registered"
EVENT_EVIDENCE_UPLOADED = "receipt.evidence_uploaded"
EVENT_DISCREPANCY_RESOLVED = "discrepancy.resolved"

IDEMPOTENCY_KEY_HEADER = "Idempotency-Key"
IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
IDEMPOTENCY_UNIQUE = "uq_receipts_customer_idempotency_key"
INVALID_IDEMPOTENCY_KEY = (
    "El encabezado Idempotency-Key no es válido: de 8 a 64 caracteres A-Z, a-z, 0-9, '_' o '-'."
)
IDEMPOTENCY_CONFLICT = (
    "La clave de idempotencia ya se usó con otra solicitud (otro cuerpo u otra orden)."
)

register_constraint_error(
    "uq_receipt_order_lines_order_product",
    422,
    "duplicate_product",
    DUPLICATE_PRODUCT,
    field="lines",
)
register_constraint_error(
    "uq_receipt_line_serials_line_serial",
    422,
    "validation_error",
    "Un número de serie figura más de una vez.",
)
register_constraint_error(
    "ck_receipts_idempotency_key_format", 422, "invalid_idempotency_key", INVALID_IDEMPOTENCY_KEY
)
# Handled explicitly in ``register_receipt`` (rollback + replay / conflict); this mapping is only
# the fallback if it ever surfaces elsewhere.
register_constraint_error(IDEMPOTENCY_UNIQUE, 409, "idempotency_key_conflict", IDEMPOTENCY_CONFLICT)
register_constraint_error(
    "ck_receipt_discrepancies_resolution_matches_type",
    422,
    "invalid_resolution",
    "La resolución no corresponde al tipo de discrepancia.",
    field="resolution",
)


# --------------------------------------------------------------------------- helpers
def _active_customer(customer_id: uuid.UUID) -> Customer:
    customer = db.session.get(Customer, customer_id)
    if customer is None:
        message = "El cliente no existe."
        raise ValidationError(message, details=field_error("customer_id", message))
    if not customer.is_active:
        message = "El cliente está inactivo."
        raise ConflictError(
            message, code="customer_inactive", details=field_error("customer_id", message)
        )
    return customer


def _visible_order(ctx: AuthContext, order_id: uuid.UUID) -> ReceiptOrder:
    order = db.session.get(ReceiptOrder, order_id)
    if order is None or not ctx.can_access(READ, order.customer_id):
        raise NotFoundError(ORDER_NOT_FOUND)
    return order


def _lock_order(ctx: AuthContext, order_id: uuid.UUID, permission: str) -> ReceiptOrder:
    _visible_order(ctx, order_id)
    order = db.session.scalar(
        sa.select(ReceiptOrder)
        .where(ReceiptOrder.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not ctx.can_access(permission, order.customer_id):
        raise scope_violation()
    # Reload the lines too (their accumulated quantities change under the lock).
    db.session.scalars(
        sa.select(ReceiptOrderLine)
        .where(ReceiptOrderLine.receipt_order_id == order_id)
        .execution_options(populate_existing=True)
    ).all()
    return order


def _receipts_count(order_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not order_ids:
        return {}
    rows = db.session.execute(
        sa.select(Receipt.receipt_order_id, sa.func.count())
        .where(Receipt.receipt_order_id.in_(order_ids))
        .group_by(Receipt.receipt_order_id)
    ).all()
    return {order_id: int(count) for order_id, count in rows}


def _decorate_orders(orders: list[ReceiptOrder]) -> list[ReceiptOrder]:
    ids = [order.id for order in orders]
    receipts = _receipts_count(ids)
    open_discrepancies: dict[uuid.UUID, int] = {}
    if ids:
        rows = db.session.execute(
            sa.select(ReceiptDiscrepancy.receipt_order_id, sa.func.count())
            .where(
                ReceiptDiscrepancy.receipt_order_id.in_(ids),
                ReceiptDiscrepancy.status == "OPEN",
            )
            .group_by(ReceiptDiscrepancy.receipt_order_id)
        ).all()
        open_discrepancies = {order_id: int(count) for order_id, count in rows}
    for order in orders:
        order.receipts_count = receipts.get(order.id, 0)
        order.open_discrepancies_count = open_discrepancies.get(order.id, 0)
    return orders


def _pending(line: ReceiptOrderLine) -> Decimal:
    return max(line.expected_quantity - line.accepted_quantity - line.damaged_quantity, ZERO)


# --------------------------------------------------------------------------- receipt orders
def list_receipt_orders(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    o = ReceiptOrder
    stmt = apply_customer_filter(sa.select(o), o.customer_id, ctx, READ)
    if args.get("customer_id") is not None:
        stmt = stmt.where(o.customer_id == resolve_target_customer(ctx, READ, args["customer_id"]))
    if args.get("warehouse_id") is not None:
        stmt = stmt.where(o.warehouse_id == args["warehouse_id"])
    if args.get("status"):
        stmt = stmt.where(o.status == args["status"])
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.where(
            sa.or_(
                o.number.ilike(pattern, escape="\\"),
                o.supplier_name.ilike(pattern, escape="\\"),
                o.supplier_reference.ilike(pattern, escape="\\"),
            )
        )
    stmt = stmt.order_by(o.created_at.desc(), sa.func.length(o.number).desc(), o.number.desc())
    page = paginate(stmt, args["page"], args["page_size"])
    _decorate_orders(page["items"])
    return page


def get_receipt_order(ctx: AuthContext, order_id: uuid.UUID) -> ReceiptOrder:
    return _decorate_orders([_visible_order(ctx, order_id)])[0]


def create_receipt_order(ctx: AuthContext, data: dict[str, Any]) -> ReceiptOrder:
    customer_id = resolve_target_customer(ctx, CREATE, data.get("customer_id"))
    if customer_id is None:
        message = "Indique el cliente de la orden."
        raise ValidationError(message, details=field_error("customer_id", message))
    if not ctx.can_access(CREATE, customer_id):
        raise scope_violation()
    _active_customer(customer_id)
    warehouse = warehouses.lock_warehouse_for_operation(data["warehouse_id"])

    seen: set[uuid.UUID] = set()
    lines = []
    for index, line in enumerate(data["lines"]):
        prefix = f"lines.{index}."
        if line["product_id"] in seen:
            raise ValidationError(
                DUPLICATE_PRODUCT,
                code="duplicate_product",
                details=field_error("lines", DUPLICATE_PRODUCT),
            )
        seen.add(line["product_id"])
        product = inventory.resolve_operation_product(
            ctx,
            CREATE,
            line["product_id"],
            customer_id,
            require_active=True,
            field_name=f"{prefix}product_id",
        )
        inventory.check_quantity(product, line["expected_quantity"], f"{prefix}expected_quantity")
        lines.append((product, line))

    order = ReceiptOrder(
        id=uuid.uuid4(),
        customer_id=customer_id,
        warehouse_id=warehouse.id,
        supplier_name=data["supplier_name"],
        supplier_reference=data.get("supplier_reference"),
        expected_date=data.get("expected_date"),
        status="OPEN",
        notes=data.get("notes"),
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(order)
    db.session.flush()
    for product, line in lines:
        db.session.add(
            ReceiptOrderLine(
                id=uuid.uuid4(),
                receipt_order_id=order.id,
                customer_id=customer_id,
                product_id=product.id,
                expected_quantity=line["expected_quantity"],
                notes=line.get("notes"),
                created_at=sa.func.clock_timestamp(),  # keeps the request order
            )
        )
    db.session.flush()
    order_id, number = order.id, order.number
    db.session.commit()
    EventStore.record(
        EVENT_ORDER_CREATED,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload={
            "receipt_order_id": order_id,
            "number": number,
            "warehouse_id": warehouse.id,
            "lines": [
                {"product_id": p.id, "expected_quantity": str(line["expected_quantity"])}
                for p, line in lines
            ],
        },
    )
    return get_receipt_order(ctx, order_id)


def update_receipt_order(
    ctx: AuthContext, order_id: uuid.UUID, data: dict[str, Any]
) -> ReceiptOrder:
    order = _lock_order(ctx, order_id, CREATE)
    if order.status != "OPEN" or _receipts_count([order.id]).get(order.id, 0) > 0:
        raise ConflictError(
            "Solo se modifica una orden abierta y sin recepciones.",
            code="receipt_order_not_editable",
        )
    fields = ("supplier_name", "supplier_reference", "expected_date", "notes")
    changes = {f: data[f] for f in fields if f in data and getattr(order, f) != data[f]}
    if not changes:
        db.session.rollback()
        return get_receipt_order(ctx, order_id)
    for name, value in changes.items():
        setattr(order, name, value)
    order.updated_by_id = ctx.user_id
    db.session.commit()
    EventStore.record(
        EVENT_ORDER_UPDATED,
        actor_user_id=ctx.user_id,
        customer_id=order.customer_id,
        payload={
            "receipt_order_id": order_id,
            "number": order.number,
            "changes": {k: (str(v) if v is not None else None) for k, v in changes.items()},
        },
    )
    return get_receipt_order(ctx, order_id)


def cancel_receipt_order(ctx: AuthContext, order_id: uuid.UUID) -> ReceiptOrder:
    order = _lock_order(ctx, order_id, CREATE)
    if _receipts_count([order.id]).get(order.id, 0) > 0:
        raise ConflictError(
            "La orden tiene recepciones: ciérrela en lugar de cancelarla.",
            code="receipt_order_has_receipts",
        )
    if order.status != "OPEN":
        raise ConflictError("La orden no está abierta.", code="receipt_order_not_open")
    order.status = "CANCELLED"
    order.cancelled_at = sa.func.now()
    order.updated_by_id = ctx.user_id
    db.session.commit()
    EventStore.record(
        EVENT_ORDER_CANCELLED,
        actor_user_id=ctx.user_id,
        customer_id=order.customer_id,
        payload={"receipt_order_id": order_id, "number": order.number},
    )
    return get_receipt_order(ctx, order_id)


def close_receipt_order(
    ctx: AuthContext, order_id: uuid.UUID, data: dict[str, Any]
) -> ReceiptOrder:
    require_internal(ctx, "Solo los usuarios internos cierran órdenes de recepción.")
    order = _lock_order(ctx, order_id, CREATE)
    if order.status not in OPEN_STATUSES:
        raise ConflictError(NOT_OPEN, code="receipt_order_not_open")
    shortages = []
    for line in order.lines:
        pending = _pending(line)
        if pending > 0:
            discrepancy = ReceiptDiscrepancy(
                id=uuid.uuid4(),
                receipt_order_id=order.id,
                receipt_id=None,
                customer_id=order.customer_id,
                warehouse_id=order.warehouse_id,
                product_id=line.product_id,
                discrepancy_type="SHORTAGE",
                quantity=pending,
                held_status=None,
                location_id=None,
                status="OPEN",
            )
            db.session.add(discrepancy)
            shortages.append({"product_id": line.product_id, "quantity": str(pending)})
    order.status = "CLOSED"
    order.closed_at = sa.func.now()
    order.closed_reason = data["reason"]
    order.updated_by_id = ctx.user_id
    db.session.flush()
    number, customer_id = order.number, order.customer_id
    db.session.commit()
    EventStore.record(
        EVENT_ORDER_CLOSED,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload={
            "receipt_order_id": order_id,
            "number": number,
            "reason": data["reason"],
            "shortages": shortages,
        },
    )
    return get_receipt_order(ctx, order_id)


# --------------------------------------------------------------------------- receipts
@dataclass
class _ReceiptLinePlan:
    index: int
    product: Product
    order_line: ReceiptOrderLine | None
    good: Decimal
    damaged: Decimal
    lot: Lot | None
    serials: list[Serial]
    location: Location
    notes: str | None
    accepted: Decimal = ZERO
    overage: Decimal = ZERO


def _resolve_lot(ctx: AuthContext, product: Product, line: dict[str, Any], prefix: str) -> Lot:
    code = line.get("lot_code")
    if not code:
        message = "El producto se controla por lote: indique el código de lote."
        raise ValidationError(
            message, code="tracking_required", details=field_error(f"{prefix}lot_code", message)
        )

    def find() -> Lot | None:
        return db.session.scalar(
            sa.select(Lot).where(
                Lot.product_id == product.id, sa.func.upper(Lot.lot_code) == code.upper()
            )
        )

    lot = find()
    made, expires = line.get("manufactured_on"), line.get("expires_on")
    if lot is None:
        if product.requires_expiration and expires is None:
            message = "El producto exige fecha de vencimiento."
            raise ValidationError(message, details=field_error(f"{prefix}expires_on", message))
        db.session.execute(
            pg_insert(Lot)
            .values(
                id=uuid.uuid4(),
                product_id=product.id,
                customer_id=product.customer_id,
                lot_code=code,
                manufactured_on=made,
                expires_on=expires,
                status="ACTIVE",
                created_by_id=ctx.user_id,
                updated_by_id=ctx.user_id,
            )
            .on_conflict_do_nothing()
        )
        lot = find()
        _ensure_lot_active(lot, prefix)  # type: ignore[arg-type]  # concurrent creation
        return lot  # type: ignore[return-value]
    for name, value in (("expires_on", expires), ("manufactured_on", made)):
        if value is not None and getattr(lot, name) is not None and getattr(lot, name) != value:
            message = f"El lote {lot.lot_code} ya existe con otra fecha ({getattr(lot, name)})."
            raise ConflictError(
                message, code="lot_mismatch", details=field_error(f"{prefix}{name}", message)
            )
    _ensure_lot_active(lot, prefix)
    return lot


def _ensure_lot_active(lot: Lot, prefix: str) -> None:
    if lot.status != "ACTIVE":
        message = f"El lote {lot.lot_code} no está activo ({lot.status})."
        raise ConflictError(
            message,
            code="lot_not_active",
            details={**field_error(f"{prefix}lot_code", message), "status": lot.status},
        )


def _resolve_serials(
    ctx: AuthContext, product: Product, numbers: list[str], prefix: str
) -> list[Serial]:
    serials = []
    for number in numbers:

        def find(value: str = number) -> Serial | None:
            return db.session.scalar(
                sa.select(Serial).where(
                    Serial.product_id == product.id,
                    sa.func.upper(Serial.serial_number) == value.upper(),
                )
            )

        serial = find()
        if serial is None:
            db.session.execute(
                pg_insert(Serial)
                .values(
                    id=uuid.uuid4(),
                    product_id=product.id,
                    customer_id=product.customer_id,
                    serial_number=number,
                    status="ACTIVE",
                    created_by_id=ctx.user_id,
                    updated_by_id=ctx.user_id,
                )
                .on_conflict_do_nothing()
            )
            serial = find()
        if serial.status != "ACTIVE":
            message = f"La serie {serial.serial_number} no está activa ({serial.status})."
            raise ConflictError(
                message,
                code="serial_not_active",
                details={
                    **field_error(f"{prefix}serial_numbers", message),
                    "serial_number": serial.serial_number,
                    "status": serial.status,
                },
            )
        in_stock = db.session.scalar(
            sa.select(
                sa.exists().where(
                    InventoryBalance.serial_id == serial.id, InventoryBalance.quantity > 0
                )
            )
        )
        if in_stock:
            message = f"La serie {serial.serial_number} ya tiene existencia."
            raise ConflictError(
                message,
                code="serial_in_stock",
                details={
                    **field_error(f"{prefix}serial_numbers", message),
                    "serial_number": serial.serial_number,
                },
            )
        serials.append(serial)
    return serials


def _plan_line(
    ctx: AuthContext,
    order: ReceiptOrder,
    index: int,
    line: dict[str, Any],
    header_location: Location,
    seen_serials: set[str],
) -> _ReceiptLinePlan:
    prefix = f"lines.{index}."
    order_lines = {ol.id: ol for ol in order.lines}
    by_product = {ol.product_id: ol for ol in order.lines}
    order_line = None
    if line.get("order_line_id") is not None:
        order_line = order_lines.get(line["order_line_id"])
        if order_line is None:
            message = "La línea no pertenece a la orden."
            raise ValidationError(message, details=field_error(f"{prefix}order_line_id", message))
        if line.get("product_id") is not None and line["product_id"] != order_line.product_id:
            message = "El producto no coincide con la línea de la orden."
            raise ValidationError(message, details=field_error(f"{prefix}product_id", message))
        product_id = order_line.product_id
    elif line.get("product_id") is not None:
        product_id = line["product_id"]
        order_line = by_product.get(product_id)
    else:
        message = "Indique la línea de la orden o el producto."
        raise ValidationError(message, details=field_error(f"{prefix}order_line_id", message))

    product = inventory.resolve_operation_product(
        ctx,
        CREATE,
        product_id,
        order.customer_id,
        require_active=True,
        field_name=f"{prefix}product_id",
    )
    good, damaged = line["quantity"], line.get("damaged_quantity") or ZERO
    if good + damaged <= 0:
        message = "Ingrese una cantidad buena o dañada mayor que cero."
        raise ValidationError(message, details=field_error(f"{prefix}quantity", message))
    inventory.check_quantity(product, good, f"{prefix}quantity")
    inventory.check_quantity(product, damaged, f"{prefix}damaged_quantity")

    lot = None
    if product.tracking_type == "LOT":
        lot = _resolve_lot(ctx, product, line, prefix)
    elif line.get("lot_code") or line.get("manufactured_on") or line.get("expires_on"):
        message = "El producto no se controla por lote."
        raise ValidationError(message, details=field_error(f"{prefix}lot_code", message))

    serials: list[Serial] = []
    numbers = line.get("serial_numbers") or []
    if product.tracking_type == "SERIAL":
        if len(numbers) != int(good + damaged):
            message = (
                "Indique un número de serie por unidad (buenas y dañadas; las dañadas al final)."
            )
            code = "tracking_required" if not numbers else "validation_error"
            raise ValidationError(
                message, code=code, details=field_error(f"{prefix}serial_numbers", message)
            )
        for number in numbers:
            token = f"{product.id}:{number.upper()}"
            if token in seen_serials:
                message = f"La serie {number} figura más de una vez."
                raise ValidationError(
                    message, details=field_error(f"{prefix}serial_numbers", message)
                )
            seen_serials.add(token)
        serials = _resolve_serials(ctx, product, numbers, prefix)
    elif numbers:
        message = "El producto no se controla por número de serie."
        raise ValidationError(message, details=field_error(f"{prefix}serial_numbers", message))

    location = header_location
    if line.get("location_id") is not None:
        location = warehouses.get_location_reference(line["location_id"], f"{prefix}location_id")
    return _ReceiptLinePlan(
        index=index,
        product=product,
        order_line=order_line,
        good=good,
        damaged=damaged,
        lot=lot,
        serials=serials,
        location=location,
        notes=line.get("notes"),
    )


def _check_received_at(received_at: datetime | None) -> None:
    if received_at is not None and received_at > datetime.now(UTC) + timedelta(minutes=5):
        message = "La fecha de recepción no puede ser futura."
        raise ValidationError(message, details=field_error("received_at", message))


def validate_idempotency_key(raw: str | None) -> str:
    """428 ``idempotency_key_required`` without the header; 422 ``invalid_idempotency_key`` if it
    does not match ``^[A-Za-z0-9_-]{8,64}$``."""
    if raw is None or not raw.strip():
        raise AppError(
            "Falta el encabezado Idempotency-Key: genere una clave única por recepción y "
            "reutilícela solo para reintentar la misma solicitud.",
            code="idempotency_key_required",
            status_code=428,
            details={"header": IDEMPOTENCY_KEY_HEADER},
        )
    if not IDEMPOTENCY_KEY_RE.fullmatch(raw):
        raise ValidationError(
            INVALID_IDEMPOTENCY_KEY,
            code="invalid_idempotency_key",
            details={"header": IDEMPOTENCY_KEY_HEADER},
        )
    return raw


def receipt_request_hash(order_id: uuid.UUID, data: dict[str, Any]) -> str:
    """SHA-256 hex of the normalized validated body plus the order id."""
    normalized = json.dumps(
        {"receipt_order_id": str(order_id), "body": data},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _idempotent_receipt(customer_id: uuid.UUID, key: str, request_hash: str) -> uuid.UUID | None:
    """Receipt already registered with ``key`` for the customer: its id when the request is the
    same (replay), 409 ``idempotency_key_conflict`` when it differs, ``None`` when unused."""
    existing = db.session.execute(
        sa.select(Receipt.id, Receipt.request_hash).where(
            Receipt.customer_id == customer_id, Receipt.idempotency_key == key
        )
    ).first()
    if existing is None:
        return None
    if existing.request_hash != request_hash:
        raise ConflictError(
            IDEMPOTENCY_CONFLICT,
            code="idempotency_key_conflict",
            details={"header": IDEMPOTENCY_KEY_HEADER},
        )
    return existing.id


def _constraint_name(error: IntegrityError) -> str | None:
    return getattr(getattr(error.orig, "diag", None), "constraint_name", None)


def register_receipt(
    ctx: AuthContext,
    order_id: uuid.UUID,
    data: dict[str, Any],
    idempotency_key: str | None,
) -> tuple[Receipt, bool]:
    """Register a receipt. Returns ``(receipt, replayed)``: ``replayed`` is ``True`` when the key
    was already used with the same request (nothing new is written)."""
    require_internal(ctx, INTERNAL_ONLY)
    key = validate_idempotency_key(idempotency_key)
    request_hash = receipt_request_hash(order_id, data)
    try:
        return _register_receipt(ctx, order_id, data, key, request_hash)
    except IntegrityError as exc:
        if _constraint_name(exc) != IDEMPOTENCY_UNIQUE:
            raise
        # A concurrent request with the same key won the race (another order of the customer):
        # nothing of this request remains; answer as a replay or a conflict.
        db.session.rollback()
        order = _visible_order(ctx, order_id)
        receipt_id = _idempotent_receipt(order.customer_id, key, request_hash)
        if receipt_id is None:
            raise ConflictError(
                "La operación entró en conflicto con otra simultánea. Reintente.",
                code="concurrency_conflict",
            ) from exc
        db.session.rollback()
        return get_receipt(ctx, receipt_id), True


def _register_receipt(
    ctx: AuthContext,
    order_id: uuid.UUID,
    data: dict[str, Any],
    key: str,
    request_hash: str,
) -> tuple[Receipt, bool]:
    # Access control first (404 / 403): a replay never reveals a receipt the caller cannot use.
    order = _lock_order(ctx, order_id, CREATE)
    # Checked under the order lock: a concurrent request with the same key on the same order
    # waits here and then sees the committed receipt.
    replay_id = _idempotent_receipt(order.customer_id, key, request_hash)
    if replay_id is not None:
        db.session.rollback()  # releases the order lock: a replay writes nothing
        return get_receipt(ctx, replay_id), True
    if order.status not in OPEN_STATUSES:
        raise ConflictError(NOT_OPEN, code="receipt_order_not_open")
    _check_received_at(data.get("received_at"))
    warehouses.lock_warehouse_for_operation(order.warehouse_id, "location_id")
    header_location = warehouses.get_location_reference(data["location_id"], "location_id")

    seen_serials: set[str] = set()
    plans = [
        _plan_line(ctx, order, index, line, header_location, seen_serials)
        for index, line in enumerate(data["lines"])
    ]

    # Destination locations: lock (stable order) and validate with everything that enters them.
    entries = [warehouses.Ingress(header_location, [], "location_id")]
    for plan in plans:
        at_header = plan.location.id == header_location.id
        entries.append(
            warehouses.Ingress(
                plan.location,
                [(plan.product, plan.good + plan.damaged)],
                "location_id" if at_header else f"lines.{plan.index}.location_id",
                capacity_field="location_id" if at_header else "lines",
            )
        )
    locked = warehouses.validate_ingress(
        entries,
        customer_id=order.customer_id,
        warehouse_id=order.warehouse_id,
        warehouse_field="location_id",
    )
    for plan in plans:
        plan.location = locked[plan.location.id]

    # Split good units into accepted (up to what is still expected) and overage.
    for plan in plans:
        if plan.order_line is None:
            continue
        line = plan.order_line
        plan.accepted = min(plan.good, _pending(line))
        plan.overage = plan.good - plan.accepted
        line.accepted_quantity = line.accepted_quantity + plan.accepted
        line.damaged_quantity = line.damaged_quantity + plan.damaged
        line.overage_quantity = line.overage_quantity + plan.overage

    receipt = Receipt(
        id=uuid.uuid4(),
        receipt_order_id=order.id,
        customer_id=order.customer_id,
        warehouse_id=order.warehouse_id,
        location_id=header_location.id,
        received_by_id=ctx.user_id,
        notes=data.get("notes"),
        idempotency_key=key,
        request_hash=request_hash,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    if data.get("received_at") is not None:
        receipt.received_at = data["received_at"]
    db.session.add(receipt)
    db.session.flush()
    receipt_id, receipt_number = receipt.id, receipt.number

    moves: list[inventory.StockMove] = []
    discrepancies: list[ReceiptDiscrepancy] = []

    def hold(plan: _ReceiptLinePlan, kind: str, status: str, qty: Decimal, serial: Any) -> None:
        discrepancies.append(
            ReceiptDiscrepancy(
                id=uuid.uuid4(),
                receipt_order_id=order.id,
                receipt_id=receipt_id,
                customer_id=order.customer_id,
                warehouse_id=order.warehouse_id,
                product_id=plan.product.id,
                lot_id=plan.lot.id if plan.lot else None,
                serial_id=serial.id if serial is not None else None,
                discrepancy_type=kind,
                quantity=qty,
                held_status=status,
                location_id=plan.location.id,
                status="OPEN",
            )
        )

    def receive(plan: _ReceiptLinePlan, status: str, qty: Decimal, serial: Any = None) -> None:
        lot_id = plan.lot.id if plan.lot else None
        serial_id = serial.id if serial is not None else None
        moves.append(
            inventory.StockMove(
                movement_type="RECEIPT",
                customer_id=order.customer_id,
                product_id=plan.product.id,
                lot_id=lot_id,
                serial_id=serial_id,
                quantity=qty,
                target=inventory.stock_key(
                    order.customer_id, plan.product.id, plan.location, lot_id, serial_id, status
                ),
                reference_type="receipt",
                reference_id=str(receipt_id),
                reference_number=receipt_number,
            )
        )

    for plan in plans:
        unexpected = plan.order_line is None
        held_good = plan.good if unexpected else plan.overage
        held_kind = "UNEXPECTED_PRODUCT" if unexpected else "OVERAGE"
        if plan.product.tracking_type == "SERIAL":
            good_count, accepted_count = int(plan.good), int(plan.accepted)
            for position, serial in enumerate(plan.serials):
                one = Decimal("1.000")
                if position >= good_count:
                    receive(plan, "BLOCKED", one, serial)
                    hold(plan, "DAMAGED", "BLOCKED", one, serial)
                elif position < accepted_count:
                    receive(plan, "AVAILABLE", one, serial)
                else:
                    receive(plan, "INSPECTION", one, serial)
                    hold(plan, held_kind, "INSPECTION", one, serial)
        else:
            if plan.accepted > 0:
                receive(plan, "AVAILABLE", plan.accepted)
            if held_good > 0:
                receive(plan, "INSPECTION", held_good)
                hold(plan, held_kind, "INSPECTION", held_good, None)
            if plan.damaged > 0:
                receive(plan, "BLOCKED", plan.damaged)
                hold(plan, "DAMAGED", "BLOCKED", plan.damaged, None)

        receipt_line = ReceiptLine(
            id=uuid.uuid4(),
            receipt_id=receipt_id,
            customer_id=order.customer_id,
            order_line_id=plan.order_line.id if plan.order_line else None,
            product_id=plan.product.id,
            lot_id=plan.lot.id if plan.lot else None,
            quantity=plan.good,
            damaged_quantity=plan.damaged,
            accepted_quantity=plan.accepted,
            overage_quantity=plan.overage,
            location_id=plan.location.id,
            notes=plan.notes,
            created_at=sa.func.clock_timestamp(),  # keeps the request order
        )
        db.session.add(receipt_line)
        db.session.flush()
        for position, serial in enumerate(plan.serials):
            db.session.add(
                ReceiptLineSerial(
                    id=uuid.uuid4(),
                    receipt_line_id=receipt_line.id,
                    customer_id=order.customer_id,
                    serial_id=serial.id,
                    is_damaged=position >= int(plan.good),
                    created_at=sa.func.clock_timestamp(),
                )
            )
    db.session.add_all(discrepancies)
    db.session.flush()
    movements = inventory.post_moves(ctx.user_id, moves)

    all_done = all(_pending(line) == 0 for line in order.lines)
    order.status = "RECEIVED" if all_done else "PARTIALLY_RECEIVED"
    order.updated_by_id = ctx.user_id
    db.session.flush()
    order_number, customer_id = order.number, order.customer_id
    movement_numbers = [movement.number for movement in movements]
    db.session.commit()
    EventStore.record(
        EVENT_RECEIPT_REGISTERED,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload={
            "receipt_id": receipt_id,
            "number": receipt_number,
            "receipt_order_id": order_id,
            "receipt_order_number": order_number,
            "lines": [
                {
                    "product_id": plan.product.id,
                    "quantity": str(plan.good),
                    "damaged_quantity": str(plan.damaged),
                    "accepted_quantity": str(plan.accepted),
                    "overage_quantity": str(plan.overage),
                    "location_id": plan.location.id,
                }
                for plan in plans
            ],
            "movements": movement_numbers,
            "discrepancies": len(discrepancies),
            "idempotency_key": key,
        },
    )
    return get_receipt(ctx, receipt_id), False


def _decorate_receipts(receipts: list[Receipt]) -> list[Receipt]:
    ids = [receipt.id for receipt in receipts]
    by_receipt: dict[uuid.UUID, list[ReceiptDiscrepancy]] = {rid: [] for rid in ids}
    if ids:
        rows = db.session.scalars(
            sa.select(ReceiptDiscrepancy)
            .where(ReceiptDiscrepancy.receipt_id.in_(ids))
            .order_by(ReceiptDiscrepancy.created_at, ReceiptDiscrepancy.number)
        )
        for discrepancy in rows:
            by_receipt[discrepancy.receipt_id].append(discrepancy)  # type: ignore[index]
    for receipt in receipts:
        receipt.discrepancies = by_receipt.get(receipt.id, [])
    return receipts


def list_receipts(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    r = Receipt
    stmt = apply_customer_filter(sa.select(r), r.customer_id, ctx, READ)
    if args.get("customer_id") is not None:
        stmt = stmt.where(r.customer_id == resolve_target_customer(ctx, READ, args["customer_id"]))
    for name in ("warehouse_id", "receipt_order_id"):
        if args.get(name) is not None:
            stmt = stmt.where(getattr(r, name) == args[name])
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.join(ReceiptOrder, ReceiptOrder.id == r.receipt_order_id).where(
            sa.or_(
                r.number.ilike(pattern, escape="\\"),
                ReceiptOrder.number.ilike(pattern, escape="\\"),
                ReceiptOrder.supplier_name.ilike(pattern, escape="\\"),
            )
        )
    stmt = stmt.order_by(r.received_at.desc(), sa.func.length(r.number).desc(), r.number.desc())
    page = paginate(stmt, args["page"], args["page_size"])
    _decorate_receipts(page["items"])
    return page


def _visible_receipt(ctx: AuthContext, receipt_id: uuid.UUID) -> Receipt:
    receipt = db.session.get(Receipt, receipt_id)
    if receipt is None or not ctx.can_access(READ, receipt.customer_id):
        raise NotFoundError(RECEIPT_NOT_FOUND)
    return receipt


def get_receipt(ctx: AuthContext, receipt_id: uuid.UUID) -> Receipt:
    return _decorate_receipts([_visible_receipt(ctx, receipt_id)])[0]


# --------------------------------------------------------------------------- evidences
# extension -> (content type, signature check)
EVIDENCE_TYPES: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}
_UNSAFE_NAME = re.compile(r"[\x00-\x1f\x7f/\\:*?\"<>|]+")


def _signature_ok(content_type: str, head: bytes) -> bool:
    if content_type == "image/jpeg":
        return head.startswith(b"\xff\xd8\xff")
    if content_type == "image/png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type == "image/webp":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if content_type == "application/pdf":
        return head.startswith(b"%PDF-")
    return False


def sanitize_file_name(raw: str | None, extension: str) -> str:
    """Base name only, no control / path characters, at most 255 characters (extension kept)."""
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = _UNSAFE_NAME.sub("_", name).strip(" .")
    if not name or not name.lower().endswith(extension):
        name = f"{name or 'evidencia'}{extension}" if name else f"evidencia{extension}"
    if len(name) > 255:
        stem = name[: -len(extension)]
        name = stem[: 255 - len(extension)] + extension
    return name


def _unsupported(message: str) -> AppError:
    return AppError(
        message,
        code="unsupported_file_type",
        status_code=415,
        details={**field_error("file", message), "allowed": sorted(set(EVIDENCE_TYPES.values()))},
    )


def _upload_root() -> Path:
    return Path(current_app.config["UPLOAD_DIR"]) / "receipts"


def upload_evidence(
    ctx: AuthContext, receipt_id: uuid.UUID, upload: Any, description: str | None
) -> ReceiptEvidence:
    require_internal(ctx, "Solo los usuarios internos adjuntan evidencias.")
    receipt = _visible_receipt(ctx, receipt_id)
    if not ctx.can_access(CREATE, receipt.customer_id):
        raise scope_violation()
    if upload is None or not getattr(upload, "filename", None):
        message = "Adjunte un archivo."
        raise ValidationError(message, details=field_error("file", message))

    extension = Path(upload.filename.replace("\\", "/")).suffix.lower()
    content_type = EVIDENCE_TYPES.get(extension)
    if content_type is None:
        raise _unsupported("Tipo de archivo no admitido: JPEG, PNG, WEBP o PDF.")
    declared = (upload.mimetype or "").lower()
    if declared != content_type:
        raise _unsupported("El tipo declarado del archivo no coincide con su extensión.")

    max_bytes = int(current_app.config.get("EVIDENCE_MAX_BYTES", EVIDENCE_MAX_BYTES))
    content = upload.stream.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise AppError(
            f"El archivo supera el máximo de {max_bytes // (1024 * 1024)} MB.",
            code="file_too_large",
            status_code=413,
            details={"max_bytes": max_bytes},
        )
    if not content:
        message = "El archivo está vacío."
        raise ValidationError(message, details=field_error("file", message))
    if not _signature_ok(content_type, content[:16]):
        raise _unsupported("El contenido del archivo no corresponde a su tipo.")

    digest = hashlib.sha256(content).hexdigest()
    stored_name = f"{uuid.uuid4().hex}{extension}"
    root = _upload_root()
    root.mkdir(parents=True, exist_ok=True)
    final_path = root / stored_name
    fd, tmp_name = tempfile.mkstemp(dir=root, prefix=".upload-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
        os.replace(tmp_name, final_path)
    except OSError:
        Path(tmp_name).unlink(missing_ok=True)
        raise

    try:
        evidence = ReceiptEvidence(
            id=uuid.uuid4(),
            receipt_id=receipt.id,
            customer_id=receipt.customer_id,
            file_name=sanitize_file_name(upload.filename, extension),
            stored_name=stored_name,
            content_type=content_type,
            size_bytes=len(content),
            sha256=digest,
            description=description,
            uploaded_by_id=ctx.user_id,
        )
        db.session.add(evidence)
        db.session.flush()
        evidence_id, customer_id, file_name = evidence.id, evidence.customer_id, evidence.file_name
        db.session.commit()
    except Exception:
        db.session.rollback()
        final_path.unlink(missing_ok=True)
        raise
    EventStore.record(
        EVENT_EVIDENCE_UPLOADED,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload={
            "receipt_id": receipt_id,
            "evidence_id": evidence_id,
            "file_name": file_name,
            "content_type": content_type,
            "size_bytes": len(content),
            "sha256": digest,
        },
    )
    return db.session.get(ReceiptEvidence, evidence_id)  # type: ignore[return-value]


@dataclass(frozen=True)
class EvidenceFile:
    path: Path
    file_name: str
    content_type: str


def evidence_file(ctx: AuthContext, receipt_id: uuid.UUID, evidence_id: uuid.UUID) -> EvidenceFile:
    """Same access control as the receipt; the stored name never comes from the client."""
    receipt = _visible_receipt(ctx, receipt_id)
    evidence = db.session.get(ReceiptEvidence, evidence_id)
    if evidence is None or evidence.receipt_id != receipt.id:
        raise NotFoundError(EVIDENCE_NOT_FOUND)
    root = _upload_root().resolve()
    path = (root / evidence.stored_name).resolve()
    if path.parent != root or not path.is_file():
        raise NotFoundError("El archivo de la evidencia no está disponible.")
    return EvidenceFile(path=path, file_name=evidence.file_name, content_type=evidence.content_type)


# --------------------------------------------------------------------------- discrepancies
def list_discrepancies(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    d = ReceiptDiscrepancy
    stmt = apply_customer_filter(sa.select(d), d.customer_id, ctx, READ)
    if args.get("customer_id") is not None:
        stmt = stmt.where(d.customer_id == resolve_target_customer(ctx, READ, args["customer_id"]))
    for name in ("warehouse_id", "receipt_order_id", "status", "discrepancy_type"):
        if args.get(name) is not None:
            stmt = stmt.where(getattr(d, name) == args[name])
    stmt = stmt.order_by(d.created_at.desc(), sa.func.length(d.number).desc(), d.number.desc())
    return paginate(stmt, args["page"], args["page_size"])


def resolve_discrepancy(
    ctx: AuthContext, discrepancy_id: uuid.UUID, data: dict[str, Any]
) -> ReceiptDiscrepancy:
    require_internal(ctx, "Solo los usuarios internos resuelven discrepancias.")
    discrepancy = db.session.get(ReceiptDiscrepancy, discrepancy_id)
    if discrepancy is None or not ctx.can_access(READ, discrepancy.customer_id):
        raise NotFoundError(DISCREPANCY_NOT_FOUND)
    discrepancy = db.session.scalar(
        sa.select(ReceiptDiscrepancy)
        .where(ReceiptDiscrepancy.id == discrepancy_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not ctx.can_access(RESOLVE, discrepancy.customer_id):
        raise scope_violation()
    if discrepancy.status == "RESOLVED":
        raise ConflictError("La discrepancia ya fue resuelta.", code="discrepancy_already_resolved")
    resolution = data["resolution"]
    is_shortage = discrepancy.discrepancy_type == "SHORTAGE"
    if is_shortage != (resolution == "ACCEPT_SHORTAGE"):
        message = (
            "Un faltante solo se resuelve con ACCEPT_SHORTAGE."
            if is_shortage
            else "ACCEPT_SHORTAGE solo aplica a faltantes."
        )
        raise ValidationError(
            message, code="invalid_resolution", details=field_error("resolution", message)
        )

    moves: list[inventory.StockMove] = []
    if not is_shortage:
        location = db.session.get(Location, discrepancy.location_id)
        held = inventory.stock_key(
            discrepancy.customer_id,
            discrepancy.product_id,
            location,
            discrepancy.lot_id,
            discrepancy.serial_id,
            discrepancy.held_status,  # type: ignore[arg-type]
        )
        common = {
            "customer_id": discrepancy.customer_id,
            "product_id": discrepancy.product_id,
            "lot_id": discrepancy.lot_id,
            "serial_id": discrepancy.serial_id,
            "quantity": discrepancy.quantity,
            "source": held,
            "release_held": discrepancy.quantity,
            "reason": data["notes"],
            "reference_type": "discrepancy",
            "reference_id": str(discrepancy.id),
            "reference_number": discrepancy.number,
        }
        if resolution == "RELEASE_TO_AVAILABLE":
            # Releasing makes the goods available: same ingress rules (nothing physically
            # enters the location, so no capacity).
            location = warehouses.validate_ingress(
                [warehouses.Ingress(location, [], "location_id")],
                customer_id=discrepancy.customer_id,
                warehouse_id=location.warehouse_id,
            )[location.id]
            target = inventory.stock_key(
                discrepancy.customer_id,
                discrepancy.product_id,
                location,
                discrepancy.lot_id,
                discrepancy.serial_id,
                "AVAILABLE",
            )
            moves.append(
                inventory.StockMove(movement_type="STATUS_CHANGE", target=target, **common)
            )
        elif resolution == "KEEP_BLOCKED":
            if discrepancy.held_status == "INSPECTION":
                target = inventory.stock_key(
                    discrepancy.customer_id,
                    discrepancy.product_id,
                    location,
                    discrepancy.lot_id,
                    discrepancy.serial_id,
                    "BLOCKED",
                )
                moves.append(
                    inventory.StockMove(movement_type="STATUS_CHANGE", target=target, **common)
                )
        else:  # RETURN_TO_SUPPLIER / WRITE_OFF
            moves.append(inventory.StockMove(movement_type="ISSUE", **common))
    movements = inventory.post_moves(ctx.user_id, moves) if moves else []

    discrepancy.status = "RESOLVED"
    discrepancy.resolution = resolution
    discrepancy.resolution_notes = data["notes"]
    discrepancy.resolved_at = sa.func.now()
    discrepancy.resolved_by_id = ctx.user_id
    db.session.flush()
    number, customer_id = discrepancy.number, discrepancy.customer_id
    movement_numbers = [movement.number for movement in movements]
    db.session.commit()
    EventStore.record(
        EVENT_DISCREPANCY_RESOLVED,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload={
            "discrepancy_id": discrepancy_id,
            "number": number,
            "resolution": resolution,
            "notes": data["notes"],
            "movements": movement_numbers,
        },
    )
    return db.session.get(ReceiptDiscrepancy, discrepancy_id)  # type: ignore[return-value]
