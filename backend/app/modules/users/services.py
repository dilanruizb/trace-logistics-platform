"""User management rules: tenancy, no self-assignment, no privilege escalation, audit."""

from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import selectinload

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
from app.core.security.passwords import hash_password
from app.core.tenancy import apply_customer_filter, resolve_target_customer, scope_violation
from app.extensions import db
from app.modules.auth.services import REVOKE_USER_DISABLED, normalize_email, revoke_user_sessions
from app.modules.carriers.models import Carrier
from app.modules.customers.models import Customer
from app.modules.users.models import Role, User, UserRole

USER_NOT_FOUND = "El usuario no existe."
CARRIER_ROLE = "CARRIER"

EVENT_USER_CREATED = "user.created"
EVENT_USER_UPDATED = "user.updated"
EVENT_USER_DISABLED = "user.disabled"
EVENT_USER_ENABLED = "user.enabled"
EVENT_ROLE_ASSIGNED = "user.role_assigned"
EVENT_ROLE_UNASSIGNED = "user.role_unassigned"

register_constraint_error(
    "uq_users_email",
    409,
    "email_already_exists",
    "Ya existe un usuario con ese email.",
    field="email",
)
register_constraint_error(
    "fk_users_customer_id_customers",
    422,
    "validation_error",
    "El cliente no existe.",
    field="customer_id",
)
register_constraint_error(
    "fk_users_carrier_id_carriers",
    422,
    "validation_error",
    "El transportista no existe.",
    field="carrier_id",
)
register_constraint_error(
    "ck_users_scope_exclusive",
    422,
    "validation_error",
    "Un usuario no puede ser de un cliente y de un transportista a la vez.",
    field="carrier_id",
)
register_constraint_error(
    "uq_user_roles_user_id_role_id_customer_id",
    409,
    "role_already_assigned",
    "El usuario ya tiene ese rol en ese alcance.",
)
register_constraint_error(
    "trg_user_roles_customer_scope",
    422,
    "validation_error",
    "Un usuario de cliente solo puede tener roles para su propio cliente.",
    field="customer_id",
)
register_constraint_error(
    "fk_user_roles_customer_id_customers",
    422,
    "validation_error",
    "El cliente no existe.",
    field="customer_id",
)


def _field_error(field: str, message: str) -> ValidationError:
    return ValidationError(details={"errors": {"json": {field: [message]}}})


def _user_query() -> sa.Select:
    return sa.select(User).options(
        selectinload(User.customer),
        selectinload(User.carrier),
        selectinload(User.role_assignments).selectinload(UserRole.role),
    )


# --------------------------------------------------------------------------------------------- #
# Loading with tenancy
# --------------------------------------------------------------------------------------------- #
def _get_user(user_id: uuid.UUID, *, lock: bool = False) -> User | None:
    stmt = _user_query().where(User.id == user_id)
    if lock:
        stmt = stmt.with_for_update(of=User).execution_options(populate_existing=True)
    return db.session.scalar(stmt)


def _load_for(ctx: AuthContext, permission: str, user_id: uuid.UUID, *, lock: bool = False) -> User:
    """Load a user the caller may act on with ``permission``.

    Not visible (neither readable nor in the permission's scope) -> 404; visible but outside the
    permission's scope -> 403.
    """
    user = _get_user(user_id, lock=lock)
    if user is None:
        raise NotFoundError(USER_NOT_FOUND)
    if not ctx.can_access(permission, user.customer_id):
        if not ctx.can_access("users.read", user.customer_id):
            raise NotFoundError(USER_NOT_FOUND)
        raise scope_violation("No tiene permisos sobre este usuario.")
    return user


def _effective_scope(user: User, assignment_customer_id: uuid.UUID | None) -> uuid.UUID | None:
    return user.customer_id if user.customer_id is not None else assignment_customer_id


def _missing_permissions(
    ctx: AuthContext, role: Role, scope_customer_id: uuid.UUID | None
) -> list[str]:
    return sorted(p.code for p in role.permissions if not ctx.can_access(p.code, scope_customer_id))


def _ensure_covers(ctx: AuthContext, target: User) -> None:
    """The actor must hold every permission the target holds (no acting on a superior)."""
    missing: set[str] = set()
    for assignment in target.role_assignments:
        scope = _effective_scope(target, assignment.customer_id)
        missing.update(_missing_permissions(ctx, assignment.role, scope))
    if missing:
        raise ForbiddenError(
            "No puede administrar a un usuario con más privilegios que usted.",
            code="privilege_escalation",
            details={"missing_permissions": sorted(missing)},
        )


def _active_customer(customer_id: uuid.UUID, field: str = "customer_id") -> Customer:
    customer = db.session.get(Customer, customer_id)
    if customer is None:
        raise _field_error(field, "El cliente no existe.")
    if not customer.is_active:
        raise ConflictError("El cliente está inactivo.", code="customer_inactive")
    return customer


