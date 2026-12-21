"""Shipments, packages, tracking, returns and dispatches (Etapa 6).

Model
- A shipment (ENV) belongs to ONE order; an order can have several. It carries packages (BUL) with
  items (order line + lot / serial + quantity). A dispatch (DSP) groups READY shipments of the same
  warehouse and carrier; confirming it is the only way goods leave the warehouse.
- What is packable per order line = picked - shipped - packed in other PENDING / READY shipments.
  Lots / series must still be reserved for that line in the dispatch staging location.
- Confirming a dispatch posts one ``SHIPMENT_OUT`` movement per consumed allocation (AVAILABLE stock
  leaves the dispatch location, the order reservation is consumed), adds ``shipped_quantity`` to the
  lines and moves the shipments to DISPATCHED. A return posts ``RETURN_IN`` into a RETURNS location
  as INSPECTION stock and adds ``returned_quantity``. Movements are never reversed: corrections are
  new movements.

Concurrency: every write is ONE transaction. Lock order: order -> order lines -> reservations
(``orders.lock_order``) -> shipment(s) -> dispatch -> locations -> balances (``post_moves``). The
order lock serializes packing (no over-packing), cancellations and confirmations of the same order;
confirming the same dispatch twice makes the second wait on the order and then find it CONFIRMED.

Isolation: reads are filtered by ``customer_id`` (``shipments.read`` scope, 404 outside it); carrier
users only see the shipments of their carrier once DISPATCHED (no inventory or internal data);
dispatches and carriers are internal only (403 ``internal_user_required``). Audit events
(``shipment.*``, ``dispatch.*``) go to MongoDB after the commit.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import quote

import sqlalchemy as sa
from flask import current_app
from sqlalchemy.exc import IntegrityError

from app.core import uploads
from app.core.audit_context import set_carrier_webhook_context
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
    field_error,
    register_constraint_error,
)
from app.core.events import EventStore, IntegrationLogStore
from app.core.permissions import AuthContext
from app.core.schemas import like_pattern, paginate
from app.core.tenancy import (
    apply_customer_filter,
    require_internal,
    resolve_target_customer,
    scope_violation,
)
from app.extensions import db
from app.modules.carriers import services as carriers
from app.modules.carriers.models import Carrier, CarrierService
from app.modules.deliveries.models import DeliveryAttempt, DeliveryReschedule
from app.modules.inventory import services as inventory
from app.modules.inventory.models import InventoryReservation
from app.modules.lots.models import Serial
from app.modules.notifications.emit import emit
from app.modules.orders import services as orders
from app.modules.orders.models import Order, OrderLine
from app.modules.products.models import Product
from app.modules.shipments import integrations
from app.modules.shipments.models import (
    DISPATCH_DOCUMENT_TYPES,
    DOCUMENT_MAX_BYTES,
    SHIPMENT_DISPATCHED_STATUSES,
    Dispatch,
    DispatchDocument,
    Shipment,
    ShipmentItem,
    ShipmentPackage,
    ShipmentTrackingEvent,
)
from app.modules.warehouses import services as warehouses

READ = "shipments.read"
MANAGE = "shipments.manage"
TRACK = "shipments.track"

ZERO = Decimal("0.000")
OPEN_STATUSES = ("PENDING", "READY")
TRACKABLE_STATUSES = ("DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "FAILED_DELIVERY")
RETURNABLE_STATUSES = ("DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "FAILED_DELIVERY")
# Dispatched shipments whose goods are still on the road: their pending quantity is meaningful.
DELIVERY_PENDING_STATUSES = ("DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "FAILED_DELIVERY")
# ``delivery_state=pending`` of the list: the delivery queue.
DELIVERY_QUEUE_STATUSES = ("OUT_FOR_DELIVERY", "FAILED_DELIVERY")
# Shipments that count against the uniqueness of a serial (a cancelled / returned one is back in
# the warehouse's hands).
SERIAL_RESERVING_EXCLUDED = ("CANCELLED", "RETURNED")
# Status changes registrable as tracking events (and accepted from carrier APIs) in this stage.
TRACKING_TRANSITIONS = {
    ("DISPATCHED", "IN_TRANSIT"),
    ("IN_TRANSIT", "OUT_FOR_DELIVERY"),
    ("OUT_FOR_DELIVERY", "IN_TRANSIT"),
}
CLOCK_TOLERANCE = timedelta(seconds=30)
DOCUMENT_AREA = "dispatches"
INTERNAL_ONLY_DISPATCHES = "Solo los usuarios internos operan despachos."
INTERNAL_ONLY_SHIPMENTS = "Solo los usuarios internos operan envíos."

SHIPMENT_NOT_FOUND = "El envío no existe."
PACKAGE_NOT_FOUND = "El paquete no existe."
DISPATCH_NOT_FOUND = "El despacho no existe."
DOCUMENT_NOT_FOUND = "El documento no existe."

EVENT_SHIPMENT_CREATED = "shipment.created"
EVENT_SHIPMENT_UPDATED = "shipment.updated"
EVENT_SHIPMENT_READY = "shipment.ready"
EVENT_SHIPMENT_REOPENED = "shipment.reopened"
EVENT_SHIPMENT_CANCELLED = "shipment.cancelled"
EVENT_SHIPMENT_DISPATCHED = "shipment.dispatched"
EVENT_SHIPMENT_RETURNED = "shipment.returned"
EVENT_SHIPMENT_TRACKING = "shipment.tracking_recorded"
EVENT_SHIPMENT_EXTERNAL = "shipment.tracking_external_update"
EVENT_PACKAGE_ADDED = "shipment.package_added"
EVENT_PACKAGE_UPDATED = "shipment.package_updated"
EVENT_PACKAGE_REMOVED = "shipment.package_removed"
EVENT_DISPATCH_CREATED = "dispatch.created"
EVENT_DISPATCH_SHIPMENTS_ADDED = "dispatch.shipments_added"
EVENT_DISPATCH_SHIPMENT_REMOVED = "dispatch.shipment_removed"
EVENT_DISPATCH_CONFIRMED = "dispatch.confirmed"
EVENT_DISPATCH_CANCELLED = "dispatch.cancelled"
EVENT_DISPATCH_DOCUMENT = "dispatch.document_uploaded"

_CONCURRENCY = "La operación cambió por otra simultánea. Reintente."
register_constraint_error(
    "trg_shipments_status_transition",
    409,
    "invalid_shipment_transition",
    "La transición de estado del envío no está permitida.",
)
for _constraint in (
    "trg_shipments_dispatch_state",
    "ck_shipments_status_dispatch_coherent",
    "ck_shipments_cancelled_coherent",
    "ck_shipments_returned_coherent",
    "trg_shipments_identity_immutable",
    "trg_shipments_initial_status",
    "uq_shipments_tracking_code",
    "ck_dispatches_confirmed_coherent",
    "ck_dispatches_cancelled_coherent",
    "trg_dispatches_cancel_empty",
    "trg_dispatches_initial_status",
    "ck_order_lines_shipped_within_picked",
    "ck_order_lines_returned_within_shipped",
):
    register_constraint_error(_constraint, 409, "concurrency_conflict", _CONCURRENCY)
register_constraint_error(
    "fk_shipments_dispatch_scope",
    409,
    "shipment_not_dispatchable",
    "El envío no coincide con el depósito y el transportista del despacho.",
)
register_constraint_error(
    "ck_shipments_carrier_required_from_ready",
    409,
    "shipment_not_ready",
    "El envío necesita un transportista asignado.",
)
register_constraint_error(
    "fk_shipments_service_carrier",
    422,
    "validation_error",
    "El servicio no pertenece al transportista.",
    field="carrier_service_id",
)
register_constraint_error(
    "fk_shipments_returned_location_warehouse",
    422,
    "location_warehouse_mismatch",
    "La ubicación no pertenece al depósito del envío.",
    field="location_id",
)
register_constraint_error(
    "trg_dispatches_status_transition",
    409,
    "dispatch_not_open",
    "El despacho ya no está abierto.",
)
register_constraint_error(
    "trg_dispatches_confirm_empty",
    409,
    "dispatch_empty",
    "El despacho no tiene envíos.",
)
register_constraint_error(
    "uq_shipment_items_shipment_serial",
    409,
    "serial_already_in_shipment",
    "La serie ya está en el envío.",
)
register_constraint_error(
    "uq_shipment_items_package_line_lot_serial",
    422,
    "duplicate_item",
    "El mismo producto (lote / serie) figura más de una vez en el paquete.",
    field="items",
)
register_constraint_error(
    "trg_shipment_items_tracking",
    422,
    "tracking_required",
    inventory.TRACKING_MISMATCH,
    field="items",
)
register_constraint_error(
    "trg_shipment_tracking_events_immutable",
    409,
    "record_immutable",
    "Los eventos de seguimiento no se modifican.",
)
for _constraint, _field in (
    ("ck_shipment_packages_weight_positive", "weight_kg"),
    ("ck_shipment_packages_length_positive", "length_cm"),
    ("ck_shipment_packages_width_positive", "width_cm"),
    ("ck_shipment_packages_height_positive", "height_cm"),
    ("ck_shipment_packages_label_not_blank", "label"),
    ("ck_shipments_external_reference_not_blank", "external_reference"),
    ("ck_shipments_destination_is_object", "destination"),
    ("ck_dispatches_vehicle_plate_not_blank", "vehicle_plate"),
    ("ck_dispatches_driver_name_not_blank", "driver_name"),
    ("ck_shipment_items_quantity_positive", "items"),
    ("ck_shipment_items_serial_single_unit", "items"),
):
    register_constraint_error(
        _constraint, 422, "validation_error", "El valor indicado no es válido.", field=_field
    )
register_constraint_error(
    "fk_shipment_items_product_owner",
    409,
    "product_has_operations",
    inventory.PRODUCT_HAS_OPERATIONS,
)


# =========================================================================== helpers
def _now() -> datetime:
    return datetime.now(UTC)


def _start_of_day(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


def _date_filters(stmt: Any, column: Any, args: dict[str, Any]) -> Any:
    if args.get("date_from") is not None:
        stmt = stmt.where(column >= _start_of_day(args["date_from"]))
    if args.get("date_to") is not None:
        stmt = stmt.where(column < _start_of_day(args["date_to"]) + timedelta(days=1))
    return stmt


def fmt(value: Decimal | None) -> str:
    return inventory.fmt(value)


def _field_error(field_name: str, message: str, code: str = "validation_error") -> ValidationError:
    return ValidationError(message, code=code, details=field_error(field_name, message))


@dataclass
class _Pending:
    """Audit events to record after the commit (in order)."""

    items: list[tuple[str, uuid.UUID | None, Any, dict[str, Any]]] = field(default_factory=list)

    def add(
        self, event_type: str, actor: uuid.UUID | None, customer_id: Any, payload: dict[str, Any]
    ) -> None:
        self.items.append((event_type, actor, customer_id, payload))

    def record(self) -> None:
        for event_type, actor, customer_id, payload in self.items:
            EventStore.record(
                event_type, actor_user_id=actor, customer_id=customer_id, payload=payload
            )


def _shipment_payload(shipment: Shipment, **extra: Any) -> dict[str, Any]:
    return {
        "shipment_id": shipment.id,
        "number": shipment.number,
        "tracking_code": shipment.tracking_code,
        "order_id": shipment.order_id,
        "status": shipment.status,
        "carrier_id": shipment.carrier_id,
        **extra,
    }


def _movements_payload(movements: list[Any]) -> list[dict[str, Any]]:
    return [
        {
            "movement_id": movement.id,
            "number": movement.number,
            "movement_type": movement.movement_type,
            "product_id": movement.product_id,
            "quantity": fmt(movement.quantity),
        }
        for movement in movements
    ]


def _emit_status_changed(shipment: Shipment, previous_status: str, event_id: uuid.UUID) -> None:
    """Outbox notification of a shipment status change (same transaction as the change)."""
    emit(
        "shipment.status_changed",
        shipment.customer_id,
        "shipment",
        shipment.id,
        {
            "shipment_id": shipment.id,
            "number": shipment.number,
            "tracking_code": shipment.tracking_code,
            "previous_status": previous_status,
            "status": shipment.status,
        },
        dedupe_token=event_id,
    )


def _add_tracking_event(
    shipment: Shipment,
    status: str,
    *,
    event_type: str = "STATUS_CHANGE",
    source: str = "SYSTEM",
    occurred_at: datetime | None = None,
    recorded_by: uuid.UUID | None = None,
    location_text: str | None = None,
    notes: str | None = None,
    external_event_id: str | None = None,
) -> ShipmentTrackingEvent:
    event = ShipmentTrackingEvent(
        id=uuid.uuid4(),
        shipment_id=shipment.id,
        customer_id=shipment.customer_id,
        status=status,
        event_type=event_type,
        occurred_at=occurred_at or _now(),
        location_text=location_text,
        notes=notes,
        source=source,
        recorded_by_id=recorded_by,
        external_event_id=external_event_id,
        created_at=sa.func.clock_timestamp(),
    )
    db.session.add(event)
    db.session.flush()
    return event


def _order_event(
    order: Order,
    event_type: str,
    actor: uuid.UUID | None,
    shipment: Shipment,
    *,
    status_change: tuple[str, str] | None = None,
    notes: str | None = None,
    **data: Any,
) -> None:
    """Order history entry (customer-safe: no locations, movements or internal ids)."""
    orders.record_order_event(
        order,
        event_type,
        actor,
        status_change=status_change,
        notes=notes,
        data={
            "shipment_id": shipment.id,
            "number": shipment.number,
            "tracking_code": shipment.tracking_code,
            **data,
        },
    )


# =========================================================================== access
def _carrier_sees(ctx: AuthContext, shipment: Shipment) -> bool:
    return (
        ctx.carrier_id is not None
        and shipment.carrier_id == ctx.carrier_id
        and shipment.status in SHIPMENT_DISPATCHED_STATUSES
        and (ctx.has(READ) or ctx.has(TRACK))
    )


def _can_read(ctx: AuthContext, shipment: Shipment) -> bool:
    if ctx.is_carrier:
        return _carrier_sees(ctx, shipment)
    if ctx.is_internal:
        return any(ctx.can_access(code, shipment.customer_id) for code in (READ, MANAGE, TRACK))
    return ctx.can_access(READ, shipment.customer_id)


def visible_shipment(ctx: AuthContext, shipment_id: uuid.UUID) -> Shipment:
    shipment = db.session.get(Shipment, shipment_id)
    if shipment is None or not _can_read(ctx, shipment):
        raise NotFoundError(SHIPMENT_NOT_FOUND)
    return shipment


def _visible_filter(stmt: Any, ctx: AuthContext) -> Any:
    s = Shipment
    if ctx.is_carrier:
        if not (ctx.has(READ) or ctx.has(TRACK)):
            return stmt.where(sa.false())
        return stmt.where(
            s.carrier_id == ctx.carrier_id, s.status.in_(SHIPMENT_DISPATCHED_STATUSES)
        )
    if ctx.is_internal:
        scopes = [ctx.scope(code) for code in (READ, MANAGE, TRACK)]
        if any(scope is not None and not isinstance(scope, frozenset) for scope in scopes):
            return stmt
        allowed = set().union(*[scope for scope in scopes if isinstance(scope, frozenset)])
        return stmt.where(s.customer_id.in_(allowed)) if allowed else stmt.where(sa.false())
    return apply_customer_filter(stmt, s.customer_id, ctx, READ)


def _require_manage(ctx: AuthContext, customer_id: uuid.UUID, message: str | None = None) -> None:
    """Internal user holding ``shipments.manage`` on the customer (403 otherwise)."""
    require_internal(ctx, message or INTERNAL_ONLY_SHIPMENTS)
    if not ctx.has(MANAGE):
        raise ForbiddenError(details={"required_permissions": [MANAGE]})
    if not ctx.can_access(MANAGE, customer_id):
        raise scope_violation()


def _decorate(ctx: AuthContext, shipments: list[Shipment]) -> list[Shipment]:
    """Transient view attributes: order number, summary of items, tracking URL, masking."""
    order_ids = {shipment.order_id for shipment in shipments}
    numbers: dict[uuid.UUID, str] = {}
    if order_ids:
        numbers = dict(
            db.session.execute(  # type: ignore[arg-type]
                sa.select(Order.id, Order.number).where(Order.id.in_(order_ids))
            ).all()
        )
    masked = not ctx.is_internal
    for shipment in shipments:
        shipment.order_number = numbers.get(shipment.order_id, "")
        shipment.view_masked = masked
        summary: dict[uuid.UUID, dict[str, Any]] = {}
        for package in shipment.packages:
            for item in package.items:
                row = summary.setdefault(
                    item.order_line_id,
                    {
                        "order_line_id": item.order_line_id,
                        "product_id": item.product_id,
                        "product_sku": item.product.sku,
                        "product_name": item.product.name,
                        "quantity": ZERO,
                    },
                )
                row["quantity"] += item.quantity
        shipment.items_summary = list(summary.values())
        _delivery_totals(shipment)
        template = shipment.carrier.tracking_url_template if shipment.carrier else None
        shipment.tracking_url = (
            template.replace("{tracking}", quote(shipment.external_reference, safe=""))
            if template and shipment.external_reference
            else None
        )
    _delivery_extras(shipments)
    return shipments


def _delivery_totals(shipment: Shipment) -> None:
    """Quantities of the delivery summary (Etapa 7) from the loaded items."""
    delivered = returned = quantity = ZERO
    for package in shipment.packages:
        for item in package.items:
            quantity += item.quantity
            delivered += item.delivered_quantity
            returned += item.returned_quantity
    shipment.delivered_quantity_total = delivered
    shipment.pending_quantity_total = (
        max(quantity - delivered - returned, ZERO)
        if shipment.status in DELIVERY_PENDING_STATUSES
        else ZERO
    )


def _delivery_extras(shipments: list[Shipment]) -> None:
    """Attempts count and current rescheduled date of the shipments (two grouped queries)."""
    for shipment in shipments:
        shipment.delivery_attempts_count_total = 0
        shipment.scheduled_for_date = None
    ids = [shipment.id for shipment in shipments if shipment.dispatched_at is not None]
    if not ids:
        return
    counts = dict(
        db.session.execute(
            sa.select(DeliveryAttempt.shipment_id, sa.func.count(DeliveryAttempt.id))
            .where(DeliveryAttempt.shipment_id.in_(ids))
            .group_by(DeliveryAttempt.shipment_id)
        ).all()
    )
    out_ids = [s.id for s in shipments if s.id in ids and s.status == "OUT_FOR_DELIVERY"]
    scheduled: dict[uuid.UUID, date] = {}
    if out_ids:
        # Latest attempt per shipment (rows come ordered: the last one wins).
        last_attempt: dict[uuid.UUID, uuid.UUID] = {}
        for shipment_id, attempt_id in db.session.execute(
            sa.select(DeliveryAttempt.shipment_id, DeliveryAttempt.id)
            .where(DeliveryAttempt.shipment_id.in_(out_ids))
            .order_by(DeliveryAttempt.shipment_id, DeliveryAttempt.attempt_number)
        ):
            last_attempt[shipment_id] = attempt_id
        latest: dict[uuid.UUID, tuple[uuid.UUID, date]] = {}
        for shipment_id, from_attempt_id, scheduled_for in db.session.execute(
            sa.select(
                DeliveryReschedule.shipment_id,
                DeliveryReschedule.from_attempt_id,
                DeliveryReschedule.scheduled_for,
            )
            .where(DeliveryReschedule.shipment_id.in_(out_ids))
            .order_by(DeliveryReschedule.shipment_id, DeliveryReschedule.created_at)
        ):
            latest[shipment_id] = (from_attempt_id, scheduled_for)
        for shipment_id, (from_attempt_id, scheduled_for) in latest.items():
            # Current only while no attempt was recorded after the reschedule.
            if last_attempt.get(shipment_id) == from_attempt_id:
                scheduled[shipment_id] = scheduled_for
    for shipment in shipments:
        shipment.delivery_attempts_count_total = int(counts.get(shipment.id, 0))
        shipment.scheduled_for_date = scheduled.get(shipment.id)


def get_shipment(ctx: AuthContext, shipment_id: uuid.UUID) -> Shipment:
    return _decorate(ctx, [visible_shipment(ctx, shipment_id)])[0]


def _reload(ctx: AuthContext, shipment_id: uuid.UUID) -> Shipment:
    """Fresh, decorated shipment after a commit."""
    db.session.expire_all()
    return _decorate(ctx, [db.session.get(Shipment, shipment_id)])[0]  # type: ignore[list-item]


def get_by_tracking(ctx: AuthContext, tracking_code: str) -> Shipment:
    shipment = db.session.scalar(
        sa.select(Shipment).where(Shipment.tracking_code == tracking_code.strip().upper())
    )
    if shipment is None or not _can_read(ctx, shipment):
        raise NotFoundError(SHIPMENT_NOT_FOUND)
    return _decorate(ctx, [shipment])[0]


def list_shipments(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    s = Shipment
    stmt = _visible_filter(sa.select(s), ctx)
    if args.get("customer_id") is not None:
        if ctx.is_carrier:
            stmt = stmt.where(s.customer_id == args["customer_id"])
        else:
            stmt = stmt.where(
                s.customer_id == resolve_target_customer(ctx, READ, args["customer_id"])
            )
    for name in ("warehouse_id", "order_id", "carrier_id", "status", "dispatch_id"):
        if args.get(name) is not None:
            stmt = stmt.where(getattr(s, name) == args[name])
    stmt = _date_filters(stmt, s.created_at, args)
    if args.get("delivery_state") == "pending":
        stmt = stmt.where(
            s.status.in_(DELIVERY_QUEUE_STATUSES),
            sa.exists().where(
                ShipmentItem.shipment_id == s.id,
                ShipmentItem.quantity
                - ShipmentItem.delivered_quantity
                - ShipmentItem.returned_quantity
                > 0,
            ),
        )
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.where(
            sa.or_(
                s.number.ilike(pattern, escape="\\"),
                s.tracking_code.ilike(pattern, escape="\\"),
                s.external_reference.ilike(pattern, escape="\\"),
                s.destination["recipient_name"].astext.ilike(pattern, escape="\\"),
            )
        )
    stmt = stmt.order_by(s.created_at.desc(), sa.func.length(s.number).desc(), s.number.desc())
    page = paginate(stmt, args["page"], args["page_size"])
    _decorate(ctx, page["items"])
    return page


# =========================================================================== locking
def _lock_shipment(shipment_id: uuid.UUID) -> Shipment:
    shipment = db.session.scalar(
        sa.select(Shipment)
        .where(Shipment.id == shipment_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if shipment is None:
        raise NotFoundError(SHIPMENT_NOT_FOUND)
    db.session.expire(shipment, ["packages"])
    return shipment


def lock_items(shipment_id: uuid.UUID) -> list[ShipmentItem]:
    """Lock the items of a shipment (after the order and the shipment) with fresh quantities."""
    return list(
        db.session.scalars(
            sa.select(ShipmentItem)
            .where(ShipmentItem.shipment_id == shipment_id)
            .order_by(ShipmentItem.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )


def _lock_for_write(ctx: AuthContext, shipment_id: uuid.UUID) -> tuple[Order, Shipment]:
    """Authorize (404 out of scope, 403 without ``shipments.manage`` on the customer) and take the
    locks in the stable order: order (+ lines, reservations), then the shipment."""
    shipment = visible_shipment(ctx, shipment_id)
    _require_manage(ctx, shipment.customer_id)
    order = orders.lock_order(shipment.order_id)
    return order, _lock_shipment(shipment_id)


def _recalc_totals(shipment: Shipment) -> None:
    db.session.flush()
    count, weight = db.session.execute(
        sa.select(
            sa.func.count(ShipmentPackage.id),
            sa.func.coalesce(sa.func.sum(ShipmentPackage.weight_kg), 0),
        ).where(ShipmentPackage.shipment_id == shipment.id)
    ).one()
    shipment.packages_count = int(count)
    shipment.total_weight_kg = Decimal(weight)
    db.session.expire(shipment, ["packages"])


def _invalid_transition(shipment: Shipment, target: str) -> ConflictError:
    return ConflictError(
        f"El envío no puede pasar de {shipment.status} a {target}.",
        code="invalid_shipment_transition",
        details={"from_status": shipment.status, "to_status": target},
    )


# =========================================================================== packing rules
def _open_packed(
    order_id: uuid.UUID, *, exclude_package_id: uuid.UUID | None = None
) -> dict[tuple[uuid.UUID, uuid.UUID | None, uuid.UUID | None], Decimal]:
    """Quantity packed per (line, lot, serial) in PENDING / READY shipments of the order."""
    i = ShipmentItem
    stmt = (
        sa.select(i.order_line_id, i.lot_id, i.serial_id, sa.func.sum(i.quantity))
        .join(Shipment, Shipment.id == i.shipment_id)
        .where(Shipment.order_id == order_id, Shipment.status.in_(OPEN_STATUSES))
        .group_by(i.order_line_id, i.lot_id, i.serial_id)
    )
    if exclude_package_id is not None:
        stmt = stmt.where(i.package_id != exclude_package_id)
    return {
        (line, lot, serial): Decimal(total) for line, lot, serial, total in db.session.execute(stmt)
    }


def _at_dispatch(
    order: Order, line: OrderLine
) -> dict[tuple[uuid.UUID | None, uuid.UUID | None], Decimal]:
    """Quantity of the line's reservation in the dispatch staging area, per (lot, serial)."""
    if line.reservation_id is None:
        return {}
    reservation = db.session.get(InventoryReservation, line.reservation_id)
    if reservation is None or reservation.status != "ACTIVE":
        return {}
    totals: dict[tuple[uuid.UUID | None, uuid.UUID | None], Decimal] = defaultdict(lambda: ZERO)
    for allocation in inventory.dispatch_allocations(reservation.id, order.warehouse_id):
        totals[(allocation.lot_id, allocation.serial_id)] += allocation.quantity
    return dict(totals)


