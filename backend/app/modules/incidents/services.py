"""Incidents, incident types, comments and evidences (Etapa 8).

Decisions (see ``docs/etapa8-incidencias-contrato.md``)
- An incident never modifies confirmed operations: resolving only records the resolution and may
  *reference* a compensating record (movement, receipt, shipment, attempt, order) of the same
  customer. Corrections are made with the procedures of each module.
- Every write is ONE transaction: the incident row is locked ``FOR UPDATE``, the state is
  re-checked with the lock held, the history (``incident_events``) is written in the same
  transaction and the Mongo audit is recorded after the commit (best effort).
- Write order required by the database triggers: resolution INSERT before the incident goes to
  RESOLVED; incident CLOSED before the ``closure_*`` of the resolution; reopening is ONE UPDATE.
- Isolation: every read is filtered by ``customer_id`` (404 outside the scope). Customers only see
  their own incidents, without internal comments / events, internal notes or the assignee id data
  of the history; carrier users have no access.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.core import uploads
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
    INTERNAL_USER_REQUIRED,
    apply_customer_filter,
    require_internal,
    resolve_target_customer,
    scope_violation,
)
from app.extensions import db
from app.modules.customers.models import Customer
from app.modules.deliveries.models import DeliveryAttempt
from app.modules.incidents.models import (
    OCCURRED_FUTURE_TOLERANCE_SECONDS,
    PRIORITIES,
    RELATED_COLUMNS,
    Incident,
    IncidentComment,
    IncidentEvent,
    IncidentEvidence,
    IncidentResolution,
    IncidentType,
)
from app.modules.inventory.models import InventoryMovement
from app.modules.lots.models import Lot, Serial
from app.modules.notifications.emit import emit
from app.modules.orders.models import Order
from app.modules.picking.models import PickingOrder
from app.modules.products.models import Product
from app.modules.receipts.models import Receipt, ReceiptDiscrepancy, ReceiptOrder
from app.modules.shipments.models import Dispatch, Shipment
from app.modules.users.models import Permission, Role, RolePermission, User, UserRole
from app.modules.warehouses.models import Warehouse

READ = "incidents.read"
CREATE = "incidents.create"
MANAGE = "incidents.manage"
APPROVE_CLOSURE = "incidents.approve_closure"
REOPEN = "incidents.reopen"
CONFIGURE = "incidents.configure"

EVIDENCE_AREA = "incidents"
CLOCK_TOLERANCE = timedelta(seconds=OCCURRED_FUTURE_TOLERANCE_SECONDS)

INCIDENT_NOT_FOUND = "La incidencia no existe."
TYPE_NOT_FOUND = "El tipo de incidencia no existe."
EVIDENCE_NOT_FOUND = "La evidencia no existe."
INTERNAL_ONLY_CONFIGURE = "Solo los usuarios internos configuran tipos de incidencia."
INTERNAL_ONLY_MANAGE = "Solo los usuarios internos gestionan incidencias."
NO_CARRIER = "Los usuarios de transportista no acceden a incidencias."

EVENT_TYPE_CREATED = "incident_type_created"
EVENT_TYPE_UPDATED = "incident_type_updated"
EVENT_TYPE_DISABLED = "incident_type_disabled"
EVENT_TYPE_ENABLED = "incident_type_enabled"
EVENT_CREATED = "incident_created"
EVENT_ASSIGNED = "incident_assigned"
EVENT_STATUS_CHANGED = "incident_status_changed"
EVENT_PRIORITY_CHANGED = "incident_priority_changed"
EVENT_RESOLVED = "incident_resolved"
EVENT_CLOSED = "incident_closed"
EVENT_REOPENED = "incident_reopened"
EVENT_COMMENT_ADDED = "incident_comment_added"
EVENT_EVIDENCE_ADDED = "incident_evidence_added"
EVENT_EVIDENCE_VOIDED = "incident_evidence_voided"

ASSIGNABLE_STATUSES = ("OPEN", "IN_ANALYSIS", "ASSIGNED", "IN_RESOLUTION", "REOPENED")
PRIORITY_EDITABLE_STATUSES = ASSIGNABLE_STATUSES
# (from, to) pairs of ``POST /transition`` (assign / resolve / close / reopen: own endpoints).
MANUAL_TRANSITIONS = frozenset(
    {
        ("OPEN", "IN_ANALYSIS"),
        ("REOPENED", "IN_ANALYSIS"),
        ("ASSIGNED", "IN_ANALYSIS"),
        ("IN_ANALYSIS", "IN_RESOLUTION"),
        ("ASSIGNED", "IN_RESOLUTION"),
        ("REOPENED", "IN_RESOLUTION"),
        ("IN_RESOLUTION", "IN_ANALYSIS"),
    }
)

_STATE_CHANGED = (
    "La incidencia cambió de estado o ya no admite la operación. Actualice y reintente."
)
for _constraint, _status, _code, _message in (
    (
        "uq_incident_types_code",
        409,
        "incident_type_code_already_exists",
        "Ya existe un tipo con ese código.",
    ),
    (
        "trg_incidents_type_inactive",
        409,
        "incident_type_inactive",
        "El tipo de incidencia está inactivo.",
    ),
    (
        "trg_incidents_future",
        422,
        "future_date_not_allowed",
        "La fecha del hecho no puede ser futura.",
    ),
    ("trg_incidents_transition", 409, "invalid_incident_transition", _STATE_CHANGED),
    ("trg_incidents_resolved_frozen", 409, "incident_not_editable", _STATE_CHANGED),
    ("trg_incidents_resolution_required", 409, "invalid_incident_transition", _STATE_CHANGED),
    (
        "trg_incidents_closure_segregation",
        409,
        "closure_requires_different_user",
        "El cierre requiere un usuario distinto de quien resolvió.",
    ),
    ("trg_incident_resolutions_state", 409, "invalid_incident_transition", _STATE_CHANGED),
    ("trg_incident_resolutions_one_per_cycle", 409, "invalid_incident_transition", _STATE_CHANGED),
    ("trg_incident_resolutions_closure_state", 409, "invalid_incident_transition", _STATE_CHANGED),
    (
        "trg_incident_evidences_incident_closed",
        409,
        "incident_not_editable",
        "La incidencia está cerrada: no admite nuevas evidencias.",
    ),
    (
        "trg_incident_evidences_already_voided",
        409,
        "evidence_already_voided",
        "La evidencia ya está anulada.",
    ),
):
    register_constraint_error(_constraint, _status, _code, _message)


# =========================================================================== helpers
def _now() -> datetime:
    return datetime.now(UTC)


def _db_now() -> datetime:
    return db.session.scalar(sa.select(sa.func.now()))  # type: ignore[return-value]


def _field_error(field_name: str, message: str, code: str = "validation_error") -> ValidationError:
    return ValidationError(message, code=code, details=field_error(field_name, message))


def _json(value: Any) -> Any:
    """JSONB-friendly copy (UUID / Decimal / datetime -> str)."""
    if isinstance(value, dict):
        return {str(k): _json(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [_json(v) for v in value]
    if isinstance(value, uuid.UUID | Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


@dataclass
class _Events:
    """Mongo audit events to record after the commit (best effort)."""

    items: list[tuple[str, uuid.UUID | None, Any, dict[str, Any]]]

    def __init__(self) -> None:
        self.items = []

    def add(
        self, event_type: str, actor: uuid.UUID | None, customer_id: Any, payload: dict[str, Any]
    ) -> None:
        self.items.append((event_type, actor, customer_id, payload))

    def record(self) -> None:
        for event_type, actor, customer_id, payload in self.items:
            EventStore.record(
                event_type, actor_user_id=actor, customer_id=customer_id, payload=payload
            )


def _reject_carrier(ctx: AuthContext) -> None:
    if ctx.is_carrier:
        raise ForbiddenError(NO_CARRIER, code="forbidden")


def _internal_with(ctx: AuthContext, permission: str, message: str) -> None:
    """403 ``internal_user_required`` / 403 ``forbidden`` (permission) for write actions."""
    _reject_carrier(ctx)
    require_internal(ctx, message)
    if not ctx.has(permission):
        raise ForbiddenError(details={"required_permissions": [permission]})


def _is_masked(ctx: AuthContext) -> bool:
    return not ctx.is_internal


# =========================================================================== related operations
@dataclass(frozen=True)
class _Related:
    column: str
    model: Any
    permissions: tuple[str, ...]
    label: Callable[[Any], str | None] = lambda _row: None


RELATED: dict[str, _Related] = {
    "RECEIPT_ORDER": _Related(
        "receipt_order_id", ReceiptOrder, ("receipts.read",), lambda r: r.supplier_name
    ),
    "RECEIPT": _Related("receipt_id", Receipt, ("receipts.read",)),
    "RECEIPT_DISCREPANCY": _Related(
        "receipt_discrepancy_id",
        ReceiptDiscrepancy,
        ("receipts.read",),
        lambda r: r.discrepancy_type,
    ),
    "ORDER": _Related("order_id", Order, ("orders.read", "orders.manage")),
    "PICKING_ORDER": _Related(
        "picking_order_id", PickingOrder, ("picking.read", "picking.manage", "picking.execute")
    ),
    "SHIPMENT": _Related(
        "shipment_id",
        Shipment,
        ("shipments.read", "shipments.manage", "shipments.track"),
        lambda r: r.tracking_code,
    ),
    "DELIVERY_ATTEMPT": _Related(
        "delivery_attempt_id",
        DeliveryAttempt,
        ("deliveries.read", "deliveries.record", "deliveries.manage"),
        lambda r: f"Intento {r.attempt_number}",
    ),
    "DISPATCH": _Related("dispatch_id", Dispatch, ("shipments.read", "shipments.manage")),
}
RELATED_BY_COLUMN = {spec.column: (name, spec) for name, spec in RELATED.items()}
assert set(RELATED_BY_COLUMN) == set(RELATED_COLUMNS)  # noqa: S101 - import-time sanity check


def _related_ref(incident: Incident) -> tuple[str, uuid.UUID] | None:
    for column, (name, _spec) in RELATED_BY_COLUMN.items():
        value = getattr(incident, column)
        if value is not None:
            return name, value
    return None


def _invalid_related(message: str) -> ValidationError:
    return _field_error("related.id", message, code="invalid_related_reference")


def _resolve_related(
    ctx: AuthContext, customer_id: uuid.UUID, related: dict[str, Any]
) -> tuple[str, uuid.UUID, uuid.UUID | None]:
    """Validate the related operation: it exists, belongs to the customer and is inside the
    caller's scope. Returns ``(column, id, warehouse_id)``. 422 ``invalid_related_reference``."""
    spec = RELATED[related["type"]]
    entity = db.session.get(spec.model, related["id"])
    message = "La operación relacionada no existe o no corresponde al cliente."
    if entity is None:
        raise _invalid_related(message)
    if related["type"] == "DISPATCH":
        if not ctx.is_internal:  # dispatches are an internal-only module
            raise _invalid_related(message)
        shipment_ids = list(
            db.session.scalars(
                sa.select(Shipment.id).where(
                    Shipment.dispatch_id == entity.id, Shipment.customer_id == customer_id
                )
            )
        )
        if not shipment_ids or not any(
            ctx.can_access(code, customer_id) for code in spec.permissions
        ):
            raise _invalid_related(message)
        return spec.column, entity.id, entity.warehouse_id
    if entity.customer_id != customer_id:
        raise _invalid_related(message)
    if not any(ctx.can_access(code, entity.customer_id) for code in spec.permissions):
        raise _invalid_related(message)
    warehouse_id = getattr(entity, "warehouse_id", None)
    if related["type"] == "DELIVERY_ATTEMPT":
        warehouse_id = db.session.scalar(
            sa.select(Shipment.warehouse_id).where(Shipment.id == entity.shipment_id)
        )
    return spec.column, entity.id, warehouse_id


