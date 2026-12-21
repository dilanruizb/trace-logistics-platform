"""Authentication context and permission checks.

Endpoints ask for **permissions**, never roles. Each permission is held with a scope:
``ALL`` (every customer: a global role of an internal user) or a set of customer ids.
External users are always clipped to their own customer, even if a role is global.

Usage::

    @blp.route("")
    class Users(MethodView):
        @require_permission("users.read")
        @blp.arguments(...)
        def get(self, args): ...

``require_permission()`` with no codes only requires a valid, active session.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import wraps
from typing import Any, Final, TypeVar

import sqlalchemy as sa
from flask import g
from flask_jwt_extended import get_jwt, verify_jwt_in_request

from app.core.audit_context import set_actor
from app.core.errors import ForbiddenError, UnauthorizedError
from app.extensions import db


class _AllCustomers:
    """Sentinel: permission held for every customer."""

    _instance: _AllCustomers | None = None

    def __new__(cls) -> _AllCustomers:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "ALL"


ALL: Final = _AllCustomers()
Scope = _AllCustomers | frozenset[uuid.UUID]

TOKEN_REVOKED_CODE = "token_revoked"  # noqa: S105 - error code, not a secret
TOKEN_REVOKED_MESSAGE = "La sesión ya no es válida. Inicie sesión nuevamente."  # noqa: S105


@dataclass(frozen=True)
class AuthContext:
    user_id: uuid.UUID
    session_id: uuid.UUID | None
    owner_customer_id: uuid.UUID | None
    is_internal: bool
    scopes: Mapping[str, Scope] = field(default_factory=dict)
    # Carrier (Etapa 6) users are external: neither internal nor customer users.
    carrier_id: uuid.UUID | None = None

    # -- queries --------------------------------------------------------------------------- #
    def has(self, permission: str) -> bool:
        """True if the permission is held in at least one scope."""
        scope = self.scopes.get(permission)
        return scope is ALL or bool(scope)

    def has_global(self, permission: str) -> bool:
        return self.scopes.get(permission) is ALL

    def scope(self, permission: str) -> Scope:
        return self.scopes.get(permission, frozenset())

    def can_access(self, permission: str, customer_id: uuid.UUID | None) -> bool:
        """Whether the permission covers ``customer_id`` (``None`` = global/internal data)."""
        scope = self.scopes.get(permission)
        if scope is ALL:
            return True
        if scope is None or customer_id is None:
            return False
        return customer_id in scope

    @property
    def is_carrier(self) -> bool:
        return self.carrier_id is not None

    @property
    def permission_codes(self) -> list[str]:
        return sorted(code for code in self.scopes if self.has(code))


def build_scopes(
    assignments: Iterable[tuple[uuid.UUID | None, Iterable[str]]],
    owner_customer_id: uuid.UUID | None,
) -> dict[str, Scope]:
    """Merge ``(assignment customer_id, permission codes)`` pairs into per-permission scopes."""
    partial: dict[str, set[uuid.UUID]] = {}
    global_codes: set[str] = set()
    for assignment_customer_id, codes in assignments:
        if owner_customer_id is not None:
            # External users: always (and only) their own customer.
            if assignment_customer_id not in (None, owner_customer_id):
                continue
            target: uuid.UUID | None = owner_customer_id
        else:
            target = assignment_customer_id
        for code in codes:
            if target is None:
                global_codes.add(code)
            else:
                partial.setdefault(code, set()).add(target)
    scopes: dict[str, Scope] = dict.fromkeys(global_codes, ALL)
    for code, customers in partial.items():
        if code not in scopes:
            scopes[code] = frozenset(customers)
    return scopes


# Effective permissions of a carrier user, whatever its roles hold (Etapas 6 y 7).
CARRIER_USER_PERMISSIONS: Final = frozenset(
    {"shipments.read", "shipments.track", "deliveries.read", "deliveries.record"}
)


def load_permission_scopes(
    user_id: uuid.UUID,
    owner_customer_id: uuid.UUID | None,
    carrier_id: uuid.UUID | None = None,
) -> dict[str, Scope]:
    """Read the user's active role assignments and compute per-permission scopes.

    Carrier users are clipped to ``CARRIER_USER_PERMISSIONS`` (the services then restrict them to
    the shipments of their carrier)."""
    from app.modules.users.models import Permission, Role, RolePermission, UserRole

    rows = db.session.execute(
        sa.select(UserRole.customer_id, Permission.code)
        .join(Role, Role.id == UserRole.role_id)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(UserRole.user_id == user_id, Role.is_active.is_(True))
    ).all()
    if carrier_id is not None:
        rows = [(cid, code) for cid, code in rows if code in CARRIER_USER_PERMISSIONS]
    return build_scopes(((cid, [code]) for cid, code in rows), owner_customer_id)


def build_auth_context(user: Any, session_id: uuid.UUID | None = None) -> AuthContext:
    return AuthContext(
        user_id=user.id,
        session_id=session_id,
        owner_customer_id=user.customer_id,
        is_internal=user.is_internal,
        scopes=load_permission_scopes(user.id, user.customer_id, user.carrier_id),
        carrier_id=user.carrier_id,
    )


def user_can_authenticate(user: Any) -> bool:
    """Active user, and (for external users) an active customer or carrier."""
    if user is None or not user.is_active:
        return False
    if user.carrier_id is not None and (user.carrier is None or not user.carrier.is_active):
        return False
    return not (
        user.customer_id is not None and (user.customer is None or not user.customer.is_active)
    )


def _parse_uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        return None


def authenticate_request() -> AuthContext:
    """Validate the Bearer access token, its session and the user; set ``g.auth``.

    Access tokens are accepted only from the ``Authorization`` header (never cookies).
    """
    from app.modules.auth.models import AuthSession
    from app.modules.users.models import User

    verify_jwt_in_request(locations=["headers"])
    claims = get_jwt()
    user_id = _parse_uuid(claims.get("sub"))
    session_id = _parse_uuid(claims.get("sid"))
    if user_id is None or session_id is None:
        raise UnauthorizedError(TOKEN_REVOKED_MESSAGE, code=TOKEN_REVOKED_CODE)

    row = db.session.execute(
        sa.select(AuthSession, User)
        .join(User, User.id == AuthSession.user_id)
        .where(AuthSession.id == session_id)
    ).first()
    now = datetime.now(UTC)
    if row is None:
        raise UnauthorizedError(TOKEN_REVOKED_MESSAGE, code=TOKEN_REVOKED_CODE)
    session, user = row
    if (
        session.user_id != user_id
        or session.revoked_at is not None
        or session.expires_at <= now
        or not user_can_authenticate(user)
    ):
        raise UnauthorizedError(TOKEN_REVOKED_MESSAGE, code=TOKEN_REVOKED_CODE)

    ctx = build_auth_context(user, session_id)
    g.auth = ctx
    g.current_user = user
    set_actor(user.id)  # audit triggers attribute the transaction (and the next ones) to the user
    return ctx


def current_auth() -> AuthContext:
    ctx = getattr(g, "auth", None)
    if ctx is None:
        raise UnauthorizedError()
    return ctx


F = TypeVar("F", bound=Callable[..., Any])


def require_permission(*permissions: str, internal_only: bool = False) -> Callable[[F], F]:
    """Require a valid session and **all** the given permissions (each in at least one scope).

    401 if the access token is missing/invalid/expired/revoked or the user is inactive;
    403 ``forbidden`` if a permission is missing. Scope (which customers) is checked by services.
    ``internal_only``: customer (external) users get 403 ``internal_user_required`` before the
    permission check (operations they never run, even holding the permission).
    Place it **above** ``@blp.arguments`` so authentication happens before input validation.
    """

    def decorator(fn: F) -> F:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            ctx = authenticate_request()
            if internal_only and not ctx.is_internal:
                raise ForbiddenError(
                    "La operación solo está disponible para usuarios internos.",
                    code="internal_user_required",
                )
            missing = [code for code in permissions if not ctx.has(code)]
            if missing:
                raise ForbiddenError(details={"required_permissions": list(permissions)})
            return fn(*args, **kwargs)

        apidoc = getattr(wrapper, "_apidoc", None) or {}
        manual = dict(apidoc.get("manual_doc", {}))
        manual.setdefault("security", [{"bearerAuth": []}])
        if permissions:
            note = "Permisos requeridos: " + ", ".join(f"`{p}`" for p in permissions) + "."
            manual.setdefault("description", note)
        wrapper._apidoc = {**apidoc, "manual_doc": manual}  # type: ignore[attr-defined]
        return wrapper  # type: ignore[return-value]

    return decorator
