"""Approval policies and decisions on operation requests (Etapa 5).

- Policy applied on submission: the most specific *active* one (customer + type -> customer ->
  type -> global). Without any: 1 approval, no self-approval. ``requires_approval = false``
  freezes ``required_approvals = 0`` (system approval and immediate conversion).
- Decisions: only internal users with ``approvals.decide`` on the customer; the request is locked
  ``FOR UPDATE`` so concurrent decisions are serialized (a request is converted once). One
  decision per approver and request version; the requester cannot decide unless the frozen policy
  allows self-approval. When the approvals of the current version reach the frozen requirement
  the request is APPROVED and converted in the same transaction (the quantities of the **last**
  approver are used).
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
from app.core.events import EventStore
from app.core.permissions import AuthContext
from app.core.schemas import paginate
from app.core.tenancy import (
    apply_customer_filter,
    apply_customer_or_shared_filter,
    require_internal,
    resolve_target_customer,
    scope_violation,
)
from app.extensions import db
from app.modules.approvals.models import ApprovalPolicy, RequestApproval
from app.modules.customers.models import Customer
from app.modules.inventory import services as inventory
from app.modules.notifications.emit import emit
from app.modules.orders import services as orders
from app.modules.orders.models import OperationRequest
from app.modules.products.models import Product

DECIDE = "approvals.decide"
MANAGE = "approvals.manage"

DEFAULT_POLICY = (1, False)
POLICY_NOT_FOUND = "La política de aprobación no existe."
POLICY_EXISTS = "Ya existe una política activa para ese cliente y tipo de solicitud."
INTERNAL_ONLY = "Solo los usuarios internos aprueban o rechazan solicitudes."
PRIORITY_RANK = {"URGENT": 0, "HIGH": 1, "NORMAL": 2, "LOW": 3}

EVENT_APPROVED = "approval.approved"
EVENT_REJECTED = "approval.rejected"
EVENT_REQUEST_APPROVED = "request.approved"
EVENT_REQUEST_REJECTED = "request.rejected"
EVENT_POLICY_CREATED = "approval.policy_created"
EVENT_POLICY_UPDATED = "approval.policy_updated"
EVENT_POLICY_ENABLED = "approval.policy_enabled"
EVENT_POLICY_DISABLED = "approval.policy_disabled"

register_constraint_error(
    "uq_approval_policies_active_scope", 409, "approval_policy_already_exists", POLICY_EXISTS
)
register_constraint_error(
    "uq_request_approvals_once_per_version",
    409,
    "approval_already_recorded",
    "Ya registró su decisión sobre esta versión de la solicitud.",
)
register_constraint_error(
    "trg_request_approvals_immutable",
    409,
    "record_immutable",
    "Las decisiones de aprobación no se modifican.",
)
register_constraint_error(
    "ck_approval_policies_required_approvals_range",
    422,
    "validation_error",
    "Entre 1 y 3 aprobaciones.",
    field="required_approvals",
)


# =========================================================================== policy resolution
def active_policies() -> list[ApprovalPolicy]:
    return list(db.session.scalars(sa.select(ApprovalPolicy).where(ApprovalPolicy.is_active)))


def resolve_policy(
    customer_id: uuid.UUID,
    request_type: str,
    policies: list[ApprovalPolicy] | None = None,
) -> tuple[int, bool]:
    """``(required approvals, self approval allowed)`` of the most specific active policy."""
    if policies is None:
        policies = list(
            db.session.scalars(
                sa.select(ApprovalPolicy).where(
                    ApprovalPolicy.is_active,
                    sa.or_(
                        ApprovalPolicy.customer_id.is_(None),
                        ApprovalPolicy.customer_id == customer_id,
                    ),
                    sa.or_(
                        ApprovalPolicy.request_type.is_(None),
                        ApprovalPolicy.request_type == request_type,
                    ),
                )
            )
        )
    by_scope = {(p.customer_id, p.request_type): p for p in policies if p.is_active}
    for scope in (
        (customer_id, request_type),
        (customer_id, None),
        (None, request_type),
        (None, None),
    ):
        policy = by_scope.get(scope)
        if policy is not None:
            required = policy.required_approvals if policy.requires_approval else 0
            return required, policy.allow_self_approval
    return DEFAULT_POLICY


# =========================================================================== decisions
def _lock_for_decision(ctx: AuthContext, request_id: uuid.UUID) -> OperationRequest:
    require_internal(ctx, INTERNAL_ONLY)
    orders.visible_request(ctx, request_id)
    request = orders.lock_request(request_id)
    if not ctx.can_access(DECIDE, request.customer_id):
        raise scope_violation()
    if request.status != "SUBMITTED":
        raise ConflictError(
            "La solicitud no está pendiente de aprobación.",
            code="request_not_pending",
            details={"status": request.status},
        )
    if request.requested_by_id == ctx.user_id and not request.self_approval_allowed:
        raise ForbiddenError(
            "Quien hizo la solicitud no puede decidir sobre ella (segregación de funciones).",
            code="self_approval_not_allowed",
        )
    already = db.session.scalar(
        sa.select(
            sa.exists().where(
                RequestApproval.request_id == request.id,
                RequestApproval.request_version == request.version,
                RequestApproval.approver_id == ctx.user_id,
            )
        )
    )
    if already:
        raise ConflictError(
            "Ya registró su decisión sobre esta versión de la solicitud.",
            code="approval_already_recorded",
        )
    return request


def _approved_lines(
    request: OperationRequest, items: list[dict[str, Any]] | None
) -> list[dict[str, str]] | None:
    if items is None:
        return None
    lines = {line.id: line for line in request.lines}
    result: dict[uuid.UUID, Decimal] = {}
    for index, item in enumerate(items):
        prefix = f"lines.{index}."
        line = lines.get(item["line_id"])
        if line is None:
            message = "La línea no pertenece a la solicitud."
            raise ValidationError(message, details=field_error(f"{prefix}line_id", message))
        if line.id in result:
            message = "La línea figura más de una vez."
            raise ValidationError(message, details=field_error(f"{prefix}line_id", message))
        quantity = item["approved_quantity"]
        if quantity > line.quantity:
            message = "La cantidad aprobada no puede superar la pedida."
            raise ValidationError(
                message,
                code="approved_exceeds_requested",
                details=field_error(f"{prefix}approved_quantity", message),
            )
        inventory.check_quantity(
            db.session.get(Product, line.product_id), quantity, f"{prefix}approved_quantity"
        )
        result[line.id] = quantity
    final = {line.id: result.get(line.id, line.quantity) for line in request.lines}
    if all(quantity <= 0 for quantity in final.values()):
        message = "Todas las cantidades aprobadas son cero: rechace la solicitud."
        raise ValidationError(
            message, code="nothing_approved", details=field_error("lines", message)
        )
    return [
        {"line_id": str(line_id), "approved_quantity": inventory.fmt(quantity)}
        for line_id, quantity in result.items()
    ]


def approve_request(
    ctx: AuthContext, request_id: uuid.UUID, data: dict[str, Any]
) -> OperationRequest:
    request = _lock_for_decision(ctx, request_id)
    approved_lines = _approved_lines(request, data.get("lines"))
    approval = RequestApproval(
        id=uuid.uuid4(),
        request_id=request.id,
        customer_id=request.customer_id,
        request_version=request.version,
        approver_id=ctx.user_id,
        decision="APPROVED",
        notes=data.get("notes"),
        approved_lines=orders.json_or_null(approved_lines),
        decided_at=sa.func.clock_timestamp(),  # "last approver" order inside a transaction
    )
    db.session.add(approval)
    db.session.flush()
    count = db.session.scalar(
        sa.select(sa.func.count()).where(
            RequestApproval.request_id == request.id,
            RequestApproval.request_version == request.version,
            RequestApproval.decision == "APPROVED",
        )
    )
    events = orders._PendingEvents()
    events.add(
        EVENT_APPROVED,
        ctx.user_id,
        request.customer_id,
        {
            "request_id": request.id,
            "number": request.number,
            "version": request.version,
            "approval_id": approval.id,
            "approvals": count,
            "required_approvals": request.required_approvals,
            "approved_lines": approved_lines,
        },
    )
    if count >= (request.required_approvals or 0):
        request.status = "APPROVED"
        request.updated_by_id = ctx.user_id
        db.session.flush()
        events.add(
            EVENT_REQUEST_APPROVED,
            ctx.user_id,
            request.customer_id,
            {"request_id": request.id, "number": request.number, "version": request.version},
        )
        orders.convert_request(request, ctx.user_id, events)
        emit(
            "order.approved",
            request.customer_id,
            "operation_request",
            request.id,
            {"request_id": request.id, "number": request.number, "version": request.version},
            dedupe_token=request.version,
        )
    db.session.commit()
    events.record()
    return orders.get_request(ctx, request_id)


def reject_request(
    ctx: AuthContext, request_id: uuid.UUID, data: dict[str, Any]
) -> OperationRequest:
    request = _lock_for_decision(ctx, request_id)
    approval = RequestApproval(
        id=uuid.uuid4(),
        request_id=request.id,
        customer_id=request.customer_id,
        request_version=request.version,
        approver_id=ctx.user_id,
        decision="REJECTED",
        notes=data.get("notes"),
        rejection_reason=data["rejection_reason"],
    )
    db.session.add(approval)
    request.status = "REJECTED"
    request.rejection_reason = data["rejection_reason"]
    request.updated_by_id = ctx.user_id
    db.session.flush()
    customer_id, number, version = request.customer_id, request.number, request.version
    approval_id = approval.id
    emit(
        "order.rejected",
        customer_id,
        "operation_request",
        request_id,
        {"request_id": request_id, "number": number, "version": version},
        dedupe_token=approval_id,
    )
    db.session.commit()
    for event_type in (EVENT_REJECTED, EVENT_REQUEST_REJECTED):
        EventStore.record(
            event_type,
            actor_user_id=ctx.user_id,
            customer_id=customer_id,
            payload={
                "request_id": request_id,
                "number": number,
                "version": version,
                "approval_id": approval_id,
                "rejection_reason": data["rejection_reason"],
            },
        )
    return orders.get_request(ctx, request_id)


def list_pending(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    require_internal(ctx, INTERNAL_ONLY)
    r = OperationRequest
    stmt = apply_customer_filter(sa.select(r), r.customer_id, ctx, DECIDE).where(
        r.status == "SUBMITTED",
        sa.or_(r.requested_by_id != ctx.user_id, r.self_approval_allowed.is_(True)),
        ~sa.exists().where(
            RequestApproval.request_id == r.id,
            RequestApproval.request_version == r.version,
            RequestApproval.approver_id == ctx.user_id,
        ),
    )
    if args.get("customer_id") is not None:
        stmt = stmt.where(
            r.customer_id == resolve_target_customer(ctx, DECIDE, args["customer_id"])
        )
    for name in ("warehouse_id", "request_type", "priority"):
        if args.get(name) is not None:
            stmt = stmt.where(getattr(r, name) == args[name])
    rank = sa.case(PRIORITY_RANK, value=r.priority, else_=9)
    stmt = stmt.order_by(rank, r.submitted_at, r.number)
    page = paginate(stmt, args["page"], args["page_size"])
    orders.decorate_requests(page["items"])
    return page


# =========================================================================== policies
def _policy_permission(ctx: AuthContext) -> str:
    """Permission whose scope applies to policy reads (``approvals.manage`` or, to read only,
    ``approvals.decide``); 403 without either."""
    require_internal(ctx, "Solo los usuarios internos consultan políticas de aprobación.")
    if ctx.has(MANAGE):
        return MANAGE
    if ctx.has(DECIDE):
        return DECIDE
    raise ForbiddenError(details={"required_permissions": [MANAGE, DECIDE]})


def _check_policy_scope(ctx: AuthContext, customer_id: uuid.UUID | None) -> None:
    """Writing the default policy (no customer) needs a global ``approvals.manage``."""
    require_internal(ctx, "Solo los usuarios internos configuran políticas de aprobación.")
    if customer_id is None:
        if not ctx.has_global(MANAGE):
            raise scope_violation("Las políticas por defecto requieren alcance global.")
    elif not ctx.can_access(MANAGE, customer_id):
        raise scope_violation()


def _visible_policy(ctx: AuthContext, policy_id: uuid.UUID) -> ApprovalPolicy:
    policy = db.session.get(ApprovalPolicy, policy_id)
    permission = _policy_permission(ctx)
    visible = policy is not None and (
        ctx.has(permission)
        if policy.customer_id is None
        else ctx.can_access(permission, policy.customer_id)
    )
    if not visible:
        raise NotFoundError(POLICY_NOT_FOUND)
    return policy


def get_policy(ctx: AuthContext, policy_id: uuid.UUID) -> ApprovalPolicy:
    return _visible_policy(ctx, policy_id)


def _lock_policy(ctx: AuthContext, policy_id: uuid.UUID) -> ApprovalPolicy:
    _visible_policy(ctx, policy_id)
    policy = db.session.scalar(
        sa.select(ApprovalPolicy)
        .where(ApprovalPolicy.id == policy_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    _check_policy_scope(ctx, policy.customer_id)
    return policy


def _ensure_scope_free(
    customer_id: uuid.UUID | None, request_type: str | None, exclude: uuid.UUID | None = None
) -> None:
    stmt = sa.select(ApprovalPolicy.id).where(
        ApprovalPolicy.is_active,
        ApprovalPolicy.customer_id.is_not_distinct_from(customer_id),
        ApprovalPolicy.request_type.is_not_distinct_from(request_type),
    )
    if exclude is not None:
        stmt = stmt.where(ApprovalPolicy.id != exclude)
    if db.session.scalar(stmt.limit(1)) is not None:
        raise ConflictError(POLICY_EXISTS, code="approval_policy_already_exists")


def list_policies(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    permission = _policy_permission(ctx)
    p = ApprovalPolicy
    stmt = apply_customer_or_shared_filter(sa.select(p), p.customer_id, ctx, permission)
    if args.get("customer_id") is not None:
        stmt = stmt.where(
            p.customer_id == resolve_target_customer(ctx, permission, args["customer_id"])
        )
    if args.get("request_type") is not None:
        stmt = stmt.where(p.request_type == args["request_type"])
    if args.get("is_active") is not None:
        stmt = stmt.where(p.is_active.is_(args["is_active"]))
    stmt = stmt.order_by(
        p.customer_id.is_not(None),
        p.customer_id,
        p.request_type.is_not(None),
        p.request_type,
        p.is_active.desc(),
        p.created_at.desc(),
    )
    return paginate(stmt, args["page"], args["page_size"])


def _policy_payload(policy: ApprovalPolicy) -> dict[str, Any]:
    return {
        "policy_id": policy.id,
        "customer_id": policy.customer_id,
        "request_type": policy.request_type,
        "requires_approval": policy.requires_approval,
        "required_approvals": policy.required_approvals,
        "allow_self_approval": policy.allow_self_approval,
        "is_active": policy.is_active,
    }


def _commit_policy(ctx: AuthContext, policy: ApprovalPolicy, event_type: str) -> ApprovalPolicy:
    db.session.flush()
    payload = _policy_payload(policy)
    policy_id = policy.id
    db.session.commit()
    EventStore.record(
        event_type, actor_user_id=ctx.user_id, customer_id=payload["customer_id"], payload=payload
    )
    return db.session.get(ApprovalPolicy, policy_id)  # type: ignore[return-value]


def create_policy(ctx: AuthContext, data: dict[str, Any]) -> ApprovalPolicy:
    customer_id = data.get("customer_id")
    _check_policy_scope(ctx, customer_id)
    if customer_id is not None and db.session.get(Customer, customer_id) is None:
        message = "El cliente no existe."
        raise ValidationError(message, details=field_error("customer_id", message))
    _ensure_scope_free(customer_id, data.get("request_type"))
    policy = ApprovalPolicy(
        id=uuid.uuid4(),
        customer_id=customer_id,
        request_type=data.get("request_type"),
        requires_approval=data["requires_approval"],
        required_approvals=data["required_approvals"],
        allow_self_approval=data["allow_self_approval"],
        is_active=True,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    db.session.add(policy)
    return _commit_policy(ctx, policy, EVENT_POLICY_CREATED)


def update_policy(ctx: AuthContext, policy_id: uuid.UUID, data: dict[str, Any]) -> ApprovalPolicy:
    policy = _lock_policy(ctx, policy_id)
    fields = ("requires_approval", "required_approvals", "allow_self_approval")
    changes = {f: data[f] for f in fields if f in data and getattr(policy, f) != data[f]}
    if not changes:
        db.session.rollback()
        return db.session.get(ApprovalPolicy, policy_id)  # type: ignore[return-value]
    for name, value in changes.items():
        setattr(policy, name, value)
    policy.updated_by_id = ctx.user_id
    return _commit_policy(ctx, policy, EVENT_POLICY_UPDATED)


def set_policy_active(ctx: AuthContext, policy_id: uuid.UUID, active: bool) -> ApprovalPolicy:
    policy = _lock_policy(ctx, policy_id)
    if policy.is_active == active:
        db.session.rollback()
        return db.session.get(ApprovalPolicy, policy_id)  # type: ignore[return-value]
    if active:
        _ensure_scope_free(policy.customer_id, policy.request_type, exclude=policy.id)
    policy.is_active = active
    policy.updated_by_id = ctx.user_id
    return _commit_policy(ctx, policy, EVENT_POLICY_ENABLED if active else EVENT_POLICY_DISABLED)
