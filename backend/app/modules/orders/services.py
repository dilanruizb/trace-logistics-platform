"""Operation requests (SOL), orders (PED), order history and availability (Etapa 5).

Requests
- A request is created as DRAFT (customer users: their own customer, forced) and is the only
  editable state; every edit bumps ``version``. Submitting validates everything again and freezes
  the approval policy on the request (``required_approvals``, ``self_approval_allowed``). With
  ``required_approvals = 0`` it is approved by the system (``AUTO_APPROVED``) and converted in the
  same transaction. A withdrawal goes back to DRAFT, bumps ``version`` (the decisions of the old
  version stop counting) and clears the frozen policy.
- Conversion (``convert_request``, called under the request lock): DISPATCH / PICKUP -> order +
  partial FEFO reservations per line; INBOUND -> receipt order (Etapa 4). In the same transaction
  as the approval: if anything fails nothing is kept.

Orders
- Status from the lines: BACKORDERED / PARTIALLY_RESERVED / RESERVED / IN_PICKING (an open
  picking order) / PARTIALLY_PICKED / PICKED / CANCELLED (also when everything was closed as short
  and nothing was picked). Every change writes an immutable ``order_events`` row.
- One ACTIVE reservation per line (``reference_type = "order_line"``); allocating extends it.
  Picked goods stay reserved (same reservation) at the dispatch staging location until dispatch.
- Lock order: request -> order -> order lines -> reservations -> locations -> balances.

Isolation: reads filtered by ``customer_id`` (``requests.read`` / ``orders.read`` scopes, 404 out
of scope); writes need the permission on the customer (403). Customer users manage their own
requests and read their orders; order operations are internal only (403
``internal_user_required``).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import sqlalchemy as sa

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
    apply_customer_filter,
    require_internal,
    resolve_target_customer,
    scope_violation,
)
from app.extensions import db
from app.modules.approvals.models import RequestApproval
from app.modules.customers.models import Customer
from app.modules.inventory import services as inventory
from app.modules.inventory.models import InventoryReservation, InventoryReservationAllocation
from app.modules.lots.models import Lot
from app.modules.orders.models import (
    ATTACHMENT_MAX_BYTES,
    OperationRequest,
    OperationRequestLine,
    Order,
    OrderEvent,
    OrderLine,
    RequestAttachment,
)
from app.modules.orders.schemas import pending
from app.modules.picking.models import PickingDifference, PickingOrder
from app.modules.products.models import Product
from app.modules.receipts import services as receipts
from app.modules.shipments.models import Shipment
from app.modules.warehouses import services as warehouses
from app.modules.warehouses.models import Location, Warehouse

READ_REQUESTS = "requests.read"
CREATE = "orders.create"
DECIDE = "approvals.decide"
READ_ORDERS = "orders.read"
MANAGE = "orders.manage"

ZERO = Decimal("0.000")
REQUEST_NOT_FOUND = "La solicitud no existe."
ORDER_NOT_FOUND = "El pedido no existe."
ATTACHMENT_NOT_FOUND = "El adjunto no existe."
DUPLICATE_LINE = "El mismo producto (y lote) figura más de una vez."
NOT_EDITABLE = "Solo se modifica una solicitud en borrador."
INTERNAL_ONLY_ORDERS = "Solo los usuarios internos operan pedidos."
OPEN_PICKING_STATUSES = ("PENDING", "IN_PROGRESS")
ATTACHMENT_AREA = "requests"
ALL_SHORT_REASON = "Todo lo aprobado se cerró como faltante."

EVENT_REQUEST_CREATED = "request.created"
EVENT_REQUEST_UPDATED = "request.updated"
EVENT_REQUEST_SUBMITTED = "request.submitted"
EVENT_REQUEST_WITHDRAWN = "request.withdrawn"
EVENT_REQUEST_CANCELLED = "request.cancelled"
EVENT_REQUEST_CONVERTED = "request.converted"
EVENT_ATTACHMENT_UPLOADED = "request.attachment_uploaded"
EVENT_AUTO_APPROVED = "approval.auto_approved"

register_constraint_error(
    "uq_operation_request_lines_request_product_lot",
    422,
    "duplicate_product",
    DUPLICATE_LINE,
    field="lines",
)
for _constraint in (
    "uq_orders_request_id",
    "uq_order_lines_request_line_id",
    "uq_operation_requests_receipt_order_id",
):
    register_constraint_error(
        _constraint, 409, "request_already_converted", "La solicitud ya fue convertida."
    )
for _constraint in (
    "ck_operation_requests_frozen_policy_coherent",
    "ck_operation_requests_rejection_coherent",
    "ck_operation_requests_cancelled_coherent",
    "ck_operation_requests_receipt_order_matches_type",
    "ck_orders_cancelled_coherent",
):
    register_constraint_error(
        _constraint,
        409,
        "concurrency_conflict",
        "La solicitud o el pedido cambió por otra operación. Reintente.",
    )
register_constraint_error(
    "ck_operation_requests_destination_matches_type",
    422,
    "validation_error",
    "El destino no corresponde al tipo de solicitud.",
    field="destination",
)
register_constraint_error(
    "ck_operation_requests_supplier_name_matches_type",
    422,
    "validation_error",
    "El proveedor solo se indica (y es obligatorio) en solicitudes de ingreso.",
    field="supplier_name",
)
register_constraint_error(
    "ck_order_lines_picked_short_within_approved",
    409,
    "quantity_exceeds_pending",
    "La cantidad supera lo pendiente de la línea.",
)
register_constraint_error(
    "uq_order_lines_reservation_id",
    409,
    "concurrency_conflict",
    "La reserva de la línea cambió por otra operación. Reintente.",
)
register_constraint_error(
    "trg_order_events_immutable",
    409,
    "record_immutable",
    "El historial del pedido no se modifica.",
)
for _table in ("operation_request_lines", "order_lines", "picking_lines", "picking_differences"):
    register_constraint_error(
        f"fk_{_table}_product_owner",
        409,
        "product_has_operations",
        inventory.PRODUCT_HAS_OPERATIONS,
    )


# =========================================================================== shared helpers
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


def json_or_null(value: Any) -> Any:
    """JSONB value to store: ``None`` as SQL NULL (the plain ``None`` would be stored as the JSON
    ``null`` and fail the ``jsonb_typeof`` CHECK constraints)."""
    return sa.null() if value is None else value


# =========================================================================== requests: access
def _can_see_request(ctx: AuthContext, customer_id: uuid.UUID) -> bool:
    return any(ctx.can_access(code, customer_id) for code in (READ_REQUESTS, CREATE, DECIDE))


def visible_request(ctx: AuthContext, request_id: uuid.UUID) -> OperationRequest:
    request = db.session.get(OperationRequest, request_id)
    if request is None or not _can_see_request(ctx, request.customer_id):
        raise NotFoundError(REQUEST_NOT_FOUND)
    return request


def lock_request(request_id: uuid.UUID) -> OperationRequest:
    """``SELECT ... FOR UPDATE`` of the request (fresh values) and reload of its lines and
    approvals. First lock of every request write: serializes edits, submissions and decisions."""
    request = db.session.scalar(
        sa.select(OperationRequest)
        .where(OperationRequest.id == request_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if request is None:
        raise NotFoundError(REQUEST_NOT_FOUND)
    db.session.scalars(
        sa.select(OperationRequestLine)
        .where(OperationRequestLine.request_id == request_id)
        .execution_options(populate_existing=True)
    ).all()
    db.session.expire(request, ["lines", "approvals", "attachments"])
    return request


def _lock_request_for(
    ctx: AuthContext, request_id: uuid.UUID, permission: str = CREATE
) -> OperationRequest:
    visible_request(ctx, request_id)
    request = lock_request(request_id)
    if not ctx.can_access(permission, request.customer_id):
        raise scope_violation()
    return request


def decorate_requests(requests: list[OperationRequest]) -> list[OperationRequest]:
    """``policy_preview``: (required approvals, self approval) that would apply if the request were
    submitted now (shown while it is a DRAFT; afterwards the frozen values are used)."""
    from app.modules.approvals import services as approvals

    policies = (
        approvals.active_policies() if any(r.required_approvals is None for r in requests) else []
    )
    for request in requests:
        request.policy_preview = approvals.resolve_policy(
            request.customer_id, request.request_type, policies
        )
    return requests


def get_request(ctx: AuthContext, request_id: uuid.UUID) -> OperationRequest:
    return decorate_requests([visible_request(ctx, request_id)])[0]


def list_requests(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    r = OperationRequest
    stmt = apply_customer_filter(sa.select(r), r.customer_id, ctx, READ_REQUESTS)
    if args.get("customer_id") is not None:
        stmt = stmt.where(
            r.customer_id == resolve_target_customer(ctx, READ_REQUESTS, args["customer_id"])
        )
    for name in ("warehouse_id", "request_type", "status", "priority"):
        if args.get(name) is not None:
            stmt = stmt.where(getattr(r, name) == args[name])
    if args.get("requested_by_me") is True:
        stmt = stmt.where(r.requested_by_id == ctx.user_id)
    elif args.get("requested_by_me") is False:
        stmt = stmt.where(r.requested_by_id != ctx.user_id)
    stmt = _date_filters(stmt, r.created_at, args)
    if args.get("q"):
        pattern = like_pattern(args["q"])
        stmt = stmt.where(
            sa.or_(
                r.number.ilike(pattern, escape="\\"),
                r.supplier_name.ilike(pattern, escape="\\"),
                r.notes.ilike(pattern, escape="\\"),
                r.destination["recipient_name"].astext.ilike(pattern, escape="\\"),
            )
        )
    stmt = stmt.order_by(r.created_at.desc(), sa.func.length(r.number).desc(), r.number.desc())
    page = paginate(stmt, args["page"], args["page_size"])
    decorate_requests(page["items"])
    return page


def warehouse_options(ctx: AuthContext) -> list[Warehouse]:
    if not (ctx.has(CREATE) or ctx.has(READ_REQUESTS)):
        raise ForbiddenError(details={"required_permissions": [CREATE, READ_REQUESTS]})
    return list(
        db.session.scalars(
            sa.select(Warehouse).where(Warehouse.is_active.is_(True)).order_by(Warehouse.code)
        )
    )


# =========================================================================== requests: content
@dataclass
class _LinePlan:
    product: Product
    lot_id: uuid.UUID | None
    quantity: Decimal
    notes: str | None


def _validate_type_rules(final: dict[str, Any]) -> None:
    request_type = final["request_type"]
    destination = final.get("destination")
    supplier = final.get("supplier_name")
    if request_type == "DISPATCH":
        if destination is None:
            message = "El despacho requiere el destino."
            raise ValidationError(message, details=field_error("destination", message))
        if not destination.get("address"):
            message = "Indique la dirección de entrega."
            raise ValidationError(message, details=field_error("destination.address", message))
    if request_type == "INBOUND":
        if destination is not None:
            message = "Una solicitud de ingreso no lleva destino."
            raise ValidationError(message, details=field_error("destination", message))
        if not supplier:
            message = "Indique el proveedor de la mercadería a ingresar."
            raise ValidationError(message, details=field_error("supplier_name", message))
    elif supplier is not None:
        message = "El proveedor solo se indica en solicitudes de ingreso."
        raise ValidationError(message, details=field_error("supplier_name", message))


def _plan_lines(
    ctx: AuthContext, customer_id: uuid.UUID, lines: list[dict[str, Any]]
) -> list[_LinePlan]:
    seen: set[tuple[uuid.UUID, uuid.UUID | None]] = set()
    plans = []
    for index, line in enumerate(lines):
        prefix = f"lines.{index}."
        product = inventory.resolve_operation_product(
            ctx,
            CREATE,
            line["product_id"],
            customer_id,
            require_active=True,
            field_name=f"{prefix}product_id",
        )
        lot_id = line.get("lot_id")
        if lot_id is not None:
            if product.tracking_type != "LOT":
                message = "El producto no se controla por lote."
                raise ValidationError(message, details=field_error(f"{prefix}lot_id", message))
            lot = db.session.get(Lot, lot_id)
            if lot is None or lot.product_id != product.id:
                message = "El lote no corresponde al producto."
                raise ValidationError(
                    message, code="lot_mismatch", details=field_error(f"{prefix}lot_id", message)
                )
        key = (product.id, lot_id)
        if key in seen:
            raise ValidationError(
                DUPLICATE_LINE,
                code="duplicate_product",
                details=field_error("lines", DUPLICATE_LINE),
            )
        seen.add(key)
        inventory.check_quantity(product, line["quantity"], f"{prefix}quantity")
        plans.append(_LinePlan(product, lot_id, line["quantity"], line.get("notes")))
    return plans


def _validate_content(
    ctx: AuthContext, customer_id: uuid.UUID, final: dict[str, Any]
) -> tuple[Warehouse, list[_LinePlan]]:
    warehouse = warehouses.lock_warehouse_for_operation(final["warehouse_id"])
    _validate_type_rules(final)
    return warehouse, _plan_lines(ctx, customer_id, final["lines"])


def _line_dicts(request: OperationRequest) -> list[dict[str, Any]]:
    return [
        {
            "product_id": line.product_id,
            "lot_id": line.lot_id,
            "quantity": line.quantity,
            "notes": line.notes,
        }
        for line in request.lines
    ]


def _add_lines(request: OperationRequest, plans: list[_LinePlan]) -> None:
    for plan in plans:
        db.session.add(
            OperationRequestLine(
                id=uuid.uuid4(),
                request_id=request.id,
                customer_id=request.customer_id,
                product_id=plan.product.id,
                lot_id=plan.lot_id,
                quantity=plan.quantity,
                notes=plan.notes,
                created_at=sa.func.clock_timestamp(),  # keeps the request order
            )
        )


def _record(
    event_type: str, ctx_user: uuid.UUID | None, customer_id: Any, payload: dict[str, Any]
) -> None:
    EventStore.record(event_type, actor_user_id=ctx_user, customer_id=customer_id, payload=payload)


# =========================================================================== requests: writes
HEADER_FIELDS = (
    "request_type",
    "warehouse_id",
    "priority",
    "required_date",
    "destination",
    "supplier_name",
    "notes",
)


def create_request(ctx: AuthContext, data: dict[str, Any]) -> OperationRequest:
    customer_id = resolve_target_customer(ctx, CREATE, data.get("customer_id"))
    if customer_id is None:
        message = "Indique el cliente de la solicitud."
        raise ValidationError(message, details=field_error("customer_id", message))
    if not ctx.can_access(CREATE, customer_id):
        raise scope_violation()
    _active_customer(customer_id)
    final = {name: data.get(name) for name in HEADER_FIELDS}
    final["lines"] = data["lines"]
    warehouse, plans = _validate_content(ctx, customer_id, final)
    request = OperationRequest(
        id=uuid.uuid4(),
        customer_id=customer_id,
        request_type=final["request_type"],
        warehouse_id=warehouse.id,
        priority=final["priority"] or "NORMAL",
        required_date=final["required_date"],
        status="DRAFT",
        version=1,
        requested_by_id=ctx.user_id,
        destination=json_or_null(final["destination"]),
        supplier_name=final["supplier_name"],
        notes=final["notes"],
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(request)
    db.session.flush()
    _add_lines(request, plans)
    db.session.flush()
    request_id, number = request.id, request.number
    db.session.commit()
    _record(
        EVENT_REQUEST_CREATED,
        ctx.user_id,
        customer_id,
        {
            "request_id": request_id,
            "number": number,
            "request_type": final["request_type"],
            "warehouse_id": warehouse.id,
            "lines": [
                {"product_id": p.product.id, "lot_id": p.lot_id, "quantity": fmt(p.quantity)}
                for p in plans
            ],
        },
    )
    return get_request(ctx, request_id)


def _not_editable(request: OperationRequest) -> ConflictError:
    return ConflictError(
        NOT_EDITABLE, code="request_not_editable", details={"status": request.status}
    )


def update_request(
    ctx: AuthContext, request_id: uuid.UUID, data: dict[str, Any]
) -> OperationRequest:
    request = _lock_request_for(ctx, request_id)
    if request.status != "DRAFT":
        raise _not_editable(request)
    current = {name: getattr(request, name) for name in HEADER_FIELDS}
    final = {**current, **{k: v for k, v in data.items() if k in HEADER_FIELDS}}
    if final["priority"] is None:
        final["priority"] = "NORMAL"
    old_lines = _line_dicts(request)
    final["lines"] = data.get("lines", old_lines)
    _active_customer(request.customer_id)
    warehouse, plans = _validate_content(ctx, request.customer_id, final)

    changes = {name: final[name] for name in HEADER_FIELDS if final[name] != current[name]}
    new_lines = [
        {"product_id": p.product.id, "lot_id": p.lot_id, "quantity": p.quantity, "notes": p.notes}
        for p in plans
    ]
    lines_changed = "lines" in data and new_lines != old_lines
    if not changes and not lines_changed:
        db.session.rollback()
        return get_request(ctx, request_id)
    for name, value in changes.items():
        setattr(request, name, json_or_null(value) if name == "destination" else value)
    request.warehouse_id = warehouse.id
    if lines_changed:
        # Delete first: the (request, product, lot) unique index is not deferrable.
        request.lines.clear()
        db.session.flush()
        _add_lines(request, plans)
    request.version = request.version + 1
    request.updated_by_id = ctx.user_id
    db.session.flush()
    version, customer_id, number = request.version, request.customer_id, request.number
    db.session.commit()
    _record(
        EVENT_REQUEST_UPDATED,
        ctx.user_id,
        customer_id,
        {
            "request_id": request_id,
            "number": number,
            "version": version,
            "changed_fields": sorted(changes) + (["lines"] if lines_changed else []),
        },
    )
    return get_request(ctx, request_id)


@dataclass
class _PendingEvents:
    """Audit events to record after the commit (in order)."""

    items: list[tuple[str, uuid.UUID | None, Any, dict[str, Any]]] = field(default_factory=list)

    def add(
        self, event_type: str, actor: uuid.UUID | None, customer_id: Any, payload: dict[str, Any]
    ) -> None:
        self.items.append((event_type, actor, customer_id, payload))

    def record(self) -> None:
        for event_type, actor, customer_id, payload in self.items:
            _record(event_type, actor, customer_id, payload)


def submit_request(ctx: AuthContext, request_id: uuid.UUID) -> OperationRequest:
    from app.modules.approvals import services as approvals

    request = _lock_request_for(ctx, request_id)
    if request.status != "DRAFT":
        raise ConflictError(
            "Solo se envía una solicitud en borrador.",
            code="request_not_draft",
            details={"status": request.status},
        )
    _active_customer(request.customer_id)
    final = {name: getattr(request, name) for name in HEADER_FIELDS}
    final["lines"] = _line_dicts(request)
    if not final["lines"]:
        message = "La solicitud no tiene líneas."
        raise ValidationError(message, details=field_error("lines", message))
    _validate_content(ctx, request.customer_id, final)
    required, self_allowed = approvals.resolve_policy(request.customer_id, request.request_type)
    request.status = "SUBMITTED"
    request.submitted_at = sa.func.now()
    request.required_approvals = required
    request.self_approval_allowed = self_allowed
    request.updated_by_id = ctx.user_id
    db.session.flush()
    events = _PendingEvents()
    events.add(
        EVENT_REQUEST_SUBMITTED,
        ctx.user_id,
        request.customer_id,
        {
            "request_id": request.id,
            "number": request.number,
            "version": request.version,
            "required_approvals": required,
            "self_approval_allowed": self_allowed,
        },
    )
    if required == 0:
        approval = RequestApproval(
            id=uuid.uuid4(),
            request_id=request.id,
            customer_id=request.customer_id,
            request_version=request.version,
            approver_id=None,
            decision="AUTO_APPROVED",
            notes="Aprobación automática: la política no exige aprobación.",
        )
        db.session.add(approval)
        db.session.flush()
        events.add(
            EVENT_AUTO_APPROVED,
            None,
            request.customer_id,
            {"request_id": request.id, "number": request.number, "version": request.version},
        )
        request.status = "APPROVED"
        db.session.flush()
        convert_request(request, ctx.user_id, events)
    db.session.commit()
    events.record()
    return get_request(ctx, request_id)


def withdraw_request(
    ctx: AuthContext, request_id: uuid.UUID, data: dict[str, Any]
) -> OperationRequest:
    request = _lock_request_for(ctx, request_id)
    if request.status != "SUBMITTED":
        raise ConflictError(
            "Solo se retira una solicitud enviada y pendiente de aprobación.",
            code="request_not_pending",
            details={"status": request.status},
        )
    request.status = "DRAFT"
    request.version = request.version + 1
    request.required_approvals = None
    request.self_approval_allowed = None
    request.submitted_at = None
    request.withdrawn_reason = data["reason"]
    request.updated_by_id = ctx.user_id
    db.session.flush()
    customer_id, number, version = request.customer_id, request.number, request.version
    db.session.commit()
    _record(
        EVENT_REQUEST_WITHDRAWN,
        ctx.user_id,
        customer_id,
        {"request_id": request_id, "number": number, "version": version, "reason": data["reason"]},
    )
    return get_request(ctx, request_id)


def cancel_request(
    ctx: AuthContext, request_id: uuid.UUID, data: dict[str, Any]
) -> OperationRequest:
    request = _lock_request_for(ctx, request_id)
    if request.status not in ("DRAFT", "SUBMITTED"):
        raise ConflictError(
            "Solo se cancela una solicitud en borrador o enviada; una aprobada se cancela desde su "
            "pedido u orden de recepción.",
            code="request_not_cancellable",
            details={"status": request.status},
        )
    previous = request.status
    request.status = "CANCELLED"
    request.cancelled_reason = data["reason"]
    request.updated_by_id = ctx.user_id
    db.session.flush()
    customer_id, number = request.customer_id, request.number
    db.session.commit()
    _record(
        EVENT_REQUEST_CANCELLED,
        ctx.user_id,
        customer_id,
        {
            "request_id": request_id,
            "number": number,
            "from_status": previous,
            "reason": data["reason"],
        },
    )
    return get_request(ctx, request_id)


# --------------------------------------------------------------------------- attachments
def upload_attachment(
    ctx: AuthContext, request_id: uuid.UUID, upload: Any, description: str | None
) -> RequestAttachment:
    visible_request(ctx, request_id)
    validated = uploads.validate_upload(
        upload, max_bytes=ATTACHMENT_MAX_BYTES, default_stem="adjunto"
    )
    request = _lock_request_for(ctx, request_id)
    if request.status not in ("DRAFT", "SUBMITTED"):
        raise ConflictError(
            "Solo se adjuntan archivos a solicitudes en borrador o enviadas.",
            code="request_not_editable",
            details={"status": request.status},
        )
    stored_name, final_path = uploads.store_upload(ATTACHMENT_AREA, validated)
    try:
        attachment = RequestAttachment(
            id=uuid.uuid4(),
            request_id=request.id,
            customer_id=request.customer_id,
            file_name=validated.file_name,
            stored_name=stored_name,
            content_type=validated.content_type,
            size_bytes=validated.size,
            sha256=validated.sha256,
            description=description,
            uploaded_by_id=ctx.user_id,
        )
        db.session.add(attachment)
        db.session.flush()
        attachment_id, customer_id = attachment.id, attachment.customer_id
        db.session.commit()
    except Exception:
        db.session.rollback()
        final_path.unlink(missing_ok=True)
        raise
    _record(
        EVENT_ATTACHMENT_UPLOADED,
        ctx.user_id,
        customer_id,
        {
            "request_id": request_id,
            "attachment_id": attachment_id,
            "file_name": validated.file_name,
            "content_type": validated.content_type,
            "size_bytes": validated.size,
            "sha256": validated.sha256,
        },
    )
    return db.session.get(RequestAttachment, attachment_id)  # type: ignore[return-value]


@dataclass(frozen=True)
class AttachmentFile:
    path: Path
    file_name: str
    content_type: str


def attachment_file(
    ctx: AuthContext, request_id: uuid.UUID, attachment_id: uuid.UUID
) -> AttachmentFile:
    request = visible_request(ctx, request_id)
    attachment = db.session.get(RequestAttachment, attachment_id)
    if attachment is None or attachment.request_id != request.id:
        raise NotFoundError(ATTACHMENT_NOT_FOUND)
    path = uploads.stored_file_path(
        ATTACHMENT_AREA, attachment.stored_name, "El archivo del adjunto no está disponible."
    )
    return AttachmentFile(path, attachment.file_name, attachment.content_type)


# =========================================================================== conversion
def approved_quantities(request: OperationRequest) -> dict[uuid.UUID, Decimal]:
    """Approved quantity per request line: the lines of the **last** approval of the current
    version (``approved_lines`` NULL or a line omitted = the requested quantity)."""
    last = db.session.scalar(
        sa.select(RequestApproval)
        .where(
            RequestApproval.request_id == request.id,
            RequestApproval.request_version == request.version,
            RequestApproval.decision.in_(("APPROVED", "AUTO_APPROVED")),
        )
        .order_by(RequestApproval.decided_at.desc(), RequestApproval.id.desc())
        .limit(1)
    )
    given: dict[str, Decimal] = {}
    if last is not None and last.approved_lines:
        given = {
            str(item["line_id"]): Decimal(str(item["approved_quantity"]))
            for item in last.approved_lines
        }
    return {line.id: given.get(str(line.id), line.quantity) for line in request.lines}


def convert_request(request: OperationRequest, user_id: uuid.UUID, events: _PendingEvents) -> None:
    """Convert an APPROVED request (locked) into its order or receipt order, in the caller's
    transaction. Any error propagates and the caller's transaction is rolled back."""
    approved = approved_quantities(request)
    if request.request_type == "INBOUND":
        _convert_inbound(request, user_id, approved, events)
    else:
        _convert_outbound(request, user_id, approved, events)
    request.status = "CONVERTED"
    request.updated_by_id = user_id
    db.session.flush()


