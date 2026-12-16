"""Warehouse and location schemas (Etapa 4)."""

from __future__ import annotations

from typing import Any

import marshmallow as ma

from app.core.schemas import (
    AuditFieldsSchema,
    InputSchema,
    NullableText,
    PageQuerySchema,
    TrimmedString,
    page_schema,
)
from app.modules.products.schemas import PositiveDecimal
from app.modules.warehouses.models import (
    LOCATION_CODE_PATTERN,
    LOCATION_TYPES,
    SPECIAL_PURPOSES,
    WAREHOUSE_CODE_PATTERN,
)


class UpperCode(TrimmedString):
    """Code trimmed and upper-cased before validation."""

    def _deserialize(self, value: Any, attr: str | None, data: Any, **kwargs: Any) -> str:
        return super()._deserialize(value, attr, data, **kwargs).upper()


# --------------------------------------------------------------------------- warehouses
class WarehouseSettingsInputSchema(InputSchema):
    """Only these keys exist (unknown keys -> 422; negative stock is never configurable)."""

    default_receiving_location_id = ma.fields.UUID(allow_none=True)
    notes = NullableText(validate=ma.validate.Length(max=1000))


class _WarehouseWriteBase(InputSchema):
    address = NullableText(validate=ma.validate.Length(max=300))
    city = NullableText(validate=ma.validate.Length(max=120))
    province = NullableText(validate=ma.validate.Length(max=120))
    country_code = UpperCode(
        validate=ma.validate.Regexp(r"^[A-Z]{2}$", error="Código de país de 2 letras (ISO).")
    )
    settings = ma.fields.Nested(WarehouseSettingsInputSchema)


class WarehouseCreateSchema(_WarehouseWriteBase):
    code = UpperCode(
        required=True,
        validate=ma.validate.Regexp(
            WAREHOUSE_CODE_PATTERN,
            error="De 2 a 20 caracteres: letras, números, guion o guion bajo.",
        ),
    )
    name = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=200))


class WarehouseUpdateSchema(_WarehouseWriteBase):
    """The code never changes (unknown field -> 422)."""

    name = TrimmedString(validate=ma.validate.Length(min=1, max=200))


class WarehouseListQuerySchema(PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    is_active = ma.fields.Boolean()


def _settings_out(warehouse: Any) -> dict[str, Any]:
    settings = warehouse.settings or {}
    return {
        "default_receiving_location_id": settings.get("default_receiving_location_id"),
        "notes": settings.get("notes"),
    }


class WarehouseSettingsSchema(ma.Schema):
    default_receiving_location_id = ma.fields.String(allow_none=True, required=True)
    notes = ma.fields.String(allow_none=True, required=True)


class WarehouseSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    code = ma.fields.String(required=True)
    name = ma.fields.String(required=True)
    address = ma.fields.String(allow_none=True, required=True)
    city = ma.fields.String(allow_none=True, required=True)
    province = ma.fields.String(allow_none=True, required=True)
    country_code = ma.fields.String(required=True)
    is_active = ma.fields.Boolean(required=True)
    settings = ma.fields.Function(
        _settings_out,
        required=True,
        metadata={"type": "object", "description": "WarehouseSettings"},
    )
    locations_count = ma.fields.Integer(required=True)


WarehousePageSchema = page_schema(WarehouseSchema, "WarehousePage")


# --------------------------------------------------------------------------- locations
class LocationCreateSchema(InputSchema):
    warehouse_id = ma.fields.UUID(required=True)
    parent_id = ma.fields.UUID(allow_none=True)
    location_type = ma.fields.String(required=True, validate=ma.validate.OneOf(LOCATION_TYPES))
    special_purpose = ma.fields.String(
        allow_none=True, validate=ma.validate.OneOf(SPECIAL_PURPOSES)
    )
    code = UpperCode(
        required=True,
        validate=ma.validate.Regexp(
            LOCATION_CODE_PATTERN,
            error="De 1 a 20 caracteres: letras, números, guion o guion bajo.",
        ),
    )
    name = NullableText(validate=ma.validate.Length(max=200))
    customer_id = ma.fields.UUID(allow_none=True)
    max_units = PositiveDecimal(places=3, max_digits=18)
    max_weight_kg = PositiveDecimal(places=3, max_digits=14)
    max_volume_m3 = PositiveDecimal(places=6, max_digits=14)


class LocationUpdateSchema(InputSchema):
    """Structure (warehouse, parent, type, purpose, code) never changes."""

    name = NullableText(validate=ma.validate.Length(max=200))
    customer_id = ma.fields.UUID(allow_none=True)
    max_units = PositiveDecimal(places=3, max_digits=18)
    max_weight_kg = PositiveDecimal(places=3, max_digits=14)
    max_volume_m3 = PositiveDecimal(places=6, max_digits=14)
    inbound_blocked = ma.fields.Boolean()
    outbound_blocked = ma.fields.Boolean()


class LocationListQuerySchema(PageQuerySchema):
    warehouse_id = ma.fields.UUID()
    parent_id = ma.fields.UUID()
    location_type = ma.fields.String(validate=ma.validate.OneOf(LOCATION_TYPES))
    special_purpose = ma.fields.String(validate=ma.validate.OneOf(SPECIAL_PURPOSES))
    storable_only = ma.fields.Boolean(load_default=False)
    customer_id = ma.fields.UUID()
    q = TrimmedString(validate=ma.validate.Length(max=100))
    is_active = ma.fields.Boolean()


class LocationSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    warehouse_id = ma.fields.UUID(required=True)
    warehouse_code = ma.fields.Function(lambda loc: loc.warehouse.code, required=True)
    parent_id = ma.fields.UUID(allow_none=True, required=True)
    location_type = ma.fields.String(required=True)
    special_purpose = ma.fields.String(allow_none=True, required=True)
    code = ma.fields.String(required=True)
    full_code = ma.fields.String(required=True)
    name = ma.fields.String(allow_none=True, required=True)
    is_storable = ma.fields.Boolean(required=True)
    customer_id = ma.fields.UUID(allow_none=True, required=True)
    customer_name = ma.fields.Function(
        lambda loc: loc.customer.business_name if loc.customer else None, required=True
    )
    max_units = ma.fields.Decimal(as_string=True, allow_none=True, required=True)
    max_weight_kg = ma.fields.Decimal(as_string=True, allow_none=True, required=True)
    max_volume_m3 = ma.fields.Decimal(as_string=True, allow_none=True, required=True)
    inbound_blocked = ma.fields.Boolean(required=True)
    outbound_blocked = ma.fields.Boolean(required=True)
    is_active = ma.fields.Boolean(required=True)
    children_count = ma.fields.Integer(required=True)


class LocationNodeSchema(LocationSchema):
    children = ma.fields.List(ma.fields.Nested(lambda: LocationNodeSchema()), required=True)


LocationPageSchema = page_schema(LocationSchema, "LocationPage")
