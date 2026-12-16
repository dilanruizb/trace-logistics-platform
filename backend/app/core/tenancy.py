"""Multi-tenant isolation helpers: every customer-owned query is filtered by ``customer_id``.

- Reading a resource by id outside the caller's scope -> **404 not_found** (do not reveal it).
- Explicit customer targets (creation, filters) outside the scope -> **403
  customer_scope_violation**. External users are always forced to their own customer.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import false, or_

from app.core.errors import ForbiddenError, NotFoundError
from app.core.permissions import ALL, AuthContext

CUSTOMER_SCOPE_VIOLATION = "customer_scope_violation"


def customer_scope(ctx: AuthContext, permission: str) -> set[uuid.UUID] | None:
    """``None`` = every customer; otherwise the (possibly empty) set of allowed customer ids."""
    scope = ctx.scope(permission)
    if scope is ALL:
        return None
    return set(scope)  # type: ignore[arg-type]


def apply_customer_filter(stmt: Any, column: Any, ctx: AuthContext, permission: str) -> Any:
    """Restrict ``stmt`` to rows whose ``column`` is inside the caller's scope.

    Rows with ``column IS NULL`` (internal data) are only visible with a global scope.
    """
    allowed = customer_scope(ctx, permission)
    if allowed is None:
        return stmt
    if not allowed:
        return stmt.where(false())
    return stmt.where(column.in_(allowed))


def ensure_customer_access(
    ctx: AuthContext,
    permission: str,
    customer_id: uuid.UUID | None,
    *,
    message: str | None = None,
) -> None:
    """404 if the resource owned by ``customer_id`` is outside the caller's scope."""
    if not ctx.can_access(permission, customer_id):
        raise NotFoundError(message)


def resolve_target_customer(
    ctx: AuthContext, permission: str, requested_customer_id: uuid.UUID | None
) -> uuid.UUID | None:
    """Customer to use for a creation or an explicit filter.

    - External users: always their own customer; asking for another one -> 403.
    - Internal users: the requested customer must be inside the scope (403 otherwise);
      ``None`` is returned as-is (callers decide whether a global scope is required).
    """
    if not ctx.is_internal:
        owner = ctx.owner_customer_id
        if requested_customer_id is not None and requested_customer_id != owner:
            raise scope_violation()
        return owner
    if requested_customer_id is not None and not ctx.can_access(permission, requested_customer_id):
        raise scope_violation()
    return requested_customer_id


def scope_violation(message: str | None = None) -> ForbiddenError:
    return ForbiddenError(
        message or "No tiene permisos sobre el cliente indicado.",
        code=CUSTOMER_SCOPE_VIOLATION,
    )


def apply_customer_or_shared_filter(
    stmt: Any, column: Any, ctx: AuthContext, permission: str
) -> Any:
    """Like ``apply_customer_filter`` but rows with ``column IS NULL`` (shared/general data such as
    general categories) are visible to anyone holding ``permission`` in any scope."""
    allowed = customer_scope(ctx, permission)
    if allowed is None:
        return stmt
    if not allowed:
        return stmt.where(column.is_(None))
    return stmt.where(or_(column.is_(None), column.in_(allowed)))


def can_read_shared(ctx: AuthContext, permission: str, customer_id: uuid.UUID | None) -> bool:
    """Read access to a row that may be shared (``customer_id`` NULL)."""
    if customer_id is None:
        return ctx.has(permission)
    return ctx.can_access(permission, customer_id)


INTERNAL_USER_REQUIRED = "internal_user_required"
INTERNAL_ONLY_MESSAGE = "La operación solo está disponible para usuarios internos."


def require_internal(ctx: AuthContext, message: str | None = None) -> None:
    """External (customer) users cannot run operational actions: 403 ``internal_user_required``."""
    if not ctx.is_internal:
        raise ForbiddenError(message or INTERNAL_ONLY_MESSAGE, code=INTERNAL_USER_REQUIRED)