# --------------------------------------------------------------------------------------------- #
# Queries
# --------------------------------------------------------------------------------------------- #
def list_users(ctx: AuthContext, args: dict[str, Any]) -> dict[str, Any]:
    stmt = sa.select(User).options(selectinload(User.customer), selectinload(User.carrier))
    stmt = apply_customer_filter(stmt, User.customer_id, ctx, "users.read")
    if args.get("customer_id") is not None:
        target = resolve_target_customer(ctx, "users.read", args["customer_id"])
        stmt = stmt.where(User.customer_id == target)
    if args.get("is_active") is not None:
        stmt = stmt.where(User.is_active.is_(args["is_active"]))
    if args.get("q"):
        pattern = like_pattern(args["q"])
        full_name = sa.func.concat(User.first_name, " ", User.last_name)
        stmt = stmt.where(
            sa.or_(
                User.email.ilike(pattern, escape="\\"),
                User.first_name.ilike(pattern, escape="\\"),
                User.last_name.ilike(pattern, escape="\\"),
                full_name.ilike(pattern, escape="\\"),
            )
        )
    stmt = stmt.order_by(User.email, User.id)
    return paginate(stmt, args["page"], args["page_size"])


def get_user(ctx: AuthContext, user_id: uuid.UUID) -> User:
    user = _get_user(user_id)
    if user is None or not ctx.can_access("users.read", user.customer_id):
        raise NotFoundError(USER_NOT_FOUND)
    return user


# --------------------------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------------------------- #
def create_user(ctx: AuthContext, data: dict[str, Any]) -> User:
    carrier_id = data.get("carrier_id")
    if carrier_id is not None and data.get("customer_id") is not None:
        raise _field_error(
            "carrier_id", "Un usuario no puede ser de un cliente y de un transportista a la vez."
        )
    customer_id = resolve_target_customer(ctx, "users.create", data.get("customer_id"))
    if customer_id is None and not (ctx.is_internal and ctx.has_global("users.create")):
        raise scope_violation(
            "Solo un administrador global puede crear usuarios internos o de transportistas."
        )
    if customer_id is not None:
        _active_customer(customer_id)
    if carrier_id is not None:
        carrier = db.session.get(Carrier, carrier_id)
        if carrier is None:
            raise _field_error("carrier_id", "El transportista no existe.")
        if not carrier.is_active:
            raise ConflictError("El transportista está inactivo.", code="carrier_inactive")

    email = normalize_email(data["email"])
    if db.session.scalar(sa.select(User.id).where(User.email == email)) is not None:
        raise ConflictError("Ya existe un usuario con ese email.", code="email_already_exists")

    user = User(
        id=uuid.uuid4(),
        email=email,
        password_hash=hash_password(data["password"]),
        first_name=data["first_name"],
        last_name=data["last_name"],
        customer_id=customer_id,
        carrier_id=carrier_id,
        is_active=True,
        is_verified=False,
    )
    db.session.add(user)
    db.session.commit()
    EventStore.record(
        EVENT_USER_CREATED,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        payload={"user_id": user.id, "email": email, "user_type": _user_type(user)},
    )
    return _get_user(user.id)  # type: ignore[return-value]


def _user_type(user: User) -> str:
    return "internal" if user.is_internal else "external"


def update_user(ctx: AuthContext, user_id: uuid.UUID, data: dict[str, Any]) -> User:
    user = _load_for(ctx, "users.update", user_id, lock=True)
    if user.id != ctx.user_id:
        _ensure_covers(ctx, user)
    elif "is_verified" in data and data["is_verified"] != user.is_verified:
        raise ForbiddenError("No puede cambiar la verificación de su propio usuario.")
    changes: dict[str, Any] = {}
    for field in ("first_name", "last_name", "is_verified"):
        if field in data and getattr(user, field) != data[field]:
            changes[field] = data[field]
            setattr(user, field, data[field])
    if changes:
        db.session.commit()
        EventStore.record(
            EVENT_USER_UPDATED,
            actor_user_id=ctx.user_id,
            customer_id=user.customer_id,
            payload={"user_id": user.id, "changes": changes},
        )
    else:
        db.session.rollback()
    return _get_user(user_id)  # type: ignore[return-value]


def set_user_active(ctx: AuthContext, user_id: uuid.UUID, active: bool) -> User:
    user = _load_for(ctx, "users.disable", user_id, lock=True)
    if not active and user.id == ctx.user_id:
        raise ConflictError("No puede desactivar su propio usuario.", code="cannot_disable_self")
    _ensure_covers(ctx, user)
    if user.is_active != active:
        user.is_active = active
        revoked = 0 if active else revoke_user_sessions(user.id, REVOKE_USER_DISABLED)
        db.session.commit()
        EventStore.record(
            EVENT_USER_ENABLED if active else EVENT_USER_DISABLED,
            actor_user_id=ctx.user_id,
            customer_id=user.customer_id,
            payload={"user_id": user.id, "revoked_sessions": revoked},
        )
    else:
        db.session.rollback()
    return _get_user(user_id)  # type: ignore[return-value]