def _line_free(line: OrderLine, packed: dict[Any, Decimal]) -> Decimal:
    taken = sum((qty for (line_id, _, _), qty in packed.items() if line_id == line.id), ZERO)
    return max(line.picked_quantity - line.shipped_quantity - taken, ZERO)


def _check_packed_within_limits(order: Order, lines: dict[uuid.UUID, OrderLine]) -> None:
    """Everything packed in PENDING / READY shipments fits in what is picked, not shipped and
    still reserved at the dispatch location (revalidated before READY and before dispatching)."""
    packed = _open_packed(order.id)
    per_line: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for (line_id, _, _), qty in packed.items():
        per_line[line_id] += qty
    for line_id, qty in per_line.items():
        line = lines[line_id]
        free = max(line.picked_quantity - line.shipped_quantity, ZERO)
        if qty > free:
            raise ConflictError(
                "Lo empacado supera lo preparado pendiente de envío.",
                code="quantity_exceeds_packable",
                details={"order_line_id": str(line_id), "packable": fmt(free)},
            )
    at_dispatch: dict[uuid.UUID, dict[Any, Decimal]] = {}
    for (line_id, lot_id, serial_id), qty in packed.items():
        if line_id not in at_dispatch:
            at_dispatch[line_id] = _at_dispatch(order, lines[line_id])
        if qty > at_dispatch[line_id].get((lot_id, serial_id), ZERO):
            raise inventory.stock_not_at_dispatch(
                {
                    "order_line_id": str(line_id),
                    "lot_id": str(lot_id) if lot_id else None,
                    "serial_id": str(serial_id) if serial_id else None,
                }
            )