def _related_views(incidents: list[Incident]) -> dict[uuid.UUID, dict[str, Any]]:
    """``related {type, id, number, label}`` per incident (one query per operation type)."""
    by_type: dict[str, dict[uuid.UUID, uuid.UUID]] = {}
    for incident in incidents:
        ref = _related_ref(incident)
        if ref is not None:
            by_type.setdefault(ref[0], {})[incident.id] = ref[1]
    result: dict[uuid.UUID, dict[str, Any]] = {}
    for type_name, mapping in by_type.items():
        spec = RELATED[type_name]
        rows = {
            row.id: row
            for row in db.session.scalars(
                sa.select(spec.model).where(spec.model.id.in_(set(mapping.values())))
            )
        }
        for incident_id, entity_id in mapping.items():
            row = rows.get(entity_id)
            result[incident_id] = {
                "type": type_name,
                "id": entity_id,
                "number": getattr(row, "number", None),
                "label": spec.label(row) if row is not None else None,
            }
    return result


# =========================================================================== views
def _decorate(ctx: AuthContext, incidents: list[Incident]) -> list[Incident]:
    """Transient attributes of the incident payload (names, codes, related, masking)."""
    if not incidents:
        return incidents
    customers = dict(
        db.session.execute(
            sa.select(Customer.id, Customer.business_name).where(
                Customer.id.in_({i.customer_id for i in incidents})
            )
        ).all()
    )
    warehouse_ids = {i.warehouse_id for i in incidents if i.warehouse_id}
    warehouses = (
        dict(
            db.session.execute(
                sa.select(Warehouse.id, Warehouse.code).where(Warehouse.id.in_(warehouse_ids))
            ).all()
        )
        if warehouse_ids
        else {}
    )
    product_ids = {i.product_id for i in incidents if i.product_id}
    products = (
        {p.id: p for p in db.session.scalars(sa.select(Product).where(Product.id.in_(product_ids)))}
        if product_ids
        else {}
    )
    lot_ids = {i.lot_id for i in incidents if i.lot_id}
    lots = (
        dict(db.session.execute(sa.select(Lot.id, Lot.lot_code).where(Lot.id.in_(lot_ids))).all())
        if lot_ids
        else {}
    )
    serial_ids = {i.serial_id for i in incidents if i.serial_id}
    serials = (
        dict(
            db.session.execute(
                sa.select(Serial.id, Serial.serial_number).where(Serial.id.in_(serial_ids))
            ).all()
        )
        if serial_ids
        else {}
    )
    related = _related_views(incidents)
    masked = _is_masked(ctx)
    for incident in incidents:
        product = products.get(incident.product_id) if incident.product_id else None
        incident.view_masked = masked  # type: ignore[attr-defined]
        incident.view_customer_name = customers.get(incident.customer_id)  # type: ignore[attr-defined]
        incident.view_warehouse_code = warehouses.get(incident.warehouse_id)  # type: ignore[attr-defined]
        incident.view_product_sku = product.sku if product else None  # type: ignore[attr-defined]
        incident.view_product_name = product.name if product else None  # type: ignore[attr-defined]
        incident.view_lot_code = lots.get(incident.lot_id)  # type: ignore[attr-defined]
        incident.view_serial_number = serials.get(incident.serial_id)  # type: ignore[attr-defined]
        incident.view_related = related.get(incident.id)  # type: ignore[attr-defined]
    return incidents


