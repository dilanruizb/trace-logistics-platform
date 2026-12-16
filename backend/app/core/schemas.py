"""Shared Marshmallow schemas and helpers (pagination, strict input schemas)."""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation
from typing import Any

import marshmallow as ma
import sqlalchemy as sa

from app.extensions import db

# Upper bound keeps OFFSET far below PostgreSQL bigint (huge pages -> 422, not 500).
MAX_PAGE_NUMBER = 1_000_000
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


class InputSchema(ma.Schema):
    """Base for every request schema: unknown fields are rejected (422)."""

    class Meta:
        unknown = ma.RAISE


class TrimmedString(ma.fields.String):
    """String stripped of surrounding whitespace on load."""

    def _deserialize(self, value: Any, attr: str | None, data: Any, **kwargs: Any) -> str:
        result = super()._deserialize(value, attr, data, **kwargs)
        return result.strip()


def not_blank(value: str) -> None:
    if not value or not value.strip():
        raise ma.ValidationError("No puede estar vacío.")


class PageQuerySchema(InputSchema):
    page = ma.fields.Integer(load_default=1, validate=ma.validate.Range(min=1, max=MAX_PAGE_NUMBER))
    page_size = ma.fields.Integer(
        load_default=DEFAULT_PAGE_SIZE, validate=ma.validate.Range(min=1, max=MAX_PAGE_SIZE)
    )


class PageSchema(ma.Schema):
    page = ma.fields.Integer(required=True)
    page_size = ma.fields.Integer(required=True)
    total = ma.fields.Integer(required=True)
    pages = ma.fields.Integer(required=True)


def page_schema(item_schema: type[ma.Schema], name: str) -> type[ma.Schema]:
    """Build ``Page<T>`` = {items: T[], page, page_size, total, pages}."""
    return type(name, (PageSchema,), {"items": ma.fields.List(ma.fields.Nested(item_schema))})


def paginate(stmt: Any, page: int, page_size: int) -> dict[str, Any]:
    """Run ``stmt`` (a SELECT of ORM entities, already ordered) with LIMIT/OFFSET."""
    total = db.session.scalar(
        sa.select(sa.func.count()).select_from(stmt.order_by(None).subquery())
    )
    total = int(total or 0)
    items = list(db.session.scalars(stmt.limit(page_size).offset((page - 1) * page_size)))
    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": math.ceil(total / page_size) if total else 0,
    }


def like_pattern(term: str) -> str:
    """Escape LIKE wildcards in a user search term (use with ``escape='\\\\'``)."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class UserRefSchema(ma.Schema):
    """Minimal user reference used by audit fields."""

    id = ma.fields.UUID(required=True)
    full_name = ma.fields.Function(
        lambda user: f"{user.first_name} {user.last_name}".strip(), required=True
    )


class AuditFieldsSchema(ma.Schema):
    """created/updated timestamps and users (``AuditUserMixin`` + ``TimestampMixin``)."""

    created_at = ma.fields.DateTime(required=True)
    updated_at = ma.fields.DateTime(required=True)
    created_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    updated_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)


class NullableText(TrimmedString):
    """Optional text: surrounding whitespace stripped and blank strings loaded as ``None``."""

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("allow_none", True)
        super().__init__(**kwargs)

    def deserialize(self, value: Any, attr: str | None = None, data: Any = None, **kwargs: Any):
        if isinstance(value, str) and not value.strip():
            value = None
        return super().deserialize(value, attr, data, **kwargs)


# --------------------------------------------------------------------------- quantities
QUANTITY_PLACES = 3
QUANTITY_LIMIT = Decimal(10) ** 15  # numeric(18, 3)


class QuantityField(ma.fields.Decimal):
    """Stock quantity: string (or number) with at most 3 decimals, dumped as ``"12.000"``.

    ``allow_zero`` / ``allow_negative`` widen the accepted range (default: strictly positive).
    Input is never rounded: more decimals than allowed -> 422.
    """

    def __init__(
        self, *, allow_zero: bool = False, allow_negative: bool = False, **kwargs: Any
    ) -> None:
        super().__init__(places=QUANTITY_PLACES, as_string=True, **kwargs)
        self.allow_zero = allow_zero
        self.allow_negative = allow_negative

    def _deserialize(self, value: Any, attr: str | None, data: Any, **kwargs: Any) -> Decimal:
        if isinstance(value, bool) or value is None:
            raise self.make_error("invalid")
        if isinstance(value, str):
            value = value.strip()
        try:
            number = Decimal(str(value))
        except (InvalidOperation, ValueError) as exc:
            raise self.make_error("invalid") from exc
        if not number.is_finite():
            raise self.make_error("special")
        exponent = number.as_tuple().exponent
        if isinstance(exponent, int) and exponent < -QUANTITY_PLACES:
            raise ma.ValidationError(f"Admite como máximo {QUANTITY_PLACES} decimales.")
        if abs(number) >= QUANTITY_LIMIT:
            raise ma.ValidationError("El valor es demasiado grande.")
        if number == 0 and not self.allow_zero:
            raise ma.ValidationError(
                "Debe ser distinto de cero." if self.allow_negative else "Debe ser mayor que cero."
            )
        if number < 0 and not self.allow_negative:
            raise ma.ValidationError("No puede ser negativo.")
        return number + Decimal("0.000")


def quantity_out(**kwargs: Any) -> ma.fields.Decimal:
    """Output quantity: string with exactly 3 decimals."""
    kwargs.setdefault("required", True)
    return ma.fields.Decimal(places=QUANTITY_PLACES, as_string=True, **kwargs)