@dataclass
class _ResolvedItem:
    line: OrderLine
    product: Product
    lot_id: uuid.UUID | None
    serial_id: uuid.UUID | None
    quantity: Decimal


def _resolve_items(
    order: Order,
    lines: dict[uuid.UUID, OrderLine],
    items: list[dict[str, Any]],
    *,
    exclude_package_id: uuid.UUID | None = None,
) -> list[_ResolvedItem]:
    """Validate the items of a package against the order (422 shape errors, 409 business rules)."""
    resolved: list[_ResolvedItem] = []
    seen: set[tuple[Any, ...]] = set()
    for index, item in enumerate(items):
        prefix = f"items.{index}."
        line = lines.get(item["order_line_id"])
        if line is None:
            raise _field_error(f"{prefix}order_line_id", "La línea no pertenece al pedido.")
        product = db.session.get(Product, line.product_id)
        lot, serial = inventory.resolve_tracking(
            product, item.get("lot_id"), item.get("serial_id"), prefix=prefix
        )
        quantity: Decimal = item["quantity"]
        inventory.check_quantity(product, quantity, f"{prefix}quantity")
        if product.tracking_type == "SERIAL" and quantity != 1:
            raise _field_error(f"{prefix}quantity", "Un número de serie se envía de a una unidad.")
        if line.lot_id is not None and (lot is None or lot.id != line.lot_id):
            raise ConflictError(
                "La línea del pedido pide otro lote.",
                code="lot_mismatch",
                details=field_error(f"{prefix}lot_id", "La línea del pedido pide otro lote."),
            )
        key = (line.id, lot.id if lot else None, serial.id if serial else None)
        if key in seen:
            raise _field_error(
                f"{prefix}order_line_id",
                "La misma línea (lote / serie) figura más de una vez en el paquete.",
                code="duplicate_item",
            )
        seen.add(key)
        resolved.append(_ResolvedItem(line, product, key[1], key[2], quantity))

    packed = _open_packed(order.id, exclude_package_id=exclude_package_id)
    wanted_by_line: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for item in resolved:
        wanted_by_line[item.line.id] += item.quantity
    for line_id, wanted in wanted_by_line.items():
        free = _line_free(lines[line_id], packed)
        if wanted > free:
            raise ConflictError(
                "La cantidad supera lo preparado pendiente de envío.",
                code="quantity_exceeds_packable",
                details={
                    "order_line_id": str(line_id),
                    "packable": fmt(free),
                    "requested": fmt(wanted),
                },
            )
    at_dispatch: dict[uuid.UUID, dict[Any, Decimal]] = {}
    for item in resolved:
        if item.line.id not in at_dispatch:
            at_dispatch[item.line.id] = _at_dispatch(order, item.line)
        key = (item.line.id, item.lot_id, item.serial_id)
        available = at_dispatch[item.line.id].get((item.lot_id, item.serial_id), ZERO)
        free = available - packed.get(key, ZERO)
        if item.quantity > free:
            raise inventory.stock_not_at_dispatch(
                {
                    "order_line_id": str(item.line.id),
                    "lot_id": str(item.lot_id) if item.lot_id else None,
                    "serial_id": str(item.serial_id) if item.serial_id else None,
                    "available": fmt(max(free, ZERO)),
                    "requested": fmt(item.quantity),
                }
            )
    serial_ids = [item.serial_id for item in resolved if item.serial_id]
    if serial_ids:
        stmt = (
            sa.select(ShipmentItem.serial_id)
            .join(Shipment, Shipment.id == ShipmentItem.shipment_id)
            .where(
                ShipmentItem.serial_id.in_(serial_ids),
                Shipment.status.not_in(SERIAL_RESERVING_EXCLUDED),
            )
        )
        if exclude_package_id is not None:
            stmt = stmt.where(ShipmentItem.package_id != exclude_package_id)
        taken = db.session.scalars(stmt).first()
        if taken is not None:
            number = db.session.scalar(sa.select(Serial.serial_number).where(Serial.id == taken))
            raise ConflictError(
                "La serie ya figura en otro envío.",
                code="serial_already_in_shipment",
                details={"serial_id": str(taken), "serial_number": number},
            )
    return resolved


def _check_weight(shipment: Shipment, weight: Decimal, field_name: str = "weight_kg") -> None:
    service = shipment.carrier_service
    if service is not None and service.max_weight_kg is not None and weight > service.max_weight_kg:
        message = f"El peso supera el máximo del servicio ({service.max_weight_kg} kg)."
        raise ConflictError(
            message,
            code="service_weight_exceeded",
            details={
                **field_error(field_name, message),
                "max_weight_kg": fmt(service.max_weight_kg),
            },
        )


def _volume(
    length: Decimal | None, width: Decimal | None, height: Decimal | None
) -> Decimal | None:
    if length is None or width is None or height is None:
        return None
    volume = (length * width * height / Decimal(1_000_000)).quantize(Decimal("0.000001"))
    return max(volume, Decimal("0.000001"))


def _editable(shipment: Shipment) -> None:
    if shipment.status != "PENDING":
        raise ConflictError(
            "Solo se modifica un envío pendiente de despacho.",
            code="shipment_not_editable",
            details={"status": shipment.status},
        )


def _lines_of(order: Order) -> dict[uuid.UUID, OrderLine]:
    return {line.id: line for line in orders.order_lines(order)}


