"""SELECT builders that normalize the transactional histories into one event shape.

Every branch selects the same 11 columns (``COLUMNS``); the service ``UNION ALL``s the branches
and paginates in the database by ``(occurred_at, id)`` (``id`` is a stable text key such as
``order_event:<uuid>``). Titles and descriptions are produced later, in Python, from ``code``.

Rules enforced here (defense in depth, the root entity was already checked by the service):

- every branch filters by the ``customer_id`` of the root entity;
- ``internal=False`` (customer users) never selects actors, internal notes, location codes,
  dispatch/driver data or internal incident events.

Only constants are ever embedded as SQL literals (``lit``); user input is always a bound
parameter of the surrounding ``WHERE``.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from app.modules.approvals.models import RequestApproval
from app.modules.deliveries.models import (
    DeliveryAttempt,
    DeliveryAttemptItem,
    DeliveryEvidence,
    DeliveryReschedule,
)
from app.modules.incidents.models import Incident, IncidentEvent
from app.modules.inventory.models import (
    InventoryMovement,
    InventoryReservation,
    InventoryReservationAllocation,
)
from app.modules.orders.models import OperationRequest, Order, OrderEvent, OrderLine
from app.modules.picking.models import PickingLine, PickingOrder
from app.modules.receipts.models import (
    Receipt,
    ReceiptDiscrepancy,
    ReceiptLine,
    ReceiptLineSerial,
    ReceiptOrder,
)
from app.modules.shipments.models import (
    Dispatch,
    Shipment,
    ShipmentItem,
    ShipmentPackage,
    ShipmentTrackingEvent,
)
from app.modules.warehouses.models import Location

COLUMNS = (
    "id",
    "occurred_at",
    "kind",
    "code",
    "ref_type",
    "ref_id",
    "ref_number",
    "quantity",
    "warehouse_id",
    "actor_id",
    "data",
)
QTY = sa.Numeric(18, 3)
_SAFE_LITERAL = re.compile(r"^[A-Za-z0-9_.:]+$")


def lit(value: str) -> Any:
    """A constant text literal. Only code constants are allowed (checked), never user input."""
    if not _SAFE_LITERAL.match(value):
        raise ValueError(f"literal not allowed: {value!r}")
    return sa.literal_column(f"'{value}'", sa.Text)


def _null(type_: Any) -> Any:
    return sa.cast(sa.null(), type_)


def _text(column: Any) -> Any:
    return sa.cast(column, sa.Text)


def jb(**values: Any) -> Any:
    """``jsonb_build_object`` of constant keys and values cast to text (NULL stays JSON null)."""
    args: list[Any] = []
    for key, value in values.items():
        args.append(lit(key))
        args.append(_text(value))
    return sa.func.jsonb_build_object(*args, type_=JSONB)


_EMPTY = sa.literal_column("'{}'::jsonb", JSONB)


@dataclass(frozen=True)
class Ref:
    type: str
    id: Any
    number: Any


def ev(
    key: str,
    key_column: Any,
    at: Any,
    kind: str,
    code: Any,
    *,
    ref: Ref | None = None,
    qty: Any = None,
    wh: Any = None,
    actor: Any = None,
    data: Any = None,
) -> list[Any]:
    """The 11 normalized columns. ``code`` may be a constant or an SQL expression."""
    code_col = lit(code) if isinstance(code, str) else code
    return [
        lit(key + ":").concat(_text(key_column)).label("id"),
        at.label("occurred_at"),
        lit(kind).label("kind"),
        code_col.label("code"),
        (lit(ref.type) if ref else _null(sa.Text)).label("ref_type"),
        (sa.cast(ref.id, sa.Uuid) if ref else _null(sa.Uuid)).label("ref_id"),
        (_text(ref.number) if ref else _null(sa.Text)).label("ref_number"),
        (sa.cast(qty, QTY) if qty is not None else _null(QTY)).label("quantity"),
        (sa.cast(wh, sa.Uuid) if wh is not None else _null(sa.Uuid)).label("warehouse_id"),
        (sa.cast(actor, sa.Uuid) if actor is not None else _null(sa.Uuid)).label("actor_id"),
        (data if data is not None else _EMPTY).label("data"),
    ]


def _reservation_original_qty() -> Any:
    """Quantity a reservation was created with.

    ``inventory_reservations.quantity`` is mutable (it shrinks on partial shipments and short
    picks), so the "created" event reads the immutable audit_log INSERT row (``changes.quantity``)
    and only falls back to the current value if that row does not exist.
    """
    from app.modules.audit.models import AuditLog as A

    original = (
        sa.select(sa.cast(A.changes["quantity"].astext, QTY))
        .where(
            A.entity_type == "inventory_reservations",
            A.entity_id == InventoryReservation.id,
            A.operation == "INSERT",
        )
        .order_by(A.id)
        .limit(1)
        .scalar_subquery()
    )
    return sa.func.coalesce(original, InventoryReservation.quantity)


def _actor(internal: bool, column: Any) -> Any:
    return column if internal else None


def _ref_or_none(internal: bool, ref: Ref) -> Ref | None:
    return ref if internal else None


def _in(column: Any, values: Iterable[Any]) -> Any:
    values = list(values)
    return column.in_(values) if values else sa.false()


def location_wh(location_id_expr: Any) -> Any:
    return sa.select(Location.warehouse_id).where(Location.id == location_id_expr).scalar_subquery()


def location_code(location_id_expr: Any) -> Any:
    return sa.select(Location.full_code).where(Location.id == location_id_expr).scalar_subquery()


# --------------------------------------------------------------------------------------------- #
# Requests and approvals
# --------------------------------------------------------------------------------------------- #
def request_branches(request_filter: Any, customer_id: uuid.UUID, internal: bool) -> list[Any]:
    """Request creation / submission and every approval decision of the filtered requests."""
    R = OperationRequest
    ref = Ref("REQUEST", R.id, R.number)
    base = (R.customer_id == customer_id, request_filter)
    created = sa.select(
        *ev(
            "request_created",
            R.id,
            R.created_at,
            "REQUEST",
            "request.created",
            ref=ref,
            wh=R.warehouse_id,
            actor=_actor(internal, R.requested_by_id),
            data=jb(request_type=R.request_type, priority=R.priority),
        )
    ).where(*base)
    submitted = sa.select(
        *ev(
            "request_submitted",
            R.id,
            R.submitted_at,
            "REQUEST",
            "request.submitted",
            ref=ref,
            wh=R.warehouse_id,
            actor=_actor(internal, R.requested_by_id),
            data=jb(required_approvals=R.required_approvals),
        )
    ).where(*base, R.submitted_at.is_not(None))
    A = RequestApproval
    decision_data = {"decision": A.decision, "rejection_reason": A.rejection_reason}
    if internal:
        decision_data["notes"] = A.notes
    approvals = (
        sa.select(
            *ev(
                "approval",
                A.id,
                A.decided_at,
                "APPROVAL",
                lit("approval.").concat(sa.func.lower(A.decision)),
                ref=ref,
                wh=R.warehouse_id,
                actor=_actor(internal, A.approver_id),
                data=jb(**decision_data),
            )
        )
        .select_from(A)
        .join(R, R.id == A.request_id)
        .where(*base, A.customer_id == customer_id)
    )
    return [created, submitted, approvals]


# --------------------------------------------------------------------------------------------- #
# Movements, incidents
# --------------------------------------------------------------------------------------------- #
def movement_columns(internal: bool) -> list[Any]:
    M = InventoryMovement
    data: dict[str, Any] = {
        "movement_type": M.movement_type,
        "from_status": M.from_status,
        "to_status": M.to_status,
        "reference_type": M.reference_type,
        "reference_number": M.reference_number,
        "product_id": M.product_id,
        "lot_id": M.lot_id,
        "serial_id": M.serial_id,
    }
    if internal:
        data["reason"] = M.reason
        data["from_location"] = location_code(M.from_location_id)
        data["to_location"] = location_code(M.to_location_id)
    return ev(
        "movement",
        M.id,
        M.created_at,
        "MOVEMENT",
        lit("movement.").concat(M.movement_type),
        ref=Ref("MOVEMENT", M.id, M.number),
        qty=M.quantity,
        wh=location_wh(sa.func.coalesce(M.to_location_id, M.from_location_id)),
        actor=_actor(internal, M.created_by_id),
        data=jb(**data),
    )


def movements_by_reference(
    customer_id: uuid.UUID, internal: bool, refs: dict[str, list[str]]
) -> list[Any]:
    """Movements whose ``(reference_type, reference_id)`` is one of the given records."""
    M = InventoryMovement
    out = []
    for reference_type, ids in refs.items():
        if not ids:
            continue
        out.append(
            sa.select(*movement_columns(internal)).where(
                M.customer_id == customer_id,
                M.reference_type == reference_type,
                M.reference_id.in_(ids),
            )
        )
    return out


def incident_branches(incident_filter: Any, customer_id: uuid.UUID, internal: bool) -> list[Any]:
    """History (``incident_events``) of the incidents selected by ``incident_filter``.
    Customers do not get the events flagged internal, nor actors, nor event data."""
    E, I = IncidentEvent, Incident  # noqa: E741
    data: dict[str, Any] = {
        "number": I.number,
        "title": I.title,
        "priority": I.priority,
        "from_status": E.from_status,
        "to_status": E.to_status,
    }
    stmt = (
        sa.select(
            *ev(
                "incident_event",
                E.id,
                E.created_at,
                "INCIDENT",
                lit("incident_event.").concat(E.event_type),
                ref=Ref("INCIDENT", I.id, I.number),
                wh=I.warehouse_id,
                actor=_actor(internal, E.actor_id),
                data=jb(**data),
            )
        )
        .select_from(E)
        .join(I, I.id == E.incident_id)
        .where(I.customer_id == customer_id, E.customer_id == customer_id, incident_filter)
    )
    if not internal:
        stmt = stmt.where(E.is_internal.is_(False))
    return [stmt]


# --------------------------------------------------------------------------------------------- #
# Delivery
# --------------------------------------------------------------------------------------------- #
def delivery_branches(shipment_ids: list[uuid.UUID], customer_id: uuid.UUID, internal: bool):
    """Delivery attempts, evidences and reschedules of the given shipments."""
    D, S = DeliveryAttempt, Shipment
    items_total = (
        sa.select(sa.func.coalesce(sa.func.sum(DeliveryAttemptItem.delivered_quantity), 0))
        .where(DeliveryAttemptItem.attempt_id == D.id)
        .scalar_subquery()
    )
    ref = Ref("SHIPMENT", S.id, S.number)
    attempt_data: dict[str, Any] = {
        "attempt_number": D.attempt_number,
        "result": D.result,
        "receiver_name": D.receiver_name,
        "failure_reason": D.failure_reason,
        "attempt": D.number,
    }
    if internal:
        attempt_data["notes"] = D.notes
        attempt_data["by_carrier_user"] = D.recorded_by_carrier_user
    attempts = (
        sa.select(
            *ev(
                "delivery_attempt",
                D.id,
                D.attempted_at,
                "DELIVERY",
                lit("delivery.").concat(D.result),
                ref=ref,
                qty=items_total,
                wh=S.warehouse_id,
                actor=_actor(internal, D.recorded_by_id),
                data=jb(**attempt_data),
            )
        )
        .select_from(D)
        .join(S, S.id == D.shipment_id)
        .where(D.customer_id == customer_id, _in(D.shipment_id, shipment_ids))
    )
    V = DeliveryEvidence
    evidence_data = {"evidence_type": V.evidence_type, "attempt": D.number}
    added = (
        sa.select(
            *ev(
                "delivery_evidence",
                V.id,
                V.uploaded_at,
                "DELIVERY",
                "evidence.added",
                ref=ref,
                wh=S.warehouse_id,
                actor=_actor(internal, V.uploaded_by_id),
                data=jb(**evidence_data),
            )
        )
        .select_from(V)
        .join(S, S.id == V.shipment_id)
        .outerjoin(D, D.id == V.attempt_id)
        .where(V.customer_id == customer_id, _in(V.shipment_id, shipment_ids))
    )
    voided_data = {"evidence_type": V.evidence_type}
    if internal:
        voided_data["void_reason"] = V.void_reason
    voided = (
        sa.select(
            *ev(
                "delivery_evidence_voided",
                V.id,
                V.voided_at,
                "DELIVERY",
                "evidence.voided",
                ref=ref,
                wh=S.warehouse_id,
                actor=_actor(internal, V.voided_by_id),
                data=jb(**voided_data),
            )
        )
        .select_from(V)
        .join(S, S.id == V.shipment_id)
        .where(
            V.customer_id == customer_id, _in(V.shipment_id, shipment_ids), V.voided_at.is_not(None)
        )
    )
    Rs = DeliveryReschedule
    resched_data = {"scheduled_for": Rs.scheduled_for, "reason": Rs.reason}
    reschedules = (
        sa.select(
            *ev(
                "delivery_reschedule",
                Rs.id,
                Rs.created_at,
                "DELIVERY",
                "delivery.rescheduled",
                ref=ref,
                wh=S.warehouse_id,
                actor=_actor(internal, Rs.recorded_by_id),
                data=jb(**resched_data),
            )
        )
        .select_from(Rs)
        .join(S, S.id == Rs.shipment_id)
        .where(Rs.customer_id == customer_id, _in(Rs.shipment_id, shipment_ids))
    )
    return [attempts, added, voided, reschedules]


# --------------------------------------------------------------------------------------------- #
# Order timeline
# --------------------------------------------------------------------------------------------- #
@dataclass
class OrderRoot:
    id: uuid.UUID
    customer_id: uuid.UUID
    number: str
    request_id: uuid.UUID | None
    shipment_ids: list[uuid.UUID]
    picking_ids: list[uuid.UUID]
    line_ids: list[uuid.UUID]
    attempt_ids: list[uuid.UUID]
    dispatch_ids: list[uuid.UUID]


def order_branches(root: OrderRoot, internal: bool) -> list[Any]:
    O, E = Order, OrderEvent  # noqa: E741
    cid = root.customer_id
    branches: list[Any] = []

    # History of the order (status changes, picking, shipments, returns).
    event_type = E.event_type
    is_ship = event_type.like("shipment\\_%", escape="\\")
    is_pick = event_type.like("picking\\_%", escape="\\")
    kind_sql = sa.case((is_ship, lit("SHIPMENT")), (is_pick, lit("PICKING")), else_=lit("ORDER"))
    ship_id = sa.cast(E.data["shipment_id"].astext, sa.Uuid)
    pick_id = sa.cast(E.data["picking_order_id"].astext, sa.Uuid)
    # Picking orders are an internal module: customers get the order as the reference.
    is_pick_ref = is_pick if internal else sa.false()
    ref_type = sa.case(
        (is_ship, lit("SHIPMENT")), (is_pick_ref, lit("PICKING_ORDER")), else_=lit("ORDER")
    )
    ref_id = sa.case((is_ship, ship_id), (is_pick_ref, pick_id), else_=O.id)
    ref_number = sa.case(
        (is_ship, E.data["number"].astext),
        (is_pick_ref, E.data["picking_number"].astext),
        else_=O.number,
    )
    if internal:
        event_data = sa.func.jsonb_build_object(
            lit("from_status"),
            E.from_status,
            lit("to_status"),
            E.to_status,
            lit("notes"),
            E.notes,
            lit("details"),
            E.data,
            type_=JSONB,
        )
    else:
        event_data = sa.func.jsonb_build_object(
            lit("from_status"),
            E.from_status,
            lit("to_status"),
            E.to_status,
            lit("number"),
            E.data["number"].astext,
            type_=JSONB,
        )
    columns = ev(
        "order_event",
        E.id,
        E.created_at,
        "ORDER",
        lit("order_event.").concat(event_type),
        qty=None,
        wh=O.warehouse_id,
        actor=_actor(internal, E.actor_id),
        data=event_data,
    )
    # kind / ref depend on the event type: replace the placeholders of ``ev``.
    columns[2] = kind_sql.label("kind")
    columns[4] = ref_type.label("ref_type")
    columns[5] = sa.cast(ref_id, sa.Uuid).label("ref_id")
    columns[6] = ref_number.label("ref_number")
    branches.append(
        sa.select(*columns)
        .select_from(E)
        .join(O, O.id == E.order_id)
        .where(E.order_id == root.id, E.customer_id == cid)
    )

    if root.request_id is not None:
        branches += request_branches(OperationRequest.id == root.request_id, cid, internal)

    # Reservations of the order lines (and their release / consumption).
    Rv = InventoryReservation
    line_texts = [str(item) for item in root.line_ids]
    res_filter = sa.and_(
        Rv.customer_id == cid,
        Rv.reference_type == "order_line",
        _in(Rv.reference_id, line_texts),
    )
    res_ref = Ref("RESERVATION", Rv.id, Rv.number)
    branches.append(
        sa.select(
            *ev(
                "reservation_created",
                Rv.id,
                Rv.created_at,
                "RESERVATION",
                "reservation.created",
                ref=res_ref,
                qty=_reservation_original_qty(),
                wh=Rv.warehouse_id,
                actor=_actor(internal, Rv.created_by_id),
            )
        ).where(res_filter)
    )
    for column, code, key in (
        (Rv.released_at, "reservation.released", "reservation_released"),
        (Rv.consumed_at, "reservation.consumed", "reservation_consumed"),
    ):
        branches.append(
            sa.select(
                *ev(
                    key,
                    Rv.id,
                    column,
                    "RESERVATION",
                    code,
                    ref=res_ref,
                    qty=Rv.quantity,
                    wh=Rv.warehouse_id,
                    data=jb(reason=Rv.release_reason) if internal else None,
                )
            ).where(res_filter, column.is_not(None))
        )

    # Picking orders: start / cancellation (creation and completion are order events).
    P = PickingOrder
    pick_ref = Ref("PICKING_ORDER", P.id, P.number) if internal else Ref("ORDER", O.id, O.number)
    for column, code, key in (
        (P.started_at, "picking.started", "picking_started"),
        (P.cancelled_at, "picking.cancelled", "picking_cancelled"),
    ):
        branches.append(
            sa.select(
                *ev(
                    key,
                    P.id,
                    column,
                    "PICKING",
                    code,
                    ref=pick_ref,
                    wh=P.warehouse_id,
                    actor=_actor(internal, P.assigned_to_id),
                    data=jb(reason=P.cancelled_reason)
                    if internal and key.endswith("cancelled")
                    else None,
                )
            )
            .select_from(P)
            .join(O, O.id == P.order_id)
            .where(P.customer_id == cid, P.order_id == root.id, column.is_not(None))
        )

    # Dispatches (internal module only).
    if internal and root.dispatch_ids:
        Dp = Dispatch
        branches.append(
            sa.select(
                *ev(
                    "dispatch",
                    Dp.id,
                    Dp.dispatched_at,
                    "DISPATCH",
                    "dispatch.confirmed",
                    ref=Ref("DISPATCH", Dp.id, Dp.number),
                    wh=Dp.warehouse_id,
                    actor=Dp.responsible_id,
                    data=jb(vehicle_plate=Dp.vehicle_plate, driver_name=Dp.driver_name),
                )
            ).where(_in(Dp.id, root.dispatch_ids), Dp.dispatched_at.is_not(None))
        )

    branches += delivery_branches(root.shipment_ids, cid, internal)

    pick_refs = [str(item) for item in root.picking_ids]
    ship_refs = [str(item) for item in root.shipment_ids]
    branches += movements_by_reference(
        cid, internal, {"picking_order": pick_refs, "shipment": ship_refs}
    )

    incident_filter = sa.or_(
        Incident.order_id == root.id,
        _in(Incident.picking_order_id, root.picking_ids),
        _in(Incident.shipment_id, root.shipment_ids),
        _in(Incident.delivery_attempt_id, root.attempt_ids),
        _in(Incident.dispatch_id, root.dispatch_ids),
    )
    branches += incident_branches(incident_filter, cid, internal)
    return branches


# --------------------------------------------------------------------------------------------- #
# Receipt timeline
# --------------------------------------------------------------------------------------------- #
@dataclass
class ReceiptRoot:
    receipt_order_id: uuid.UUID
    customer_id: uuid.UUID
    number: str
    receipt_ids: list[uuid.UUID]
    discrepancy_ids: list[uuid.UUID]


def receipt_branches(root: ReceiptRoot, internal: bool) -> list[Any]:
    cid = root.customer_id
    branches: list[Any] = []
    branches += request_branches(
        OperationRequest.receipt_order_id == root.receipt_order_id, cid, internal
    )

    RO = ReceiptOrder
    ro_ref = Ref("RECEIPT_ORDER", RO.id, RO.number)
    base = (RO.id == root.receipt_order_id, RO.customer_id == cid)
    branches.append(
        sa.select(
            *ev(
                "receipt_order_created",
                RO.id,
                RO.created_at,
                "RECEIPT",
                "receipt_order.created",
                ref=ro_ref,
                wh=RO.warehouse_id,
                actor=_actor(internal, RO.created_by_id),
                data=jb(supplier_name=RO.supplier_name, expected_date=RO.expected_date),
            )
        ).where(*base)
    )
    for column, code, key in (
        (RO.closed_at, "receipt_order.closed", "receipt_order_closed"),
        (RO.cancelled_at, "receipt_order.cancelled", "receipt_order_cancelled"),
    ):
        branches.append(
            sa.select(
                *ev(
                    key,
                    RO.id,
                    column,
                    "RECEIPT",
                    code,
                    ref=ro_ref,
                    wh=RO.warehouse_id,
                    actor=_actor(internal, RO.updated_by_id),
                    data=jb(reason=RO.closed_reason),
                )
            ).where(*base, column.is_not(None))
        )

    Rc, L = Receipt, ReceiptLine
    total = (
        sa.select(sa.func.coalesce(sa.func.sum(L.quantity), 0))
        .where(L.receipt_id == Rc.id)
        .scalar_subquery()
    )
    damaged = (
        sa.select(sa.func.coalesce(sa.func.sum(L.damaged_quantity), 0))
        .where(L.receipt_id == Rc.id)
        .scalar_subquery()
    )
    overage = (
        sa.select(sa.func.coalesce(sa.func.sum(L.overage_quantity), 0))
        .where(L.receipt_id == Rc.id)
        .scalar_subquery()
    )
    receipt_data: dict[str, Any] = {"damaged": damaged, "overage": overage}
    if internal:
        receipt_data["notes"] = Rc.notes
    branches.append(
        sa.select(
            *ev(
                "receipt",
                Rc.id,
                Rc.received_at,
                "RECEIPT",
                "receipt.registered",
                ref=Ref("RECEIPT", Rc.id, Rc.number),
                qty=total,
                wh=Rc.warehouse_id,
                actor=_actor(internal, Rc.received_by_id),
                data=jb(**receipt_data),
            )
        ).where(Rc.customer_id == cid, Rc.receipt_order_id == root.receipt_order_id)
    )

    Dc = ReceiptDiscrepancy
    d_ref = Ref("RECEIPT_DISCREPANCY", Dc.id, Dc.number)
    d_filter = (Dc.customer_id == cid, Dc.receipt_order_id == root.receipt_order_id)
    branches.append(
        sa.select(
            *ev(
                "discrepancy",
                Dc.id,
                Dc.created_at,
                "DISCREPANCY",
                "discrepancy.detected",
                ref=d_ref,
                qty=Dc.quantity,
                wh=Dc.warehouse_id,
                data=jb(discrepancy_type=Dc.discrepancy_type, held_status=Dc.held_status),
            )
        ).where(*d_filter)
    )
    resolved_data: dict[str, Any] = {
        "discrepancy_type": Dc.discrepancy_type,
        "resolution": Dc.resolution,
    }
    if internal:
        resolved_data["resolution_notes"] = Dc.resolution_notes
    branches.append(
        sa.select(
            *ev(
                "discrepancy_resolved",
                Dc.id,
                Dc.resolved_at,
                "DISCREPANCY",
                "discrepancy.resolved",
                ref=d_ref,
                qty=Dc.quantity,
                wh=Dc.warehouse_id,
                actor=_actor(internal, Dc.resolved_by_id),
                data=jb(**resolved_data),
            )
        ).where(*d_filter, Dc.resolved_at.is_not(None))
    )

    branches += movements_by_reference(
        cid,
        internal,
        {
            "receipt": [str(item) for item in root.receipt_ids],
            "discrepancy": [str(item) for item in root.discrepancy_ids],
        },
    )
    incident_filter = sa.or_(
        Incident.receipt_order_id == root.receipt_order_id,
        _in(Incident.receipt_id, root.receipt_ids),
        _in(Incident.receipt_discrepancy_id, root.discrepancy_ids),
    )
    branches += incident_branches(incident_filter, cid, internal)
    return branches


# --------------------------------------------------------------------------------------------- #
# Shipment timeline
# --------------------------------------------------------------------------------------------- #
@dataclass
class ShipmentRoot:
    id: uuid.UUID
    customer_id: uuid.UUID
    number: str
    dispatch_id: uuid.UUID | None
    attempt_ids: list[uuid.UUID]


def shipment_branches(root: ShipmentRoot, internal: bool) -> list[Any]:
    S = Shipment
    cid = root.customer_id
    ref = Ref("SHIPMENT", S.id, S.number)
    base = (S.id == root.id, S.customer_id == cid)
    branches: list[Any] = []
    branches.append(
        sa.select(
            *ev(
                "shipment_created",
                S.id,
                S.created_at,
                "SHIPMENT",
                "shipment.created",
                ref=ref,
                wh=S.warehouse_id,
                actor=_actor(internal, S.created_by_id),
                data=jb(tracking_code=S.tracking_code, packages=S.packages_count),
            )
        ).where(*base)
    )
    for column, code, kind, key, reason in (
        (S.dispatched_at, "shipment.dispatched", "SHIPMENT", "shipment_dispatched", None),
        (
            S.cancelled_at,
            "shipment.cancelled",
            "SHIPMENT",
            "shipment_cancelled",
            S.cancelled_reason,
        ),
        (S.returned_at, "shipment.returned", "RETURN", "shipment_returned", S.returned_reason),
    ):
        branches.append(
            sa.select(
                *ev(
                    key,
                    S.id,
                    column,
                    kind,
                    code,
                    ref=ref,
                    wh=S.warehouse_id,
                    data=jb(reason=reason) if reason is not None else None,
                )
            ).where(*base, column.is_not(None))
        )

    Pk = ShipmentPackage
    branches.append(
        sa.select(
            *ev(
                "package",
                Pk.id,
                Pk.created_at,
                "PACKAGE",
                "package.created",
                ref=ref,
                wh=S.warehouse_id,
                actor=_actor(internal, Pk.created_by_id),
                data=jb(package=Pk.number, package_type=Pk.package_type, weight_kg=Pk.weight_kg),
            )
        )
        .select_from(Pk)
        .join(S, S.id == Pk.shipment_id)
        .where(Pk.shipment_id == root.id, Pk.customer_id == cid)
    )

    if internal and root.dispatch_id is not None:
        Dp = Dispatch
        branches.append(
            sa.select(
                *ev(
                    "dispatch",
                    Dp.id,
                    Dp.dispatched_at,
                    "DISPATCH",
                    "dispatch.confirmed",
                    ref=Ref("DISPATCH", Dp.id, Dp.number),
                    wh=Dp.warehouse_id,
                    actor=Dp.responsible_id,
                    data=jb(vehicle_plate=Dp.vehicle_plate, driver_name=Dp.driver_name),
                )
            ).where(Dp.id == root.dispatch_id, Dp.dispatched_at.is_not(None))
        )

    T = ShipmentTrackingEvent
    tracking_data: dict[str, Any] = {
        "status": T.status,
        "event_type": T.event_type,
        "location_text": T.location_text,
        "source": T.source,
    }
    if internal:
        tracking_data["notes"] = T.notes
    branches.append(
        sa.select(
            *ev(
                "tracking",
                T.id,
                T.occurred_at,
                "TRACKING",
                lit("tracking.").concat(T.event_type),
                ref=ref,
                wh=S.warehouse_id,
                actor=_actor(internal, T.recorded_by_id),
                data=jb(**tracking_data),
            )
        )
        .select_from(T)
        .join(S, S.id == T.shipment_id)
        .where(T.shipment_id == root.id, T.customer_id == cid)
    )

    branches += delivery_branches([root.id], cid, internal)
    branches += movements_by_reference(cid, internal, {"shipment": [str(root.id)]})
    incident_filter = sa.or_(
        Incident.shipment_id == root.id, _in(Incident.delivery_attempt_id, root.attempt_ids)
    )
    branches += incident_branches(incident_filter, cid, internal)
    return branches


# --------------------------------------------------------------------------------------------- #
# Trajectory (product / lot / serial)
# --------------------------------------------------------------------------------------------- #
TRAJECTORY_KINDS = (
    "ORDER",
    "RECEIPT",
    "MOVEMENT",
    "RESERVATION",
    "PICKING",
    "DISPATCH",
    "DELIVERY",
    "INCIDENT",
)


@dataclass
class Subject:
    customer_id: uuid.UUID
    product_id: uuid.UUID
    lot_id: uuid.UUID | None = None
    serial_id: uuid.UUID | None = None


def _subject_filter(
    subject: Subject, product: Any, lot: Any = None, serial: Any = None
) -> list[Any]:
    conditions = [product == subject.product_id]
    if subject.lot_id is not None:
        conditions.append(lot == subject.lot_id if lot is not None else sa.false())
    if subject.serial_id is not None:
        conditions.append(serial == subject.serial_id if serial is not None else sa.false())
    return conditions


def trajectory_branches(subject: Subject, internal: bool, kinds: set[str]) -> list[Any]:
    cid = subject.customer_id
    out: list[Any] = []

    if "RECEIPT" in kinds:
        Rc, L = Receipt, ReceiptLine
        ref = Ref("RECEIPT", Rc.id, Rc.number)
        if subject.serial_id is not None:
            Sx = ReceiptLineSerial
            stmt = (
                sa.select(
                    *ev(
                        "receipt_serial",
                        Sx.id,
                        Rc.received_at,
                        "RECEIPT",
                        sa.case(
                            (Sx.is_damaged, lit("receipt.serial_damaged")),
                            else_=lit("receipt.serial"),
                        ),
                        ref=ref,
                        qty=sa.literal_column("1"),
                        wh=Rc.warehouse_id,
                        actor=_actor(internal, Rc.received_by_id),
                    )
                )
                .select_from(Sx)
                .join(L, L.id == Sx.receipt_line_id)
                .join(Rc, Rc.id == L.receipt_id)
                .where(
                    Sx.customer_id == cid,
                    Sx.serial_id == subject.serial_id,
                    L.product_id == subject.product_id,
                )
            )
        else:
            stmt = (
                sa.select(
                    *ev(
                        "receipt_line",
                        L.id,
                        Rc.received_at,
                        "RECEIPT",
                        "receipt.line",
                        ref=ref,
                        qty=L.quantity,
                        wh=Rc.warehouse_id,
                        actor=_actor(internal, Rc.received_by_id),
                        data=jb(
                            damaged=L.damaged_quantity,
                            accepted=L.accepted_quantity,
                            overage=L.overage_quantity,
                            lot_id=L.lot_id,
                        ),
                    )
                )
                .select_from(L)
                .join(Rc, Rc.id == L.receipt_id)
                .where(L.customer_id == cid, *_subject_filter(subject, L.product_id, L.lot_id))
            )
        out.append(stmt)

    if "MOVEMENT" in kinds:
        M = InventoryMovement
        out.append(
            sa.select(*movement_columns(internal)).where(
                M.customer_id == cid,
                *_subject_filter(subject, M.product_id, M.lot_id, M.serial_id),
            )
        )

    if "RESERVATION" in kinds:
        Rv, Al = InventoryReservation, InventoryReservationAllocation
        conditions = [Rv.customer_id == cid, Rv.product_id == subject.product_id]
        if subject.lot_id is not None or subject.serial_id is not None:
            allocation = sa.select(sa.literal_column("1")).where(Al.reservation_id == Rv.id)
            if subject.lot_id is not None:
                allocation = allocation.where(Al.lot_id == subject.lot_id)
            if subject.serial_id is not None:
                allocation = allocation.where(Al.serial_id == subject.serial_id)
            conditions.append(allocation.exists())
        ref = Ref("RESERVATION", Rv.id, Rv.number)
        out.append(
            sa.select(
                *ev(
                    "reservation_created",
                    Rv.id,
                    Rv.created_at,
                    "RESERVATION",
                    "reservation.created",
                    ref=ref,
                    qty=_reservation_original_qty(),
                    wh=Rv.warehouse_id,
                    actor=_actor(internal, Rv.created_by_id),
                    data=jb(reference_type=Rv.reference_type),
                )
            ).where(*conditions)
        )
        for column, code, key in (
            (Rv.released_at, "reservation.released", "reservation_released"),
            (Rv.consumed_at, "reservation.consumed", "reservation_consumed"),
        ):
            out.append(
                sa.select(
                    *ev(
                        key,
                        Rv.id,
                        column,
                        "RESERVATION",
                        code,
                        ref=ref,
                        qty=Rv.quantity,
                        wh=Rv.warehouse_id,
                    )
                ).where(*conditions, column.is_not(None))
            )

    if "PICKING" in kinds:
        Pl, P, O = PickingLine, PickingOrder, Order  # noqa: E741
        ref = Ref("PICKING_ORDER", P.id, P.number) if internal else Ref("ORDER", O.id, O.number)
        data: dict[str, Any] = {
            "order_number": O.number,
            "quantity_to_pick": Pl.quantity_to_pick,
            "short_quantity": Pl.short_quantity,
        }
        if internal:
            data["picking_number"] = P.number
            data["difference_reason"] = Pl.difference_reason
        out.append(
            sa.select(
                *ev(
                    "picking_line",
                    Pl.id,
                    Pl.picked_at,
                    "PICKING",
                    lit("picking.").concat(sa.func.lower(Pl.status)),
                    ref=ref,
                    qty=Pl.picked_quantity,
                    wh=P.warehouse_id,
                    actor=_actor(internal, Pl.picked_by_id),
                    data=jb(**data),
                )
            )
            .select_from(Pl)
            .join(P, P.id == Pl.picking_order_id)
            .join(O, O.id == Pl.order_id)
            .where(
                Pl.customer_id == cid,
                Pl.picked_at.is_not(None),
                *_subject_filter(subject, Pl.product_id, Pl.lot_id, Pl.serial_id),
            )
        )

    if "DISPATCH" in kinds:
        It, S = ShipmentItem, Shipment
        ref = Ref("SHIPMENT", S.id, S.number)
        item_filter = _subject_filter(subject, It.product_id, It.lot_id, It.serial_id)
        out.append(
            sa.select(
                *ev(
                    "shipment_item",
                    It.id,
                    S.dispatched_at,
                    "DISPATCH",
                    "dispatch.shipped",
                    ref=ref,
                    qty=It.quantity,
                    wh=S.warehouse_id,
                    data=jb(tracking_code=S.tracking_code),
                )
            )
            .select_from(It)
            .join(S, S.id == It.shipment_id)
            .where(It.customer_id == cid, S.dispatched_at.is_not(None), *item_filter)
        )
        out.append(
            sa.select(
                *ev(
                    "shipment_item_returned",
                    It.id,
                    S.returned_at,
                    "DISPATCH",
                    "shipment.returned",
                    ref=ref,
                    qty=It.returned_quantity,
                    wh=S.warehouse_id,
                    data=jb(reason=S.returned_reason),
                )
            )
            .select_from(It)
            .join(S, S.id == It.shipment_id)
            .where(
                It.customer_id == cid,
                S.returned_at.is_not(None),
                It.returned_quantity > 0,
                *item_filter,
            )
        )

    if "DELIVERY" in kinds:
        Di, D, It, S = DeliveryAttemptItem, DeliveryAttempt, ShipmentItem, Shipment
        data = {
            "attempt_number": D.attempt_number,
            "result": D.result,
            "receiver_name": D.receiver_name,
        }
        out.append(
            sa.select(
                *ev(
                    "delivery_item",
                    Di.id,
                    D.attempted_at,
                    "DELIVERY",
                    "delivery.item_delivered",
                    ref=Ref("SHIPMENT", S.id, S.number),
                    qty=Di.delivered_quantity,
                    wh=S.warehouse_id,
                    actor=_actor(internal, D.recorded_by_id),
                    data=jb(**data),
                )
            )
            .select_from(Di)
            .join(D, D.id == Di.attempt_id)
            .join(It, It.id == Di.shipment_item_id)
            .join(S, S.id == D.shipment_id)
            .where(
                Di.customer_id == cid,
                Di.delivered_quantity > 0,
                *_subject_filter(subject, It.product_id, It.lot_id, It.serial_id),
            )
        )

    if "INCIDENT" in kinds:
        I = Incident  # noqa: E741
        ref = Ref("INCIDENT", I.id, I.number)
        conditions = [
            I.customer_id == cid,
            *_subject_filter(subject, I.product_id, I.lot_id, I.serial_id),
        ]
        data = {"title": I.title, "priority": I.priority, "status": I.status}
        out.append(
            sa.select(
                *ev(
                    "incident",
                    I.id,
                    I.occurred_at,
                    "INCIDENT",
                    "incident.reported",
                    ref=ref,
                    qty=I.quantity,
                    wh=I.warehouse_id,
                    actor=_actor(internal, I.reporter_id),
                    data=jb(**data),
                )
            ).where(*conditions)
        )
        for column, code, key in (
            (I.resolved_at, "incident.resolved", "incident_resolved"),
            (I.closed_at, "incident.closed", "incident_closed"),
        ):
            out.append(
                sa.select(
                    *ev(
                        key,
                        I.id,
                        column,
                        "INCIDENT",
                        code,
                        ref=ref,
                        qty=I.quantity,
                        wh=I.warehouse_id,
                    )
                ).where(*conditions, column.is_not(None))
            )

    if "ORDER" in kinds and subject.serial_id is None:
        Ol, O = OrderLine, Order  # noqa: E741
        out.append(
            sa.select(
                *ev(
                    "order_line",
                    Ol.id,
                    O.created_at,
                    "ORDER",
                    "order.line_requested",
                    ref=Ref("ORDER", O.id, O.number),
                    qty=Ol.requested_quantity,
                    wh=O.warehouse_id,
                    actor=_actor(internal, O.created_by_id),
                    data=jb(
                        approved=Ol.approved_quantity,
                        picked=Ol.picked_quantity,
                        shipped=Ol.shipped_quantity,
                        delivered=Ol.delivered_quantity,
                        returned=Ol.returned_quantity,
                    ),
                )
            )
            .select_from(Ol)
            .join(O, O.id == Ol.order_id)
            .where(Ol.customer_id == cid, *_subject_filter(subject, Ol.product_id, Ol.lot_id))
        )
    return out
