"""Filters shared by reports, indicators and the portal (contract section 4) and their validation.

Tenancy: an external user is always forced to its own customer (another ``customer_id`` -> 403
``customer_scope_violation``); an internal user keeps the customers of the permission scope.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import sqlalchemy as sa

from app.core.errors import ForbiddenError, ValidationError, field_error
from app.core.permissions import AuthContext
from app.core.tenancy import customer_scope, resolve_target_customer

READ = "reports.read"
EXPORT = "reports.export"
MAX_RANGE_DAYS = 366
INVALID_DATE_RANGE = "invalid_date_range"

FILTER_NAMES = (
    "date_from",
    "date_to",
    "customer_id",
    "warehouse_id",
    "product_id",
    "status",
    "carrier_id",
    "operation_type",
)


def reject_carrier(ctx: AuthContext) -> None:
    """Carrier users have no access to reports, indicators or the portal."""
    if ctx.is_carrier:
        raise ForbiddenError("Los usuarios de transportista no tienen acceso a los reportes.")


def validate_date_range(date_from: date | None, date_to: date | None) -> None:
    if date_from is None or date_to is None:
        return
    if date_from > date_to:
        message = "date_from no puede ser posterior a date_to."
        raise ValidationError(
            message, code=INVALID_DATE_RANGE, details=field_error("date_from", message)
        )
    if (date_to - date_from).days > MAX_RANGE_DAYS - 1:
        message = f"El rango de fechas no puede superar {MAX_RANGE_DAYS} días."
        raise ValidationError(
            message,
            code=INVALID_DATE_RANGE,
            details={**field_error("date_to", message), "max_days": MAX_RANGE_DAYS},
        )


def _utc_midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


@dataclass(frozen=True)
class Filters:
    date_from: date | None = None
    date_to: date | None = None
    # Explicit (or forced) customer. ``None`` -> ``scope`` applies.
    customer_id: uuid.UUID | None = None
    # Allowed customers when ``customer_id`` is None: ``None`` = every customer.
    scope: frozenset[uuid.UUID] | None = None
    warehouse_id: uuid.UUID | None = None
    product_id: uuid.UUID | None = None
    status: str | None = None
    carrier_id: uuid.UUID | None = None
    operation_type: str | None = None

    # -- conditions (``None`` = no restriction) -------------------------------------------- #
    def customer_cond(self, column: Any) -> Any:
        if self.customer_id is not None:
            return column == self.customer_id
        if self.scope is None:
            return None
        if not self.scope:
            return sa.false()
        return column.in_(self.scope)

    def date_cond(self, column: Any) -> list[Any]:
        """Inclusive ``[date_from, date_to]`` window over a timestamp column (UTC days)."""
        conds: list[Any] = []
        if self.date_from is not None:
            conds.append(column >= _utc_midnight(self.date_from))
        if self.date_to is not None:
            conds.append(column < _utc_midnight(self.date_to) + timedelta(days=1))
        return conds

    def conditions(self, customer_column: Any, *date_columns: Any) -> list[Any]:
        conds = [c for c in (self.customer_cond(customer_column),) if c is not None]
        for column in date_columns:
            conds.extend(self.date_cond(column))
        return conds

    @property
    def status_upper(self) -> str | None:
        return self.status.upper() if self.status else None

    @property
    def operation_type_upper(self) -> str | None:
        return self.operation_type.upper() if self.operation_type else None

    def provided(self) -> dict[str, Any]:
        """Filters the caller sent (customer_id also when forced)."""
        values = {name: getattr(self, name) for name in FILTER_NAMES}
        return {name: value for name, value in values.items() if value is not None}


def resolve_filters(ctx: AuthContext, args: dict[str, Any], permission: str = READ) -> Filters:
    """Validate the query filters and compute the customer restriction of the caller."""
    reject_carrier(ctx)
    validate_date_range(args.get("date_from"), args.get("date_to"))
    customer_id = resolve_target_customer(ctx, permission, args.get("customer_id"))
    scope: frozenset[uuid.UUID] | None = None
    if customer_id is None:
        allowed = customer_scope(ctx, permission)
        scope = None if allowed is None else frozenset(allowed)
    return Filters(
        date_from=args.get("date_from"),
        date_to=args.get("date_to"),
        customer_id=customer_id,
        scope=scope,
        warehouse_id=args.get("warehouse_id"),
        product_id=args.get("product_id"),
        status=args.get("status"),
        carrier_id=args.get("carrier_id"),
        operation_type=args.get("operation_type"),
    )


def serialize_filter(value: Any) -> str:
    return value.isoformat() if isinstance(value, date) else str(value)