# =========================================================================== shipments: create
def _new_tracking_code() -> str:
    # No I, L, O, 0, 1: the code is read aloud and typed by people.
    alphabet = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    return "TRC" + "".join(secrets.choice(alphabet) for _ in range(9))


def _validate_carrier_choice(
    order: Order,
    carrier_id: uuid.UUID,
    service_id: uuid.UUID | None,
    destination: dict[str, Any] | None,
) -> tuple[Carrier, CarrierService | None]:
    carrier = carriers.lock_carrier_for_use(carrier_id)
    service = None
    if service_id is not None:
        service = carriers.service_of(carrier, service_id)
    if order.order_type == "DISPATCH":
        carriers.ensure_covers(carrier, destination, service.id if service else None)
    return carrier, service


def create_shipment(ctx: AuthContext, order_id: uuid.UUID, data: dict[str, Any]) -> Shipment:
    require_internal(ctx, INTERNAL_ONLY_SHIPMENTS)
    visible = db.session.get(Order, order_id)
    if visible is None or not any(
        ctx.can_access(code, visible.customer_id) for code in (MANAGE, READ, "orders.read")
    ):
        raise NotFoundError(orders.ORDER_NOT_FOUND)
    _require_manage(ctx, visible.customer_id)
    order = orders.lock_order(order_id)
    lines = _lines_of(order)

    outstanding = sum((orders.line_outstanding_picked(line) for line in lines.values()), ZERO)
    if order.status == "CANCELLED":
        raise ConflictError(
            "El pedido está cancelado.", code="order_not_ready_for_dispatch", details={"checks": []}
        )
    readiness = orders.readiness(order)
    if not readiness["ready"]:
        # A PARTIALLY_SHIPPED order with prepared goods waiting can keep shipping while the rest is
        # still being picked: open pickings / their differences do not block it.
        ignored = ("no_open_picking", "differences_reviewed")
        partially_shipped_ok = (
            order.status == "PARTIALLY_SHIPPED"
            and outstanding > 0
            and all(check["ok"] for check in readiness["checks"] if check["code"] not in ignored)
        )
        if not partially_shipped_ok:
            raise ConflictError(
                "El pedido no está listo para despacho.",
                code="order_not_ready_for_dispatch",
                details={"checks": readiness["checks"]},
            )
    packed = _open_packed(order.id)
    packable = sum((_line_free(line, packed) for line in lines.values()), ZERO)
    if packable <= 0:
        raise ConflictError(
            "No queda mercadería preparada sin enviar ni empacar en otros envíos.",
            code="order_not_ready_for_dispatch",
            details={"checks": readiness["checks"], "packable": fmt(packable)},
        )

    destination = data.get("destination")
    if destination is None:
        destination = order.destination
    if order.order_type == "DISPATCH" and destination is None:
        raise _field_error("destination", "El destino es obligatorio en pedidos de despacho.")
    _validate_carrier_choice(order, data["carrier_id"], data["carrier_service_id"], destination)

    shipment = None
    for _ in range(8):
        candidate = Shipment(
            id=uuid.uuid4(),
            tracking_code=_new_tracking_code(),
            order_id=order.id,
            customer_id=order.customer_id,
            warehouse_id=order.warehouse_id,
            carrier_id=data["carrier_id"],
            carrier_service_id=data["carrier_service_id"],
            status="PENDING",
            destination=orders.json_or_null(destination),
            notes=data.get("notes"),
            created_by_id=ctx.user_id,
            updated_by_id=ctx.user_id,
        )
        try:
            with db.session.begin_nested():
                db.session.add(candidate)
                db.session.flush()
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            if constraint == "uq_shipments_tracking_code":
                continue
            raise
        shipment = candidate
        break
    if shipment is None:  # pragma: no cover - 31^9 codes: practically unreachable
        raise ConflictError("No se pudo generar el código de seguimiento.", code="conflict")

    _add_tracking_event(shipment, "PENDING", notes="Envío creado.")
    _order_event(order, "shipment_created", ctx.user_id, shipment)
    pending = _Pending()
    pending.add(
        EVENT_SHIPMENT_CREATED,
        ctx.user_id,
        shipment.customer_id,
        _shipment_payload(
            shipment, order_number=order.number, service_id=shipment.carrier_service_id
        ),
    )
    shipment_id = shipment.id
    db.session.commit()
    pending.record()
    return _reload(ctx, shipment_id)


# =========================================================================== shipments: update
def update_shipment(ctx: AuthContext, shipment_id: uuid.UUID, data: dict[str, Any]) -> Shipment:
    shipment = visible_shipment(ctx, shipment_id)
    if ctx.is_carrier:
        return _carrier_update_reference(ctx, shipment, data)
    _require_manage(ctx, shipment.customer_id)
    order = orders.lock_order(shipment.order_id)
    shipment = _lock_shipment(shipment_id)

    structural = {"carrier_id", "carrier_service_id", "destination", "notes"} & set(data)
    if structural:
        _editable(shipment)
    elif shipment.status == "CANCELLED":
        raise ConflictError(
            "Un envío cancelado no se modifica.",
            code="shipment_not_editable",
            details={"status": shipment.status},
        )
    changes: dict[str, Any] = {}
    if structural & {"carrier_id", "carrier_service_id", "destination"}:
        carrier_id = data.get("carrier_id", shipment.carrier_id)
        service_id = data.get("carrier_service_id", shipment.carrier_service_id)
        if (
            "carrier_id" in data
            and data["carrier_id"] != shipment.carrier_id
            and "carrier_service_id" not in data
        ):
            raise _field_error("carrier_service_id", "Indique el servicio del nuevo transportista.")
        destination = data.get("destination", shipment.destination)
        if "destination" in data and destination is None:
            destination = order.destination
        if order.order_type == "DISPATCH" and destination is None:
            raise _field_error("destination", "El destino es obligatorio en pedidos de despacho.")
        _validate_carrier_choice(order, carrier_id, service_id, destination)
        if shipment.carrier_id != carrier_id:
            changes["carrier_id"] = carrier_id
            shipment.carrier_id = carrier_id
        if shipment.carrier_service_id != service_id:
            changes["carrier_service_id"] = service_id
            shipment.carrier_service_id = service_id
        if "destination" in data and shipment.destination != destination:
            changes["destination"] = destination
            shipment.destination = orders.json_or_null(destination)
        # Weights already packed must still fit the (new) service.
        db.session.flush()
        db.session.expire(shipment, ["carrier_service", "carrier"])
        for package in shipment.packages:
            _check_weight(shipment, package.weight_kg)
    if "notes" in data and shipment.notes != data["notes"]:
        changes["notes"] = data["notes"]
        shipment.notes = data["notes"]
    if "external_reference" in data and shipment.external_reference != data["external_reference"]:
        changes["external_reference"] = data["external_reference"]
        shipment.external_reference = data["external_reference"]
    if changes:
        shipment.updated_by_id = ctx.user_id
        pending = _Pending()
        pending.add(
            EVENT_SHIPMENT_UPDATED,
            ctx.user_id,
            shipment.customer_id,
            _shipment_payload(shipment, changes=changes),
        )
        db.session.commit()
        pending.record()
    else:
        db.session.rollback()
    return _reload(ctx, shipment_id)


def _carrier_update_reference(
    ctx: AuthContext, shipment: Shipment, data: dict[str, Any]
) -> Shipment:
    """Carrier users only set the carrier's own guide number on their dispatched shipments."""
    if not ctx.has(TRACK):
        raise ForbiddenError(details={"required_permissions": [TRACK]})
    if set(data) - {"external_reference"}:
        raise ForbiddenError(
            "Un usuario de transportista solo puede editar la referencia externa.",
            code="forbidden_fields",
        )
    locked = _lock_shipment(shipment.id)
    if not _carrier_sees(ctx, locked):
        raise NotFoundError(SHIPMENT_NOT_FOUND)
    if locked.external_reference != data["external_reference"]:
        locked.external_reference = data["external_reference"]
        locked.updated_by_id = ctx.user_id
        pending = _Pending()
        pending.add(
            EVENT_SHIPMENT_UPDATED,
            ctx.user_id,
            locked.customer_id,
            _shipment_payload(locked, changes={"external_reference": data["external_reference"]}),
        )
        shipment_id = locked.id
        db.session.commit()
        pending.record()
    else:
        shipment_id = locked.id
        db.session.rollback()
    return _reload(ctx, shipment_id)


