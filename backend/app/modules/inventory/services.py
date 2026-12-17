"""Inventory rules (Etapa 4): balances, immutable movements, transfers and reservations.

Stock engine (``post_moves``):

- Every balance change happens in the same transaction as its movement.
- Destination rows are created with ``INSERT ... ON CONFLICT DO NOTHING`` (in a stable key order)
  and then every involved row is locked with ``SELECT ... FOR UPDATE`` ordered by id, so
  concurrent writers never deadlock and never read stale quantities.
- Decrements are flushed before increments: a serial leaves its old row (quantity 0) before it
  enters the new one (``uq_inventory_balances_serial_in_stock`` is not deferrable).
- No negative stock, reserved <= quantity (also ``CHECK`` constraints); reserved stock is never
  moved except when a reservation is consumed.
- Quantity held by OPEN receipt discrepancies (``held_quantities``) is not operable: generic
  operations get 409 ``stock_held_by_discrepancy``; only the resolution takes it.
- Every ingress (relocation, positive adjustment, transfers, cancellation, reversal) goes through
  ``warehouses.validate_ingress``.
- Outbound operations (generic issues, reservation consumption, transfer dispatch) share-lock
  their origin locations and reject the ``outbound_blocked`` ones (409
  ``location_outbound_blocked``); reservations skip stock in those locations. Relocations, status
  changes, reversals and discrepancy resolutions are not outbound operations.
- Movements are append-only (PostgreSQL rejects UPDATE/DELETE). Corrections are REVERSAL
  movements (one per movement, unique index).

Isolation: reads are filtered by ``customer_id`` (``inventory.read`` scope); operations are only
for internal users with the operation permission on the customer (``inventory.move``,
``inventory.adjust``, ``inventory.reserve``).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from dataclasses import replace as dataclass_replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.errors import (
    ConflictError,
    ForbiddenError,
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
from app.modules.inventory.models import (
    InventoryBalance,
    InventoryMovement,
    InventoryReservation,
    InventoryReservationAllocation,
    InventoryTransfer,
    InventoryTransferLine,
)
from app.modules.lots.models import Lot, Serial
from app.modules.products.models import Product
from app.modules.products.services import ensure_product_operable
from app.modules.receipts.models import ReceiptDiscrepancy
from app.modules.warehouses import services as warehouses
from app.modules.warehouses.models import Location, Warehouse

READ = "inventory.read"
MOVE = "inventory.move"
ADJUST = "inventory.adjust"
RESERVE = "inventory.reserve"

DISCRETE_UNITS = ("UNIT", "BOX", "PACK", "PALLET")
PHYSICAL_STATUSES = ("AVAILABLE", "BLOCKED", "INSPECTION")
HELD_STATUSES = ("BLOCKED", "INSPECTION")  # statuses a receipt discrepancy can hold goods in
ZERO = Decimal("0.000")

PRODUCT_NOT_FOUND = "El producto no existe."
MOVEMENT_NOT_FOUND = "El movimiento no existe."
TRANSFER_NOT_FOUND = "La transferencia no existe."
RESERVATION_NOT_FOUND = "La reserva no existe."
INSUFFICIENT = "No hay existencia suficiente."
ALREADY_REVERSED = "El movimiento ya fue revertido."
RESERVATION_EXISTS = "Ya existe una reserva activa para esa referencia, producto y depósito."
PRODUCT_HAS_OPERATIONS = (
    "El producto tiene recepciones, existencias, movimientos o reservas: no puede cambiar de dueño."
)
TRACKING_MISMATCH = "El lote o la serie no coinciden con el tipo de seguimiento del producto."

# SHIPMENT_OUT / RETURN_IN belong to a shipment (Etapa 6): they are corrected through the shipment
# flow (return, cancellation), never reversed one by one.
NOT_REVERSIBLE_TYPES = (
    "REVERSAL",
    "RECEIPT",
    "TRANSFER_OUT",
    "TRANSFER_IN",
    "SHIPMENT_OUT",
    "RETURN_IN",
)
OUTBOUND_TRANSIT_STATUSES = ("DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "FAILED_DELIVERY")
STATUS_TRANSITIONS = {
    ("AVAILABLE", "BLOCKED"),
    ("BLOCKED", "AVAILABLE"),
    ("AVAILABLE", "INSPECTION"),
    ("INSPECTION", "AVAILABLE"),
    ("INSPECTION", "BLOCKED"),
}

EVENT_RELOCATED = "inventory.relocated"
EVENT_STATUS_CHANGED = "inventory.status_changed"
EVENT_ISSUED = "inventory.issued"
EVENT_ADJUSTED = "inventory.adjusted"
EVENT_REVERSED = "inventory.movement_reversed"
EVENT_TRANSFER_DISPATCHED = "inventory.transfer_dispatched"
EVENT_TRANSFER_RECEIVED = "inventory.transfer_received"
EVENT_TRANSFER_CANCELLED = "inventory.transfer_cancelled"
EVENT_RESERVATION_CREATED = "inventory.reservation_created"
EVENT_RESERVATION_RELEASED = "inventory.reservation_released"
EVENT_RESERVATION_CONSUMED = "inventory.reservation_consumed"

for _constraint in (
    "ck_inventory_balances_quantity_not_negative",
    "ck_inventory_balances_reserved_within_quantity",
    "ck_inventory_balances_reserved_not_negative",
):
    register_constraint_error(_constraint, 409, "insufficient_stock", INSUFFICIENT)
for _constraint in (
    "uq_inventory_balances_serial_in_stock",
    "ck_inventory_balances_serial_single_unit",
):
    register_constraint_error(
        _constraint, 409, "serial_in_stock", "La serie ya tiene existencia en el depósito."
    )
register_constraint_error(
    "uq_inventory_reservation_allocations_balance",
    409,
    "concurrency_conflict",
    "La reserva cambió por otra operación. Reintente.",
)
register_constraint_error(
    "uq_inventory_movements_single_reversal", 409, "movement_already_reversed", ALREADY_REVERSED
)
register_constraint_error(
    "trg_inventory_movements_immutable",
    409,
    "movement_immutable",
    "Los movimientos confirmados no se modifican: registre un movimiento compensatorio.",
)
register_constraint_error(
    "uq_inventory_reservations_active_reference",
    409,
    "reservation_already_exists",
    RESERVATION_EXISTS,
    field="reference_id",
)
for _table in (
    "inventory_balances",
    "inventory_movements",
    "inventory_transfer_lines",
    "receipt_lines",
):
    register_constraint_error(f"trg_{_table}_tracking", 422, "tracking_required", TRACKING_MISMATCH)
# Products are referenced with ON UPDATE RESTRICT: an owner change with operations fails here.
for _table in (
    "receipt_order_lines",
    "receipt_lines",
    "receipt_discrepancies",
    "inventory_balances",
    "inventory_movements",
    "inventory_transfer_lines",
    "inventory_reservations",
):
    register_constraint_error(
        f"fk_{_table}_product_owner", 409, "product_has_operations", PRODUCT_HAS_OPERATIONS
    )


# =========================================================================== quantities
def must_be_integral(product: Product) -> bool:
    return product.unit_of_measure in DISCRETE_UNITS or product.tracking_type == "SERIAL"


def check_quantity(product: Product, quantity: Decimal, field_name: str = "quantity") -> None:
    """Whole numbers for discrete units and serial-tracked products; one unit per serial row."""
    if must_be_integral(product) and quantity != quantity.to_integral_value():
        message = (
            "La cantidad debe ser entera para productos con número de serie."
            if product.tracking_type == "SERIAL"
            else f"La cantidad debe ser entera para la unidad {product.unit_of_measure}."
        )
        raise ValidationError(message, details=field_error(field_name, message))


def fmt(value: Decimal | None) -> str:
    return str((value or ZERO).quantize(Decimal("0.001")))


# =========================================================================== stock engine
@dataclass(frozen=True)
class StockKey:
    """Identity of a balance row (``uq_inventory_balances_key``). ``warehouse_id`` is derived from
    the location and is not part of the identity."""

    customer_id: uuid.UUID
    product_id: uuid.UUID
    location_id: uuid.UUID
    lot_id: uuid.UUID | None
    serial_id: uuid.UUID | None
    stock_status: str
    warehouse_id: uuid.UUID = field(compare=False, hash=False)

    def sort_token(self) -> tuple[str, ...]:
        return (
            str(self.customer_id),
            str(self.product_id),
            str(self.location_id),
            str(self.lot_id or ""),
            str(self.serial_id or ""),
            self.stock_status,
        )

    def describe(self) -> dict[str, Any]:
        return {
            "product_id": str(self.product_id),
            "location_id": str(self.location_id),
            "lot_id": str(self.lot_id) if self.lot_id else None,
            "serial_id": str(self.serial_id) if self.serial_id else None,
            "stock_status": self.stock_status,
        }


def stock_key(
    customer_id: uuid.UUID,
    product_id: uuid.UUID,
    location: Location,
    lot_id: uuid.UUID | None,
    serial_id: uuid.UUID | None,
    stock_status: str,
) -> StockKey:
    return StockKey(
        customer_id=customer_id,
        product_id=product_id,
        location_id=location.id,
        lot_id=lot_id,
        serial_id=serial_id,
        stock_status=stock_status,
        warehouse_id=location.warehouse_id,
    )


def key_of_balance(balance: InventoryBalance) -> StockKey:
    return StockKey(
        customer_id=balance.customer_id,
        product_id=balance.product_id,
        location_id=balance.location_id,
        lot_id=balance.lot_id,
        serial_id=balance.serial_id,
        stock_status=balance.stock_status,
        warehouse_id=balance.warehouse_id,
    )


@dataclass
class StockMove:
    """A movement to post: ``source`` loses ``quantity``, ``target`` gains it."""

    movement_type: str
    customer_id: uuid.UUID
    product_id: uuid.UUID
    lot_id: uuid.UUID | None
    serial_id: uuid.UUID | None
    quantity: Decimal
    source: StockKey | None = None
    target: StockKey | None = None
    reason: str | None = None
    reference_type: str | None = None
    reference_id: str | None = None
    reference_number: str | None = None
    reverses_movement_id: uuid.UUID | None = None
    consume_reserved: Decimal = ZERO  # reserved quantity of ``source`` consumed by this move
    # Quantity of ``source`` held by an OPEN discrepancy that this move resolves (only the
    # discrepancy resolution sets it).
    release_held: Decimal = ZERO


def _match(key: StockKey) -> Any:
    return sa.and_(
        InventoryBalance.customer_id == key.customer_id,
        InventoryBalance.product_id == key.product_id,
        InventoryBalance.location_id == key.location_id,
        InventoryBalance.lot_id.is_not_distinct_from(key.lot_id),
        InventoryBalance.serial_id.is_not_distinct_from(key.serial_id),
        InventoryBalance.stock_status == key.stock_status,
    )


def _ensure_rows(keys: Iterable[StockKey]) -> None:
    """Create missing balance rows (quantity 0) in a stable order. A concurrent insert of the same
    key makes this wait for the other transaction and then do nothing."""
    for key in sorted(set(keys), key=StockKey.sort_token):
        db.session.execute(
            pg_insert(InventoryBalance)
            .values(
                id=uuid.uuid4(),
                customer_id=key.customer_id,
                product_id=key.product_id,
                warehouse_id=key.warehouse_id,
                location_id=key.location_id,
                lot_id=key.lot_id,
                serial_id=key.serial_id,
                stock_status=key.stock_status,
                quantity=ZERO,
                reserved_quantity=ZERO,
                version=1,
            )
            .on_conflict_do_nothing()
        )


def lock_balances(keys: Iterable[StockKey]) -> dict[StockKey, InventoryBalance]:
    """``SELECT ... FOR UPDATE`` of the existing rows for ``keys``, ordered by id."""
    keys = set(keys)
    if not keys:
        return {}
    rows = db.session.scalars(
        sa.select(InventoryBalance)
        .where(sa.or_(*(_match(key) for key in keys)))
        .order_by(InventoryBalance.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    return {key_of_balance(balance): balance for balance in rows}


def insufficient_stock(key: StockKey, available: Decimal, requested: Decimal) -> ConflictError:
    return ConflictError(
        INSUFFICIENT,
        code="insufficient_stock",
        details={
            "available": fmt(max(available, ZERO)),
            "requested": fmt(requested),
            **key.describe(),
        },
    )


def held_quantities(keys: Iterable[StockKey]) -> dict[StockKey, Decimal]:
    """Quantity of each balance held by OPEN receipt discrepancies (same customer, product,
    location, lot, serial and held status). Call with the balances locked: a receipt inserts its
    discrepancies in the transaction that increments the balance, so this read is consistent."""
    keys = {key for key in keys if key.stock_status in HELD_STATUSES}
    if not keys:
        return {}
    d = ReceiptDiscrepancy
    rows = db.session.execute(
        sa.select(
            d.customer_id,
            d.product_id,
            d.location_id,
            d.lot_id,
            d.serial_id,
            d.held_status,
            sa.func.sum(d.quantity),
        )
        .where(
            d.status == "OPEN",
            d.location_id.is_not(None),
            sa.or_(
                *(
                    sa.and_(
                        d.customer_id == key.customer_id,
                        d.product_id == key.product_id,
                        d.location_id == key.location_id,
                        d.lot_id.is_not_distinct_from(key.lot_id),
                        d.serial_id.is_not_distinct_from(key.serial_id),
                        d.held_status == key.stock_status,
                    )
                    for key in keys
                )
            ),
        )
        .group_by(d.customer_id, d.product_id, d.location_id, d.lot_id, d.serial_id, d.held_status)
    ).all()
    by_token = {key.sort_token(): key for key in keys}
    held: dict[StockKey, Decimal] = {}
    for customer_id, product_id, location_id, lot_id, serial_id, status, total in rows:
        token = (
            str(customer_id),
            str(product_id),
            str(location_id),
            str(lot_id or ""),
            str(serial_id or ""),
            status,
        )
        if token in by_token:
            held[by_token[token]] = Decimal(total)
    return held


def stock_held(
    key: StockKey, held: Decimal, operable: Decimal, requested: Decimal
) -> ConflictError:
    return ConflictError(
        "La cantidad está retenida por una discrepancia abierta: se libera o egresa resolviendo "
        "la discrepancia.",
        code="stock_held_by_discrepancy",
        details={
            "held": fmt(held),
            "operable": fmt(max(operable, ZERO)),
            "requested": fmt(requested),
            **key.describe(),
        },
    )


def post_moves(user_id: uuid.UUID, moves: list[StockMove]) -> list[InventoryMovement]:
    """Apply ``moves`` to the balances and insert their movements (caller commits).

    Quantity held by OPEN discrepancies is not operable: only a move that resolves the
    discrepancy (``release_held``) takes it."""
    targets = {m.target for m in moves if m.target is not None}
    sources = {m.source for m in moves if m.source is not None}
    _ensure_rows(targets)
    balances = lock_balances(targets | sources)

    outflow: dict[StockKey, Decimal] = defaultdict(lambda: ZERO)
    consumed: dict[StockKey, Decimal] = defaultdict(lambda: ZERO)
    released: dict[StockKey, Decimal] = defaultdict(lambda: ZERO)
    inflow: dict[StockKey, Decimal] = defaultdict(lambda: ZERO)
    for move in moves:
        if move.quantity <= 0:
            raise ValidationError("La cantidad debe ser mayor que cero.")
        if move.source is not None:
            outflow[move.source] += move.quantity
            consumed[move.source] += move.consume_reserved
            released[move.source] += move.release_held
        if move.target is not None:
            inflow[move.target] += move.quantity

    for key, quantity in outflow.items():
        balance = balances.get(key)
        on_hand = balance.quantity if balance is not None else ZERO
        reserved = balance.reserved_quantity if balance is not None else ZERO
        use_reserved = consumed[key]
        free = on_hand - reserved
        if use_reserved > reserved or quantity - use_reserved > free:
            raise insufficient_stock(key, free, quantity - use_reserved)

    held = held_quantities(outflow)
    for key, quantity in outflow.items():
        key_held = held.get(key, ZERO)
        retained = max(key_held - released[key], ZERO)
        if not retained:
            continue
        balance = balances[key]
        operable = balance.quantity - balance.reserved_quantity - retained
        requested = quantity - consumed[key]
        if requested > operable:
            raise stock_held(key, retained, operable, requested)

    # Decrements first (a serial leaves its row before entering another one).
    for key, quantity in outflow.items():
        balance = balances[key]
        balance.quantity = balance.quantity - quantity
        balance.reserved_quantity = balance.reserved_quantity - consumed[key]
    db.session.flush()
    for key, quantity in inflow.items():
        balance = balances[key]
        balance.quantity = balance.quantity + quantity
    db.session.flush()

    movements = []
    for move in moves:
        movement = InventoryMovement(
            id=uuid.uuid4(),
            movement_type=move.movement_type,
            customer_id=move.customer_id,
            product_id=move.product_id,
            lot_id=move.lot_id,
            serial_id=move.serial_id,
            quantity=move.quantity,
            from_location_id=move.source.location_id if move.source else None,
            from_status=move.source.stock_status if move.source else None,
            to_location_id=move.target.location_id if move.target else None,
            to_status=move.target.stock_status if move.target else None,
            reason=move.reason,
            reference_type=move.reference_type,
            reference_id=move.reference_id,
            reference_number=move.reference_number,
            reverses_movement_id=move.reverses_movement_id,
            created_by_id=user_id,
        )
        db.session.add(movement)
        movements.append(movement)
    db.session.flush()
    return movements


def check_consistency() -> list[dict[str, Any]]:
    """Balances vs. the sum of their movements, and reserved vs. active allocations.

    Returns one entry per difference (empty list = consistent). Read-only.
    """
    nil = sa.literal(uuid.UUID(int=0), sa.Uuid)
    m = InventoryMovement
    to_side = sa.select(
        m.customer_id,
        m.product_id,
        m.to_location_id.label("location_id"),
        sa.func.coalesce(m.lot_id, nil).label("lot_key"),
        sa.func.coalesce(m.serial_id, nil).label("serial_key"),
        m.to_status.label("stock_status"),
        m.quantity.label("qty"),
    ).where(m.to_location_id.is_not(None))
    from_side = sa.select(
        m.customer_id,
        m.product_id,
        m.from_location_id.label("location_id"),
        sa.func.coalesce(m.lot_id, nil).label("lot_key"),
        sa.func.coalesce(m.serial_id, nil).label("serial_key"),
        m.from_status.label("stock_status"),
        (-m.quantity).label("qty"),
    ).where(m.from_location_id.is_not(None))
    flows = sa.union_all(to_side, from_side).subquery("flows")
    sums = (
        sa.select(
            flows.c.customer_id,
            flows.c.product_id,
            flows.c.location_id,
            flows.c.lot_key,
            flows.c.serial_key,
            flows.c.stock_status,
            sa.func.sum(flows.c.qty).label("total"),
        )
        .group_by(
            flows.c.customer_id,
            flows.c.product_id,
            flows.c.location_id,
            flows.c.lot_key,
            flows.c.serial_key,
            flows.c.stock_status,
        )
        .subquery("sums")
    )
    b = InventoryBalance
    bal = sa.select(
        b.id,
        b.customer_id,
        b.product_id,
        b.location_id,
        sa.func.coalesce(b.lot_id, nil).label("lot_key"),
        sa.func.coalesce(b.serial_id, nil).label("serial_key"),
        b.stock_status,
        b.quantity,
    ).subquery("bal")
    join = sa.and_(
        bal.c.customer_id == sums.c.customer_id,
        bal.c.product_id == sums.c.product_id,
        bal.c.location_id == sums.c.location_id,
        bal.c.lot_key == sums.c.lot_key,
        bal.c.serial_key == sums.c.serial_key,
        bal.c.stock_status == sums.c.stock_status,
    )
    balance_qty = sa.func.coalesce(bal.c.quantity, 0)
    movement_qty = sa.func.coalesce(sums.c.total, 0)
    rows = db.session.execute(
        sa.select(
            bal.c.id,
            sa.func.coalesce(bal.c.customer_id, sums.c.customer_id),
            sa.func.coalesce(bal.c.product_id, sums.c.product_id),
            sa.func.coalesce(bal.c.location_id, sums.c.location_id),
            sa.func.coalesce(bal.c.lot_key, sums.c.lot_key),
            sa.func.coalesce(bal.c.serial_key, sums.c.serial_key),
            sa.func.coalesce(bal.c.stock_status, sums.c.stock_status),
            balance_qty,
            movement_qty,
        )
        .select_from(bal.join(sums, join, full=True))
        .where(balance_qty != movement_qty)
    ).all()
    zero_uuid = uuid.UUID(int=0)
    differences: list[dict[str, Any]] = []
    for row in rows:
        balance_id, customer_id, product_id, location_id, lot_key, serial_key, status, bq, mq = row
        differences.append(
            {
                "kind": "quantity",
                "balance_id": str(balance_id) if balance_id else None,
                "customer_id": str(customer_id),
                "product_id": str(product_id),
                "location_id": str(location_id),
                "lot_id": None if lot_key == zero_uuid else str(lot_key),
                "serial_id": None if serial_key == zero_uuid else str(serial_key),
                "stock_status": status,
                "balance_quantity": fmt(Decimal(bq)),
                "movements_quantity": fmt(Decimal(mq)),
            }
        )

    allocated = (
        sa.select(
            InventoryReservationAllocation.balance_id,
            sa.func.sum(InventoryReservationAllocation.quantity).label("total"),
        )
        .join(
            InventoryReservation,
            InventoryReservation.id == InventoryReservationAllocation.reservation_id,
        )
        .where(InventoryReservation.status == "ACTIVE")
        .group_by(InventoryReservationAllocation.balance_id)
        .subquery("allocated")
    )
    reserved_rows = db.session.execute(
        sa.select(b.id, b.reserved_quantity, sa.func.coalesce(allocated.c.total, 0))
        .select_from(b)
        .outerjoin(allocated, allocated.c.balance_id == b.id)
        .where(b.reserved_quantity != sa.func.coalesce(allocated.c.total, 0))
    ).all()
    for balance_id, reserved, total in reserved_rows:
        differences.append(
            {
                "kind": "reserved",
                "balance_id": str(balance_id),
                "balance_reserved": fmt(Decimal(reserved)),
                "active_allocations": fmt(Decimal(total)),
            }
        )

    # Every ACTIVE reservation holds exactly its quantity in allocations (also after picking moves
    # part of it to a dispatch location).
    r = InventoryReservation
    per_reservation = (
        sa.select(
            InventoryReservationAllocation.reservation_id,
            sa.func.sum(InventoryReservationAllocation.quantity).label("total"),
        )
        .group_by(InventoryReservationAllocation.reservation_id)
        .subquery("per_reservation")
    )
    reservation_rows = db.session.execute(
        sa.select(r.id, r.number, r.quantity, sa.func.coalesce(per_reservation.c.total, 0))
        .select_from(r)
        .outerjoin(per_reservation, per_reservation.c.reservation_id == r.id)
        .where(r.status == "ACTIVE", r.quantity != sa.func.coalesce(per_reservation.c.total, 0))
    ).all()
    for reservation_id, number, quantity, total in reservation_rows:
        differences.append(
            {
                "kind": "reservation",
                "reservation_id": str(reservation_id),
                "number": number,
                "reservation_quantity": fmt(Decimal(quantity)),
                "allocations": fmt(Decimal(total)),
            }
        )

    # Order lines (Etapa 5): the line's reservation is ACTIVE and references the line, and every
    # ACTIVE order-line reservation is the one of its line.
    from app.modules.orders.models import OrderLine

    line_rows = db.session.execute(
        sa.select(OrderLine.id, r.id, r.status, r.reference_type, r.reference_id)
        .join(r, r.id == OrderLine.reservation_id)
        .where(
            sa.or_(
                r.status != "ACTIVE",
                r.reference_type != ORDER_LINE_REFERENCE,
                r.reference_id != sa.cast(OrderLine.id, sa.String),
            )
        )
    ).all()
    for line_id, reservation_id, status, _, _ in line_rows:
        differences.append(
            {
                "kind": "order_line_reservation",
                "order_line_id": str(line_id),
                "reservation_id": str(reservation_id),
                "reservation_status": status,
            }
        )
    orphan_rows = db.session.execute(
        sa.select(r.id, r.reference_id).where(
            r.status == "ACTIVE",
            r.reference_type == ORDER_LINE_REFERENCE,
            ~sa.exists().where(OrderLine.reservation_id == r.id),
        )
    ).all()
    for reservation_id, reference_id in orphan_rows:
        differences.append(
            {
                "kind": "orphan_order_reservation",
                "reservation_id": str(reservation_id),
                "order_line_id": reference_id,
            }
        )
    differences.extend(_check_shipment_consistency())
    return differences


def _check_shipment_consistency() -> list[dict[str, Any]]:
    """Etapa 6: what left the warehouse matches the shipments.

    - ``shipped_quantity`` of every order line = its items in shipments that were dispatched;
    - every dispatched shipment has SHIPMENT_OUT movements for exactly its items (per product)
      and, once RETURNED, RETURN_IN movements for the same quantity (none otherwise);
    - ``returned_quantity`` of every line = the ``returned_quantity`` of its shipment items (since
      Etapa 7 a return only brings back what was not delivered).
    """
    from app.modules.orders.models import OrderLine
    from app.modules.shipments.models import (
        SHIPMENT_DISPATCHED_STATUSES,
        Shipment,
        ShipmentItem,
    )

    differences: list[dict[str, Any]] = []
    si, sh, ol = ShipmentItem, Shipment, OrderLine
    shipped = (
        sa.select(si.order_line_id, sa.func.sum(si.quantity).label("total"))
        .join(sh, sh.id == si.shipment_id)
        .where(sh.status.in_(SHIPMENT_DISPATCHED_STATUSES))
        .group_by(si.order_line_id)
        .subquery("shipped")
    )
    returned = (
        sa.select(si.order_line_id, sa.func.sum(si.returned_quantity).label("total"))
        .join(sh, sh.id == si.shipment_id)
        .where(sh.status == "RETURNED")
        .group_by(si.order_line_id)
        .subquery("returned")
    )
    line_rows = db.session.execute(
        sa.select(
            ol.id,
            ol.shipped_quantity,
            sa.func.coalesce(shipped.c.total, 0),
            ol.returned_quantity,
            sa.func.coalesce(returned.c.total, 0),
        )
        .select_from(ol)
        .outerjoin(shipped, shipped.c.order_line_id == ol.id)
        .outerjoin(returned, returned.c.order_line_id == ol.id)
        .where(
            sa.or_(
                ol.shipped_quantity != sa.func.coalesce(shipped.c.total, 0),
                ol.returned_quantity != sa.func.coalesce(returned.c.total, 0),
            )
        )
    ).all()
    for line_id, line_shipped, items_shipped, line_returned, items_returned in line_rows:
        differences.append(
            {
                "kind": "order_line_shipped",
                "order_line_id": str(line_id),
                "line_shipped": fmt(Decimal(line_shipped)),
                "shipment_items_shipped": fmt(Decimal(items_shipped)),
                "line_returned": fmt(Decimal(line_returned)),
                "shipment_items_returned": fmt(Decimal(items_returned)),
            }
        )

    m = InventoryMovement
    for movement_type, statuses, quantity_column in (
        ("SHIPMENT_OUT", SHIPMENT_DISPATCHED_STATUSES, si.quantity),
        ("RETURN_IN", ("RETURNED",), si.returned_quantity),
    ):
        items = (
            sa.select(
                si.shipment_id.label("shipment_id"),
                si.product_id.label("product_id"),
                sa.func.sum(quantity_column).label("total"),
            )
            .join(sh, sh.id == si.shipment_id)
            .where(sh.status.in_(statuses))
            .group_by(si.shipment_id, si.product_id)
            .subquery("items")
        )
        moved = (
            sa.select(
                m.reference_id.label("shipment_id"),
                m.product_id.label("product_id"),
                sa.func.sum(m.quantity).label("total"),
            )
            .where(m.movement_type == movement_type, m.reference_type == "shipment")
            .group_by(m.reference_id, m.product_id)
            .subquery("moved")
        )
        join = sa.and_(
            sa.cast(items.c.shipment_id, sa.String) == moved.c.shipment_id,
            items.c.product_id == moved.c.product_id,
        )
        item_qty = sa.func.coalesce(items.c.total, 0)
        moved_qty = sa.func.coalesce(moved.c.total, 0)
        rows = db.session.execute(
            sa.select(
                sa.func.coalesce(sa.cast(items.c.shipment_id, sa.String), moved.c.shipment_id),
                sa.func.coalesce(items.c.product_id, moved.c.product_id),
                item_qty,
                moved_qty,
            )
            .select_from(items.join(moved, join, full=True))
            .where(item_qty != moved_qty)
        ).all()
        for shipment_id, product_id, item_total, moved_total in rows:
            differences.append(
                {
                    "kind": "shipment_movements",
                    "movement_type": movement_type,
                    "shipment_id": str(shipment_id),
                    "product_id": str(product_id),
                    "items_quantity": fmt(Decimal(item_total)),
                    "movements_quantity": fmt(Decimal(moved_total)),
                }
            )
    return differences


# =========================================================================== shared helpers
def _scope_permission_error(ctx: AuthContext, permission: str, customer_id: uuid.UUID) -> None:
    if not ctx.can_access(permission, customer_id):
        raise scope_violation()


def resolve_operation_product(
    ctx: AuthContext,
    permission: str,
    product_id: uuid.UUID,
    customer_id: uuid.UUID | None = None,
    *,
    require_active: bool = False,
    field_name: str = "product_id",
) -> Product:
    """Product referenced in an operation: unknown/out of scope -> 422; another customer than the
    requested one -> 422; not operable with ``permission`` -> 403; inactive (when required) -> 409.
    The product row is share-locked until the end of the transaction."""
    if customer_id is not None:
        _scope_permission_error(ctx, permission, customer_id)
    product = db.session.get(Product, product_id)
    visible = product is not None and any(
        ctx.can_access(code, product.customer_id) for code in (permission, READ, "products.read")
    )
    if not visible:
        raise ValidationError(PRODUCT_NOT_FOUND, details=field_error(field_name, PRODUCT_NOT_FOUND))
    if customer_id is not None and product.customer_id != customer_id:
        message = "El producto no pertenece al cliente indicado."
        raise ValidationError(message, details=field_error(field_name, message))
    _scope_permission_error(ctx, permission, product.customer_id)
    product = db.session.scalar(
        sa.select(Product)
        .where(Product.id == product_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if require_active:
        try:
            ensure_product_operable(product)
        except ConflictError as exc:
            exc.details = field_error(field_name, exc.message)
            raise
    return product


def resolve_tracking(
    product: Product,
    lot_id: uuid.UUID | None,
    serial_id: uuid.UUID | None,
    *,
    prefix: str = "",
) -> tuple[Lot | None, Serial | None]:
    lot_field, serial_field = f"{prefix}lot_id", f"{prefix}serial_id"
    lot = serial = None
    if product.tracking_type == "LOT":
        if lot_id is None:
            message = "El producto se controla por lote: indique el lote."
            raise ValidationError(
                message, code="tracking_required", details=field_error(lot_field, message)
            )
    elif lot_id is not None:
        message = "El producto no se controla por lote."
        raise ValidationError(message, details=field_error(lot_field, message))
    if product.tracking_type == "SERIAL":
        if serial_id is None:
            message = "El producto se controla por número de serie: indique la serie."
            raise ValidationError(
                message, code="tracking_required", details=field_error(serial_field, message)
            )
    elif serial_id is not None:
        message = "El producto no se controla por número de serie."
        raise ValidationError(message, details=field_error(serial_field, message))
    if lot_id is not None:
        lot = db.session.get(Lot, lot_id)
        if lot is None or lot.product_id != product.id:
            message = "El lote no corresponde al producto."
            raise ConflictError(
                message, code="lot_mismatch", details=field_error(lot_field, message)
            )
    if serial_id is not None:
        serial = db.session.get(Serial, serial_id)
        if serial is None or serial.product_id != product.id:
            message = "La serie no corresponde al producto."
            raise ConflictError(
                message, code="serial_mismatch", details=field_error(serial_field, message)
            )
    return lot, serial


def _check_serial_quantity(product: Product, quantity: Decimal, field_name: str) -> None:
    if product.tracking_type == "SERIAL" and quantity != 1:
        message = "Un número de serie se opera de a una unidad."
        raise ValidationError(message, details=field_error(field_name, message))


@dataclass
class _Operation:
    product: Product
    lot: Lot | None
    serial: Serial | None
    location: Location


def _prepare_operation(
    ctx: AuthContext,
    permission: str,
    data: dict[str, Any],
    quantity: Decimal,
    *,
    require_active: bool = False,
    quantity_field: str = "quantity",
) -> _Operation:
    require_internal(ctx, "Solo los usuarios internos registran operaciones de inventario.")
    customer_id = data.get("customer_id")
    if customer_id is not None:
        customer_id = resolve_target_customer(ctx, permission, customer_id)
    product = resolve_operation_product(
        ctx, permission, data["product_id"], customer_id, require_active=require_active
    )
    lot, serial = resolve_tracking(product, data.get("lot_id"), data.get("serial_id"))
    check_quantity(product, abs(quantity), quantity_field)
    _check_serial_quantity(product, abs(quantity), quantity_field)
    location = warehouses.get_location_reference(data["location_id"], "location_id")
    return _Operation(product, lot, serial, location)


def _op_key(op: _Operation, location: Location, status: str) -> StockKey:
    return stock_key(
        op.product.customer_id,
        op.product.id,
        location,
        op.lot.id if op.lot else None,
        op.serial.id if op.serial else None,
        status,
    )


def _move(op: _Operation, movement_type: str, quantity: Decimal, **kwargs: Any) -> StockMove:
    return StockMove(
        movement_type=movement_type,
        customer_id=op.product.customer_id,
        product_id=op.product.id,
        lot_id=op.lot.id if op.lot else None,
        serial_id=op.serial.id if op.serial else None,
        quantity=quantity,
        **kwargs,
    )


def _validate_ingress(
    location: Location,
    customer_id: uuid.UUID,
    incoming: list[tuple[Product, Decimal]],
    *,
    warehouse_id: uuid.UUID | None,
    field_name: str,
) -> Location:
    """Lock ``location`` (and its warehouse) and apply the ingress rules (incl. capacity)."""
    return warehouses.validate_ingress(
        [warehouses.Ingress(location, list(incoming), field_name)],
        customer_id=customer_id,
        warehouse_id=warehouse_id,
    )[location.id]


def _status_field_error(field_name: str, message: str, code: str = "validation_error") -> Any:
    return ValidationError(message, code=code, details=field_error(field_name, message))


def _reload_movements(ids: list[uuid.UUID]) -> list[InventoryMovement]:
    movements = list(
        db.session.scalars(
            sa.select(InventoryMovement)
            .where(InventoryMovement.id.in_(ids))
            .order_by(InventoryMovement.created_at, InventoryMovement.number)
        )
    )
    _decorate_movements(movements)
    order = {movement_id: index for index, movement_id in enumerate(ids)}
    movements.sort(key=lambda movement: order[movement.id])
    return movements


def _commit_and_record(
    ctx: AuthContext,
    event_type: str,
    movements: list[InventoryMovement],
    payload: dict[str, Any] | None = None,
) -> list[InventoryMovement]:
    ids = [movement.id for movement in movements]
    customer_id = movements[0].customer_id if movements else None
    db.session.commit()
    result = _reload_movements(ids)
    EventStore.record(
        event_type,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload={
            **(payload or {}),
            "movements": [
                {
                    "movement_id": movement.id,
                    "number": movement.number,
                    "movement_type": movement.movement_type,
                    "product_id": movement.product_id,
                    "quantity": fmt(movement.quantity),
                    "from_location_id": movement.from_location_id,
                    "from_status": movement.from_status,
                    "to_location_id": movement.to_location_id,
                    "to_status": movement.to_status,
                }
                for movement in result
            ],
        },
    )
    return result


# =========================================================================== balances (read)
def _visible(ctx: AuthContext, stmt: Any, column: Any, args: dict[str, Any]) -> Any:
    stmt = apply_customer_filter(stmt, column, ctx, READ)
    if args.get("customer_id") is not None:
        stmt = stmt.where(column == resolve_target_customer(ctx, READ, args["customer_id"]))
    return stmt


def list_balances(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    b = InventoryBalance
    stmt = _visible(ctx, sa.select(b), b.customer_id, args)
    filters = ("warehouse_id", "location_id", "product_id", "lot_id", "serial_id", "stock_status")
    for name in filters:
        if args.get(name) is not None:
            stmt = stmt.where(getattr(b, name) == args[name])
    if not args.get("include_zero"):
        stmt = stmt.where(b.quantity > 0)
    stmt = stmt.join(Product, Product.id == b.product_id).join(
        Location, Location.id == b.location_id
    )
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = (
            stmt.outerjoin(Lot, Lot.id == b.lot_id)
            .outerjoin(Serial, Serial.id == b.serial_id)
            .where(
                sa.or_(
                    Product.sku.ilike(pattern, escape="\\"),
                    Product.name.ilike(pattern, escape="\\"),
                    Location.full_code.ilike(pattern, escape="\\"),
                    Lot.lot_code.ilike(pattern, escape="\\"),
                    Serial.serial_number.ilike(pattern, escape="\\"),
                )
            )
        )
    stmt = stmt.order_by(Product.sku, Location.full_code, b.stock_status, b.id)
    return paginate(stmt, args["page"], args["page_size"])


def inventory_summary(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    """Stock per customer / product / warehouse. ``outbound_in_transit_quantity`` is what left the
    warehouse in a dispatch and is not delivered / returned yet (from the shipment items): it is
    reported next to the physical stock and never added to it."""
    from app.modules.shipments.models import Shipment, ShipmentItem

    b = InventoryBalance

    def total(condition: Any, value: Any = b.quantity) -> Any:
        return sa.func.coalesce(sa.func.sum(sa.case((condition, value), else_=0)), 0)

    stock_stmt = sa.select(
        b.customer_id.label("customer_id"),
        b.product_id.label("product_id"),
        b.warehouse_id.label("warehouse_id"),
        total(b.stock_status.in_(PHYSICAL_STATUSES)).label("physical_quantity"),
        total(b.stock_status == "AVAILABLE", b.quantity - b.reserved_quantity).label(
            "available_quantity"
        ),
        sa.func.coalesce(sa.func.sum(b.reserved_quantity), 0).label("reserved_quantity"),
        total(b.stock_status == "BLOCKED").label("blocked_quantity"),
        total(b.stock_status == "INSPECTION").label("inspection_quantity"),
        total(b.stock_status == "IN_TRANSIT").label("in_transit_quantity"),
    )
    stock_stmt = _visible(ctx, stock_stmt, b.customer_id, args)
    transit_stmt = (
        sa.select(
            ShipmentItem.customer_id.label("customer_id"),
            ShipmentItem.product_id.label("product_id"),
            Shipment.warehouse_id.label("warehouse_id"),
            sa.func.sum(ShipmentItem.quantity).label("outbound_in_transit_quantity"),
        )
        .join(Shipment, Shipment.id == ShipmentItem.shipment_id)
        .where(Shipment.status.in_(OUTBOUND_TRANSIT_STATUSES))
    )
    transit_stmt = _visible(ctx, transit_stmt, ShipmentItem.customer_id, args)
    if args.get("warehouse_id") is not None:
        stock_stmt = stock_stmt.where(b.warehouse_id == args["warehouse_id"])
        transit_stmt = transit_stmt.where(Shipment.warehouse_id == args["warehouse_id"])
    if args.get("product_id") is not None:
        stock_stmt = stock_stmt.where(b.product_id == args["product_id"])
        transit_stmt = transit_stmt.where(ShipmentItem.product_id == args["product_id"])
    stock = (
        stock_stmt.group_by(b.customer_id, b.product_id, b.warehouse_id)
        .having(sa.func.sum(b.quantity) > 0)
        .subquery("stock")
    )
    transit = transit_stmt.group_by(
        ShipmentItem.customer_id, ShipmentItem.product_id, Shipment.warehouse_id
    ).subquery("transit")
    keys = ("customer_id", "product_id", "warehouse_id")
    joined = stock.join(
        transit, sa.and_(*(stock.c[key] == transit.c[key] for key in keys)), full=True
    )

    def column(name: str) -> Any:
        return sa.func.coalesce(stock.c[name], 0)

    customer_id, product_id, warehouse_id = (
        sa.func.coalesce(stock.c[key], transit.c[key]) for key in keys
    )
    stmt = (
        sa.select(
            Customer.id.label("customer_id"),
            Customer.business_name.label("customer_name"),
            Product.id.label("product_id"),
            Product.sku.label("product_sku"),
            Product.name.label("product_name"),
            Product.unit_of_measure.label("unit_of_measure"),
            Warehouse.id.label("warehouse_id"),
            Warehouse.code.label("warehouse_code"),
            column("physical_quantity").label("physical_quantity"),
            column("available_quantity").label("available_quantity"),
            column("reserved_quantity").label("reserved_quantity"),
            column("blocked_quantity").label("blocked_quantity"),
            column("inspection_quantity").label("inspection_quantity"),
            column("in_transit_quantity").label("in_transit_quantity"),
            sa.func.coalesce(transit.c.outbound_in_transit_quantity, 0).label(
                "outbound_in_transit_quantity"
            ),
        )
        .select_from(joined)
        .join(Customer, Customer.id == customer_id)
        .join(Product, Product.id == product_id)
        .join(Warehouse, Warehouse.id == warehouse_id)
    )
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.where(
            sa.or_(
                Product.sku.ilike(pattern, escape="\\"),
                Product.name.ilike(pattern, escape="\\"),
            )
        )
    total_rows = int(
        db.session.scalar(sa.select(sa.func.count()).select_from(stmt.subquery())) or 0
    )
    page, page_size = args["page"], args["page_size"]
    rows = db.session.execute(
        stmt.order_by(Customer.business_name, Product.sku, Warehouse.code)
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).mappings()
    return {
        "items": [dict(row) for row in rows],
        "page": page,
        "page_size": page_size,
        "total": total_rows,
        "pages": -(-total_rows // page_size) if total_rows else 0,
    }


# =========================================================================== movements (read)
def _decorate_movements(movements: list[InventoryMovement]) -> list[InventoryMovement]:
    ids = [movement.id for movement in movements]
    reversed_by: dict[uuid.UUID, uuid.UUID] = {}
    if ids:
        rows = db.session.execute(
            sa.select(InventoryMovement.reverses_movement_id, InventoryMovement.id).where(
                InventoryMovement.reverses_movement_id.in_(ids)
            )
        ).all()
        reversed_by = dict(rows)  # type: ignore[arg-type]
    for movement in movements:
        movement.reversed_by_movement_id = reversed_by.get(movement.id)
    return movements


def list_movements(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    m = InventoryMovement
    stmt = _visible(ctx, sa.select(m), m.customer_id, args)
    for name in ("product_id", "lot_id", "serial_id", "movement_type", "reference_type"):
        if args.get(name) is not None:
            stmt = stmt.where(getattr(m, name) == args[name])
    if args.get("reference_id") is not None:
        stmt = stmt.where(m.reference_id == str(args["reference_id"]))
    if args.get("location_id") is not None:
        location_id = args["location_id"]
        stmt = stmt.where(
            sa.or_(m.from_location_id == location_id, m.to_location_id == location_id)
        )
    if args.get("warehouse_id") is not None:
        in_warehouse = sa.select(Location.id).where(Location.warehouse_id == args["warehouse_id"])
        stmt = stmt.where(
            sa.or_(m.from_location_id.in_(in_warehouse), m.to_location_id.in_(in_warehouse))
        )
    if args.get("date_from") is not None:
        stmt = stmt.where(m.created_at >= _start_of_day(args["date_from"]))
    if args.get("date_to") is not None:
        stmt = stmt.where(m.created_at < _start_of_day(args["date_to"]) + timedelta(days=1))
    stmt = stmt.order_by(
        m.created_at.desc(), sa.func.length(m.number).desc(), m.number.desc(), m.id
    )
    page = paginate(stmt, args["page"], args["page_size"])
    _decorate_movements(page["items"])
    return page


def _start_of_day(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def get_movement(ctx: AuthContext, movement_id: uuid.UUID) -> InventoryMovement:
    movement = db.session.get(InventoryMovement, movement_id)
    if movement is None or not ctx.can_access(READ, movement.customer_id):
        raise NotFoundError(MOVEMENT_NOT_FOUND)
    return _decorate_movements([movement])[0]


# =========================================================================== operations
def relocate(ctx: AuthContext, data: dict[str, Any]) -> list[InventoryMovement]:
    quantity = data["quantity"]
    status = data.get("stock_status") or "AVAILABLE"
    if status == "IN_TRANSIT":
        raise _status_field_error(
            "stock_status", "La mercadería en tránsito se recibe con la transferencia."
        )
    op = _prepare_operation(ctx, MOVE, data, quantity)
    if data["to_location_id"] == op.location.id:
        raise _status_field_error(
            "to_location_id", "La ubicación destino debe ser distinta de la de origen."
        )
    destination = warehouses.get_location_reference(data["to_location_id"], "to_location_id")
    if destination.warehouse_id != op.location.warehouse_id:
        raise _status_field_error(
            "to_location_id",
            "La ubicación destino es de otro depósito: use una transferencia.",
            "location_warehouse_mismatch",
        )
    destination = _validate_ingress(
        destination,
        op.product.customer_id,
        [(op.product, quantity)],
        warehouse_id=op.location.warehouse_id,
        field_name="to_location_id",
    )
    move = _move(
        op,
        "RELOCATION",
        quantity,
        source=_op_key(op, op.location, status),
        target=_op_key(op, destination, status),
        reason=data.get("reason"),
    )
    movements = post_moves(ctx.user_id, [move])
    return _commit_and_record(ctx, EVENT_RELOCATED, movements)


def change_status(ctx: AuthContext, data: dict[str, Any]) -> list[InventoryMovement]:
    pair = (data["from_status"], data["to_status"])
    if pair not in STATUS_TRANSITIONS:
        allowed = ", ".join(f"{a}→{b}" for a, b in sorted(STATUS_TRANSITIONS))
        raise _status_field_error(
            "to_status",
            f"Cambio de estado no permitido. Admitidos: {allowed}.",
            "invalid_status_transition",
        )
    quantity = data["quantity"]
    op = _prepare_operation(ctx, MOVE, data, quantity)
    move = _move(
        op,
        "STATUS_CHANGE",
        quantity,
        source=_op_key(op, op.location, pair[0]),
        target=_op_key(op, op.location, pair[1]),
        reason=data["reason"],
    )
    movements = post_moves(ctx.user_id, [move])
    return _commit_and_record(ctx, EVENT_STATUS_CHANGED, movements)


def issue(ctx: AuthContext, data: dict[str, Any]) -> list[InventoryMovement]:
    quantity = data["quantity"]
    status = data.get("stock_status") or "AVAILABLE"
    if status == "IN_TRANSIT":
        raise _status_field_error("stock_status", "No se egresa mercadería en tránsito.")
    op = _prepare_operation(ctx, MOVE, data, quantity)
    warehouses.check_outbound([(op.location.id, "location_id")])
    move = _move(
        op, "ISSUE", quantity, source=_op_key(op, op.location, status), reason=data["reason"]
    )
    movements = post_moves(ctx.user_id, [move])
    return _commit_and_record(ctx, EVENT_ISSUED, movements)


def adjust(ctx: AuthContext, data: dict[str, Any]) -> list[InventoryMovement]:
    delta = data["quantity_delta"]
    status = data.get("stock_status") or "AVAILABLE"
    op = _prepare_operation(
        ctx, ADJUST, data, delta, require_active=delta > 0, quantity_field="quantity_delta"
    )
    quantity = abs(delta)
    key = _op_key(op, op.location, status)
    if delta > 0:
        _validate_ingress(
            op.location,
            op.product.customer_id,
            [(op.product, quantity)],
            warehouse_id=op.location.warehouse_id,
            field_name="location_id",
        )
        move = _move(op, "ADJUSTMENT", quantity, target=key, reason=data["reason"])
    else:
        move = _move(op, "ADJUSTMENT", quantity, source=key, reason=data["reason"])
    movements = post_moves(ctx.user_id, [move])
    return _commit_and_record(
        ctx, EVENT_ADJUSTED, movements, {"quantity_delta": fmt(delta), "reason": data["reason"]}
    )


def reverse_movement(
    ctx: AuthContext, movement_id: uuid.UUID, data: dict[str, Any]
) -> InventoryMovement:
    require_internal(ctx, "Solo los usuarios internos registran operaciones de inventario.")
    original = db.session.get(InventoryMovement, movement_id)
    if original is None or not ctx.can_access(READ, original.customer_id):
        raise NotFoundError(MOVEMENT_NOT_FOUND)
    _scope_permission_error(ctx, MOVE, original.customer_id)
    if original.movement_type == "ADJUSTMENT" and not ctx.can_access(ADJUST, original.customer_id):
        raise ForbiddenError(
            "Revertir un ajuste requiere el permiso de ajustes.",
            details={"required_permissions": [MOVE, ADJUST]},
        )
    if original.movement_type in NOT_REVERSIBLE_TYPES:
        raise ConflictError(
            "Este tipo de movimiento no se revierte (recepciones y transferencias se corrigen con "
            "ajustes; los de envíos con la devolución del envío; una reversión no se revierte).",
            code="movement_not_reversible",
        )
    # Serializes concurrent reversals of the same movement (the row itself is never updated).
    original = db.session.scalar(
        sa.select(InventoryMovement)
        .where(InventoryMovement.id == movement_id)
        .with_for_update(key_share=True)
    )
    already = db.session.scalar(
        sa.select(InventoryMovement.id).where(InventoryMovement.reverses_movement_id == movement_id)
    )
    if already is not None:
        raise ConflictError(
            ALREADY_REVERSED,
            code="movement_already_reversed",
            details={"reversed_by_movement_id": str(already)},
        )

    def side(location_id: uuid.UUID | None, status: str | None) -> StockKey | None:
        if location_id is None or status is None:
            return None
        location = db.session.get(Location, location_id)
        return stock_key(
            original.customer_id,
            original.product_id,
            location,
            original.lot_id,
            original.serial_id,
            status,
        )

    target = side(original.from_location_id, original.from_status)
    source = side(original.to_location_id, original.to_status)
    if target is not None:
        # The goods go back to the original location: same ingress rules as any other ingress.
        # Within the same location (status change) nothing physically enters: no capacity.
        location = db.session.get(Location, target.location_id)
        same_location = source is not None and source.location_id == target.location_id
        product = db.session.get(Product, original.product_id)
        _validate_ingress(
            location,
            original.customer_id,
            [] if same_location else [(product, original.quantity)],
            warehouse_id=location.warehouse_id,
            field_name="from_location_id",
        )
    move = StockMove(
        movement_type="REVERSAL",
        customer_id=original.customer_id,
        product_id=original.product_id,
        lot_id=original.lot_id,
        serial_id=original.serial_id,
        quantity=original.quantity,
        source=source,
        target=target,
        reason=data["reason"],
        reference_type=original.reference_type,
        reference_id=original.reference_id,
        reference_number=original.reference_number,
        reverses_movement_id=original.id,
    )
    movements = post_moves(ctx.user_id, [move])
    return _commit_and_record(
        ctx,
        EVENT_REVERSED,
        movements,
        {"reversed_movement_id": original.id, "reversed_number": original.number},
    )[0]


# =========================================================================== transfers
def list_transfers(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    t = InventoryTransfer
    stmt = _visible(ctx, sa.select(t), t.customer_id, args)
    if args.get("warehouse_id") is not None:
        stmt = stmt.where(
            sa.or_(
                t.from_warehouse_id == args["warehouse_id"],
                t.to_warehouse_id == args["warehouse_id"],
            )
        )
    if args.get("status"):
        stmt = stmt.where(t.status == args["status"])
    stmt = stmt.order_by(t.dispatched_at.desc(), sa.func.length(t.number).desc(), t.number.desc())
    return paginate(stmt, args["page"], args["page_size"])


def get_transfer(ctx: AuthContext, transfer_id: uuid.UUID) -> InventoryTransfer:
    transfer = db.session.get(InventoryTransfer, transfer_id)
    if transfer is None or not ctx.can_access(READ, transfer.customer_id):
        raise NotFoundError(TRANSFER_NOT_FOUND)
    return transfer


def _lock_transfer(ctx: AuthContext, transfer_id: uuid.UUID) -> InventoryTransfer:
    require_internal(ctx, "Solo los usuarios internos registran operaciones de inventario.")
    get_transfer(ctx, transfer_id)
    transfer = db.session.scalar(
        sa.select(InventoryTransfer)
        .where(InventoryTransfer.id == transfer_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    _scope_permission_error(ctx, MOVE, transfer.customer_id)
    if transfer.status != "IN_TRANSIT":
        raise ConflictError(
            "La transferencia ya no está en tránsito.", code="transfer_not_in_transit"
        )
    return transfer


def _transfer_moves(
    transfer: InventoryTransfer,
    movement_type: str,
    source_of: Any,
    target_of: Any,
    reason: str | None,
) -> list[StockMove]:
    return [
        StockMove(
            movement_type=movement_type,
            customer_id=transfer.customer_id,
            product_id=line.product_id,
            lot_id=line.lot_id,
            serial_id=line.serial_id,
            quantity=line.quantity,
            source=source_of(line),
            target=target_of(line),
            reason=reason,
            reference_type="transfer",
            reference_id=str(transfer.id),
            reference_number=transfer.number,
        )
        for line in transfer.lines
    ]


def _line_key(
    transfer: InventoryTransfer, line: InventoryTransferLine, location: Location, status: str
) -> StockKey:
    return stock_key(
        transfer.customer_id, line.product_id, location, line.lot_id, line.serial_id, status
    )


def create_transfer(ctx: AuthContext, data: dict[str, Any]) -> InventoryTransfer:
    require_internal(ctx, "Solo los usuarios internos registran operaciones de inventario.")
    customer_id = data.get("customer_id")
    if customer_id is not None:
        customer_id = resolve_target_customer(ctx, MOVE, customer_id)
    resolved = []
    from_warehouse_id: uuid.UUID | None = None
    for index, line in enumerate(data["lines"]):
        prefix = f"lines.{index}."
        product = resolve_operation_product(
            ctx, MOVE, line["product_id"], customer_id, field_name=f"{prefix}product_id"
        )
        if customer_id is None:
            customer_id = product.customer_id
        elif product.customer_id != customer_id:
            message = "Todos los productos deben ser del mismo cliente."
            raise ValidationError(message, details=field_error(f"{prefix}product_id", message))
        lot, serial = resolve_tracking(
            product, line.get("lot_id"), line.get("serial_id"), prefix=prefix
        )
        check_quantity(product, line["quantity"], f"{prefix}quantity")
        _check_serial_quantity(product, line["quantity"], f"{prefix}quantity")
        origin = warehouses.get_location_reference(
            line["from_location_id"], f"{prefix}from_location_id"
        )
        if from_warehouse_id is None:
            from_warehouse_id = origin.warehouse_id
        elif origin.warehouse_id != from_warehouse_id:
            message = "Todas las ubicaciones de origen deben ser del mismo depósito."
            raise ValidationError(
                message, details=field_error(f"{prefix}from_location_id", message)
            )
        resolved.append((product, lot, serial, origin, line["quantity"]))
    assert customer_id is not None and from_warehouse_id is not None  # noqa: S101 - lines >= 1

    destination = warehouses.get_location_reference(data["to_location_id"], "to_location_id")
    if destination.warehouse_id == from_warehouse_id:
        message = (
            "El destino debe estar en otro depósito: dentro del mismo use un cambio de ubicación."
        )
        raise ValidationError(
            message, code="same_warehouse", details=field_error("to_location_id", message)
        )
    # Origins (outbound, share) and destination (ingress) locked in one stable order.
    warehouses.lock_locations_mixed(
        (origin.id for _p, _l, _s, origin, _q in resolved), [destination.id]
    )
    warehouses.check_outbound(
        (origin.id, f"lines.{index}.from_location_id")
        for index, (_p, _l, _s, origin, _q) in enumerate(resolved)
    )
    # Capacity is checked when the goods arrive (in transit does not occupy the location).
    destination = _validate_ingress(
        destination,
        customer_id,
        [],
        warehouse_id=destination.warehouse_id,
        field_name="to_location_id",
    )

    transfer = InventoryTransfer(
        id=uuid.uuid4(),
        customer_id=customer_id,
        from_warehouse_id=from_warehouse_id,
        to_warehouse_id=destination.warehouse_id,
        to_location_id=destination.id,
        status="IN_TRANSIT",
        notes=data.get("notes"),
        dispatched_by_id=ctx.user_id,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(transfer)
    db.session.flush()
    transfer_id, number = transfer.id, transfer.number
    moves = []
    for product, lot, serial, origin, quantity in resolved:
        lot_id = lot.id if lot else None
        serial_id = serial.id if serial else None
        db.session.add(
            InventoryTransferLine(
                id=uuid.uuid4(),
                transfer_id=transfer_id,
                customer_id=customer_id,
                product_id=product.id,
                lot_id=lot_id,
                serial_id=serial_id,
                from_location_id=origin.id,
                quantity=quantity,
                created_at=sa.func.clock_timestamp(),  # keeps the request order
            )
        )
        moves.append(
            StockMove(
                movement_type="TRANSFER_OUT",
                customer_id=customer_id,
                product_id=product.id,
                lot_id=lot_id,
                serial_id=serial_id,
                quantity=quantity,
                source=stock_key(customer_id, product.id, origin, lot_id, serial_id, "AVAILABLE"),
                target=stock_key(
                    customer_id, product.id, destination, lot_id, serial_id, "IN_TRANSIT"
                ),
                reason=data.get("notes"),
                reference_type="transfer",
                reference_id=str(transfer_id),
                reference_number=number,
            )
        )
    db.session.flush()
    movements = post_moves(ctx.user_id, moves)
    _commit_and_record(
        ctx, EVENT_TRANSFER_DISPATCHED, movements, {"transfer_id": transfer_id, "number": number}
    )
    return get_transfer(ctx, transfer_id)


def receive_transfer(
    ctx: AuthContext, transfer_id: uuid.UUID, data: dict[str, Any]
) -> InventoryTransfer:
    transfer = _lock_transfer(ctx, transfer_id)
    location_id = data.get("location_id") or transfer.to_location_id
    location = warehouses.get_location_reference(location_id, "location_id")
    if location.warehouse_id != transfer.to_warehouse_id:
        message = "La ubicación debe ser del depósito destino."
        raise ValidationError(
            message, code="location_warehouse_mismatch", details=field_error("location_id", message)
        )
    in_transit_at = db.session.get(Location, transfer.to_location_id)
    incoming = [(line.product, line.quantity) for line in transfer.lines]
    location = _validate_ingress(
        location,
        transfer.customer_id,
        incoming,
        warehouse_id=transfer.to_warehouse_id,
        field_name="location_id",
    )
    moves = _transfer_moves(
        transfer,
        "TRANSFER_IN",
        lambda line: _line_key(transfer, line, in_transit_at, "IN_TRANSIT"),
        lambda line: _line_key(transfer, line, location, "AVAILABLE"),
        None,
    )
    movements = post_moves(ctx.user_id, moves)
    transfer.status = "RECEIVED"
    transfer.received_at = sa.func.now()
    transfer.received_by_id = ctx.user_id
    transfer.received_location_id = location.id
    transfer.updated_by_id = ctx.user_id
    db.session.flush()
    _commit_and_record(
        ctx,
        EVENT_TRANSFER_RECEIVED,
        movements,
        {"transfer_id": transfer_id, "number": transfer.number, "location_id": location.id},
    )
    return get_transfer(ctx, transfer_id)


def cancel_transfer(
    ctx: AuthContext, transfer_id: uuid.UUID, data: dict[str, Any]
) -> InventoryTransfer:
    transfer = _lock_transfer(ctx, transfer_id)
    in_transit_at = db.session.get(Location, transfer.to_location_id)
    # The goods go back to their origin locations: same ingress rules as any other ingress. If
    # the origin no longer admits them (409), the transfer stays IN_TRANSIT.
    origins = warehouses.validate_ingress(
        [
            warehouses.Ingress(
                line.from_location,
                [(line.product, line.quantity)],
                f"lines.{index}.from_location_id",
            )
            for index, line in enumerate(transfer.lines)
        ],
        customer_id=transfer.customer_id,
        warehouse_id=transfer.from_warehouse_id,
    )
    moves = _transfer_moves(
        transfer,
        "TRANSFER_IN",
        lambda line: _line_key(transfer, line, in_transit_at, "IN_TRANSIT"),
        lambda line: _line_key(transfer, line, origins[line.from_location_id], "AVAILABLE"),
        data["reason"],
    )
    movements = post_moves(ctx.user_id, moves)
    transfer.status = "CANCELLED"
    transfer.cancelled_at = sa.func.now()
    transfer.cancelled_reason = data["reason"]
    transfer.updated_by_id = ctx.user_id
    db.session.flush()
    _commit_and_record(
        ctx,
        EVENT_TRANSFER_CANCELLED,
        movements,
        {"transfer_id": transfer_id, "number": transfer.number, "reason": data["reason"]},
    )
    return get_transfer(ctx, transfer_id)


# =========================================================================== reservations
def _decorate_reservations(
    reservations: list[InventoryReservation],
) -> list[InventoryReservation]:
    """``order_id`` / ``order_number`` of the reservations that belong to an order line."""
    from app.modules.orders.models import Order, OrderLine

    line_ids: dict[uuid.UUID, list[InventoryReservation]] = defaultdict(list)
    for reservation in reservations:
        reservation.order_id = None
        reservation.order_number = None
        if reservation.reference_type == ORDER_LINE_REFERENCE:
            try:
                line_ids[uuid.UUID(reservation.reference_id)].append(reservation)
            except ValueError:
                continue
    if line_ids:
        rows = db.session.execute(
            sa.select(OrderLine.id, Order.id, Order.number)
            .join(Order, Order.id == OrderLine.order_id)
            .where(OrderLine.id.in_(list(line_ids)))
        ).all()
        for line_id, order_id, number in rows:
            for reservation in line_ids[line_id]:
                reservation.order_id = order_id
                reservation.order_number = number
    return reservations


def list_reservations(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    r = InventoryReservation
    stmt = _visible(ctx, sa.select(r), r.customer_id, args)
    for name in ("warehouse_id", "product_id", "status", "reference_type", "reference_id"):
        if args.get(name) is not None:
            stmt = stmt.where(getattr(r, name) == args[name])
    stmt = stmt.order_by(r.created_at.desc(), sa.func.length(r.number).desc(), r.number.desc())
    page = paginate(stmt, args["page"], args["page_size"])
    _decorate_reservations(page["items"])
    return page


def get_reservation(ctx: AuthContext, reservation_id: uuid.UUID) -> InventoryReservation:
    reservation = db.session.get(InventoryReservation, reservation_id)
    if reservation is None or not ctx.can_access(READ, reservation.customer_id):
        raise NotFoundError(RESERVATION_NOT_FOUND)
    return _decorate_reservations([reservation])[0]


def _today() -> date:
    return datetime.now(UTC).date()


def create_reservation(ctx: AuthContext, data: dict[str, Any]) -> InventoryReservation:
    require_internal(ctx, "Solo los usuarios internos registran reservas.")
    customer_id = data.get("customer_id")
    if customer_id is not None:
        customer_id = resolve_target_customer(ctx, RESERVE, customer_id)
    product = resolve_operation_product(
        ctx, RESERVE, data["product_id"], customer_id, require_active=True
    )
    quantity = data["quantity"]
    check_quantity(product, quantity, "quantity")
    warehouse = db.session.get(Warehouse, data["warehouse_id"])
    if warehouse is None:
        message = "El depósito no existe."
        raise ValidationError(message, details=field_error("warehouse_id", message))
    lot_id = data.get("lot_id")
    if lot_id is not None:
        if product.tracking_type != "LOT":
            message = "El producto no se controla por lote."
            raise ValidationError(message, details=field_error("lot_id", message))
        lot = db.session.get(Lot, lot_id)
        if lot is None or lot.product_id != product.id:
            message = "El lote no corresponde al producto."
            raise ConflictError(
                message, code="lot_mismatch", details=field_error("lot_id", message)
            )

    reference_type, reference_id = data["reference_type"], data["reference_id"]
    if reference_type in MANAGED_REFERENCE_TYPES:
        message = "Ese tipo de referencia lo gestionan los pedidos: no se reserva manualmente."
        raise ValidationError(message, details=field_error("reference_type", message))
    duplicate = db.session.scalar(
        sa.select(InventoryReservation.id).where(
            InventoryReservation.status == "ACTIVE",
            InventoryReservation.reference_type == reference_type,
            InventoryReservation.reference_id == reference_id,
            InventoryReservation.product_id == product.id,
            InventoryReservation.warehouse_id == warehouse.id,
        )
    )
    if duplicate is not None:
        raise ConflictError(
            RESERVATION_EXISTS,
            code="reservation_already_exists",
            details=field_error("reference_id", RESERVATION_EXISTS),
        )
    reservation = InventoryReservation(
        id=uuid.uuid4(),
        customer_id=product.customer_id,
        product_id=product.id,
        warehouse_id=warehouse.id,
        lot_id=lot_id,
        quantity=quantity,
        status="ACTIVE",
        reference_type=reference_type,
        reference_id=reference_id,
        notes=data.get("notes"),
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(reservation)
    # Insert first: a concurrent duplicate waits on the unique index and fails with 409.
    db.session.flush()

    candidates, blocked_total = _lock_fefo_candidates(
        product.customer_id, product.id, warehouse.id, lot_id
    )
    free_total = sum((bal.quantity - bal.reserved_quantity for bal in candidates), ZERO)
    if free_total < quantity:
        raise ConflictError(
            INSUFFICIENT,
            code="insufficient_stock",
            details={
                **field_error("quantity", INSUFFICIENT),
                "available": fmt(free_total),
                "requested": fmt(quantity),
                "outbound_blocked": fmt(blocked_total),
            },
        )
    _allocate_fefo(reservation, candidates, quantity)
    db.session.flush()
    reservation_id, number = reservation.id, reservation.number
    db.session.commit()
    EventStore.record(
        EVENT_RESERVATION_CREATED,
        actor_user_id=ctx.user_id,
        customer_id=product.customer_id,
        payload={
            "reservation_id": reservation_id,
            "number": number,
            "product_id": product.id,
            "warehouse_id": warehouse.id,
            "quantity": fmt(quantity),
            "reference_type": reference_type,
            "reference_id": reference_id,
        },
    )
    return get_reservation(ctx, reservation_id)


def _lock_active_reservation(ctx: AuthContext, reservation_id: uuid.UUID) -> InventoryReservation:
    require_internal(ctx, "Solo los usuarios internos registran reservas.")
    get_reservation(ctx, reservation_id)
    reservation = db.session.scalar(
        sa.select(InventoryReservation)
        .where(InventoryReservation.id == reservation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    _scope_permission_error(ctx, RESERVE, reservation.customer_id)
    if reservation.status != "ACTIVE":
        raise ConflictError("La reserva no está activa.", code="reservation_not_active")
    if reservation.reference_type in MANAGED_REFERENCE_TYPES:
        raise ConflictError(
            "La reserva pertenece a un pedido: se libera o consume desde el pedido.",
            code="reservation_managed_by_order",
        )
    return reservation


def release_reservation(
    ctx: AuthContext, reservation_id: uuid.UUID, data: dict[str, Any]
) -> InventoryReservation:
    reservation = _lock_active_reservation(ctx, reservation_id)
    release_reservation_records(reservation, ctx.user_id, data.get("reason"))
    number, customer_id = reservation.number, reservation.customer_id
    db.session.commit()
    EventStore.record(
        EVENT_RESERVATION_RELEASED,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload={"reservation_id": reservation_id, "number": number, "reason": data.get("reason")},
    )
    return get_reservation(ctx, reservation_id)


def consume_reservation(
    ctx: AuthContext, reservation_id: uuid.UUID, data: dict[str, Any]
) -> InventoryReservation:
    reservation = _lock_active_reservation(ctx, reservation_id)
    # Consuming is an outbound operation: no allocation may sit in an outbound-blocked location.
    warehouses.check_outbound(
        (allocation.location_id, None) for allocation in reservation.allocations
    )
    moves = []
    for allocation in reservation.allocations:
        balance = db.session.get(InventoryBalance, allocation.balance_id)
        moves.append(
            StockMove(
                movement_type="ISSUE",
                customer_id=reservation.customer_id,
                product_id=reservation.product_id,
                lot_id=balance.lot_id,
                serial_id=balance.serial_id,
                quantity=allocation.quantity,
                source=key_of_balance(balance),
                reason=data.get("reason"),
                reference_type="reservation",
                reference_id=str(reservation.id),
                reference_number=reservation.number,
                consume_reserved=allocation.quantity,
            )
        )
    movements = post_moves(ctx.user_id, moves)
    reservation.status = "CONSUMED"
    reservation.consumed_at = sa.func.now()
    reservation.updated_by_id = ctx.user_id
    db.session.flush()
    _commit_and_record(
        ctx,
        EVENT_RESERVATION_CONSUMED,
        movements,
        {"reservation_id": reservation_id, "number": reservation.number},
    )
    return get_reservation(ctx, reservation_id)


# =========================================================================== reservation engine
# Shared by manual reservations (Etapa 4) and order reservations (Etapa 5, ``order_line``).
ORDER_LINE_REFERENCE = "order_line"
# Reservations of these reference types are owned by their document: the generic endpoints do not
# create, release or consume them.
MANAGED_REFERENCE_TYPES = (ORDER_LINE_REFERENCE,)
# Order reservations never take stock sitting in a dispatch staging area: what is there was
# already picked (it stays reserved for its order) or is waiting to be put away.
ORDER_EXCLUDED_PURPOSES = ("DISPATCH",)


def lot_is_eligible(lot: Lot | None, today: date) -> bool:
    """Stock of a lot can be reserved only while the lot is ACTIVE and not expired."""
    if lot is None:
        return True
    return lot.status == "ACTIVE" and (lot.expires_on is None or lot.expires_on >= today)


def _fefo_order(balance: InventoryBalance) -> tuple[Any, ...]:
    return (
        balance.lot.expires_on if balance.lot and balance.lot.expires_on else date.max,
        balance.created_at,
        str(balance.id),
    )


def _free_condition(
    customer_id: uuid.UUID, product_id: uuid.UUID, warehouse_id: uuid.UUID, lot_id: uuid.UUID | None
) -> Any:
    b = InventoryBalance
    condition = sa.and_(
        b.customer_id == customer_id,
        b.product_id == product_id,
        b.warehouse_id == warehouse_id,
        b.stock_status == "AVAILABLE",
        b.quantity > b.reserved_quantity,
    )
    if lot_id is not None:
        condition = sa.and_(condition, b.lot_id == lot_id)
    return condition


def _lock_fefo_candidates(
    customer_id: uuid.UUID,
    product_id: uuid.UUID,
    warehouse_id: uuid.UUID,
    lot_id: uuid.UUID | None,
    *,
    excluded_purposes: tuple[str, ...] = (),
) -> tuple[list[InventoryBalance], Decimal]:
    """Lock and return the AVAILABLE balances with free stock that can be reserved, in FEFO order,
    and the free quantity skipped because its location is blocked for outbound.

    Locks: the candidate locations ``FOR SHARE`` (stable order) and then the balances ``FOR
    UPDATE`` ordered by id, so the ``outbound_blocked`` flag cannot change until commit and two
    reservations never take the same free stock. Lots must be ACTIVE and not expired."""
    b = InventoryBalance
    condition = _free_condition(customer_id, product_id, warehouse_id, lot_id)
    if excluded_purposes:
        condition = sa.and_(
            condition,
            b.location_id.not_in(
                sa.select(Location.id).where(Location.special_purpose.in_(excluded_purposes))
            ),
        )
    locations = warehouses.lock_outbound_locations(
        db.session.scalars(sa.select(b.location_id).where(condition).distinct())
    )
    candidates = list(
        db.session.scalars(
            sa.select(b)
            .where(condition)
            .order_by(b.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    # Rows that appeared in other locations meanwhile: lock those locations too.
    missing = {bal.location_id for bal in candidates} - set(locations)
    if missing:
        locations.update(warehouses.lock_outbound_locations(missing))
    today = _today()
    candidates = [bal for bal in candidates if lot_is_eligible(bal.lot, today)]
    blocked_total = sum(
        (
            bal.quantity - bal.reserved_quantity
            for bal in candidates
            if locations[bal.location_id].outbound_blocked
        ),
        ZERO,
    )
    candidates = [
        bal
        for bal in candidates
        if not locations[bal.location_id].outbound_blocked
        and locations[bal.location_id].special_purpose not in excluded_purposes
    ]
    candidates.sort(key=_fefo_order)
    return candidates, blocked_total


def _allocate_fefo(
    reservation: InventoryReservation, candidates: list[InventoryBalance], quantity: Decimal
) -> Decimal:
    """Reserve up to ``quantity`` on the (locked, FEFO-ordered) candidates. An allocation of the
    reservation on the same balance is extended (one allocation per balance). Returns the reserved
    quantity (the caller sets ``reservation.quantity``)."""
    existing = {allocation.balance_id: allocation for allocation in reservation.allocations}
    remaining = quantity
    for balance in candidates:
        if remaining <= 0:
            break
        take = min(balance.quantity - balance.reserved_quantity, remaining)
        if take <= 0:
            continue
        balance.reserved_quantity = balance.reserved_quantity + take
        allocation = existing.get(balance.id)
        if allocation is not None:
            allocation.quantity = allocation.quantity + take
        else:
            allocation = InventoryReservationAllocation(
                id=uuid.uuid4(),
                reservation_id=reservation.id,
                customer_id=reservation.customer_id,
                balance_id=balance.id,
                location_id=balance.location_id,
                lot_id=balance.lot_id,
                serial_id=balance.serial_id,
                quantity=take,
                created_at=sa.func.clock_timestamp(),  # keeps the FEFO order
            )
            db.session.add(allocation)
            existing[balance.id] = allocation
        remaining -= take
    db.session.flush()
    # Allocations were added to the session, not to the collection: reload it on next access.
    db.session.expire(reservation, ["allocations"])
    return quantity - remaining


def reserve_up_to(
    user_id: uuid.UUID,
    *,
    customer_id: uuid.UUID,
    product_id: uuid.UUID,
    warehouse_id: uuid.UUID,
    lot_id: uuid.UUID | None,
    quantity: Decimal,
    reference_type: str,
    reference_id: str,
    reservation: InventoryReservation | None = None,
    notes: str | None = None,
) -> tuple[InventoryReservation | None, Decimal]:
    """Reserve **as much as possible** up to ``quantity`` (partial reservations allowed, unlike
    ``create_reservation``). With ``reservation`` (ACTIVE, locked ``FOR UPDATE`` by the caller)
    the same reservation is extended; otherwise a new ACTIVE one is inserted only if something
    can be reserved. Same FEFO rules and lock order as ``create_reservation`` (locations FOR
    SHARE, then balances FOR UPDATE); stock in outbound-blocked locations, expired / non-active
    lots and dispatch staging areas is skipped. The caller owns the transaction.

    Returns ``(reservation or None, reserved quantity)``."""
    if quantity <= 0:
        return reservation, ZERO
    if reservation is not None and reservation.status != "ACTIVE":
        raise ConflictError("La reserva no está activa.", code="reservation_not_active")
    candidates, _ = _lock_fefo_candidates(
        customer_id,
        product_id,
        warehouse_id,
        lot_id,
        excluded_purposes=ORDER_EXCLUDED_PURPOSES,
    )
    free_total = sum((bal.quantity - bal.reserved_quantity for bal in candidates), ZERO)
    take = min(free_total, quantity)
    if take <= 0:
        return reservation, ZERO
    if reservation is None:
        reservation = InventoryReservation(
            id=uuid.uuid4(),
            customer_id=customer_id,
            product_id=product_id,
            warehouse_id=warehouse_id,
            lot_id=lot_id,
            quantity=take,
            status="ACTIVE",
            reference_type=reference_type,
            reference_id=reference_id,
            notes=notes,
            created_by_id=user_id,
            updated_by_id=user_id,
        )
        db.session.add(reservation)
        db.session.flush()
    else:
        reservation.quantity = reservation.quantity + take
        reservation.updated_by_id = user_id
    reserved = _allocate_fefo(reservation, candidates, take)
    return reservation, reserved


def _lock_balances_by_id(ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, InventoryBalance]:
    ordered = sorted(set(ids), key=str)
    if not ordered:
        return {}
    return {
        balance.id: balance
        for balance in db.session.scalars(
            sa.select(InventoryBalance)
            .where(InventoryBalance.id.in_(ordered))
            .order_by(InventoryBalance.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }


def release_reservation_records(
    reservation: InventoryReservation, user_id: uuid.UUID, reason: str | None
) -> None:
    """Release an ACTIVE reservation (locked by the caller): every allocation gives its quantity
    back to its balance (locked FOR UPDATE ordered by id). The caller owns the transaction."""
    balances = _lock_balances_by_id(a.balance_id for a in reservation.allocations)
    for allocation in reservation.allocations:
        balance = balances[allocation.balance_id]
        balance.reserved_quantity = balance.reserved_quantity - allocation.quantity
    reservation.status = "RELEASED"
    reservation.released_at = sa.func.now()
    reservation.release_reason = reason
    reservation.updated_by_id = user_id
    db.session.flush()


def settle_pick(
    user_id: uuid.UUID,
    *,
    reservation: InventoryReservation,
    allocation: InventoryReservationAllocation,
    picked: Decimal,
    short: Decimal,
    staging: Location,
    short_reason: str | None,
    reference_type: str,
    reference_id: str,
    reference_number: str,
) -> list[InventoryMovement]:
    """Settle a picking line on one reservation allocation (all locked by the caller; the staging
    location already validated as an ingress and the origin checked for outbound).

    - ``picked``: RELOCATION from the allocation balance to ``staging`` (AVAILABLE) **with its
      reservation**: reserved is consumed at the origin and added at the destination, and the
      quantity moves to the reservation allocation on the destination balance (merged if any).
    - ``short``: released from the reservation and moved AVAILABLE -> BLOCKED at the origin
      (STATUS_CHANGE) so it is not reserved again until reviewed.

    Movements and balances in the caller's transaction. The reservation becomes RELEASED if
    nothing is left in it. Returns the movements."""
    if picked < 0 or short < 0 or picked + short <= 0 or picked + short > allocation.quantity:
        raise ConflictError(
            "La asignación de la reserva cambió: vuelva a cargar la preparación.",
            code="concurrency_conflict",
        )
    if picked > 0 and staging.id == allocation.location_id:
        raise ConflictError(
            "La mercadería ya está en la ubicación de despacho.", code="picking_mismatch"
        )
    # Key columns never change: read without lock, ``post_moves`` locks every balance by id.
    source_balance = db.session.get(InventoryBalance, allocation.balance_id)
    source = key_of_balance(source_balance)
    common = {
        "customer_id": reservation.customer_id,
        "product_id": reservation.product_id,
        "lot_id": source_balance.lot_id,
        "serial_id": source_balance.serial_id,
        "reference_type": reference_type,
        "reference_id": reference_id,
        "reference_number": reference_number,
    }
    target: StockKey | None = None
    moves = []
    if picked > 0:
        target = StockKey(
            customer_id=source.customer_id,
            product_id=source.product_id,
            location_id=staging.id,
            lot_id=source.lot_id,
            serial_id=source.serial_id,
            stock_status="AVAILABLE",
            warehouse_id=staging.warehouse_id,
        )
        moves.append(
            StockMove(
                movement_type="RELOCATION",
                quantity=picked,
                source=source,
                target=target,
                reason="Preparación de pedido",
                consume_reserved=picked,
                **common,
            )
        )
    if short > 0:
        moves.append(
            StockMove(
                movement_type="STATUS_CHANGE",
                quantity=short,
                source=source,
                target=dataclass_replace(source, stock_status="BLOCKED"),
                reason=short_reason,
                consume_reserved=short,
                **common,
            )
        )
    movements = post_moves(user_id, moves)

    allocation.quantity = allocation.quantity - picked - short
    if allocation.quantity <= 0:
        db.session.delete(allocation)
    if target is not None:
        destination = lock_balances([target])[target]
        destination.reserved_quantity = destination.reserved_quantity + picked
        merged = db.session.scalar(
            sa.select(InventoryReservationAllocation).where(
                InventoryReservationAllocation.reservation_id == reservation.id,
                InventoryReservationAllocation.balance_id == destination.id,
            )
        )
        if merged is not None:
            merged.quantity = merged.quantity + picked
        else:
            db.session.add(
                InventoryReservationAllocation(
                    id=uuid.uuid4(),
                    reservation_id=reservation.id,
                    customer_id=reservation.customer_id,
                    balance_id=destination.id,
                    location_id=destination.location_id,
                    lot_id=destination.lot_id,
                    serial_id=destination.serial_id,
                    quantity=picked,
                    created_at=sa.func.clock_timestamp(),
                )
            )
    if short > 0:
        reservation.quantity = reservation.quantity - short
        if reservation.quantity <= 0:
            # Nothing left: keep the last positive quantity (CHECK quantity > 0) and release it.
            reservation.quantity = short
            reservation.status = "RELEASED"
            reservation.released_at = sa.func.now()
            reservation.release_reason = short_reason
    reservation.updated_by_id = user_id
    db.session.flush()
    db.session.expire(reservation, ["allocations"])
    return movements


# =========================================================================== shipments (Etapa 6)
@dataclass
class ShipmentOutItem:
    """Goods of an order line leaving the warehouse in a shipment (``lot_id`` / ``serial_id`` as
    packed). ``reservation`` is the ACTIVE reservation of the order line (locked by the caller)."""

    reservation: InventoryReservation
    warehouse_id: uuid.UUID
    lot_id: uuid.UUID | None
    serial_id: uuid.UUID | None
    quantity: Decimal
    reference_id: str
    reference_number: str


def dispatch_allocations(
    reservation_id: uuid.UUID, warehouse_id: uuid.UUID
) -> list[InventoryReservationAllocation]:
    """Allocations of a reservation sitting in the DISPATCH staging locations of ``warehouse_id``
    (the picked goods that wait to be shipped), oldest first."""
    a = InventoryReservationAllocation
    return list(
        db.session.scalars(
            sa.select(a)
            .join(Location, Location.id == a.location_id)
            .where(
                a.reservation_id == reservation_id,
                Location.warehouse_id == warehouse_id,
                Location.special_purpose.in_(ORDER_EXCLUDED_PURPOSES),
            )
            .order_by(a.created_at, a.id)
            .execution_options(populate_existing=True)
        )
    )


def stock_not_at_dispatch(details: dict[str, Any] | None = None) -> ConflictError:
    return ConflictError(
        "La mercadería no está reservada para el pedido en la ubicación de despacho.",
        code="stock_not_at_dispatch",
        details=details or {},
    )


def ship_out(
    user_id: uuid.UUID, items: list[ShipmentOutItem]
) -> tuple[list[InventoryMovement], set[uuid.UUID]]:
    """Consume order reservations for shipped goods: one SHIPMENT_OUT movement per allocation,
    AVAILABLE stock leaves the dispatch location (``quantity`` and ``reserved_quantity``), the
    allocations and the reservations shrink and a reservation that reaches zero becomes CONSUMED.

    The caller owns the transaction and has locked the order, its lines and the reservations (so
    allocations are stable). Origin locations are share-locked and must not be outbound-blocked
    (409 ``location_outbound_blocked``); balances are locked by ``post_moves`` (ordered by id).
    Returns ``(movements, ids of the reservations consumed)``."""
    remaining: dict[uuid.UUID, Decimal] = {}
    allocations: dict[uuid.UUID, list[InventoryReservationAllocation]] = {}
    plan: list[tuple[ShipmentOutItem, InventoryReservationAllocation, Decimal]] = []
    for item in items:
        if item.reservation.status != "ACTIVE":
            raise stock_not_at_dispatch({"reservation_id": str(item.reservation.id)})
        candidates = allocations.get(item.reservation.id)
        if candidates is None:
            candidates = dispatch_allocations(item.reservation.id, item.warehouse_id)
            allocations[item.reservation.id] = candidates
            for allocation in candidates:
                remaining[allocation.id] = allocation.quantity
        need = item.quantity
        for allocation in candidates:
            if need <= 0:
                break
            if allocation.lot_id != item.lot_id or allocation.serial_id != item.serial_id:
                continue
            take = min(remaining[allocation.id], need)
            if take <= 0:
                continue
            remaining[allocation.id] -= take
            need -= take
            plan.append((item, allocation, take))
        if need > 0:
            raise stock_not_at_dispatch(
                {
                    "reservation_id": str(item.reservation.id),
                    "lot_id": str(item.lot_id) if item.lot_id else None,
                    "serial_id": str(item.serial_id) if item.serial_id else None,
                    "missing": fmt(need),
                }
            )

    warehouses.check_outbound((allocation.location_id, None) for _, allocation, _ in plan)
    moves = []
    for item, allocation, take in plan:
        balance = db.session.get(InventoryBalance, allocation.balance_id)
        moves.append(
            StockMove(
                movement_type="SHIPMENT_OUT",
                customer_id=item.reservation.customer_id,
                product_id=item.reservation.product_id,
                lot_id=balance.lot_id,
                serial_id=balance.serial_id,
                quantity=take,
                source=key_of_balance(balance),
                reason="Despacho de envío",
                reference_type="shipment",
                reference_id=item.reference_id,
                reference_number=item.reference_number,
                consume_reserved=take,
            )
        )
    movements = post_moves(user_id, moves)

    taken_by_allocation: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    taken_by_reservation: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for item, allocation, take in plan:
        taken_by_allocation[allocation.id] += take
        taken_by_reservation[item.reservation.id] += take
    consumed: set[uuid.UUID] = set()
    reservations = {item.reservation.id: item.reservation for item in items}
    for reservation_id, candidates in allocations.items():
        for allocation in candidates:
            taken = taken_by_allocation.get(allocation.id)
            if not taken:
                continue
            allocation.quantity = allocation.quantity - taken
            if allocation.quantity <= 0:
                db.session.delete(allocation)
        reservation = reservations[reservation_id]
        shipped = taken_by_reservation[reservation_id]
        left = reservation.quantity - shipped
        reservation.updated_by_id = user_id
        if left <= 0:
            # Nothing left to hold: keep the last positive quantity (CHECK) and mark it consumed.
            reservation.quantity = shipped
            reservation.status = "CONSUMED"
            reservation.consumed_at = sa.func.now()
            consumed.add(reservation_id)
        else:
            reservation.quantity = left
    db.session.flush()
    for reservation in reservations.values():
        db.session.expire(reservation, ["allocations"])
    return movements, consumed


@dataclass
class ProductAvailability:
    product_id: uuid.UUID
    available: Decimal = ZERO
    excluded_outbound_blocked: Decimal = ZERO
    excluded_expired: Decimal = ZERO
    excluded_not_active_lot: Decimal = ZERO
    excluded_dispatch_staging: Decimal = ZERO
    lots: dict[uuid.UUID, Decimal] = field(default_factory=dict)


def availability(
    customer_id: uuid.UUID,
    warehouse_id: uuid.UUID,
    product_ids: list[uuid.UUID] | None,
    lot_id: uuid.UUID | None = None,
) -> dict[uuid.UUID, ProductAvailability]:
    """Free AVAILABLE stock that an order reservation would take (read-only, no locks), with the
    excluded quantities by reason. Same rules as ``reserve_up_to``."""
    b = InventoryBalance
    stmt = (
        sa.select(b, Location)
        .join(Location, Location.id == b.location_id)
        .where(
            b.customer_id == customer_id,
            b.warehouse_id == warehouse_id,
            b.stock_status == "AVAILABLE",
            b.quantity > b.reserved_quantity,
        )
    )
    if product_ids is not None:
        stmt = stmt.where(b.product_id.in_(product_ids))
    if lot_id is not None:
        stmt = stmt.where(b.lot_id == lot_id)
    result: dict[uuid.UUID, ProductAvailability] = {}
    for pid in product_ids or []:
        result[pid] = ProductAvailability(pid)
    today = _today()
    for balance, location in db.session.execute(stmt).all():
        entry = result.setdefault(balance.product_id, ProductAvailability(balance.product_id))
        free = balance.quantity - balance.reserved_quantity
        lot = balance.lot
        if lot is not None and lot.status != "ACTIVE":
            entry.excluded_not_active_lot += free
        elif lot is not None and lot.expires_on is not None and lot.expires_on < today:
            entry.excluded_expired += free
        elif location.outbound_blocked:
            entry.excluded_outbound_blocked += free
        elif location.special_purpose in ORDER_EXCLUDED_PURPOSES:
            entry.excluded_dispatch_staging += free
        else:
            entry.available += free
            if lot is not None:
                entry.lots[lot.id] = entry.lots.get(lot.id, ZERO) + free
    return result


# =========================================================================== product ownership
def product_has_operations(product_id: uuid.UUID) -> bool:
    """Whether the product appears in receipts, stock, movements, transfers or reservations."""
    from app.modules.receipts.models import ReceiptDiscrepancy, ReceiptLine, ReceiptOrderLine

    models = (
        ReceiptOrderLine,
        ReceiptLine,
        ReceiptDiscrepancy,
        InventoryBalance,
        InventoryMovement,
        InventoryTransferLine,
        InventoryReservation,
    )
    return bool(
        db.session.scalar(
            sa.select(sa.or_(*(sa.exists().where(m.product_id == product_id) for m in models)))
        )
    )