def _last_resolution(resolutions: list[IncidentResolution]) -> IncidentResolution | None:
    return resolutions[-1] if resolutions else None


def _can_close(ctx: AuthContext, incident: Incident, last: IncidentResolution | None) -> bool:
    if not ctx.is_internal:
        return False
    if incident.type.requires_closure_approval:
        return ctx.can_access(APPROVE_CLOSURE, incident.customer_id) and (
            last is None or last.resolved_by_id != ctx.user_id
        )
    return ctx.can_access(MANAGE, incident.customer_id)


def available_actions(
    ctx: AuthContext, incident: Incident, resolutions: list[IncidentResolution]
) -> list[str]:
    """Actions the caller can run now (state, permissions and segregation of duties)."""
    if not ctx.is_internal:
        return []
    actions: list[str] = []
    status = incident.status
    if ctx.can_access(MANAGE, incident.customer_id):
        if status in ASSIGNABLE_STATUSES:
            actions.append("reassign" if incident.assignee_id else "assign")
        if status in ("OPEN", "ASSIGNED", "REOPENED"):
            actions.append("analyze")
        if status in ("IN_ANALYSIS", "ASSIGNED", "REOPENED") and incident.assignee_id:
            actions.append("start_resolution")
        if status == "IN_RESOLUTION":
            actions.extend(["back_to_analysis", "resolve"])
        if status in PRIORITY_EDITABLE_STATUSES:
            actions.append("change_priority")
    if status == "RESOLVED" and _can_close(ctx, incident, _last_resolution(resolutions)):
        actions.append("close")
    if status in ("RESOLVED", "CLOSED") and ctx.can_access(REOPEN, incident.customer_id):
        actions.append("reopen")
    return actions


def _resolutions_of(incident_id: uuid.UUID) -> list[IncidentResolution]:
    return list(
        db.session.scalars(
            sa.select(IncidentResolution)
            .where(IncidentResolution.incident_id == incident_id)
            .order_by(IncidentResolution.resolved_at, IncidentResolution.id)
        )
    )


def _evidences_of(incident_id: uuid.UUID) -> list[IncidentEvidence]:
    return list(
        db.session.scalars(
            sa.select(IncidentEvidence)
            .where(IncidentEvidence.incident_id == incident_id)
            .order_by(IncidentEvidence.uploaded_at, IncidentEvidence.id)
        )
    )


def _comments_filter(ctx: AuthContext, stmt: Any) -> Any:
    if ctx.is_internal:
        return stmt
    return stmt.where(IncidentComment.is_internal.is_(False))


def _decorate_detail(ctx: AuthContext, incident: Incident) -> Incident:
    _decorate(ctx, [incident])
    masked = _is_masked(ctx)
    evidences = _evidences_of(incident.id)
    resolutions = _resolutions_of(incident.id)
    for row in (*evidences, *resolutions):
        row.view_masked = masked  # type: ignore[attr-defined]
    incident.view_evidences = evidences  # type: ignore[attr-defined]
    incident.view_resolutions = resolutions  # type: ignore[attr-defined]
    incident.view_comments_count = int(  # type: ignore[attr-defined]
        db.session.scalar(
            _comments_filter(
                ctx,
                sa.select(sa.func.count(IncidentComment.id)).where(
                    IncidentComment.incident_id == incident.id
                ),
            )
        )
        or 0
    )
    incident.view_actions = available_actions(ctx, incident, resolutions)  # type: ignore[attr-defined]
    return incident


# =========================================================================== access
def _visible(ctx: AuthContext, incident_id: uuid.UUID) -> Incident:
    _reject_carrier(ctx)
    incident = db.session.get(Incident, incident_id)
    if incident is None or not ctx.can_access(READ, incident.customer_id):
        raise NotFoundError(INCIDENT_NOT_FOUND)
    return incident


def _authorize(ctx: AuthContext, incident_id: uuid.UUID, permission: str) -> Incident:
    """Internal write: 403 (kind of user / permission), 404 (not visible), 403 (scope)."""
    _internal_with(ctx, permission, INTERNAL_ONLY_MANAGE)
    incident = _visible(ctx, incident_id)
    if not ctx.can_access(permission, incident.customer_id):
        raise scope_violation()
    return incident