def _check_assignment_rights(
    ctx: AuthContext, target: User, role: Role, scope: uuid.UUID | None
) -> None:
    if target.id == ctx.user_id:
        raise ForbiddenError(
            "No puede modificar sus propios roles.", code="self_assignment_forbidden"
        )
    if not ctx.can_access("roles.assign", scope):
        raise scope_violation("No puede asignar roles en ese alcance.")
    missing = _missing_permissions(ctx, role, scope)
    if missing:
        raise ForbiddenError(
            "No puede otorgar permisos que usted no tiene en ese alcance.",
            code="privilege_escalation",
            details={"missing_permissions": missing},
        )


def assign_role(ctx: AuthContext, user_id: uuid.UUID, data: dict[str, Any]) -> UserRole:
    target = _load_for(ctx, "roles.assign", user_id, lock=True)
    if target.id == ctx.user_id:
        raise ForbiddenError(
            "No puede modificar sus propios roles.", code="self_assignment_forbidden"
        )
    role = db.session.scalar(
        sa.select(Role).options(selectinload(Role.permissions)).where(Role.id == data["role_id"])
    )
    if role is None:
        raise _field_error("role_id", "El rol no existe.")
    if not role.is_active:
        raise ConflictError("El rol está inactivo.", code="role_inactive")

    requested = data.get("customer_id")
    if target.carrier_id is not None:
        # Carrier users hold only the CARRIER role, always global (no customer scope).
        if role.name != CARRIER_ROLE:
            raise ValidationError(
                "Un usuario de transportista solo puede tener el rol CARRIER.",
                code="role_not_allowed_for_carrier_user",
                details={"errors": {"json": {"role_id": ["Solo se admite el rol CARRIER."]}}},
            )
        if requested is not None:
            raise _field_error(
                "customer_id", "Un usuario de transportista no tiene roles por cliente."
            )
        scope = None
    elif target.customer_id is not None:
        if requested is not None and requested != target.customer_id:
            raise _field_error(
                "customer_id",
                "Un usuario de cliente solo puede tener roles para su propio cliente.",
            )
        scope = target.customer_id
    else:
        scope = requested
        if scope is not None:
            _active_customer(scope)

    _check_assignment_rights(ctx, target, role, scope)

    duplicate = db.session.scalar(
        sa.select(UserRole.id).where(
            UserRole.user_id == target.id,
            UserRole.role_id == role.id,
            UserRole.customer_id.is_not_distinct_from(scope),
        )
    )
    if duplicate is not None:
        raise ConflictError(
            "El usuario ya tiene ese rol en ese alcance.", code="role_already_assigned"
        )

    assignment = UserRole(
        user_id=target.id, role_id=role.id, customer_id=scope, assigned_by_id=ctx.user_id
    )
    db.session.add(assignment)
    db.session.commit()
    EventStore.record(
        EVENT_ROLE_ASSIGNED,
        actor_user_id=ctx.user_id,
        customer_id=target.customer_id or scope,
        payload={
            "user_id": target.id,
            "assignment_id": assignment.id,
            "role_id": role.id,
            "role_name": role.name,
            "scope_customer_id": scope,
        },
    )
    return db.session.scalar(
        sa.select(UserRole).options(selectinload(UserRole.role)).where(UserRole.id == assignment.id)
    )  # type: ignore[return-value]


def unassign_role(ctx: AuthContext, user_id: uuid.UUID, assignment_id: int) -> None:
    target = _load_for(ctx, "roles.assign", user_id, lock=True)
    assignment = db.session.scalar(
        sa.select(UserRole)
        .options(selectinload(UserRole.role).selectinload(Role.permissions))
        .where(UserRole.id == assignment_id, UserRole.user_id == target.id)
    )
    if assignment is None:
        raise NotFoundError("La asignación de rol no existe.")
    scope = _effective_scope(target, assignment.customer_id)
    _check_assignment_rights(ctx, target, assignment.role, scope)

    payload = {
        "user_id": target.id,
        "assignment_id": assignment.id,
        "role_id": assignment.role_id,
        "role_name": assignment.role.name,
        "scope_customer_id": assignment.customer_id,
    }
    db.session.delete(assignment)
    db.session.commit()
    EventStore.record(
        EVENT_ROLE_UNASSIGNED,
        actor_user_id=ctx.user_id,
        customer_id=target.customer_id or assignment.customer_id,
        payload=payload,
    )