def _convert_inbound(
    request: OperationRequest,
    user_id: uuid.UUID,
    approved: dict[uuid.UUID, Decimal],
    events: _PendingEvents,
) -> None:
    warehouse = warehouses.lock_warehouse_for_operation(request.warehouse_id)
    _active_customer(request.customer_id)
    # Receipt orders expect one line per product (lots are captured on reception).
    per_product: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    notes: dict[uuid.UUID, list[str]] = defaultdict(list)
    order_of_products: list[uuid.UUID] = []
    for line in request.lines:
        quantity = approved[line.id]
        if quantity <= 0:
            continue
        product = db.session.scalar(
            sa.select(Product).where(Product.id == line.product_id).with_for_update(read=True)
        )
        if not product.is_active:
            message = f"El producto {product.sku} está inactivo: no se puede generar la recepción."
            raise ConflictError(
                message, code="product_inactive", details={"product_id": str(product.id)}
            )
        if line.product_id not in per_product:
            order_of_products.append(line.product_id)
        per_product[line.product_id] += quantity
        if line.notes:
            notes[line.product_id].append(line.notes)
    header_notes = f"Generada por la solicitud {request.number}."
    if request.notes:
        header_notes = f"{header_notes} {request.notes}"[:1000]
    order = receipts.insert_receipt_order(
        user_id=user_id,
        customer_id=request.customer_id,
        warehouse_id=warehouse.id,
        header={
            "supplier_name": request.supplier_name,
            "supplier_reference": request.number,
            "expected_date": request.required_date,
            "notes": header_notes,
        },
        lines=[
            (pid, per_product[pid], ("; ".join(notes[pid])[:500] or None))
            for pid in order_of_products
        ],
    )
    # Both in the same UPDATE: ``ck_operation_requests_receipt_order_matches_type`` requires the
    # receipt order exactly on CONVERTED INBOUND requests.
    request.status = "CONVERTED"
    request.receipt_order_id = order.id
    db.session.flush()
    payload = receipts.receipt_order_created_payload(order)
    events.add(receipts.EVENT_ORDER_CREATED, user_id, request.customer_id, payload)
    events.add(
        EVENT_REQUEST_CONVERTED,
        user_id,
        request.customer_id,
        {
            "request_id": request.id,
            "number": request.number,
            "receipt_order_id": order.id,
            "receipt_order_number": order.number,
        },
    )


