"""Role catalog rules: global scope only, no granting of permissions the actor lacks."""

from __future__ import annotations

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
from app.extensions import db
from app.modules.users.models import Permission, Role

LOCKED_ROLE_NAMES = frozenset({"SUPER_ADMIN"})

EVENT_ROLE_CREATED = "role.created"
EVENT_ROLE_PERMISSIONS_UPDATED = "role.permissions_updated"

register_constraint_error(
    "uq_roles_name", 409, "role_name_exists", "Ya existe un rol con ese nombre.", field="name"
)


def list_roles() -> list[Role]:
    return list(
        db.session.scalars(
            sa.select(Role).options(selectinload(Role.permissions)).order_by(Role.name)
        )
    )


def list_permissions() -> list[Permission]:
    return list(db.session.scalars(sa.select(Permission).order_by(Permission.code)))


def _require_global_manage(ctx: AuthContext) -> None:
    if not (ctx.is_internal and ctx.has_global("roles.manage")):
        raise ForbiddenError("La gestión de roles requiere alcance global.")


def _resolve_permissions(codes: list[str]) -> list[Permission]:
    unique = sorted(set(codes))
    found = list(db.session.scalars(sa.select(Permission).where(Permission.code.in_(unique))))
    unknown = sorted(set(unique) - {p.code for p in found})
    if unknown:
        raise ValidationError(
            details={
                "errors": {
                    "json": {"permission_codes": [f"Permisos inexistentes: {', '.join(unknown)}."]}
                },
                "unknown_permissions": unknown,
            }
        )
    return found


def _ensure_can_grant(ctx: AuthContext, codes: set[str]) -> None:
    missing = sorted(code for code in codes if not ctx.has_global(code))
    if missing:
        raise ForbiddenError(
            "No puede otorgar permisos que usted no tiene.",
            code="privilege_escalation",
            details={"missing_permissions": missing},
        )


def _get_role(role_id: int) -> Role | None:
    return db.session.scalar(
        sa.select(Role).options(selectinload(Role.permissions)).where(Role.id == role_id)
    )


def create_role(ctx: AuthContext, data: dict[str, Any]) -> Role:
    _require_global_manage(ctx)
    permissions = _resolve_permissions(data["permission_codes"])
    _ensure_can_grant(ctx, {p.code for p in permissions})
    if db.session.scalar(sa.select(Role.id).where(Role.name == data["name"])) is not None:
        raise ConflictError("Ya existe un rol con ese nombre.", code="role_name_exists")

    role = Role(
        name=data["name"],
        description=data.get("description"),
        is_system_role=False,
        is_active=True,
        permissions=permissions,
    )
    db.session.add(role)
    db.session.commit()
    EventStore.record(
        EVENT_ROLE_CREATED,
        actor_user_id=ctx.user_id,
        payload={
            "role_id": role.id,
            "name": role.name,
            "permissions": [p.code for p in permissions],
        },
    )
    return _get_role(role.id)  # type: ignore[return-value]


def set_role_permissions(ctx: AuthContext, role_id: int, codes: list[str]) -> Role:
    _require_global_manage(ctx)
    role = db.session.scalar(
        sa.select(Role)
        .options(selectinload(Role.permissions))
        .where(Role.id == role_id)
        .with_for_update(of=Role)
    )
    if role is None:
        raise NotFoundError("El rol no existe.")
    if role.name in LOCKED_ROLE_NAMES:
        raise ConflictError("Este rol de sistema no se puede modificar.", code="system_role_locked")

    permissions = _resolve_permissions(codes)
    new_codes = {p.code for p in permissions}
    old_codes = {p.code for p in role.permissions}
    _ensure_can_grant(ctx, new_codes - old_codes)

    if new_codes != old_codes:
        role.permissions = permissions
        db.session.commit()
        EventStore.record(
            EVENT_ROLE_PERMISSIONS_UPDATED,
            actor_user_id=ctx.user_id,
            payload={
                "role_id": role.id,
                "name": role.name,
                "added": sorted(new_codes - old_codes),
                "removed": sorted(old_codes - new_codes),
            },
        )
    else:
        db.session.rollback()
    return _get_role(role_id)  # type: ignore[return-value]