def _lock(incident_id: uuid.UUID) -> Incident:
    incident = db.session.scalar(
        sa.select(Incident)
        .where(Incident.id == incident_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if incident is None:  # pragma: no cover - incidents are never deleted
        raise NotFoundError(INCIDENT_NOT_FOUND)
    return incident


def _reload(ctx: AuthContext, incident_id: uuid.UUID) -> Incident:
    db.session.expire_all()
    incident = db.session.get(Incident, incident_id)
    return _decorate_detail(ctx, incident)  # type: ignore[arg-type]


def get_incident(ctx: AuthContext, incident_id: uuid.UUID) -> Incident:
    return _decorate_detail(ctx, _visible(ctx, incident_id))


# =========================================================================== types
def _type_or_404(type_id: uuid.UUID) -> IncidentType:
    row = db.session.get(IncidentType, type_id)
    if row is None:
        raise NotFoundError(TYPE_NOT_FOUND)
    return row


def list_types(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    _reject_carrier(ctx)
    stmt = sa.select(IncidentType)
    if args.get("is_active") is not None:
        stmt = stmt.where(IncidentType.is_active.is_(args["is_active"]))
    stmt = stmt.order_by(IncidentType.is_system.desc(), IncidentType.name, IncidentType.code)
    return {"items": list(db.session.scalars(stmt))}


def _configure(ctx: AuthContext) -> None:
    _internal_with(ctx, CONFIGURE, INTERNAL_ONLY_CONFIGURE)
    if not ctx.has_global(CONFIGURE):
        raise scope_violation("La configuración de tipos requiere alcance global.")


def create_type(ctx: AuthContext, data: dict[str, Any]) -> IncidentType:
    _configure(ctx)
    if db.session.scalar(sa.select(IncidentType.id).where(IncidentType.code == data["code"])):
        raise ConflictError(
            "Ya existe un tipo con ese código.",
            code="incident_type_code_already_exists",
            details=field_error("code", "Ya existe un tipo con ese código."),
        )
    row = IncidentType(
        id=uuid.uuid4(),
        code=data["code"],
        name=data["name"],
        description=data.get("description"),
        default_priority=data["default_priority"],
        requires_closure_approval=data["requires_closure_approval"],
        is_system=False,
        is_active=True,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    events = _Events()
    try:
        db.session.add(row)
        db.session.flush()
        events.add(
            EVENT_TYPE_CREATED,
            ctx.user_id,
            None,
            {"type_id": row.id, "code": row.code, "name": row.name},
        )
        type_id = row.id
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    events.record()
    db.session.expire_all()
    return _type_or_404(type_id)


def update_type(ctx: AuthContext, type_id: uuid.UUID, data: dict[str, Any]) -> IncidentType:
    _configure(ctx)
    _type_or_404(type_id)
    events = _Events()
    try:
        row = db.session.scalar(
            sa.select(IncidentType)
            .where(IncidentType.id == type_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        changes: dict[str, Any] = {}
        for name in ("name", "description", "default_priority", "requires_closure_approval"):
            if name in data and getattr(row, name) != data[name]:
                changes[name] = {"from": getattr(row, name), "to": data[name]}
                setattr(row, name, data[name])
        if changes:
            row.updated_by_id = ctx.user_id
            db.session.flush()
            events.add(
                EVENT_TYPE_UPDATED,
                ctx.user_id,
                None,
                {"type_id": row.id, "code": row.code, "changes": changes},
            )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    events.record()
    db.session.expire_all()
    return _type_or_404(type_id)


def set_type_active(ctx: AuthContext, type_id: uuid.UUID, active: bool) -> IncidentType:
    _configure(ctx)
    _type_or_404(type_id)
    events = _Events()
    try:
        row = db.session.scalar(
            sa.select(IncidentType)
            .where(IncidentType.id == type_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row.is_active != active:
            if not active and row.is_system:
                open_count = int(
                    db.session.scalar(
                        sa.select(sa.func.count(Incident.id)).where(
                            Incident.type_id == type_id, Incident.status != "CLOSED"
                        )
                    )
                    or 0
                )
                if open_count:
                    raise ConflictError(
                        "El tipo de sistema tiene incidencias abiertas: ciérrelas antes de "
                        "desactivarlo.",
                        code="incident_type_in_use",
                        details={"open_incidents": open_count},
                    )
            row.is_active = active
            row.updated_by_id = ctx.user_id
            db.session.flush()
            events.add(
                EVENT_TYPE_ENABLED if active else EVENT_TYPE_DISABLED,
                ctx.user_id,
                None,
                {"type_id": row.id, "code": row.code},
            )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    events.record()
    db.session.expire_all()
    return _type_or_404(type_id)


# =========================================================================== assignees
def _eligible_clause(customer_id: uuid.UUID | None) -> Any:
    holds_manage = (
        sa.select(UserRole.id)
        .join(Role, Role.id == UserRole.role_id)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            UserRole.user_id == User.id,
            Role.is_active.is_(True),
            Permission.code == MANAGE,
        )
    )
    if customer_id is not None:
        holds_manage = holds_manage.where(
            sa.or_(UserRole.customer_id.is_(None), UserRole.customer_id == customer_id)
        )
    return sa.and_(
        User.is_active.is_(True),
        User.customer_id.is_(None),
        User.carrier_id.is_(None),
        sa.exists(holds_manage),
    )


def list_assignees(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    """Active internal users that can be assignee (``incidents.manage``) for the customer."""
    _internal_with(ctx, MANAGE, INTERNAL_ONLY_MANAGE)
    customer_id = resolve_target_customer(ctx, MANAGE, args.get("customer_id"))
    stmt = (
        sa.select(User)
        .where(_eligible_clause(customer_id))
        .order_by(User.first_name, User.last_name, User.email)
    )
    return {"items": list(db.session.scalars(stmt))}


def _eligible_assignee(assignee_id: uuid.UUID, customer_id: uuid.UUID) -> User:
    """Active internal user holding ``incidents.manage`` for the customer (422 otherwise)."""
    user = db.session.scalar(
        sa.select(User).where(User.id == assignee_id, _eligible_clause(customer_id))
    )
    if user is None:
        raise _field_error(
            "assignee_id",
            "El responsable debe ser un usuario interno activo con permiso de gestión de "
            "incidencias.",
            code="assignee_not_eligible",
        )
    return user


# =========================================================================== list / summary
def _scoped(ctx: AuthContext, customer_id: uuid.UUID | None) -> Any:
    stmt = apply_customer_filter(sa.select(Incident), Incident.customer_id, ctx, READ)
    if customer_id is not None:
        stmt = stmt.where(Incident.customer_id == resolve_target_customer(ctx, READ, customer_id))
    return stmt


def list_incidents(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    _reject_carrier(ctx)
    i = Incident
    stmt = _scoped(ctx, args.get("customer_id"))
    for name in (
        "status",
        "type_id",
        "priority",
        "warehouse_id",
        "assignee_id",
        "reporter_id",
        "product_id",
    ):
        if args.get(name) is not None:
            stmt = stmt.where(getattr(i, name) == args[name])
    if args.get("mine"):
        stmt = stmt.where(sa.or_(i.assignee_id == ctx.user_id, i.reporter_id == ctx.user_id))
    if args.get("open_only"):
        stmt = stmt.where(i.status != "CLOSED")
    if args.get("related_type"):
        column = getattr(i, RELATED[args["related_type"]].column)
        stmt = stmt.where(column.is_not(None))
        if args.get("related_id") is not None:
            stmt = stmt.where(column == args["related_id"])
    if args.get("date_from") is not None:
        stmt = stmt.where(
            i.created_at >= datetime.combine(args["date_from"], datetime.min.time(), tzinfo=UTC)
        )
    if args.get("date_to") is not None:
        stmt = stmt.where(
            i.created_at
            < datetime.combine(args["date_to"], datetime.min.time(), tzinfo=UTC) + timedelta(days=1)
        )
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.where(
            sa.or_(i.number.ilike(pattern, escape="\\"), i.title.ilike(pattern, escape="\\"))
        )
    stmt = stmt.order_by(i.created_at.desc(), sa.func.length(i.number).desc(), i.number.desc())
    page = paginate(stmt, args["page"], args["page_size"])
    _decorate(ctx, page["items"])
    return page


def summary(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    _reject_carrier(ctx)
    scoped = _scoped(ctx, args.get("customer_id")).subquery()
    by_status = dict.fromkeys(INCIDENT_STATUS_ORDER, 0)
    by_priority = dict.fromkeys(PRIORITIES, 0)
    for status, count in db.session.execute(
        sa.select(scoped.c.status, sa.func.count()).group_by(scoped.c.status)
    ):
        by_status[status] = int(count)
    for priority, count in db.session.execute(
        sa.select(scoped.c.priority, sa.func.count()).group_by(scoped.c.priority)
    ):
        by_priority[priority] = int(count)
    return {"total": sum(by_status.values()), "by_status": by_status, "by_priority": by_priority}


INCIDENT_STATUS_ORDER = (
    "OPEN",
    "IN_ANALYSIS",
    "ASSIGNED",
    "IN_RESOLUTION",
    "RESOLVED",
    "CLOSED",
    "REOPENED",
)


# =========================================================================== history
def _add_event(
    ctx: AuthContext,
    incident: Incident,
    event_type: str,
    *,
    from_status: str | None = None,
    to_status: str | None = None,
    is_internal: bool = False,
    data: dict[str, Any] | None = None,
) -> IncidentEvent:
    event = IncidentEvent(
        id=uuid.uuid4(),
        incident_id=incident.id,
        customer_id=incident.customer_id,
        event_type=event_type,
        from_status=from_status,
        to_status=to_status,
        actor_id=ctx.user_id,
        is_internal=is_internal,
        data=_json({k: v for k, v in (data or {}).items() if v is not None}),
        # clock_timestamp() (not now()): events of one transaction keep their order.
        created_at=sa.func.clock_timestamp(),
    )
    db.session.add(event)
    return event


_CUSTOMER_EVENT_KEYS = {"COMMENT_ADDED": ("comment_id", "comment")}
_CUSTOMER_DEFAULT_KEYS = ("result", "reopened_count")


def _event_data(ctx: AuthContext, event: IncidentEvent) -> dict[str, Any]:
    if ctx.is_internal:
        return dict(event.data or {})
    keys = _CUSTOMER_EVENT_KEYS.get(event.event_type, _CUSTOMER_DEFAULT_KEYS)
    return {k: v for k, v in (event.data or {}).items() if k in keys}


def timeline(ctx: AuthContext, incident_id: uuid.UUID) -> dict[str, Any]:
    incident = _visible(ctx, incident_id)
    stmt = sa.select(IncidentEvent).where(IncidentEvent.incident_id == incident.id)
    if not ctx.is_internal:
        stmt = stmt.where(IncidentEvent.is_internal.is_(False))
    events = list(db.session.scalars(stmt.order_by(IncidentEvent.created_at, IncidentEvent.id)))
    for event in events:
        event.view_data = _event_data(ctx, event)  # type: ignore[attr-defined]
    return {"items": events}


def _incident_payload(incident: Incident) -> dict[str, Any]:
    return {
        "incident_id": incident.id,
        "number": incident.number,
        "type_code": incident.type.code,
        "status": incident.status,
        "priority": incident.priority,
    }


# =========================================================================== create
def _validate_item(
    customer_id: uuid.UUID, data: dict[str, Any]
) -> tuple[uuid.UUID | None, uuid.UUID | None, uuid.UUID | None, Decimal | None]:
    product_id, lot_id, serial_id = (
        data.get("product_id"),
        data.get("lot_id"),
        data.get("serial_id"),
    )
    quantity = data.get("quantity")
    if product_id is None:
        if lot_id is not None or serial_id is not None or quantity is not None:
            raise _field_error("product_id", "Indique el producto del lote, serie o cantidad.")
        return None, None, None, None
    product = db.session.get(Product, product_id)
    if product is None or product.customer_id != customer_id:
        raise _field_error("product_id", "El producto no existe para el cliente.")
    if lot_id is not None:
        lot = db.session.get(Lot, lot_id)
        if lot is None or lot.product_id != product_id or lot.customer_id != customer_id:
            raise _field_error("lot_id", "El lote no corresponde al producto.")
    if serial_id is not None:
        serial = db.session.get(Serial, serial_id)
        if serial is None or serial.product_id != product_id or serial.customer_id != customer_id:
            raise _field_error("serial_id", "La serie no corresponde al producto.")
    return product_id, lot_id, serial_id, quantity


def _target_customer(ctx: AuthContext, requested: uuid.UUID | None) -> uuid.UUID:
    customer_id = resolve_target_customer(ctx, CREATE, requested)
    if customer_id is None:
        raise _field_error("customer_id", "El cliente es obligatorio.")
    customer = db.session.get(Customer, customer_id)
    if customer is None or not customer.is_active:
        raise _field_error("customer_id", "El cliente no existe o está inactivo.")
    return customer_id


def create_incident(ctx: AuthContext, data: dict[str, Any]) -> Incident:
    _reject_carrier(ctx)
    customer_id = _target_customer(ctx, data.get("customer_id"))
    if not ctx.can_access(CREATE, customer_id):
        raise scope_violation()
    internal = ctx.is_internal

    incident_type = db.session.get(IncidentType, data["type_id"])
    if incident_type is None:
        raise _field_error("type_id", "El tipo de incidencia no existe.")
    if not incident_type.is_active:
        raise ConflictError(
            "El tipo de incidencia está inactivo.",
            code="incident_type_inactive",
            details=field_error("type_id", "El tipo de incidencia está inactivo."),
        )

    occurred_at = data.get("occurred_at") or _now()
    if occurred_at > _now() + CLOCK_TOLERANCE:
        raise _field_error(
            "occurred_at",
            "La fecha del hecho no puede ser futura.",
            code="future_date_not_allowed",
        )

    related_column: str | None = None
    related_id: uuid.UUID | None = None
    related_warehouse: uuid.UUID | None = None
    if data.get("related"):
        related_column, related_id, related_warehouse = _resolve_related(
            ctx, customer_id, data["related"]
        )

    warehouse_id = related_warehouse
    if internal and data.get("warehouse_id") is not None:
        warehouse = db.session.get(Warehouse, data["warehouse_id"])
        if warehouse is None or not warehouse.is_active:
            raise _field_error("warehouse_id", "El depósito no existe o está inactivo.")
        if related_warehouse is not None and related_warehouse != warehouse.id:
            raise _field_error(
                "warehouse_id", "El depósito no coincide con el de la operación relacionada."
            )
        warehouse_id = warehouse.id

    product_id, lot_id, serial_id, quantity = _validate_item(customer_id, data)

    assignee_id = data.get("assignee_id")
    if assignee_id is not None:
        if not internal:
            raise ForbiddenError(
                "Solo los usuarios internos asignan responsable.", code=INTERNAL_USER_REQUIRED
            )
        _eligible_assignee(assignee_id, customer_id)

    events = _Events()
    try:
        incident = Incident(
            id=uuid.uuid4(),
            type_id=incident_type.id,
            customer_id=customer_id,
            warehouse_id=warehouse_id,
            title=data["title"],
            description=data["description"],
            priority=data.get("priority") or incident_type.default_priority,
            status="ASSIGNED" if assignee_id else "OPEN",
            occurred_at=occurred_at,
            reporter_id=ctx.user_id,
            reporter_is_customer=not internal,
            assignee_id=assignee_id,
            product_id=product_id,
            lot_id=lot_id,
            serial_id=serial_id,
            quantity=quantity,
            reopened_count=0,
            created_by_id=ctx.user_id,
            updated_by_id=ctx.user_id,
        )
        if related_column is not None:
            setattr(incident, related_column, related_id)
        db.session.add(incident)
        db.session.flush()
        incident_id = incident.id
        related_type = _related_ref(incident)
        _add_event(
            ctx,
            incident,
            "CREATED",
            to_status=incident.status,
            data={
                "type_code": incident_type.code,
                "priority": incident.priority,
                "related_type": related_type[0] if related_type else None,
                "assignee_id": assignee_id,
            },
        )
        if assignee_id is not None:
            _add_event(
                ctx,
                incident,
                "ASSIGNED",
                data={"to_assignee_id": assignee_id},
            )
        events.add(
            EVENT_CREATED,
            ctx.user_id,
            customer_id,
            {
                **_incident_payload(incident),
                "title": incident.title,
                "reporter_is_customer": not internal,
                "related": {"type": related_type[0], "id": related_type[1]}
                if related_type
                else None,
                "assignee_id": assignee_id,
            },
        )
        emit(
            "incident.opened",
            customer_id,
            "incident",
            incident_id,
            {
                "incident_id": incident_id,
                "number": incident.number,
                "priority": incident.priority,
                "status": incident.status,
            },
        )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise
    except Exception:
        db.session.rollback()
        raise
    events.record()
    return _reload(ctx, incident_id)


# =========================================================================== assign
def assign(ctx: AuthContext, incident_id: uuid.UUID, data: dict[str, Any]) -> Incident:
    visible = _authorize(ctx, incident_id, MANAGE)
    assignee = _eligible_assignee(data["assignee_id"], visible.customer_id)
    events = _Events()
    try:
        incident = _lock(incident_id)
        if incident.status not in ASSIGNABLE_STATUSES:
            raise ConflictError(
                "Una incidencia resuelta o cerrada no admite cambios de responsable.",
                code="incident_not_editable",
                details={"status": incident.status},
            )
        previous = incident.assignee_id
        previous_status = incident.status
        new_status = "IN_RESOLUTION" if previous_status == "IN_RESOLUTION" else "ASSIGNED"
        if previous == assignee.id and new_status == previous_status:
            db.session.rollback()  # nothing to change
            return _reload(ctx, incident_id)
        incident.assignee_id = assignee.id
        incident.status = new_status
        incident.updated_by_id = ctx.user_id
        db.session.flush()
        changed = new_status != previous_status
        _add_event(
            ctx,
            incident,
            "REASSIGNED" if previous is not None else "ASSIGNED",
            from_status=previous_status if changed else None,
            to_status=new_status if changed else None,
            data={
                "from_assignee_id": previous,
                "to_assignee_id": assignee.id,
                "comment": data.get("comment"),
            },
        )
        events.add(
            EVENT_ASSIGNED,
            ctx.user_id,
            incident.customer_id,
            {
                **_incident_payload(incident),
                "previous_status": previous_status,
                "from_assignee_id": previous,
                "to_assignee_id": assignee.id,
                "comment": data.get("comment"),
            },
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    events.record()
    return _reload(ctx, incident_id)


# =========================================================================== transition
def transition(ctx: AuthContext, incident_id: uuid.UUID, data: dict[str, Any]) -> Incident:
    _authorize(ctx, incident_id, MANAGE)
    target = data["status"]
    comment = data.get("comment")
    events = _Events()
    try:
        incident = _lock(incident_id)
        source = incident.status
        if (source, target) not in MANUAL_TRANSITIONS:
            raise ConflictError(
                f"No se puede pasar de {source} a {target} con esta operación.",
                code="invalid_incident_transition",
                details={"status": source, "requested": target},
            )
        if target == "IN_RESOLUTION" and incident.assignee_id is None:
            raise ConflictError(
                "Asigne un responsable antes de iniciar la resolución.",
                code="assignee_required",
                details={"status": source},
            )
        if source == "IN_RESOLUTION" and not comment:
            raise _field_error("comment", "Indique el motivo de la vuelta a análisis.")
        incident.status = target
        incident.updated_by_id = ctx.user_id
        db.session.flush()
        _add_event(
            ctx,
            incident,
            "STATUS_CHANGED",
            from_status=source,
            to_status=target,
            data={"comment": comment},
        )
        events.add(
            EVENT_STATUS_CHANGED,
            ctx.user_id,
            incident.customer_id,
            {**_incident_payload(incident), "from_status": source, "comment": comment},
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    events.record()
    return _reload(ctx, incident_id)


# =========================================================================== priority
def change_priority(ctx: AuthContext, incident_id: uuid.UUID, data: dict[str, Any]) -> Incident:
    _authorize(ctx, incident_id, MANAGE)
    events = _Events()
    try:
        incident = _lock(incident_id)
        if incident.status not in PRIORITY_EDITABLE_STATUSES:
            raise ConflictError(
                "Una incidencia resuelta o cerrada no cambia de prioridad.",
                code="incident_not_editable",
                details={"status": incident.status},
            )
        previous = incident.priority
        if previous == data["priority"]:
            raise _field_error("priority", "La incidencia ya tiene esa prioridad.")
        incident.priority = data["priority"]
        incident.updated_by_id = ctx.user_id
        db.session.flush()
        _add_event(
            ctx,
            incident,
            "PRIORITY_CHANGED",
            is_internal=True,
            data={
                "from_priority": previous,
                "to_priority": data["priority"],
                "reason": data["reason"],
            },
        )
        events.add(
            EVENT_PRIORITY_CHANGED,
            ctx.user_id,
            incident.customer_id,
            {
                **_incident_payload(incident),
                "from_priority": previous,
                "to_priority": data["priority"],
                "reason": data["reason"],
            },
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    events.record()
    return _reload(ctx, incident_id)


# =========================================================================== resolve
COMPENSATION_MODELS: dict[str, Any] = {
    "INVENTORY_MOVEMENT": InventoryMovement,
    "RECEIPT": Receipt,
    "SHIPMENT": Shipment,
    "DELIVERY_ATTEMPT": DeliveryAttempt,
    "ORDER": Order,
}


def _check_compensation(incident: Incident, reference: dict[str, Any] | None) -> None:
    if reference is None:
        return
    row = db.session.get(COMPENSATION_MODELS[reference["type"]], reference["id"])
    if row is None or row.customer_id != incident.customer_id:
        message = "La referencia compensatoria no existe o no corresponde al cliente."
        raise _field_error(
            "compensation_reference.id", message, code="invalid_compensation_reference"
        )


def resolve(ctx: AuthContext, incident_id: uuid.UUID, data: dict[str, Any]) -> Incident:
    _authorize(ctx, incident_id, MANAGE)
    reference = data.get("compensation_reference")
    events = _Events()
    try:
        incident = _lock(incident_id)
        if incident.status != "IN_RESOLUTION":
            raise ConflictError(
                "Solo una incidencia en resolución puede resolverse.",
                code="invalid_incident_transition",
                details={"status": incident.status, "requested": "RESOLVED"},
            )
        _check_compensation(incident, reference)
        now = _db_now()
        resolution = IncidentResolution(
            id=uuid.uuid4(),
            incident_id=incident.id,
            customer_id=incident.customer_id,
            cause=data["cause"],
            corrective_action=data["corrective_action"],
            result=data["result"],
            notes=data.get("notes"),
            compensation_reference_type=reference["type"] if reference else None,
            compensation_reference_id=reference["id"] if reference else None,
            resolved_by_id=ctx.user_id,
            resolved_at=now,
        )
        db.session.add(resolution)
        db.session.flush()  # the resolution BEFORE the incident goes to RESOLVED
        incident.status = "RESOLVED"
        incident.resolved_at = now
        incident.updated_by_id = ctx.user_id
        db.session.flush()
        _add_event(
            ctx,
            incident,
            "RESOLVED",
            from_status="IN_RESOLUTION",
            to_status="RESOLVED",
            data={
                "resolution_id": resolution.id,
                "result": resolution.result,
                "cause": resolution.cause,
                "corrective_action": resolution.corrective_action,
                "compensation_reference": reference,
            },
        )
        events.add(
            EVENT_RESOLVED,
            ctx.user_id,
            incident.customer_id,
            {
                **_incident_payload(incident),
                "resolution_id": resolution.id,
                "result": resolution.result,
                "compensation_reference": reference,
                "requires_closure_approval": incident.type.requires_closure_approval,
            },
        )
        emit(
            "incident.resolved",
            incident.customer_id,
            "incident",
            incident.id,
            {
                "incident_id": incident.id,
                "number": incident.number,
                "result": resolution.result,
            },
            dedupe_token=resolution.id,
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    events.record()
    return _reload(ctx, incident_id)


# =========================================================================== close
def close(ctx: AuthContext, incident_id: uuid.UUID, data: dict[str, Any]) -> Incident:
    _reject_carrier(ctx)
    require_internal(ctx, INTERNAL_ONLY_MANAGE)
    visible = _visible(ctx, incident_id)
    needed = APPROVE_CLOSURE if visible.type.requires_closure_approval else MANAGE
    if not ctx.has(needed):
        raise ForbiddenError(details={"required_permissions": [needed]})
    if not ctx.can_access(needed, visible.customer_id):
        raise scope_violation()
    events = _Events()
    try:
        incident = _lock(incident_id)
        if incident.status != "RESOLVED":
            raise ConflictError(
                "Solo una incidencia resuelta puede cerrarse.",
                code="invalid_incident_transition",
                details={"status": incident.status, "requested": "CLOSED"},
            )
        last = _last_resolution(_resolutions_of(incident.id))
        if last is None:  # pragma: no cover - guaranteed by the database
            raise ConflictError(
                "La incidencia no tiene resolución.", code="invalid_incident_transition"
            )
        if incident.type.requires_closure_approval and last.resolved_by_id == ctx.user_id:
            raise ConflictError(
                "El cierre de este tipo requiere un usuario distinto de quien resolvió.",
                code="closure_requires_different_user",
                details={"resolved_by_id": str(last.resolved_by_id)},
            )
        now = _db_now()
        incident.status = "CLOSED"
        incident.closed_at = now
        incident.closed_by_id = ctx.user_id
        incident.updated_by_id = ctx.user_id
        db.session.flush()  # the incident BEFORE the closure of its resolution
        last.closure_approved_by_id = ctx.user_id
        last.closure_closed_at = now
        last.closure_notes = data.get("notes")
        db.session.flush()
        _add_event(
            ctx,
            incident,
            "CLOSED",
            from_status="RESOLVED",
            to_status="CLOSED",
            data={"notes": data.get("notes"), "resolution_id": last.id},
        )
        events.add(
            EVENT_CLOSED,
            ctx.user_id,
            incident.customer_id,
            {
                **_incident_payload(incident),
                "resolution_id": last.id,
                "resolved_by_id": last.resolved_by_id,
                "approved_with_segregation": incident.type.requires_closure_approval,
                "notes": data.get("notes"),
            },
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    events.record()
    return _reload(ctx, incident_id)


# =========================================================================== reopen
def reopen(ctx: AuthContext, incident_id: uuid.UUID, data: dict[str, Any]) -> Incident:
    _authorize(ctx, incident_id, REOPEN)
    events = _Events()
    try:
        incident = _lock(incident_id)
        source = incident.status
        if source not in ("RESOLVED", "CLOSED"):
            raise ConflictError(
                "Solo una incidencia resuelta o cerrada puede reabrirse.",
                code="invalid_incident_transition",
                details={"status": source, "requested": "REOPENED"},
            )
        # ONE update: status, counter and the resolution / closure data.
        incident.status = "REOPENED"
        incident.reopened_count = incident.reopened_count + 1
        incident.resolved_at = None
        incident.closed_at = None
        incident.closed_by_id = None
        incident.updated_by_id = ctx.user_id
        db.session.flush()
        _add_event(
            ctx,
            incident,
            "REOPENED",
            from_status=source,
            to_status="REOPENED",
            data={"reason": data["reason"], "reopened_count": incident.reopened_count},
        )
        events.add(
            EVENT_REOPENED,
            ctx.user_id,
            incident.customer_id,
            {
                **_incident_payload(incident),
                "from_status": source,
                "reason": data["reason"],
                "reopened_count": incident.reopened_count,
            },
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    events.record()
    return _reload(ctx, incident_id)


# =========================================================================== comments
def list_comments(ctx: AuthContext, incident_id: uuid.UUID) -> dict[str, Any]:
    incident = _visible(ctx, incident_id)
    stmt = _comments_filter(
        ctx, sa.select(IncidentComment).where(IncidentComment.incident_id == incident.id)
    ).order_by(IncidentComment.created_at, IncidentComment.id)
    return {"items": list(db.session.scalars(stmt))}


def add_comment(ctx: AuthContext, incident_id: uuid.UUID, data: dict[str, Any]) -> IncidentComment:
    incident = _visible(ctx, incident_id)
    if not ctx.can_access(CREATE, incident.customer_id):
        raise scope_violation()
    internal_comment = bool(data.get("is_internal")) and ctx.is_internal
    events = _Events()
    try:
        # Lock: serializes with the other writes of the incident.
        locked = _lock(incident_id)
        comment = IncidentComment(
            id=uuid.uuid4(),
            incident_id=locked.id,
            customer_id=locked.customer_id,
            author_id=ctx.user_id,
            body=data["body"],
            is_internal=internal_comment,
            created_at=sa.func.clock_timestamp(),
        )
        db.session.add(comment)
        db.session.flush()
        _add_event(
            ctx,
            locked,
            "COMMENT_ADDED",
            is_internal=internal_comment,
            data={"comment_id": comment.id, "comment": data["body"]},
        )
        events.add(
            EVENT_COMMENT_ADDED,
            ctx.user_id,
            locked.customer_id,
            {
                **_incident_payload(locked),
                "comment_id": comment.id,
                "is_internal": internal_comment,
                "by_customer": not ctx.is_internal,
            },
        )
        comment_id = comment.id
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    events.record()
    db.session.expire_all()
    return db.session.get(IncidentComment, comment_id)  # type: ignore[return-value]


# =========================================================================== evidences
def _evidence_of(incident_id: uuid.UUID, evidence_id: uuid.UUID) -> IncidentEvidence:
    evidence = db.session.get(IncidentEvidence, evidence_id)
    if evidence is None or evidence.incident_id != incident_id:
        raise NotFoundError(EVIDENCE_NOT_FOUND)
    return evidence


def _evidence_payload(evidence: IncidentEvidence) -> dict[str, Any]:
    return {
        "evidence_id": evidence.id,
        "evidence_type": evidence.evidence_type,
        "file_name": evidence.file_name,
        "content_type": evidence.content_type,
        "size_bytes": evidence.size_bytes,
        "sha256": evidence.sha256,
    }


def add_evidence(
    ctx: AuthContext, incident_id: uuid.UUID, form: dict[str, Any], upload: Any
) -> IncidentEvidence:
    incident = _visible(ctx, incident_id)
    if not ctx.can_access(CREATE, incident.customer_id):
        raise scope_violation()
    if incident.status == "CLOSED":
        raise ConflictError(
            "La incidencia está cerrada: no admite nuevas evidencias.",
            code="incident_not_editable",
            details={"status": incident.status},
        )
    validated = uploads.validate_upload(upload)
    if form["evidence_type"] == "PHOTO" and validated.content_type not in (
        "image/jpeg",
        "image/png",
        "image/webp",
    ):
        raise uploads.unsupported_file("Una foto debe ser una imagen JPEG, PNG o WEBP.")
    path: Path | None = None
    events = _Events()
    try:
        locked = _lock(incident_id)
        if locked.status == "CLOSED":
            raise ConflictError(
                "La incidencia está cerrada: no admite nuevas evidencias.",
                code="incident_not_editable",
                details={"status": locked.status},
            )
        stored_name, path = uploads.store_upload(EVIDENCE_AREA, validated)
        row = IncidentEvidence(
            id=uuid.uuid4(),
            incident_id=locked.id,
            customer_id=locked.customer_id,
            evidence_type=form["evidence_type"],
            file_name=validated.file_name,
            stored_name=stored_name,
            content_type=validated.content_type,
            size_bytes=validated.size,
            sha256=validated.sha256,
            description=form.get("description"),
            uploaded_by_id=ctx.user_id,
        )
        db.session.add(row)
        db.session.flush()
        _add_event(
            ctx,
            locked,
            "EVIDENCE_ADDED",
            data={
                "evidence_id": row.id,
                "evidence_type": row.evidence_type,
                "file_name": row.file_name,
            },
        )
        events.add(
            EVENT_EVIDENCE_ADDED,
            ctx.user_id,
            locked.customer_id,
            {**_incident_payload(locked), **_evidence_payload(row)},
        )
        evidence_id = row.id
        db.session.commit()
    except Exception:
        db.session.rollback()
        if path is not None:
            path.unlink(missing_ok=True)
        raise
    events.record()
    db.session.expire_all()
    evidence = db.session.get(IncidentEvidence, evidence_id)
    evidence.view_masked = _is_masked(ctx)  # type: ignore[union-attr]
    return evidence  # type: ignore[return-value]


@dataclass(frozen=True)
class EvidenceFile:
    path: Path
    file_name: str
    content_type: str


def evidence_file(ctx: AuthContext, incident_id: uuid.UUID, evidence_id: uuid.UUID) -> EvidenceFile:
    incident = _visible(ctx, incident_id)
    evidence = _evidence_of(incident.id, evidence_id)
    if evidence.voided_at is not None and not (
        ctx.is_internal and ctx.can_access(MANAGE, incident.customer_id)
    ):
        raise NotFoundError(EVIDENCE_NOT_FOUND)
    path = uploads.stored_file_path(
        EVIDENCE_AREA, evidence.stored_name, "El archivo de la evidencia no está disponible."
    )
    return EvidenceFile(path, evidence.file_name, evidence.content_type)


def void_evidence(
    ctx: AuthContext, incident_id: uuid.UUID, evidence_id: uuid.UUID, data: dict[str, Any]
) -> IncidentEvidence:
    visible = _authorize(ctx, incident_id, MANAGE)
    _evidence_of(visible.id, evidence_id)
    events = _Events()
    try:
        locked = _lock(incident_id)
        evidence = db.session.scalar(
            sa.select(IncidentEvidence)
            .where(IncidentEvidence.id == evidence_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if evidence is None:  # pragma: no cover - evidences are never deleted
            raise NotFoundError(EVIDENCE_NOT_FOUND)
        if evidence.voided_at is not None:
            raise ConflictError(
                "La evidencia ya está anulada.",
                code="evidence_already_voided",
                details={"voided_at": evidence.voided_at.isoformat()},
            )
        evidence.voided_at = sa.func.now()
        evidence.voided_by_id = ctx.user_id
        evidence.void_reason = data["reason"]
        db.session.flush()
        _add_event(
            ctx,
            locked,
            "EVIDENCE_VOIDED",
            is_internal=True,
            data={"evidence_id": evidence.id, "reason": data["reason"]},
        )
        events.add(
            EVENT_EVIDENCE_VOIDED,
            ctx.user_id,
            locked.customer_id,
            {
                **_incident_payload(locked),
                **_evidence_payload(evidence),
                "reason": data["reason"],
            },
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    events.record()
    db.session.expire_all()
    voided = db.session.get(IncidentEvidence, evidence_id)
    voided.view_masked = False  # type: ignore[union-attr]
    return voided  # type: ignore[return-value]
