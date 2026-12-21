"""Picking orders (PICK), picking lines and picking differences (DPK) (Etapa 5).

- A picking order is created from the reserved and not yet picked stock of an order: one line per
  reservation allocation outside the dispatch staging area that is not already in another open
  picking (``uq_picking_lines_allocation_pending``), ordered by location for the walk.
- Confirming a line moves what was picked (``RELOCATION``, reference ``picking_order``) from the
  suggested location to the staging DISPATCH location **with its reservation**; what was not
  found is released from the reservation and BLOCKED at the origin (``STATUS_CHANGE``) and a
  ``PickingDifference`` is recorded. The order line adds ``picked_quantity``; its short part goes
  back to "pending without reservation" (re-allocate or close as short from the order).
- Every write locks in the stable order of the module: order -> order lines -> reservations ->
  picking order -> picking line -> locations -> balances. One transaction per action; Mongo
  events (``picking.*``) after the commit, order history (``order_events``) inside it.

Picking is internal only: customer users get 403 ``internal_user_required`` (also on reads).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import sqlalchemy as sa

from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
    field_error,
    register_constraint_error,
)
from app.core.permissions import AuthContext
from app.core.schemas import like_pattern, paginate
from app.core.tenancy import (
    apply_customer_filter,
    require_internal,
    resolve_target_customer,
    scope_violation,
)
from app.extensions import db
from app.modules.inventory import services as inventory
from app.modules.inventory.models import (
    InventoryBalance,
    InventoryReservationAllocation,
)
from app.modules.notifications.emit import emit
from app.modules.orders import services as orders
from app.modules.orders.models import Order, OrderLine
from app.modules.picking.models import PickingDifference, PickingLine, PickingOrder
from app.modules.products.models import Product
from app.modules.users.models import Permission, Role, RolePermission, User, UserRole
from app.modules.warehouses import services as warehouses
from app.modules.warehouses.models import Location

READ = "picking.read"
MANAGE = "picking.manage"
EXECUTE = "picking.execute"
ORDERS_MANAGE = "orders.manage"

ZERO = Decimal("0.000")
PICKING_NOT_FOUND = "La orden de preparación no existe."
LINE_NOT_FOUND = "La línea de preparación no existe."
DIFFERENCE_NOT_FOUND = "La diferencia de picking no existe."
INTERNAL_ONLY = "La preparación de pedidos solo la operan usuarios internos."
OPEN_STATUSES = ("PENDING", "IN_PROGRESS")
STAGING_PURPOSE = "DISPATCH"
MOVEMENT_REFERENCE = "picking_order"

EVENT_CREATED = "picking.created"
EVENT_ASSIGNED = "picking.assigned"
EVENT_STARTED = "picking.started"
EVENT_LINE_CONFIRMED = "picking.line_confirmed"
EVENT_DIFFERENCE_REPORTED = "picking.difference_reported"
EVENT_COMPLETED = "picking.completed"
EVENT_CANCELLED = "picking.cancelled"
EVENT_DIFFERENCE_REVIEWED = "picking.difference_reviewed"

register_constraint_error(
    "uq_picking_lines_allocation_pending",
    409,
    "picking_line_already_open",
    "Esa existencia reservada ya está en otra preparación abierta.",
)
register_constraint_error(
    "uq_picking_differences_picking_line_id",
    409,
    "picking_line_already_confirmed",
    "La línea de preparación ya fue confirmada.",
)
for _constraint in (
    "ck_picking_lines_picked_short_within_to_pick",
    "ck_picking_lines_status_matches_quantities",
    "ck_picking_differences_quantities_add_up",
):
    register_constraint_error(
        _constraint,
        409,
        "concurrency_conflict",
        "La línea de preparación cambió por otra operación. Reintente.",
    )
for _constraint in (
    "ck_picking_orders_started_coherent",
    "ck_picking_orders_completed_coherent",
    "ck_picking_orders_cancelled_coherent",
    "ck_picking_differences_review_coherent",
):
    register_constraint_error(
        _constraint,
        409,
        "concurrency_conflict",
        "La orden de preparación cambió por otra operación. Reintente.",
    )
register_constraint_error(
    "fk_picking_orders_staging_location_warehouse",
    422,
    "invalid_staging_location",
    "La ubicación de despacho no pertenece al depósito del pedido.",
    field="staging_location_id",
)
for _table in ("picking_lines", "picking_differences"):
    register_constraint_error(
        f"trg_{_table}_tracking", 422, "tracking_required", inventory.TRACKING_MISMATCH
    )


# =========================================================================== helpers
def _can_see(ctx: AuthContext, customer_id: uuid.UUID) -> bool:
    return any(ctx.can_access(code, customer_id) for code in (READ, MANAGE, EXECUTE))


def _visible_picking(ctx: AuthContext, picking_id: uuid.UUID) -> PickingOrder:
    require_internal(ctx, INTERNAL_ONLY)
    picking = db.session.get(PickingOrder, picking_id)
    if picking is None or not _can_see(ctx, picking.customer_id):
        raise NotFoundError(PICKING_NOT_FOUND)
    return picking


def _lock_picking(picking_id: uuid.UUID) -> PickingOrder:
    picking = db.session.scalar(
        sa.select(PickingOrder)
        .where(PickingOrder.id == picking_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if picking is None:
        raise NotFoundError(PICKING_NOT_FOUND)
    db.session.expire(picking, ["lines"])
    return picking


def _lock_with_order(
    ctx: AuthContext, picking_id: uuid.UUID, permission: str
) -> tuple[Order, PickingOrder]:
    """Lock the order (lines, reservations) and then the picking order."""
    visible = _visible_picking(ctx, picking_id)
    if not ctx.can_access(permission, visible.customer_id):
        raise scope_violation()
    order = orders.lock_order(visible.order_id)
    return order, _lock_picking(picking_id)


def _ensure_open(picking: PickingOrder, code: str, message: str) -> None:
    if picking.status not in OPEN_STATUSES:
        raise ConflictError(message, code=code, details={"status": picking.status})


def assignable_users_query(customer_id: uuid.UUID) -> Any:
    """Active internal users holding ``picking.execute`` globally or on ``customer_id``."""
    holders = (
        sa.select(UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            Role.is_active.is_(True),
            Permission.code == EXECUTE,
            sa.or_(UserRole.customer_id.is_(None), UserRole.customer_id == customer_id),
        )
    )
    return sa.select(User).where(
        User.is_active.is_(True), User.customer_id.is_(None), User.id.in_(holders)
    )


def _resolve_assignee(user_id: uuid.UUID, customer_id: uuid.UUID, field_name: str) -> User:
    user = db.session.scalar(assignable_users_query(customer_id).where(User.id == user_id))
    if user is None:
        message = "El usuario no existe, está inactivo o no puede preparar pedidos de este cliente."
        raise ValidationError(
            message, code="invalid_assignee", details=field_error(field_name, message)
        )
    return user


def _staging_location(order: Order, location_id: uuid.UUID) -> Location:
    location = warehouses.get_location_reference(location_id, "staging_location_id")
    if (
        location.warehouse_id != order.warehouse_id
        or location.location_type != "SPECIAL"
        or location.special_purpose != STAGING_PURPOSE
    ):
        message = "Indique una ubicación especial de despacho (DISPATCH) del depósito del pedido."
        raise ValidationError(
            message,
            code="invalid_staging_location",
            details=field_error("staging_location_id", message),
        )
    locked = warehouses.lock_locations([location.id])[location.id]
    warehouses.validate_location_state(
        locked,
        warehouse_id=order.warehouse_id,
        customer_id=order.customer_id,
        field="staging_location_id",
    )
    return locked


def _payload(picking: PickingOrder, **extra: Any) -> dict[str, Any]:
    return {
        "picking_order_id": picking.id,
        "number": picking.number,
        "order_id": picking.order_id,
        **extra,
    }


def _record_all(events: list[tuple[str, uuid.UUID, uuid.UUID, dict[str, Any]]]) -> None:
    for event_type, actor, customer_id, payload in events:
        orders._record(event_type, actor, customer_id, orders._jsonable(payload))


# =========================================================================== reads
def get_picking(ctx: AuthContext, picking_id: uuid.UUID) -> PickingOrder:
    return _visible_picking(ctx, picking_id)


def list_pickings(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    require_internal(ctx, INTERNAL_ONLY)
    p = PickingOrder
    stmt = apply_customer_filter(sa.select(p), p.customer_id, ctx, READ)
    if args.get("customer_id") is not None:
        stmt = stmt.where(p.customer_id == resolve_target_customer(ctx, READ, args["customer_id"]))
    for name in ("warehouse_id", "status", "order_id"):
        if args.get(name) is not None:
            stmt = stmt.where(getattr(p, name) == args[name])
    if args.get("assigned_to_me") is True:
        stmt = stmt.where(p.assigned_to_id == ctx.user_id)
    elif args.get("assigned_to_me") is False:
        stmt = stmt.where(sa.or_(p.assigned_to_id.is_(None), p.assigned_to_id != ctx.user_id))
    if args.get("q"):
        pattern = like_pattern(args["q"])
        order_numbers = sa.select(Order.id).where(Order.number.ilike(pattern, escape="\\"))
        stmt = stmt.where(
            sa.or_(p.number.ilike(pattern, escape="\\"), p.order_id.in_(order_numbers))
        )
    stmt = stmt.order_by(p.created_at.desc(), sa.func.length(p.number).desc(), p.number.desc())
    return paginate(stmt, args["page"], args["page_size"])


def assignable_users(ctx: AuthContext, picking_id: uuid.UUID) -> list[User]:
    picking = _visible_picking(ctx, picking_id)
    if not ctx.can_access(MANAGE, picking.customer_id):
        raise scope_violation()
    return list(
        db.session.scalars(
            assignable_users_query(picking.customer_id).order_by(
                User.first_name, User.last_name, User.id
            )
        )
    )


# =========================================================================== create
def create_picking(ctx: AuthContext, order_id: uuid.UUID, data: dict[str, Any]) -> PickingOrder:
    order = orders.lock_order_for(ctx, order_id, MANAGE, INTERNAL_ONLY)
    if order.status == "CANCELLED":
        raise ConflictError("El pedido está cancelado.", code="order_cancelled")
    assignee = None
    if data.get("assigned_to_id") is not None:
        assignee = _resolve_assignee(data["assigned_to_id"], order.customer_id, "assigned_to_id")
    lines = orders.order_lines(order)
    if data.get("line_ids"):
        by_id = {line.id: line for line in lines}
        selected = []
        for index, line_id in enumerate(dict.fromkeys(data["line_ids"])):
            if line_id not in by_id:
                message = "La línea no pertenece al pedido."
                raise ValidationError(message, details=field_error(f"line_ids.{index}", message))
            selected.append(by_id[line_id])
        lines = selected
    staging = _staging_location(order, data["staging_location_id"])

    # Allocations already in an open picking (pending lines) are not repeated.
    taken = set(
        db.session.scalars(
            sa.select(PickingLine.reservation_allocation_id).where(
                PickingLine.order_id == order.id,
                PickingLine.status == "PENDING",
                PickingLine.reservation_allocation_id.is_not(None),
            )
        )
    )
    candidates: list[tuple[OrderLine, InventoryReservationAllocation, Location]] = []
    for line in lines:
        if orders.pending(line) <= 0:
            continue
        reservation = orders.line_reservation(line)
        if reservation is None or reservation.status != "ACTIVE":
            continue
        for allocation in reservation.allocations:
            if allocation.id in taken or allocation.quantity <= 0:
                continue
            location = db.session.get(Location, allocation.location_id)
            # Picked goods already wait at a dispatch staging area.
            if location.special_purpose == STAGING_PURPOSE:
                continue
            candidates.append((line, allocation, location))
    if not candidates:
        raise ConflictError(
            "No hay existencia reservada pendiente de preparar en el pedido.",
            code="nothing_to_pick",
        )

    def walk_key(item: tuple[OrderLine, InventoryReservationAllocation, Location]) -> Any:
        line, allocation, location = item
        product = db.session.get(Product, line.product_id)
        return (location.full_code, product.sku, str(allocation.lot_id or ""), str(allocation.id))

    candidates.sort(key=walk_key)
    picking = PickingOrder(
        id=uuid.uuid4(),
        order_id=order.id,
        customer_id=order.customer_id,
        warehouse_id=order.warehouse_id,
        staging_location_id=staging.id,
        status="PENDING",
        assigned_to_id=assignee.id if assignee else None,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(picking)
    db.session.flush()
    for sequence, (line, allocation, _) in enumerate(candidates, start=1):
        db.session.add(
            PickingLine(
                id=uuid.uuid4(),
                picking_order_id=picking.id,
                customer_id=order.customer_id,
                order_id=order.id,
                order_line_id=line.id,
                product_id=line.product_id,
                lot_id=allocation.lot_id,
                serial_id=allocation.serial_id,
                reservation_allocation_id=allocation.id,
                from_location_id=allocation.location_id,
                quantity_to_pick=allocation.quantity,
                status="PENDING",
                sequence=sequence,
            )
        )
    db.session.flush()
    change = orders.update_order_status(order, ctx.user_id)
    summary = [
        {
            "order_line_id": line.id,
            "allocation_id": allocation.id,
            "location_id": allocation.location_id,
            "quantity": orders.fmt(allocation.quantity),
        }
        for line, allocation, _ in candidates
    ]
    orders.record_order_event(
        order,
        "picking_created",
        ctx.user_id,
        status_change=change,
        data={"picking_order_id": picking.id, "picking_number": picking.number, "lines": summary},
    )
    picking_id = picking.id
    events = [
        (
            EVENT_CREATED,
            ctx.user_id,
            order.customer_id,
            _payload(
                picking,
                order_number=order.number,
                staging_location_id=staging.id,
                assigned_to_id=picking.assigned_to_id,
                lines=summary,
            ),
        )
    ]
    db.session.commit()
    _record_all(events)
    return get_picking(ctx, picking_id)


# =========================================================================== assignment / start
def assign_picking(ctx: AuthContext, picking_id: uuid.UUID, data: dict[str, Any]) -> PickingOrder:
    visible = _visible_picking(ctx, picking_id)
    if not ctx.can_access(MANAGE, visible.customer_id):
        raise scope_violation()
    picking = _lock_picking(picking_id)
    _ensure_open(picking, "picking_not_open", "La orden de preparación ya está cerrada.")
    assignee = _resolve_assignee(data["assigned_to_id"], picking.customer_id, "assigned_to_id")
    previous = picking.assigned_to_id
    if previous == assignee.id:
        db.session.rollback()
        return get_picking(ctx, picking_id)
    picking.assigned_to_id = assignee.id
    picking.updated_by_id = ctx.user_id
    db.session.flush()
    events = [
        (
            EVENT_ASSIGNED,
            ctx.user_id,
            picking.customer_id,
            _payload(picking, assigned_to_id=assignee.id, previous_assigned_to_id=previous),
        )
    ]
    db.session.commit()
    _record_all(events)
    return get_picking(ctx, picking_id)


def _check_assignee(ctx: AuthContext, picking: PickingOrder) -> None:
    if (
        picking.assigned_to_id is not None
        and picking.assigned_to_id != ctx.user_id
        and not ctx.can_access(MANAGE, picking.customer_id)
    ):
        raise ForbiddenError(
            "La orden de preparación está asignada a otro usuario.",
            code="picking_assigned_to_other",
        )


def start_picking(ctx: AuthContext, picking_id: uuid.UUID) -> PickingOrder:
    visible = _visible_picking(ctx, picking_id)
    if not ctx.can_access(EXECUTE, visible.customer_id):
        raise scope_violation()
    picking = _lock_picking(picking_id)
    if picking.status != "PENDING":
        raise ConflictError(
            "Solo se inicia una orden de preparación pendiente.",
            code="picking_not_pending",
            details={"status": picking.status},
        )
    _check_assignee(ctx, picking)
    if picking.assigned_to_id is None:
        picking.assigned_to_id = ctx.user_id
    picking.status = "IN_PROGRESS"
    picking.started_at = sa.func.now()
    picking.updated_by_id = ctx.user_id
    db.session.flush()
    events = [
        (
            EVENT_STARTED,
            ctx.user_id,
            picking.customer_id,
            _payload(picking, assigned_to_id=picking.assigned_to_id),
        )
    ]
    db.session.commit()
    _record_all(events)
    return get_picking(ctx, picking_id)


# =========================================================================== confirm
def _mismatch(field_name: str, message: str) -> ConflictError:
    return ConflictError(message, code="picking_mismatch", details=field_error(field_name, message))


def confirm_line(
    ctx: AuthContext, picking_id: uuid.UUID, line_id: uuid.UUID, data: dict[str, Any]
) -> PickingOrder:
    order, picking = _lock_with_order(ctx, picking_id, EXECUTE)
    line = db.session.scalar(
        sa.select(PickingLine)
        .where(PickingLine.id == line_id, PickingLine.picking_order_id == picking.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if line is None:
        raise NotFoundError(LINE_NOT_FOUND)
    if picking.status != "IN_PROGRESS":
        raise ConflictError(
            "La orden de preparación no está en curso.",
            code="picking_not_in_progress",
            details={"status": picking.status},
        )
    _check_assignee(ctx, picking)
    if line.status != "PENDING":
        raise ConflictError(
            "La línea de preparación ya fue confirmada.",
            code="picking_line_already_confirmed",
            details={"status": line.status},
        )

    product = db.session.get(Product, line.product_id)
    picked = data["picked_quantity"]
    if picked > line.quantity_to_pick:
        message = f"No puede superar la cantidad a preparar ({orders.fmt(line.quantity_to_pick)})."
        raise ValidationError(message, details=field_error("picked_quantity", message))
    inventory.check_quantity(product, picked, "picked_quantity")
    short = line.quantity_to_pick - picked
    reason = data.get("difference_reason")
    if short > 0 and not reason:
        message = "Indique el motivo de la diferencia (cantidad recogida menor a la indicada)."
        raise ValidationError(message, details=field_error("difference_reason", message))
    for field_name, expected, label in (
        ("lot_id", line.lot_id, "El lote no coincide con el sugerido."),
        ("serial_id", line.serial_id, "La serie no coincide con la sugerida."),
        ("from_location_id", line.from_location_id, "La ubicación no coincide con la sugerida."),
    ):
        if data.get(field_name) is not None and data[field_name] != expected:
            raise _mismatch(field_name, label)

    order_line = db.session.get(OrderLine, line.order_line_id)
    reservation = orders.line_reservation(order_line)
    allocation = (
        db.session.get(InventoryReservationAllocation, line.reservation_allocation_id)
        if line.reservation_allocation_id is not None
        else None
    )
    if (
        reservation is None
        or reservation.status != "ACTIVE"
        or allocation is None
        or allocation.reservation_id != reservation.id
        or allocation.location_id != line.from_location_id
        or allocation.quantity < line.quantity_to_pick
    ):
        raise ConflictError(
            "La reserva de la línea cambió: cancele la preparación y vuelva a generarla.",
            code="reservation_changed",
        )

    # Locations: the staging area receives (ingress rules, capacity) and the origin is an outbound.
    staging = db.session.get(Location, picking.staging_location_id)
    if picked > 0:
        staging = warehouses.validate_ingress(
            [warehouses.Ingress(staging, [(product, picked)], "staging_location_id")],
            customer_id=order.customer_id,
            warehouse_id=order.warehouse_id,
        )[staging.id]
        warehouses.check_outbound([(line.from_location_id, "from_location_id")])

    difference_reason = reason if short > 0 else None
    status_reason = None
    if short > 0:
        status_reason = f"Diferencia de picking {picking.number}: {difference_reason}"
        if data.get("difference_notes"):
            status_reason = f"{status_reason} - {data['difference_notes']}"
        status_reason = status_reason[:500]
    source_balance = db.session.get(InventoryBalance, allocation.balance_id)
    lot_id, serial_id, origin_id = (
        source_balance.lot_id,
        source_balance.serial_id,
        allocation.location_id,
    )
    movements = inventory.settle_pick(
        ctx.user_id,
        reservation=reservation,
        allocation=allocation,
        picked=picked,
        short=short,
        staging=staging,
        short_reason=status_reason,
        reference_type=MOVEMENT_REFERENCE,
        reference_id=str(picking.id),
        reference_number=picking.number,
    )
    db.session.refresh(reservation)
    if reservation.status != "ACTIVE":
        order_line.reservation_id = None

    line.picked_quantity = picked
    line.short_quantity = short
    line.status = "PICKED" if short == 0 else ("SHORT" if picked == 0 else "PARTIAL")
    line.difference_reason = difference_reason
    line.difference_notes = data.get("difference_notes")
    line.picked_by_id = ctx.user_id
    line.picked_at = sa.func.now()
    order_line.picked_quantity = order_line.picked_quantity + picked
    picking.updated_by_id = ctx.user_id
    db.session.flush()

    difference = None
    if short > 0:
        difference = PickingDifference(
            id=uuid.uuid4(),
            picking_line_id=line.id,
            picking_order_id=picking.id,
            order_id=order.id,
            customer_id=order.customer_id,
            product_id=line.product_id,
            lot_id=lot_id,
            serial_id=serial_id,
            location_id=origin_id,
            expected_quantity=line.quantity_to_pick,
            picked_quantity=picked,
            missing_quantity=short,
            reason=difference_reason,
            notes=data.get("difference_notes"),
            reported_by_id=ctx.user_id,
        )
        db.session.add(difference)
        db.session.flush()

    change = orders.update_order_status(order, ctx.user_id)
    line_data = {
        "picking_order_id": picking.id,
        "picking_number": picking.number,
        "picking_line_id": line.id,
        "order_line_id": order_line.id,
        "product_id": line.product_id,
        "from_location_id": origin_id,
        "staging_location_id": picking.staging_location_id,
        "quantity_to_pick": line.quantity_to_pick,
        "picked_quantity": picked,
        "short_quantity": short,
        "difference_reason": difference_reason,
        "movement_ids": [m.id for m in movements],
    }
    if difference is not None:
        line_data["difference_id"] = difference.id
        line_data["difference_number"] = difference.number
    orders.record_order_event(
        order,
        "picking_line_confirmed" if short == 0 else "picking_difference",
        ctx.user_id,
        status_change=change,
        notes=data.get("difference_notes") if short > 0 else None,
        data=line_data,
    )
    events = [(EVENT_LINE_CONFIRMED, ctx.user_id, order.customer_id, line_data)]
    if difference is not None:
        events.append(
            (
                EVENT_DIFFERENCE_REPORTED,
                ctx.user_id,
                order.customer_id,
                {
                    "difference_id": difference.id,
                    "number": difference.number,
                    "picking_order_id": picking.id,
                    "order_id": order.id,
                    "product_id": line.product_id,
                    "location_id": origin_id,
                    "missing_quantity": short,
                    "reason": difference_reason,
                },
            )
        )
    db.session.commit()
    _record_all(events)
    return get_picking(ctx, picking_id)


# =========================================================================== complete / cancel
def complete_picking(ctx: AuthContext, picking_id: uuid.UUID) -> PickingOrder:
    order, picking = _lock_with_order(ctx, picking_id, EXECUTE)
    if picking.status != "IN_PROGRESS":
        raise ConflictError(
            "La orden de preparación no está en curso.",
            code="picking_not_in_progress",
            details={"status": picking.status},
        )
    _check_assignee(ctx, picking)
    pending_lines = [line.id for line in picking.lines if line.status == "PENDING"]
    if pending_lines:
        raise ConflictError(
            "Hay líneas de preparación sin confirmar.",
            code="picking_lines_pending",
            details={"pending_line_ids": [str(i) for i in pending_lines]},
        )
    picking.status = "COMPLETED"
    picking.completed_at = sa.func.now()
    picking.updated_by_id = ctx.user_id
    db.session.flush()
    change = orders.update_order_status(order, ctx.user_id)
    totals = {
        "picked": sum((line.picked_quantity for line in picking.lines), ZERO),
        "short": sum((line.short_quantity for line in picking.lines), ZERO),
    }
    orders.record_order_event(
        order,
        "picking_completed",
        ctx.user_id,
        status_change=change,
        data={"picking_order_id": picking.id, "picking_number": picking.number, **totals},
    )
    events = [
        (
            EVENT_COMPLETED,
            ctx.user_id,
            picking.customer_id,
            _payload(picking, order_status=order.status, **totals),
        )
    ]
    emit(
        "order.picked",
        picking.customer_id,
        "picking_order",
        picking.id,
        {
            "picking_order_id": picking.id,
            "number": picking.number,
            "order_id": picking.order_id,
            "order_status": order.status,
        },
    )
    db.session.commit()
    _record_all(events)
    return get_picking(ctx, picking_id)


def cancel_picking(ctx: AuthContext, picking_id: uuid.UUID, data: dict[str, Any]) -> PickingOrder:
    order, picking = _lock_with_order(ctx, picking_id, MANAGE)
    if picking.status not in OPEN_STATUSES:
        raise ConflictError(
            "Solo se cancela una orden de preparación pendiente o en curso.",
            code="picking_not_cancellable",
            details={"status": picking.status},
        )
    lines = list(
        db.session.scalars(
            sa.select(PickingLine)
            .where(PickingLine.picking_order_id == picking.id)
            .order_by(PickingLine.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    cancelled = []
    for line in lines:
        if line.status == "PENDING":
            line.status = "CANCELLED"
            cancelled.append(line.id)
    previous = picking.status
    picking.status = "CANCELLED"
    picking.cancelled_at = sa.func.now()
    picking.cancelled_reason = data["reason"]
    picking.updated_by_id = ctx.user_id
    db.session.flush()
    change = orders.update_order_status(order, ctx.user_id)
    orders.record_order_event(
        order,
        "picking_cancelled",
        ctx.user_id,
        status_change=change,
        notes=data["reason"],
        data={
            "picking_order_id": picking.id,
            "picking_number": picking.number,
            "cancelled_line_ids": cancelled,
        },
    )
    events = [
        (
            EVENT_CANCELLED,
            ctx.user_id,
            picking.customer_id,
            _payload(
                picking,
                from_status=previous,
                reason=data["reason"],
                cancelled_line_ids=cancelled,
                order_status=order.status,
            ),
        )
    ]
    db.session.commit()
    _record_all(events)
    return get_picking(ctx, picking_id)


# =========================================================================== differences
def list_differences(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    require_internal(ctx, INTERNAL_ONLY)
    d = PickingDifference
    stmt = apply_customer_filter(sa.select(d), d.customer_id, ctx, READ)
    if args.get("customer_id") is not None:
        stmt = stmt.where(d.customer_id == resolve_target_customer(ctx, READ, args["customer_id"]))
    if args.get("warehouse_id") is not None:
        stmt = stmt.where(
            d.picking_order_id.in_(
                sa.select(PickingOrder.id).where(PickingOrder.warehouse_id == args["warehouse_id"])
            )
        )
    if args.get("order_id") is not None:
        stmt = stmt.where(d.order_id == args["order_id"])
    if args.get("reviewed") is not None:
        stmt = stmt.where(d.reviewed.is_(args["reviewed"]))
    stmt = stmt.order_by(d.reported_at.desc(), sa.func.length(d.number).desc(), d.number.desc())
    return paginate(stmt, args["page"], args["page_size"])


def review_difference(
    ctx: AuthContext, difference_id: uuid.UUID, data: dict[str, Any]
) -> PickingDifference:
    require_internal(ctx, INTERNAL_ONLY)
    difference = db.session.get(PickingDifference, difference_id)
    if difference is None or not (
        _can_see(ctx, difference.customer_id)
        or ctx.can_access(ORDERS_MANAGE, difference.customer_id)
    ):
        raise NotFoundError(DIFFERENCE_NOT_FOUND)
    if not ctx.can_access(ORDERS_MANAGE, difference.customer_id):
        raise scope_violation()
    order = orders.lock_order(difference.order_id)
    difference = db.session.scalar(
        sa.select(PickingDifference)
        .where(PickingDifference.id == difference_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if difference.reviewed:
        raise ConflictError("La diferencia ya fue revisada.", code="difference_already_reviewed")
    difference.reviewed = True
    difference.reviewed_by_id = ctx.user_id
    difference.reviewed_at = sa.func.now()
    difference.review_notes = data["notes"]
    db.session.flush()
    payload = {
        "difference_id": difference.id,
        "number": difference.number,
        "picking_order_id": difference.picking_order_id,
        "order_id": difference.order_id,
        "notes": data["notes"],
    }
    orders.record_order_event(
        order, "picking_difference_reviewed", ctx.user_id, notes=data["notes"], data=payload
    )
    events = [(EVENT_DIFFERENCE_REVIEWED, ctx.user_id, order.customer_id, payload)]
    db.session.commit()
    _record_all(events)
    return db.session.get(PickingDifference, difference_id)  # type: ignore[return-value]