def _convert_outbound(
    request: OperationRequest,
    user_id: uuid.UUID,
    approved: dict[uuid.UUID, Decimal],
    events: _PendingEvents,
) -> None:
    warehouse = warehouses.lock_warehouse_for_operation(request.warehouse_id)
    order = Order(
        id=uuid.uuid4(),
        request_id=request.id,
        customer_id=request.customer_id,
        order_type=request.request_type,
        warehouse_id=warehouse.id,
        priority=request.priority,
        required_date=request.required_date,
        destination=json_or_null(request.destination),
        status="BACKORDERED",
        notes=request.notes,
        created_by_id=user_id,
        updated_by_id=user_id,
    )
    db.session.add(order)
    db.session.flush()
    lines = []
    for request_line in request.lines:
        line = OrderLine(
            id=uuid.uuid4(),
            order_id=order.id,
            customer_id=order.customer_id,
            request_line_id=request_line.id,
            product_id=request_line.product_id,
            lot_id=request_line.lot_id,
            requested_quantity=request_line.quantity,
            approved_quantity=approved[request_line.id],
            created_at=sa.func.clock_timestamp(),
        )
        db.session.add(line)
        lines.append(line)
    db.session.flush()
    reserved, skipped = _allocate_lines(order, lines, user_id)
    update_order_status(order, user_id)
    _record_event(
        order,
        "created",
        user_id,
        to_status=order.status,
        data={
            "request_id": request.id,
            "request_number": request.number,
            "reserved": reserved,
            "skipped": skipped,
        },
    )
    events.add(
        "order.created",
        user_id,
        order.customer_id,
        {
            "order_id": order.id,
            "number": order.number,
            "request_id": request.id,
            "request_number": request.number,
            "status": order.status,
            "lines": [
                {
                    "order_line_id": line.id,
                    "product_id": line.product_id,
                    "approved_quantity": fmt(line.approved_quantity),
                }
                for line in lines
            ],
            "reserved": reserved,
        },
    )
    events.add(
        EVENT_REQUEST_CONVERTED,
        user_id,
        request.customer_id,
        {
            "request_id": request.id,
            "number": request.number,
            "order_id": order.id,
            "order_number": order.number,
        },
    )