# =========================================================================== packages
def _package_row(shipment: Shipment, package_id: uuid.UUID) -> ShipmentPackage:
    package = db.session.scalar(
        sa.select(ShipmentPackage)
        .where(ShipmentPackage.id == package_id, ShipmentPackage.shipment_id == shipment.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if package is None:
        raise NotFoundError(PACKAGE_NOT_FOUND)
    db.session.expire(package, ["items"])
    return package


def _add_items(shipment: Shipment, package: ShipmentPackage, items: list[_ResolvedItem]) -> None:
    for item in items:
        db.session.add(
            ShipmentItem(
                id=uuid.uuid4(),
                package_id=package.id,
                shipment_id=shipment.id,
                customer_id=shipment.customer_id,
                order_id=shipment.order_id,
                order_line_id=item.line.id,
                product_id=item.line.product_id,
                lot_id=item.lot_id,
                serial_id=item.serial_id,
                quantity=item.quantity,
            )
        )
    db.session.flush()
    db.session.expire(package, ["items"])


def create_package(
    ctx: AuthContext, shipment_id: uuid.UUID, data: dict[str, Any]
) -> ShipmentPackage:
    order, shipment = _lock_for_write(ctx, shipment_id)
    _editable(shipment)
    _check_weight(shipment, data["weight_kg"])
    items = _resolve_items(order, _lines_of(order), data["items"])
    package = ShipmentPackage(
        id=uuid.uuid4(),
        shipment_id=shipment.id,
        customer_id=shipment.customer_id,
        package_type=data["package_type"],
        weight_kg=data["weight_kg"],
        length_cm=data.get("length_cm"),
        width_cm=data.get("width_cm"),
        height_cm=data.get("height_cm"),
        volume_m3=_volume(data.get("length_cm"), data.get("width_cm"), data.get("height_cm")),
        label=data.get("label"),
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(package)
    db.session.flush()
    _add_items(shipment, package, items)
    _recalc_totals(shipment)
    shipment.updated_by_id = ctx.user_id
    pending = _Pending()
    pending.add(
        EVENT_PACKAGE_ADDED,
        ctx.user_id,
        shipment.customer_id,
        _shipment_payload(
            shipment,
            package_id=package.id,
            package_number=package.number,
            weight_kg=data["weight_kg"],
            items=[
                {
                    "order_line_id": i.line.id,
                    "quantity": fmt(i.quantity),
                    "lot_id": i.lot_id,
                    "serial_id": i.serial_id,
                }
                for i in items
            ],
        ),
    )
    package_id = package.id
    db.session.commit()
    pending.record()
    return db.session.get(ShipmentPackage, package_id)  # type: ignore[return-value]


def update_package(
    ctx: AuthContext, shipment_id: uuid.UUID, package_id: uuid.UUID, data: dict[str, Any]
) -> ShipmentPackage:
    order, shipment = _lock_for_write(ctx, shipment_id)
    _editable(shipment)
    package = _package_row(shipment, package_id)
    if "weight_kg" in data:
        _check_weight(shipment, data["weight_kg"])
    for name in ("package_type", "weight_kg", "length_cm", "width_cm", "height_cm", "label"):
        if name in data:
            setattr(package, name, data[name])
    package.volume_m3 = _volume(package.length_cm, package.width_cm, package.height_cm)
    package.updated_by_id = ctx.user_id
    if "items" in data:
        items = _resolve_items(
            order, _lines_of(order), data["items"], exclude_package_id=package.id
        )
        for old in list(package.items):
            db.session.delete(old)
        db.session.flush()
        _add_items(shipment, package, items)
    db.session.flush()
    _recalc_totals(shipment)
    shipment.updated_by_id = ctx.user_id
    pending = _Pending()
    pending.add(
        EVENT_PACKAGE_UPDATED,
        ctx.user_id,
        shipment.customer_id,
        _shipment_payload(
            shipment,
            package_id=package.id,
            package_number=package.number,
            fields=sorted(data),
        ),
    )
    db.session.commit()
    pending.record()
    return db.session.get(ShipmentPackage, package_id)  # type: ignore[return-value]


def remove_package(ctx: AuthContext, shipment_id: uuid.UUID, package_id: uuid.UUID) -> Shipment:
    _, shipment = _lock_for_write(ctx, shipment_id)
    _editable(shipment)
    package = _package_row(shipment, package_id)
    number = package.number
    for item in list(package.items):
        db.session.delete(item)
    db.session.flush()
    db.session.delete(package)
    _recalc_totals(shipment)
    shipment.updated_by_id = ctx.user_id
    pending = _Pending()
    pending.add(
        EVENT_PACKAGE_REMOVED,
        ctx.user_id,
        shipment.customer_id,
        _shipment_payload(shipment, package_id=package_id, package_number=number),
    )
    db.session.commit()
    pending.record()
    return _reload(ctx, shipment_id)


# =========================================================================== state changes
def _not_ready(reason: str, message: str, **details: Any) -> ConflictError:
    return ConflictError(message, code="shipment_not_ready", details={"reason": reason, **details})


def mark_ready(ctx: AuthContext, shipment_id: uuid.UUID) -> Shipment:
    order, shipment = _lock_for_write(ctx, shipment_id)
    if shipment.status != "PENDING":
        raise _invalid_transition(shipment, "READY")
    if order.status == "CANCELLED":
        raise ConflictError("El pedido está cancelado.", code="order_cancelled")
    packages = list(shipment.packages)
    if not packages:
        raise _not_ready("no_packages", "El envío necesita al menos un paquete.")
    for package in packages:
        if not package.items:
            raise _not_ready(
                "empty_package",
                f"El paquete {package.number} no tiene ítems.",
                package_id=str(package.id),
            )
        if package.weight_kg <= 0:
            raise _not_ready(
                "package_without_weight",
                f"El paquete {package.number} no tiene peso.",
                package_id=str(package.id),
            )
    if shipment.carrier_id is None:
        raise _not_ready("no_carrier", "El envío no tiene transportista.")
    carrier = carriers.lock_carrier_for_use(shipment.carrier_id)
    service = None
    if shipment.carrier_service_id is not None:
        service = carriers.service_of(carrier, shipment.carrier_service_id)
    if service is not None:
        if service.max_packages is not None and len(packages) > service.max_packages:
            raise ConflictError(
                "El envío supera la cantidad máxima de paquetes del servicio.",
                code="service_packages_exceeded",
                details={"max_packages": service.max_packages, "packages": len(packages)},
            )
        for package in packages:
            _check_weight(shipment, package.weight_kg)
    if order.order_type == "DISPATCH":
        if shipment.destination is None:
            raise _not_ready("no_destination", "El envío necesita un destino.")
        carriers.ensure_covers(carrier, shipment.destination, service.id if service else None)
    _check_packed_within_limits(order, _lines_of(order))
    shipment.status = "READY"
    shipment.updated_by_id = ctx.user_id
    db.session.flush()
    _add_tracking_event(shipment, "READY", notes="Envío preparado.")
    _order_event(order, "shipment_ready", ctx.user_id, shipment)
    pending = _Pending()
    pending.add(
        EVENT_SHIPMENT_READY,
        ctx.user_id,
        shipment.customer_id,
        _shipment_payload(
            shipment, packages=len(packages), weight_kg=fmt(shipment.total_weight_kg)
        ),
    )
    db.session.commit()
    pending.record()
    return _reload(ctx, shipment_id)


def _detach(shipment: Shipment) -> uuid.UUID | None:
    """Take a READY shipment out of its (OPEN) dispatch; PENDING / CANCELLED have none."""
    previous = shipment.dispatch_id
    if previous is not None:
        shipment.dispatch_id = None
        db.session.flush()
    return previous


def reopen_shipment(ctx: AuthContext, shipment_id: uuid.UUID) -> Shipment:
    order, shipment = _lock_for_write(ctx, shipment_id)
    if shipment.status != "READY":
        raise _invalid_transition(shipment, "PENDING")
    previous = _detach(shipment)
    shipment.status = "PENDING"
    shipment.updated_by_id = ctx.user_id
    db.session.flush()
    _add_tracking_event(shipment, "PENDING", notes="Envío reabierto para edición.")
    _order_event(order, "shipment_reopened", ctx.user_id, shipment)
    pending = _Pending()
    pending.add(
        EVENT_SHIPMENT_REOPENED,
        ctx.user_id,
        shipment.customer_id,
        _shipment_payload(shipment, previous_dispatch_id=previous),
    )
    db.session.commit()
    pending.record()
    return _reload(ctx, shipment_id)


def cancel_shipment(ctx: AuthContext, shipment_id: uuid.UUID, data: dict[str, Any]) -> Shipment:
    order, shipment = _lock_for_write(ctx, shipment_id)
    if shipment.status not in OPEN_STATUSES:
        raise _invalid_transition(shipment, "CANCELLED")
    previous_status = shipment.status
    previous = _detach(shipment)
    shipment.status = "CANCELLED"
    shipment.cancelled_at = sa.func.now()
    shipment.cancelled_reason = data["reason"]
    shipment.updated_by_id = ctx.user_id
    db.session.flush()
    # What was packed stays reserved for the order (it is simply packable again).
    _add_tracking_event(shipment, "CANCELLED", notes=data["reason"])
    _order_event(
        order,
        "shipment_cancelled",
        ctx.user_id,
        shipment,
        notes=data["reason"],
        previous_status=previous_status,
    )
    pending = _Pending()
    pending.add(
        EVENT_SHIPMENT_CANCELLED,
        ctx.user_id,
        shipment.customer_id,
        _shipment_payload(
            shipment,
            reason=data["reason"],
            previous_status=previous_status,
            previous_dispatch_id=previous,
        ),
    )
    db.session.commit()
    pending.record()
    return _reload(ctx, shipment_id)


def return_shipment(ctx: AuthContext, shipment_id: uuid.UUID, data: dict[str, Any]) -> Shipment:
    order, shipment = _lock_for_write(ctx, shipment_id)
    if shipment.status not in RETURNABLE_STATUSES:
        raise _invalid_transition(shipment, "RETURNED")
    location = warehouses.get_location_reference(data["location_id"], "location_id")
    if location.special_purpose != "RETURNS":
        raise _field_error(
            "location_id",
            "Indique una ubicación especial de devoluciones (RETURNS) del depósito del envío.",
            code="invalid_return_location",
        )
    lines = _lines_of(order)
    # Etapa 7: only what was not delivered nor returned before comes back (RETURN_IN).
    items = lock_items(shipment.id)
    grouped: dict[tuple[uuid.UUID, uuid.UUID | None, uuid.UUID | None], Decimal] = defaultdict(
        lambda: ZERO
    )
    pending_by_item: dict[uuid.UUID, Decimal] = {}
    for item in items:
        pending_quantity = item.quantity - item.delivered_quantity - item.returned_quantity
        if pending_quantity > 0:
            pending_by_item[item.id] = pending_quantity
            grouped[(item.order_line_id, item.lot_id, item.serial_id)] += pending_quantity
    if not grouped:
        raise ConflictError(
            "El envío no tiene cantidades pendientes de devolver.",
            code="nothing_to_return",
            details={"status": shipment.status},
        )
    products: dict[uuid.UUID, Product] = {}
    incoming: list[tuple[Product, Decimal]] = []
    for (line_id, _, _), quantity in grouped.items():
        product = products.setdefault(
            lines[line_id].product_id, db.session.get(Product, lines[line_id].product_id)
        )
        incoming.append((product, quantity))
    locked = warehouses.validate_ingress(
        [warehouses.Ingress(location, incoming, "location_id")],
        customer_id=shipment.customer_id,
        warehouse_id=shipment.warehouse_id,
    )
    location = locked[location.id]

    moves = []
    for (line_id, lot_id, serial_id), quantity in grouped.items():
        line = lines[line_id]
        moves.append(
            inventory.StockMove(
                movement_type="RETURN_IN",
                customer_id=shipment.customer_id,
                product_id=line.product_id,
                lot_id=lot_id,
                serial_id=serial_id,
                quantity=quantity,
                target=inventory.stock_key(
                    shipment.customer_id, line.product_id, location, lot_id, serial_id, "INSPECTION"
                ),
                reason=data["reason"],
                reference_type="shipment",
                reference_id=str(shipment.id),
                reference_number=shipment.number,
            )
        )
        line.returned_quantity = line.returned_quantity + quantity
    for item in items:
        if item.id in pending_by_item:
            item.returned_quantity = item.returned_quantity + pending_by_item[item.id]
    movements = inventory.post_moves(ctx.user_id, moves)
    previous_status = shipment.status
    shipment.status = "RETURNED"
    shipment.returned_at = sa.func.now()
    shipment.returned_reason = data["reason"]
    shipment.returned_location_id = location.id
    shipment.updated_by_id = ctx.user_id
    db.session.flush()
    returned_event = _add_tracking_event(
        shipment,
        "RETURNED",
        notes=data["reason"] + (f" — {data['notes']}" if data.get("notes") else ""),
    )
    _emit_status_changed(shipment, previous_status, returned_event.id)
    change = orders.update_order_status(order, ctx.user_id)
    _order_event(
        order,
        "shipment_returned",
        ctx.user_id,
        shipment,
        status_change=change,
        notes=data["reason"],
        quantity=fmt(sum(grouped.values(), ZERO)),
    )
    pending = _Pending()
    pending.add(
        EVENT_SHIPMENT_RETURNED,
        ctx.user_id,
        shipment.customer_id,
        _shipment_payload(
            shipment,
            reason=data["reason"],
            notes=data.get("notes"),
            previous_status=previous_status,
            location_id=location.id,
            movements=_movements_payload(movements),
        ),
    )
    db.session.commit()
    pending.record()
    return _reload(ctx, shipment_id)


# =========================================================================== tracking
def _check_occurred_at(shipment: Shipment, occurred_at: datetime) -> None:
    if occurred_at > _now() + CLOCK_TOLERANCE:
        raise _field_error(
            "occurred_at", "La fecha no puede ser futura.", code="future_date_not_allowed"
        )
    if shipment.dispatched_at is not None and occurred_at < shipment.dispatched_at:
        raise _field_error(
            "occurred_at",
            "El evento no puede ser anterior al despacho.",
            code="tracking_before_dispatch",
        )


def _check_trackable(shipment: Shipment, new_status: str | None) -> None:
    """409 unless the shipment can receive the event (status change or note)."""
    if shipment.status in OPEN_STATUSES:
        raise ConflictError(
            "El envío todavía no fue despachado.",
            code="tracking_before_dispatch",
            details={"status": shipment.status},
        )
    if new_status is None:
        if shipment.status not in TRACKABLE_STATUSES:
            raise ConflictError(
                "El envío ya no admite eventos de seguimiento.",
                code="invalid_shipment_transition",
                details={"status": shipment.status},
            )
        return
    if (shipment.status, new_status) not in TRACKING_TRANSITIONS:
        raise _invalid_transition(shipment, new_status)


def list_tracking(ctx: AuthContext, shipment_id: uuid.UUID) -> dict[str, Any]:
    shipment = visible_shipment(ctx, shipment_id)
    stmt = (
        sa.select(ShipmentTrackingEvent)
        .where(ShipmentTrackingEvent.shipment_id == shipment.id)
        .order_by(
            ShipmentTrackingEvent.occurred_at,
            ShipmentTrackingEvent.created_at,
            ShipmentTrackingEvent.id,
        )
    )
    if ctx.is_carrier:
        stmt = stmt.where(ShipmentTrackingEvent.status.in_(SHIPMENT_DISPATCHED_STATUSES))
    events = list(db.session.scalars(stmt))
    for event in events:
        event.view_masked = not ctx.is_internal
    return {"items": events}


def create_tracking_event(
    ctx: AuthContext, shipment_id: uuid.UUID, data: dict[str, Any]
) -> ShipmentTrackingEvent:
    if not ctx.is_internal and not ctx.is_carrier:
        raise ForbiddenError(
            "Los usuarios de cliente no registran eventos de seguimiento.",
            code="internal_user_required",
        )
    shipment = visible_shipment(ctx, shipment_id)
    if ctx.is_internal and not ctx.can_access(TRACK, shipment.customer_id):
        raise (
            scope_violation()
            if ctx.has(TRACK)
            else ForbiddenError(details={"required_permissions": [TRACK]})
        )
    shipment = _lock_shipment(shipment_id)
    if ctx.is_carrier and not _carrier_sees(ctx, shipment):
        raise NotFoundError(SHIPMENT_NOT_FOUND)
    new_status = data["status"]
    occurred_at = data.get("occurred_at") or _now()
    _check_trackable(shipment, new_status)
    _check_occurred_at(shipment, occurred_at)
    previous_status = shipment.status
    if new_status is not None:
        shipment.status = new_status
        shipment.updated_by_id = ctx.user_id
        db.session.flush()
    event = _add_tracking_event(
        shipment,
        shipment.status,
        event_type="STATUS_CHANGE" if new_status else "NOTE",
        source="CARRIER_USER" if ctx.is_carrier else "MANUAL",
        occurred_at=occurred_at,
        recorded_by=ctx.user_id,
        location_text=data.get("location_text"),
        notes=data.get("notes"),
    )
    pending = _Pending()
    pending.add(
        EVENT_SHIPMENT_TRACKING,
        ctx.user_id,
        shipment.customer_id,
        _shipment_payload(
            shipment,
            event_id=event.id,
            event_type=event.event_type,
            previous_status=previous_status,
            source=event.source,
            occurred_at=occurred_at,
        ),
    )
    event_id = event.id
    if new_status is not None and new_status != previous_status:
        _emit_status_changed(shipment, previous_status, event_id)
    db.session.commit()
    pending.record()
    created = db.session.get(ShipmentTrackingEvent, event_id)
    created.view_masked = not ctx.is_internal  # type: ignore[union-attr]
    return created  # type: ignore[return-value]


# =========================================================================== carrier webhook
def _webhook_not_found() -> NotFoundError:
    return NotFoundError("El recurso solicitado no existe.")


def process_carrier_webhook(
    carrier_code: str, raw_body: bytes, signature_header: str | None
) -> dict[str, Any]:
    """Signed carrier push (no JWT). 404 without a configured secret or for a non-API carrier;
    401 ``invalid_signature``; idempotent per ``external_event_id``; only the transitions of this
    stage are applied, the rest is reported as rejected. The raw payload goes to MongoDB."""
    code = carrier_code.strip().upper()
    secret = current_app.config.get("CARRIER_WEBHOOK_SECRETS", {}).get(code)
    if not secret:
        raise _webhook_not_found()
    carrier = db.session.scalar(sa.select(Carrier).where(Carrier.code == code))
    if carrier is None or carrier.integration_type != "API":
        raise _webhook_not_found()
    set_carrier_webhook_context()  # audit: actor_type CARRIER_API, source WEBHOOK

    provided = (signature_header or "").strip()
    if provided.lower().startswith("sha256="):
        provided = provided[7:]
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not provided or not hmac.compare_digest(expected, provided.lower()):
        current_app.logger.warning(
            "Carrier webhook with an invalid signature", extra={"carrier_code": code}
        )
        raise UnauthorizedError("La firma del mensaje no es válida.", code="invalid_signature")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
        updates = integrations.get_adapter().parse_webhook(payload)
    except (UnicodeDecodeError, ValueError) as exc:
        IntegrationLogStore.record(
            f"carrier:{code}",
            "inbound",
            payload=raw_body.decode("utf-8", "replace")[:5000],
            status="invalid_payload",
        )
        message = (
            str(exc)
            if isinstance(exc, integrations.InvalidWebhookPayload)
            else ("El cuerpo no es un JSON válido.")
        )
        raise ValidationError(message, code="invalid_payload") from exc
    IntegrationLogStore.record(
        f"carrier:{code}", "inbound", payload=payload, status="received", correlation_id=None
    )

    accepted: list[str] = []
    rejected: list[dict[str, Any]] = []
    carrier_id = carrier.id
    for update in sorted(updates, key=lambda item: item.occurred_at):
        result = _apply_external_update(carrier_id, update)
        if result is None:
            accepted.append(update.external_event_id)
        else:
            rejected.append(
                {
                    "external_event_id": update.external_event_id,
                    "code": result[0],
                    "message": result[1],
                }
            )
    return {"accepted": accepted, "rejected": rejected}


def _apply_external_update(
    carrier_id: uuid.UUID, update: integrations.ExternalTrackingUpdate
) -> tuple[str, str] | None:
    """Apply one update in its own transaction. ``None`` = accepted (also when it was already
    applied: idempotent); otherwise ``(code, message)`` of the rejection."""
    condition = (
        Shipment.tracking_code == update.tracking_code
        if update.tracking_code
        else Shipment.external_reference == update.reference
    )
    shipment_id = db.session.scalar(
        sa.select(Shipment.id).where(condition, Shipment.carrier_id == carrier_id)
    )
    if shipment_id is None:
        return "shipment_not_found", "El envío no existe para este transportista."
    try:
        shipment = _lock_shipment(shipment_id)
        duplicate = db.session.scalar(
            sa.select(ShipmentTrackingEvent.id).where(
                ShipmentTrackingEvent.shipment_id == shipment.id,
                ShipmentTrackingEvent.external_event_id == update.external_event_id,
            )
        )
        if duplicate is not None:
            db.session.rollback()
            return None
        if shipment.carrier_id != carrier_id:
            db.session.rollback()
            return "shipment_not_found", "El envío no existe para este transportista."
        new_status = update.status
        if new_status is not None and new_status == shipment.status:
            # The carrier repeats the current state: nothing to change, keep it as a note.
            new_status = None
        try:
            _check_trackable(shipment, new_status)
        except ConflictError as exc:
            db.session.rollback()
            code = (
                "transition_not_supported"
                if update.status in ("DELIVERED", "FAILED_DELIVERY", "RETURNED")
                else exc.code
            )
            return code, exc.message
        try:
            _check_occurred_at(shipment, update.occurred_at)
        except ValidationError as exc:
            db.session.rollback()
            return exc.code, exc.message
        previous_status = shipment.status
        if new_status is not None:
            shipment.status = new_status
            db.session.flush()
        event = _add_tracking_event(
            shipment,
            shipment.status,
            event_type="EXTERNAL_UPDATE",
            source="CARRIER_API",
            occurred_at=update.occurred_at,
            location_text=update.location_text,
            notes=update.notes,
            external_event_id=update.external_event_id,
        )
        pending = _Pending()
        pending.add(
            EVENT_SHIPMENT_EXTERNAL,
            None,
            shipment.customer_id,
            _shipment_payload(
                shipment,
                event_id=event.id,
                external_event_id=update.external_event_id,
                previous_status=previous_status,
                occurred_at=update.occurred_at,
            ),
        )
        if new_status is not None:
            _emit_status_changed(shipment, previous_status, event.id)
        db.session.commit()
        pending.record()
        return None
    except IntegrityError as exc:
        db.session.rollback()
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "uq_shipment_tracking_events_shipment_external":
            return None  # applied by a concurrent identical delivery
        if constraint == "trg_shipments_status_transition":
            return "invalid_shipment_transition", "La transición de estado no está permitida."
        raise


# =========================================================================== dispatches: access
def _require_dispatch_reader(ctx: AuthContext) -> None:
    require_internal(ctx, INTERNAL_ONLY_DISPATCHES)
    if not any(ctx.has(code) for code in (READ, MANAGE)):
        raise ForbiddenError(details={"required_permissions": [READ]})


def _require_dispatch_manager(ctx: AuthContext) -> None:
    require_internal(ctx, INTERNAL_ONLY_DISPATCHES)
    if not ctx.has(MANAGE):
        raise ForbiddenError(details={"required_permissions": [MANAGE]})


def _can_read_shipment(ctx: AuthContext, shipment: Shipment) -> bool:
    return any(ctx.can_access(code, shipment.customer_id) for code in (READ, MANAGE))


def _decorate_dispatches(ctx: AuthContext, dispatches: list[Dispatch]) -> list[Dispatch]:
    """Shipments of a dispatch visible to the caller (a dispatch mixes customers) and totals over
    them: a scoped user never learns about the shipments of customers outside the scope."""
    visible: dict[uuid.UUID, list[Shipment]] = {}
    for dispatch in dispatches:
        visible[dispatch.id] = [s for s in dispatch.shipments if _can_read_shipment(ctx, s)]
    flat = [shipment for rows in visible.values() for shipment in rows]
    order_numbers: dict[uuid.UUID, str] = {}
    if flat:
        order_numbers = dict(
            db.session.execute(  # type: ignore[arg-type]
                sa.select(Order.id, Order.number).where(
                    Order.id.in_({shipment.order_id for shipment in flat})
                )
            ).all()
        )
    for shipment in flat:
        shipment.order_number = order_numbers.get(shipment.order_id, "")
    for dispatch in dispatches:
        rows = visible[dispatch.id]
        dispatch.view_shipments = rows
        dispatch.total_packages = sum(shipment.packages_count for shipment in rows)
        dispatch.total_weight = sum((shipment.total_weight_kg for shipment in rows), ZERO)
    return dispatches


def get_dispatch(ctx: AuthContext, dispatch_id: uuid.UUID) -> Dispatch:
    _require_dispatch_reader(ctx)
    dispatch = db.session.get(Dispatch, dispatch_id)
    if dispatch is None:
        raise NotFoundError(DISPATCH_NOT_FOUND)
    return _decorate_dispatches(ctx, [dispatch])[0]


def _reload_dispatch(ctx: AuthContext, dispatch_id: uuid.UUID) -> Dispatch:
    db.session.expire_all()
    return _decorate_dispatches(ctx, [db.session.get(Dispatch, dispatch_id)])[0]  # type: ignore[list-item]


def list_dispatches(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    _require_dispatch_reader(ctx)
    d = Dispatch
    stmt = sa.select(d)
    for name in ("warehouse_id", "carrier_id", "status"):
        if args.get(name) is not None:
            stmt = stmt.where(getattr(d, name) == args[name])
    stmt = _date_filters(
        stmt, sa.func.coalesce(d.dispatched_at, d.scheduled_at, d.created_at), args
    )
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.where(
            sa.or_(
                d.number.ilike(pattern, escape="\\"),
                d.vehicle_plate.ilike(pattern, escape="\\"),
                d.driver_name.ilike(pattern, escape="\\"),
            )
        )
    stmt = stmt.order_by(d.created_at.desc(), sa.func.length(d.number).desc(), d.number.desc())
    page = paginate(stmt, args["page"], args["page_size"])
    _decorate_dispatches(ctx, page["items"])
    return page


def _lock_dispatch(dispatch_id: uuid.UUID) -> Dispatch:
    dispatch = db.session.scalar(
        sa.select(Dispatch)
        .where(Dispatch.id == dispatch_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if dispatch is None:
        raise NotFoundError(DISPATCH_NOT_FOUND)
    db.session.expire(dispatch, ["shipments", "documents"])
    return dispatch


def _lock_dispatch_shipments(dispatch_id: uuid.UUID) -> list[Shipment]:
    return list(
        db.session.scalars(
            sa.select(Shipment)
            .where(Shipment.dispatch_id == dispatch_id)
            .order_by(Shipment.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )


def _lock_orders(order_ids: Any) -> dict[uuid.UUID, Order]:
    return {oid: orders.lock_order(oid) for oid in sorted(set(order_ids), key=str)}


def _not_dispatchable(shipment: Shipment | None, shipment_id: uuid.UUID, reason: str, message: str):
    return ConflictError(
        message,
        code="shipment_not_dispatchable",
        details={
            "shipment_id": str(shipment_id),
            "number": shipment.number if shipment else None,
            "reason": reason,
        },
    )


def _attach(ctx: AuthContext, dispatch: Dispatch, shipment_ids: list[uuid.UUID]) -> list[Shipment]:
    """Add READY shipments of the dispatch's warehouse and carrier (caller holds the dispatch and
    the orders locked). Order of the request is kept; duplicates are ignored."""
    ordered = list(dict.fromkeys(shipment_ids))
    rows = {
        shipment.id: shipment
        for shipment in db.session.scalars(
            sa.select(Shipment)
            .where(Shipment.id.in_(ordered))
            .order_by(Shipment.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    attached = []
    for shipment_id in ordered:
        shipment = rows.get(shipment_id)
        if shipment is None or not _can_read_shipment(ctx, shipment):
            raise ValidationError(
                "El envío no existe.",
                details=field_error("shipment_ids", "El envío no existe."),
            )
        if not ctx.can_access(MANAGE, shipment.customer_id):
            raise scope_violation()
        if shipment.status != "READY":
            raise _not_dispatchable(
                shipment, shipment_id, "not_ready", "Solo se despachan envíos preparados (READY)."
            )
        if shipment.warehouse_id != dispatch.warehouse_id:
            raise _not_dispatchable(
                shipment, shipment_id, "other_warehouse", "El envío es de otro depósito."
            )
        if shipment.carrier_id != dispatch.carrier_id:
            raise _not_dispatchable(
                shipment, shipment_id, "other_carrier", "El envío es de otro transportista."
            )
        if shipment.dispatch_id is not None:
            raise _not_dispatchable(
                shipment,
                shipment_id,
                "already_in_dispatch",
                "El envío ya está en un despacho.",
            )
        shipment.dispatch_id = dispatch.id
        shipment.updated_by_id = ctx.user_id
        attached.append(shipment)
    db.session.flush()
    return attached


def _order_ids_of(shipment_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    if not shipment_ids:
        return set()
    return set(
        db.session.scalars(sa.select(Shipment.order_id).where(Shipment.id.in_(shipment_ids)))
    )


def create_dispatch(ctx: AuthContext, data: dict[str, Any]) -> Dispatch:
    _require_dispatch_manager(ctx)
    shipment_ids = list(dict.fromkeys(data.get("shipment_ids") or []))
    _lock_orders(_order_ids_of(shipment_ids))
    warehouse = warehouses.lock_warehouse_for_operation(data["warehouse_id"])
    carrier = carriers.lock_carrier_for_use(data["carrier_id"])
    scheduled_at = data.get("scheduled_at")
    dispatch = Dispatch(
        id=uuid.uuid4(),
        warehouse_id=warehouse.id,
        carrier_id=carrier.id,
        status="OPEN",
        scheduled_at=scheduled_at,
        vehicle_plate=data.get("vehicle_plate"),
        driver_name=data.get("driver_name"),
        notes=data.get("notes"),
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(dispatch)
    db.session.flush()
    attached = _attach(ctx, dispatch, shipment_ids)
    pending = _Pending()
    pending.add(
        EVENT_DISPATCH_CREATED,
        ctx.user_id,
        None,
        {
            "dispatch_id": dispatch.id,
            "number": dispatch.number,
            "warehouse_id": warehouse.id,
            "carrier_id": carrier.id,
            "shipment_ids": [shipment.id for shipment in attached],
        },
    )
    dispatch_id = dispatch.id
    db.session.commit()
    pending.record()
    return _reload_dispatch(ctx, dispatch_id)


def add_dispatch_shipments(
    ctx: AuthContext, dispatch_id: uuid.UUID, data: dict[str, Any]
) -> Dispatch:
    _require_dispatch_manager(ctx)
    if db.session.get(Dispatch, dispatch_id) is None:
        raise NotFoundError(DISPATCH_NOT_FOUND)
    shipment_ids = list(dict.fromkeys(data["shipment_ids"]))
    _lock_orders(_order_ids_of(shipment_ids))
    dispatch = _lock_dispatch(dispatch_id)
    if dispatch.status != "OPEN":
        raise _dispatch_not_open(dispatch)
    attached = _attach(ctx, dispatch, shipment_ids)
    dispatch.updated_by_id = ctx.user_id
    pending = _Pending()
    pending.add(
        EVENT_DISPATCH_SHIPMENTS_ADDED,
        ctx.user_id,
        None,
        {
            "dispatch_id": dispatch_id,
            "number": dispatch.number,
            "shipment_ids": [shipment.id for shipment in attached],
        },
    )
    db.session.commit()
    pending.record()
    return _reload_dispatch(ctx, dispatch_id)


def _dispatch_not_open(dispatch: Dispatch) -> ConflictError:
    return ConflictError(
        "El despacho ya no está abierto.",
        code="dispatch_not_open",
        details={"status": dispatch.status},
    )


def remove_dispatch_shipment(
    ctx: AuthContext, dispatch_id: uuid.UUID, shipment_id: uuid.UUID
) -> Dispatch:
    _require_dispatch_manager(ctx)
    if db.session.get(Dispatch, dispatch_id) is None:
        raise NotFoundError(DISPATCH_NOT_FOUND)
    _lock_orders(_order_ids_of([shipment_id]))
    dispatch = _lock_dispatch(dispatch_id)
    if dispatch.status != "OPEN":
        raise _dispatch_not_open(dispatch)
    shipment = db.session.scalar(
        sa.select(Shipment)
        .where(Shipment.id == shipment_id, Shipment.dispatch_id == dispatch_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if shipment is None:
        raise NotFoundError("El envío no está en el despacho.")
    if not ctx.can_access(MANAGE, shipment.customer_id):
        raise scope_violation()
    shipment.dispatch_id = None
    shipment.updated_by_id = ctx.user_id
    dispatch.updated_by_id = ctx.user_id
    db.session.flush()
    pending = _Pending()
    pending.add(
        EVENT_DISPATCH_SHIPMENT_REMOVED,
        ctx.user_id,
        shipment.customer_id,
        {"dispatch_id": dispatch_id, "number": dispatch.number, "shipment_id": shipment_id},
    )
    db.session.commit()
    pending.record()
    return _reload_dispatch(ctx, dispatch_id)


def cancel_dispatch(ctx: AuthContext, dispatch_id: uuid.UUID, data: dict[str, Any]) -> Dispatch:
    _require_dispatch_manager(ctx)
    if db.session.get(Dispatch, dispatch_id) is None:
        raise NotFoundError(DISPATCH_NOT_FOUND)
    current = [
        shipment.order_id
        for shipment in db.session.scalars(
            sa.select(Shipment).where(Shipment.dispatch_id == dispatch_id)
        )
    ]
    _lock_orders(current)
    dispatch = _lock_dispatch(dispatch_id)
    if dispatch.status != "OPEN":
        raise _dispatch_not_open(dispatch)
    shipments = _lock_dispatch_shipments(dispatch_id)
    for shipment in shipments:
        if not ctx.can_access(MANAGE, shipment.customer_id):
            raise scope_violation()
    # A cancelled dispatch has no shipments (trigger): release them first, they stay READY.
    for shipment in shipments:
        shipment.dispatch_id = None
        shipment.updated_by_id = ctx.user_id
    db.session.flush()
    dispatch.status = "CANCELLED"
    dispatch.cancelled_at = sa.func.now()
    dispatch.cancelled_reason = data["reason"]
    dispatch.updated_by_id = ctx.user_id
    db.session.flush()
    pending = _Pending()
    pending.add(
        EVENT_DISPATCH_CANCELLED,
        ctx.user_id,
        None,
        {
            "dispatch_id": dispatch_id,
            "number": dispatch.number,
            "reason": data["reason"],
            "released_shipment_ids": [shipment.id for shipment in shipments],
        },
    )
    db.session.commit()
    pending.record()
    return _reload_dispatch(ctx, dispatch_id)


# =========================================================================== dispatches: confirm
def confirm_dispatch(ctx: AuthContext, dispatch_id: uuid.UUID, data: dict[str, Any]) -> Dispatch:
    """Confirm a dispatch atomically: revalidate everything, consume the order reservations
    (``SHIPMENT_OUT``), update the lines and the orders and move the shipments to DISPATCHED.
    Two simultaneous confirmations: the second waits on the order locks and finds it CONFIRMED."""
    _require_dispatch_manager(ctx)
    if db.session.get(Dispatch, dispatch_id) is None:
        raise NotFoundError(DISPATCH_NOT_FOUND)
    order_ids = _order_ids_of(
        list(db.session.scalars(sa.select(Shipment.id).where(Shipment.dispatch_id == dispatch_id)))
    )
    locked_orders = _lock_orders(order_ids)
    dispatch = _lock_dispatch(dispatch_id)
    if dispatch.status != "OPEN":
        raise _dispatch_not_open(dispatch)
    shipments = _lock_dispatch_shipments(dispatch_id)
    if not shipments:
        raise ConflictError("El despacho no tiene envíos.", code="dispatch_empty")
    for shipment in shipments:  # a shipment attached while we waited: its order too
        if shipment.order_id not in locked_orders:
            locked_orders[shipment.order_id] = orders.lock_order(shipment.order_id)
    for shipment in shipments:
        if not ctx.can_access(MANAGE, shipment.customer_id):
            raise scope_violation()

    moment = data.get("dispatched_at") or _now()
    if moment > _now() + CLOCK_TOLERANCE:
        raise _field_error(
            "dispatched_at", "La fecha no puede ser futura.", code="future_date_not_allowed"
        )
    warehouses.lock_warehouse_for_operation(dispatch.warehouse_id)
    carriers.lock_carrier_for_use(dispatch.carrier_id)

    for shipment in shipments:
        if shipment.status != "READY":
            raise _not_dispatchable(
                shipment, shipment.id, "not_ready", "Solo se despachan envíos preparados (READY)."
            )
        if locked_orders[shipment.order_id].status == "CANCELLED":
            raise ConflictError("El pedido está cancelado.", code="order_cancelled")

    # Goods leaving: per shipment, grouped by (line, lot, serial).
    out_items: list[inventory.ShipmentOutItem] = []
    shipped_by_line: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    lines_by_order: dict[uuid.UUID, dict[uuid.UUID, OrderLine]] = {
        oid: _lines_of(order) for oid, order in locked_orders.items()
    }
    for shipment in shipments:
        lines = lines_by_order[shipment.order_id]
        grouped: dict[tuple[uuid.UUID, uuid.UUID | None, uuid.UUID | None], Decimal] = defaultdict(
            lambda: ZERO
        )
        for package in shipment.packages:
            for item in package.items:
                grouped[(item.order_line_id, item.lot_id, item.serial_id)] += item.quantity
        if not grouped:
            raise _not_dispatchable(
                shipment, shipment.id, "no_items", "El envío no tiene mercadería."
            )
        for (line_id, lot_id, serial_id), quantity in grouped.items():
            line = lines[line_id]
            reservation = (
                db.session.get(InventoryReservation, line.reservation_id)
                if line.reservation_id
                else None
            )
            if reservation is None:
                raise inventory.stock_not_at_dispatch({"order_line_id": str(line_id)})
            out_items.append(
                inventory.ShipmentOutItem(
                    reservation=reservation,
                    warehouse_id=shipment.warehouse_id,
                    lot_id=lot_id,
                    serial_id=serial_id,
                    quantity=quantity,
                    reference_id=str(shipment.id),
                    reference_number=shipment.number,
                )
            )
            shipped_by_line[line_id] += quantity
    movements, consumed = inventory.ship_out(ctx.user_id, out_items)

    # Order lines, then the dispatch (CONFIRMED) and only then the shipments (DISPATCHED): the
    # triggers require the dispatch row to be CONFIRMED first.
    all_lines = {
        line_id: line for lines in lines_by_order.values() for line_id, line in lines.items()
    }
    for line_id, quantity in shipped_by_line.items():
        line = all_lines[line_id]
        line.shipped_quantity = line.shipped_quantity + quantity
        if line.reservation_id in consumed:
            line.reservation_id = None
    db.session.flush()
    dispatch.status = "CONFIRMED"
    dispatch.dispatched_at = moment
    dispatch.responsible_id = ctx.user_id
    dispatch.updated_by_id = ctx.user_id
    if data.get("notes"):
        dispatch.notes = (
            f"{dispatch.notes}\n{data['notes']}" if dispatch.notes else data["notes"]
        )[:1000]
    db.session.flush()
    for shipment in shipments:
        shipment.status = "DISPATCHED"
        shipment.dispatched_at = moment
        shipment.updated_by_id = ctx.user_id
    db.session.flush()

    pending = _Pending()
    movements_by_shipment: dict[str, list[Any]] = defaultdict(list)
    for movement in movements:
        movements_by_shipment[movement.reference_id].append(movement)
    by_order: dict[uuid.UUID, list[Shipment]] = defaultdict(list)
    for shipment in shipments:
        by_order[shipment.order_id].append(shipment)
        _add_tracking_event(
            shipment,
            "DISPATCHED",
            occurred_at=moment,
            notes=f"Despachado en {dispatch.number}.",
        )
    for order_id, group in by_order.items():
        order = locked_orders[order_id]
        change = orders.update_order_status(order, ctx.user_id)
        for position, shipment in enumerate(group):
            last = position == len(group) - 1
            _order_event(
                order,
                "shipment_dispatched",
                ctx.user_id,
                shipment,
                status_change=change if last else None,
                dispatched_at=moment,
            )
    for shipment in shipments:
        pending.add(
            EVENT_SHIPMENT_DISPATCHED,
            ctx.user_id,
            shipment.customer_id,
            _shipment_payload(
                shipment,
                dispatch_id=dispatch_id,
                dispatch_number=dispatch.number,
                dispatched_at=moment,
                movements=_movements_payload(movements_by_shipment.get(str(shipment.id), [])),
            ),
        )
    for shipment in shipments:
        emit(
            "shipment.dispatched",
            shipment.customer_id,
            "shipment",
            shipment.id,
            {
                "shipment_id": shipment.id,
                "number": shipment.number,
                "tracking_code": shipment.tracking_code,
                "dispatch_number": dispatch.number,
                "status": shipment.status,
            },
        )
    pending.add(
        EVENT_DISPATCH_CONFIRMED,
        ctx.user_id,
        None,
        {
            "dispatch_id": dispatch_id,
            "number": dispatch.number,
            "dispatched_at": moment,
            "shipment_ids": [shipment.id for shipment in shipments],
            "movements": _movements_payload(movements),
            "consumed_reservations": sorted(str(rid) for rid in consumed),
        },
    )
    db.session.commit()
    pending.record()
    return _reload_dispatch(ctx, dispatch_id)


# =========================================================================== dispatches: documents
def upload_document(
    ctx: AuthContext, dispatch_id: uuid.UUID, upload: Any, form: dict[str, Any]
) -> DispatchDocument:
    _require_dispatch_manager(ctx)
    if db.session.get(Dispatch, dispatch_id) is None:
        raise NotFoundError(DISPATCH_NOT_FOUND)
    if form["document_type"] not in DISPATCH_DOCUMENT_TYPES:  # pragma: no cover - schema checks
        raise _field_error("document_type", "Tipo de documento inválido.")
    validated = uploads.validate_upload(
        upload, max_bytes=DOCUMENT_MAX_BYTES, default_stem="documento"
    )
    dispatch = _lock_dispatch(dispatch_id)
    if dispatch.status == "CANCELLED":
        raise _dispatch_not_open(dispatch)
    stored_name, final_path = uploads.store_upload(DOCUMENT_AREA, validated)
    try:
        document = DispatchDocument(
            id=uuid.uuid4(),
            dispatch_id=dispatch.id,
            document_type=form["document_type"],
            file_name=validated.file_name,
            stored_name=stored_name,
            content_type=validated.content_type,
            size_bytes=validated.size,
            sha256=validated.sha256,
            description=form.get("description"),
            uploaded_by_id=ctx.user_id,
        )
        db.session.add(document)
        db.session.flush()
        document_id = document.id
        db.session.commit()
    except Exception:
        db.session.rollback()
        final_path.unlink(missing_ok=True)
        raise
    EventStore.record(
        EVENT_DISPATCH_DOCUMENT,
        actor_user_id=ctx.user_id,
        payload={
            "dispatch_id": dispatch_id,
            "document_id": document_id,
            "document_type": form["document_type"],
            "file_name": validated.file_name,
            "content_type": validated.content_type,
            "size_bytes": validated.size,
            "sha256": validated.sha256,
        },
    )
    return db.session.get(DispatchDocument, document_id)  # type: ignore[return-value]


@dataclass(frozen=True)
class DocumentFile:
    path: Path
    file_name: str
    content_type: str


def document_file(ctx: AuthContext, dispatch_id: uuid.UUID, document_id: uuid.UUID) -> DocumentFile:
    _require_dispatch_reader(ctx)
    document = db.session.get(DispatchDocument, document_id)
    if document is None or document.dispatch_id != dispatch_id:
        raise NotFoundError(DOCUMENT_NOT_FOUND)
    path = uploads.stored_file_path(
        DOCUMENT_AREA, document.stored_name, "El archivo del documento no está disponible."
    )
    return DocumentFile(path, document.file_name, document.content_type)


# =========================================================================== manifest
def dispatch_manifest(ctx: AuthContext, dispatch_id: uuid.UUID) -> dict[str, Any]:
    """Printable data of the dispatch: no stock locations or internal inventory data."""
    dispatch = get_dispatch(ctx, dispatch_id)
    shipments = []
    for shipment in dispatch.view_shipments:
        packages = []
        for package in shipment.packages:
            packages.append(
                {
                    "number": package.number,
                    "package_type": package.package_type,
                    "weight_kg": str(package.weight_kg.quantize(Decimal("0.001"))),
                    "items": [
                        {
                            "product_sku": item.product.sku,
                            "product_name": item.product.name,
                            "lot_code": item.lot.lot_code if item.lot else None,
                            "serial_number": item.serial.serial_number if item.serial else None,
                            "quantity": item.quantity,
                        }
                        for item in package.items
                    ],
                }
            )
        shipments.append(
            {
                "number": shipment.number,
                "tracking_code": shipment.tracking_code,
                "order_number": shipment.order_number,
                "customer_name": shipment.customer.business_name,
                "destination": shipment.destination,
                "packages": packages,
                "total_weight_kg": str(shipment.total_weight_kg.quantize(Decimal("0.001"))),
            }
        )
    return {
        "dispatch": {
            "number": dispatch.number,
            "warehouse_code": dispatch.warehouse.code,
            "scheduled_at": dispatch.scheduled_at,
            "dispatched_at": dispatch.dispatched_at,
            "vehicle_plate": dispatch.vehicle_plate,
            "driver_name": dispatch.driver_name,
        },
        "carrier": {"code": dispatch.carrier.code, "name": dispatch.carrier.name},
        "shipments": shipments,
        "total_packages": dispatch.total_packages,
        "total_weight_kg": str(dispatch.total_weight.quantize(Decimal("0.001"))),
    }