# =========================================================================== orders: helpers
def order_lines(order: Order) -> list[OrderLine]:
    return list(
        db.session.scalars(
            sa.select(OrderLine)
            .where(OrderLine.order_id == order.id)
            .order_by(OrderLine.created_at, OrderLine.id)
        )
    )


def line_reservation(line: OrderLine) -> InventoryReservation | None:
    if line.reservation_id is None:
        return None
    return db.session.get(InventoryReservation, line.reservation_id)


def line_outstanding_picked(line: OrderLine) -> Decimal:
    """Picked and not yet shipped: still reserved at the dispatch staging area."""
    return max(line.picked_quantity - line.shipped_quantity, ZERO)


def line_reserved_open(line: OrderLine) -> Decimal:
    reservation = line_reservation(line)
    if reservation is None or reservation.status != "ACTIVE":
        return ZERO
    return max(reservation.quantity - line_outstanding_picked(line), ZERO)


def line_unreserved(line: OrderLine) -> Decimal:
    return max(pending(line) - line_reserved_open(line), ZERO)


def has_open_picking(order_id: uuid.UUID) -> bool:
    return bool(
        db.session.scalar(
            sa.select(
                sa.exists().where(
                    PickingOrder.order_id == order_id,
                    PickingOrder.status.in_(OPEN_PICKING_STATUSES),
                )
            )
        )
    )


def compute_order_status(order: Order, lines: list[OrderLine]) -> str:
    if order.status == "CANCELLED":
        return "CANCELLED"
    # Etapa 6: once something left the warehouse the order is PARTIALLY_SHIPPED until everything
    # that was approved is shipped or closed as short (returns do not undo the shipment).
    if any(line.shipped_quantity > 0 for line in lines):
        done = all(pending(line) <= 0 and line_outstanding_picked(line) <= 0 for line in lines)
        return "SHIPPED" if done else "PARTIALLY_SHIPPED"
    if has_open_picking(order.id):
        return "IN_PICKING"
    picked_total = sum((line.picked_quantity for line in lines), ZERO)
    pending_total = sum((pending(line) for line in lines), ZERO)
    if pending_total <= 0:
        return "PICKED" if picked_total > 0 else "CANCELLED"
    if picked_total > 0:
        return "PARTIALLY_PICKED"
    reserved_total = sum((line_reserved_open(line) for line in lines), ZERO)
    unreserved_total = sum((line_unreserved(line) for line in lines), ZERO)
    if reserved_total <= 0:
        return "BACKORDERED"
    if unreserved_total <= 0:
        return "RESERVED"
    return "PARTIALLY_RESERVED"


def update_order_status(
    order: Order, user_id: uuid.UUID | None, *, cancel_reason: str | None = None
) -> tuple[str, str] | None:
    """Recompute and set the order status. Returns ``(from, to)`` when it changed."""
    db.session.flush()
    new = compute_order_status(order, order_lines(order))
    old = order.status
    if new == old:
        return None
    order.status = new
    if new == "CANCELLED":
        order.cancelled_at = sa.func.now()
        order.cancelled_reason = cancel_reason or ALL_SHORT_REASON
    order.updated_by_id = user_id
    db.session.flush()
    return old, new


def _record_event(
    order: Order,
    event_type: str,
    actor_id: uuid.UUID | None,
    *,
    status_change: tuple[str, str] | None = None,
    to_status: str | None = None,
    notes: str | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    from_status = status_change[0] if status_change else None
    if status_change:
        to_status = status_change[1]
    db.session.add(
        OrderEvent(
            id=uuid.uuid4(),
            order_id=order.id,
            customer_id=order.customer_id,
            event_type=event_type,
            from_status=from_status,
            to_status=to_status,
            actor_id=actor_id,
            notes=notes,
            data=_jsonable(data or {}),
            created_at=sa.func.clock_timestamp(),  # keeps the order inside a transaction
        )
    )
    db.session.flush()


def record_order_event(
    order: Order,
    event_type: str,
    actor_id: uuid.UUID | None,
    *,
    status_change: tuple[str, str] | None = None,
    notes: str | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    _record_event(order, event_type, actor_id, status_change=status_change, notes=notes, data=data)


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return fmt(value)
    if isinstance(value, date | datetime):
        return value.isoformat()
    return value


def _allocate_lines(
    order: Order, lines: list[OrderLine], user_id: uuid.UUID
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Reserve what is pending and unreserved on each line (partial allowed). Lines are processed
    in their order; products are share-locked. Returns (reserved, skipped)."""
    reserved: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    # Stable order across transactions (by product): two orders competing for the same products
    # lock their balances in the same sequence and never deadlock. Lines asking for a specific lot
    # go before the "any lot" line of the same product.
    def sequence(item: OrderLine) -> tuple[str, bool, str]:
        return (str(item.product_id), item.lot_id is None, str(item.lot_id or ""))

    for line in sorted(lines, key=sequence):
        wanted = line_unreserved(line)
        if wanted <= 0:
            continue
        product = db.session.scalar(
            sa.select(Product).where(Product.id == line.product_id).with_for_update(read=True)
        )
        if not product.is_active:
            skipped.append(
                {
                    "line_id": line.id,
                    "code": "product_inactive",
                    "message": f"El producto {product.sku} está inactivo: no se reserva.",
                }
            )
            continue
        current = line_reservation(line)
        if current is not None and current.status != "ACTIVE":
            current = None
        reservation, quantity = inventory.reserve_up_to(
            user_id,
            customer_id=order.customer_id,
            product_id=line.product_id,
            warehouse_id=order.warehouse_id,
            lot_id=line.lot_id,
            quantity=wanted,
            reference_type=inventory.ORDER_LINE_REFERENCE,
            reference_id=str(line.id),
            reservation=current,
            notes=f"Pedido {order.number}",
        )
        if quantity > 0 and reservation is not None:
            line.reservation_id = reservation.id
            reserved.append(
                {
                    "line_id": line.id,
                    "reservation_id": reservation.id,
                    "reservation_number": reservation.number,
                    "quantity": fmt(quantity),
                }
            )
    db.session.flush()
    return reserved, skipped


# =========================================================================== orders: reads
def _can_see_order(ctx: AuthContext, customer_id: uuid.UUID) -> bool:
    return any(
        ctx.can_access(code, customer_id)
        for code in (READ_ORDERS, MANAGE, "picking.read", "picking.manage")
    )


def visible_order(ctx: AuthContext, order_id: uuid.UUID) -> Order:
    order = db.session.get(Order, order_id)
    if order is None or not _can_see_order(ctx, order.customer_id):
        raise NotFoundError(ORDER_NOT_FOUND)
    return order


def readiness(order: Order) -> dict[str, Any]:
    lines = order_lines(order)
    checks = []

    def check(code: str, ok: bool, yes: str, no: str) -> None:
        checks.append({"code": code, "ok": ok, "message": yes if ok else no})

    check(
        "not_cancelled",
        order.status != "CANCELLED",
        "El pedido no está cancelado.",
        "El pedido está cancelado.",
    )
    outstanding = sum((line_outstanding_picked(line) for line in lines), ZERO)
    # PICKED, or PARTIALLY_SHIPPED with prepared goods still waiting to be shipped (Etapa 6).
    picked_ok = order.status == "PICKED" or (
        order.status == "PARTIALLY_SHIPPED" and outstanding > 0
    )
    check(
        "picked",
        picked_ok,
        "Todo lo aprobado está preparado o cerrado como faltante."
        if order.status == "PICKED"
        else "Hay mercadería preparada pendiente de envío.",
        "No hay mercadería preparada pendiente de envío."
        if order.status in ("PARTIALLY_SHIPPED", "SHIPPED")
        else "El pedido todavía no está preparado por completo.",
    )
    check(
        "no_open_picking",
        not has_open_picking(order.id),
        "No hay preparaciones abiertas.",
        "Hay órdenes de preparación abiertas.",
    )
    unreviewed = db.session.scalar(
        sa.select(sa.func.count()).where(
            PickingDifference.order_id == order.id, PickingDifference.reviewed.is_(False)
        )
    )
    check(
        "differences_reviewed",
        not unreviewed,
        "No hay diferencias de picking sin revisar.",
        f"Hay {unreviewed} diferencia(s) de picking sin revisar.",
    )
    problems = _picked_not_reserved_at_dispatch(order, lines)
    check(
        "picked_reserved_at_dispatch",
        order.status != "CANCELLED" and not problems,
        "Lo preparado sigue reservado en la ubicación de despacho.",
        "Lo preparado ya no está reservado en la ubicación de despacho"
        + (f" ({len(problems)} línea(s))." if problems else "."),
    )
    return {"ready": all(c["ok"] for c in checks), "checks": checks}


def _picked_not_reserved_at_dispatch(order: Order, lines: list[OrderLine]) -> list[uuid.UUID]:
    problems = []
    for line in lines:
        outstanding = line_outstanding_picked(line)
        if outstanding <= 0:
            continue
        reservation = line_reservation(line)
        if reservation is None or reservation.status != "ACTIVE":
            problems.append(line.id)
            continue
        at_dispatch = db.session.scalar(
            sa.select(sa.func.coalesce(sa.func.sum(InventoryReservationAllocation.quantity), 0))
            .join(Location, Location.id == InventoryReservationAllocation.location_id)
            .where(
                InventoryReservationAllocation.reservation_id == reservation.id,
                Location.special_purpose.in_(inventory.ORDER_EXCLUDED_PURPOSES),
                Location.warehouse_id == order.warehouse_id,
            )
        )
        if Decimal(at_dispatch) != outstanding:
            problems.append(line.id)
    return problems


def decorate_orders(ctx: AuthContext, orders: list[Order]) -> list[Order]:
    for order in orders:
        order.ready_for_dispatch = (
            order.status in ("PICKED", "PARTIALLY_SHIPPED") and readiness(order)["ready"]
        )
        # Customer users do not see picking orders.
        order.picking_refs = list(order.picking_orders) if ctx.is_internal else []
    return orders


def get_order(ctx: AuthContext, order_id: uuid.UUID) -> Order:
    return decorate_orders(ctx, [visible_order(ctx, order_id)])[0]


def list_orders(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    o = Order
    stmt = apply_customer_filter(sa.select(o), o.customer_id, ctx, READ_ORDERS)
    if args.get("customer_id") is not None:
        stmt = stmt.where(
            o.customer_id == resolve_target_customer(ctx, READ_ORDERS, args["customer_id"])
        )
    for name in ("warehouse_id", "status", "order_type", "priority"):
        if args.get(name) is not None:
            stmt = stmt.where(getattr(o, name) == args[name])
    stmt = _date_filters(stmt, o.created_at, args)
    if args.get("q"):
        pattern = like_pattern(args["q"])
        request_numbers = sa.select(OperationRequest.id).where(
            OperationRequest.number.ilike(pattern, escape="\\")
        )
        stmt = stmt.where(
            sa.or_(
                o.number.ilike(pattern, escape="\\"),
                o.request_id.in_(request_numbers),
                o.destination["recipient_name"].astext.ilike(pattern, escape="\\"),
            )
        )
    stmt = stmt.order_by(o.created_at.desc(), sa.func.length(o.number).desc(), o.number.desc())
    page = paginate(stmt, args["page"], args["page_size"])
    decorate_orders(ctx, page["items"])
    return page


def order_history(ctx: AuthContext, order_id: uuid.UUID) -> dict[str, Any]:
    order = visible_order(ctx, order_id)
    items = list(
        db.session.scalars(
            sa.select(OrderEvent)
            .where(OrderEvent.order_id == order.id)
            .order_by(OrderEvent.created_at, OrderEvent.id)
        )
    )
    if ctx.is_internal:
        return {"items": items}
    # Customer users do not see picking orders: their events keep only the type, the status change
    # and the time (no picking ids, movements, locations, internal notes or operator).
    return {
        "items": [
            {
                "id": event.id,
                "event_type": event.event_type,
                "from_status": event.from_status,
                "to_status": event.to_status,
                "actor": None,
                "notes": None,
                "data": {},
                "created_at": event.created_at,
            }
            if event.event_type.startswith("picking_")
            else event
            for event in items
        ]
    }


def dispatch_readiness(ctx: AuthContext, order_id: uuid.UUID) -> dict[str, Any]:
    require_internal(ctx, "La preparación para despacho solo la consultan usuarios internos.")
    return readiness(visible_order(ctx, order_id))


# =========================================================================== orders: writes
def lock_order(order_id: uuid.UUID) -> Order:
    """Lock the order, then its lines and their reservations (stable order)."""
    order = db.session.scalar(
        sa.select(Order)
        .where(Order.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if order is None:
        raise NotFoundError(ORDER_NOT_FOUND)
    lines = db.session.scalars(
        sa.select(OrderLine)
        .where(OrderLine.order_id == order_id)
        .order_by(OrderLine.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    reservation_ids = sorted(
        {line.reservation_id for line in lines if line.reservation_id}, key=str
    )
    if reservation_ids:
        db.session.scalars(
            sa.select(InventoryReservation)
            .where(InventoryReservation.id.in_(reservation_ids))
            .order_by(InventoryReservation.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
        for reservation_id in reservation_ids:
            reservation = db.session.get(InventoryReservation, reservation_id)
            db.session.expire(reservation, ["allocations"])
    return order


def lock_order_for(
    ctx: AuthContext, order_id: uuid.UUID, permission: str, message: str = INTERNAL_ONLY_ORDERS
) -> Order:
    require_internal(ctx, message)
    visible_order(ctx, order_id)
    order = lock_order(order_id)
    if not ctx.can_access(permission, order.customer_id):
        raise scope_violation()
    return order


def _ensure_not_cancelled(order: Order) -> None:
    if order.status == "CANCELLED":
        raise ConflictError("El pedido está cancelado.", code="order_cancelled")


def allocate_order(ctx: AuthContext, order_id: uuid.UUID) -> Order:
    order = lock_order_for(ctx, order_id, MANAGE)
    _ensure_not_cancelled(order)
    reserved, skipped = _allocate_lines(order, order_lines(order), ctx.user_id)
    change = update_order_status(order, ctx.user_id)
    _record_event(
        order,
        "allocated",
        ctx.user_id,
        status_change=change,
        data={"reserved": reserved, "skipped": skipped},
    )
    customer_id, number, status = order.customer_id, order.number, order.status
    db.session.commit()
    _record(
        "order.allocated",
        ctx.user_id,
        customer_id,
        {
            "order_id": order_id,
            "number": number,
            "status": status,
            "reserved": _jsonable(reserved),
            "skipped": _jsonable(skipped),
        },
    )
    result = get_order(ctx, order_id)
    result.skipped = skipped
    return result


def close_short(ctx: AuthContext, order_id: uuid.UUID, data: dict[str, Any]) -> Order:
    order = lock_order_for(ctx, order_id, MANAGE)
    _ensure_not_cancelled(order)
    lines = order_lines(order)
    by_id = {line.id: line for line in lines}
    closing: list[tuple[OrderLine, Decimal]] = []
    if data.get("lines"):
        seen: set[uuid.UUID] = set()
        for index, item in enumerate(data["lines"]):
            prefix = f"lines.{index}."
            line = by_id.get(item["line_id"])
            if line is None:
                message = "La línea no pertenece al pedido."
                raise ValidationError(message, details=field_error(f"{prefix}line_id", message))
            if line.id in seen:
                message = "La línea figura más de una vez."
                raise ValidationError(message, details=field_error(f"{prefix}line_id", message))
            seen.add(line.id)
            product = db.session.get(Product, line.product_id)
            inventory.check_quantity(product, item["quantity"], f"{prefix}quantity")
            available = line_unreserved(line)
            if item["quantity"] > available:
                message = (
                    "Solo se puede cerrar como faltante lo pendiente sin reservar "
                    f"({fmt(available)})."
                )
                raise ValidationError(
                    message,
                    code="quantity_exceeds_pending",
                    details={
                        **field_error(f"{prefix}quantity", message),
                        "unreserved": fmt(available),
                    },
                )
            closing.append((line, item["quantity"]))
    else:
        closing = [(line, line_unreserved(line)) for line in lines if line_unreserved(line) > 0]
    if not closing or all(quantity <= 0 for _, quantity in closing):
        raise ConflictError(
            "No hay cantidades pendientes sin reservar para cerrar como faltante.",
            code="nothing_to_close",
        )
    for line, quantity in closing:
        line.short_quantity = line.short_quantity + quantity
    change = update_order_status(order, ctx.user_id, cancel_reason=data["reason"])
    closed = [{"line_id": line.id, "quantity": fmt(q)} for line, q in closing if q > 0]
    _record_event(
        order,
        "short_closed",
        ctx.user_id,
        status_change=change,
        notes=data["reason"],
        data={"lines": closed},
    )
    customer_id, number, status = order.customer_id, order.number, order.status
    db.session.commit()
    _record(
        "order.short_closed",
        ctx.user_id,
        customer_id,
        {
            "order_id": order_id,
            "number": number,
            "status": status,
            "reason": data["reason"],
            "lines": _jsonable(closed),
        },
    )
    return get_order(ctx, order_id)


def _ensure_no_shipments(order: Order) -> None:
    """Etapa 6: an order with dispatched shipments cannot be cancelled; with PENDING / READY ones
    they must be cancelled first (their goods stay reserved for the order)."""
    statuses = set(
        db.session.scalars(
            sa.select(Shipment.status).where(Shipment.order_id == order.id).distinct()
        )
    )
    if statuses - {"PENDING", "READY", "CANCELLED"}:
        raise ConflictError(
            "El pedido tiene envíos despachados: no se puede cancelar.",
            code="order_has_shipments",
        )
    if statuses & {"PENDING", "READY"}:
        raise ConflictError(
            "El pedido tiene envíos pendientes o preparados: cancélelos primero.",
            code="order_has_open_shipments",
        )


def cancel_order(ctx: AuthContext, order_id: uuid.UUID, data: dict[str, Any]) -> Order:
    order = lock_order_for(ctx, order_id, MANAGE)
    if order.status == "CANCELLED":
        raise ConflictError("El pedido ya está cancelado.", code="order_cancelled")
    _ensure_no_shipments(order)
    if has_open_picking(order.id):
        raise ConflictError(
            "El pedido tiene órdenes de preparación abiertas: cancélelas o complételas primero.",
            code="order_has_open_picking",
        )
    lines = order_lines(order)
    released = []
    picked_left = []
    for line in lines:
        reservation = line_reservation(line)
        if reservation is not None and reservation.status == "ACTIVE":
            inventory.release_reservation_records(
                reservation, ctx.user_id, f"Pedido {order.number} cancelado: {data['reason']}"[:500]
            )
            released.append(
                {"line_id": line.id, "reservation_id": reservation.id, "number": reservation.number}
            )
        line.reservation_id = None
        if line.picked_quantity > 0:
            picked_left.append({"line_id": line.id, "picked_quantity": fmt(line.picked_quantity)})
    previous = order.status
    order.status = "CANCELLED"
    order.cancelled_at = sa.func.now()
    order.cancelled_reason = data["reason"]
    order.updated_by_id = ctx.user_id
    db.session.flush()
    _record_event(
        order,
        "cancelled",
        ctx.user_id,
        status_change=(previous, "CANCELLED"),
        notes=data["reason"],
        data={
            "released_reservations": released,
            # Picked goods stay at the dispatch location, released (AVAILABLE).
            "picked_left_at_dispatch": picked_left,
        },
    )
    customer_id, number = order.customer_id, order.number
    db.session.commit()
    _record(
        "order.cancelled",
        ctx.user_id,
        customer_id,
        {
            "order_id": order_id,
            "number": number,
            "from_status": previous,
            "reason": data["reason"],
            "released_reservations": _jsonable(released),
            "picked_left_at_dispatch": picked_left,
        },
    )
    return get_order(ctx, order_id)


# =========================================================================== availability
def availability(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    customer_id = resolve_target_customer(ctx, READ_ORDERS, args["customer_id"])
    warehouse = db.session.get(Warehouse, args["warehouse_id"])
    if warehouse is None:
        message = "El depósito no existe."
        raise ValidationError(message, details=field_error("warehouse_id", message))
    product_ids = args.get("product_ids") or None
    if product_ids is not None:
        product_ids = list(dict.fromkeys(product_ids))
        owned = set(
            db.session.scalars(
                sa.select(Product.id).where(
                    Product.id.in_(product_ids), Product.customer_id == customer_id
                )
            )
        )
        unknown = [pid for pid in product_ids if pid not in owned]
        if unknown:
            message = "Hay productos que no existen o no son del cliente."
            raise ValidationError(
                message,
                details={
                    **field_error("product_ids", message),
                    "product_ids": [str(u) for u in unknown],
                },
            )
    result = inventory.availability(customer_id, warehouse.id, product_ids, args.get("lot_id"))
    products = {
        p.id: p for p in db.session.scalars(sa.select(Product).where(Product.id.in_(list(result))))
    }
    lot_ids = {lot_id for entry in result.values() for lot_id in entry.lots}
    lots = (
        {lot.id: lot for lot in db.session.scalars(sa.select(Lot).where(Lot.id.in_(lot_ids)))}
        if lot_ids
        else {}
    )
    items = []
    for pid, entry in result.items():
        product = products[pid]
        lot_items = sorted(
            (
                {
                    "lot_id": lot_id,
                    "lot_code": lots[lot_id].lot_code,
                    "expires_on": lots[lot_id].expires_on,
                    "available_quantity": quantity,
                }
                for lot_id, quantity in entry.lots.items()
            ),
            key=lambda item: (item["expires_on"] or date.max, item["lot_code"]),
        )
        items.append(
            {
                "product_id": pid,
                "product_sku": product.sku,
                "product_name": product.name,
                "unit_of_measure": product.unit_of_measure,
                "available_quantity": entry.available,
                "excluded_outbound_blocked": entry.excluded_outbound_blocked,
                "excluded_expired": entry.excluded_expired,
                "excluded_not_active_lot": entry.excluded_not_active_lot,
                "excluded_dispatch_staging": entry.excluded_dispatch_staging,
                "lots": lot_items,
            }
        )
    items.sort(key=lambda item: item["product_sku"])
    return {"items": items}
