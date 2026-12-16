"""Lot and serial number schemas."""

from __future__ import annotations

from datetime import UTC, datetime

import marshmallow as ma

from app.core.schemas import (
    AuditFieldsSchema,
    InputSchema,
    NullableText,
    PageQuerySchema,
    TrimmedString,
    page_schema,
)
from app.modules.lots.models import LOT_STATUSES, SERIAL_STATUSES

CODE = [
    ma.validate.Regexp(r"^[!-~]+$", error="Sin espacios ni caracteres especiales."),
]


def status_reason_field() -> NullableText:
    return NullableText(validate=ma.validate.Length(min=5, max=500), load_only=True)


def today_utc():
    return datetime.now(UTC).date()


class _ProductInfo:
    product_sku = ma.fields.Function(lambda r: r.product.sku, required=True)
    product_name = ma.fields.Function(lambda r: r.product.name, required=True)
    customer_name = ma.fields.Function(lambda r: r.product.customer.business_name, required=True)


# --------------------------------------------------------------------------- lots
class LotCreateSchema(InputSchema):
    product_id = ma.fields.UUID(required=True)
    lot_code = TrimmedString(required=True, validate=[ma.validate.Length(min=1, max=64), *CODE])
    manufactured_on = ma.fields.Date(allow_none=True)
    expires_on = ma.fields.Date(allow_none=True)
    status = ma.fields.String(load_default="ACTIVE", validate=ma.validate.OneOf(LOT_STATUSES))
    notes = NullableText(validate=ma.validate.Length(max=1000))


class LotUpdateSchema(InputSchema):
    """The lot code and its product are not editable."""

    manufactured_on = ma.fields.Date(allow_none=True)
    expires_on = ma.fields.Date(allow_none=True)
    status = ma.fields.String(validate=ma.validate.OneOf(LOT_STATUSES))
    # Input only: reason of a status change (required to reactivate a BLOCKED / QUARANTINE lot);
    # stored in the audit event, not in the lot.
    status_reason = status_reason_field()
    notes = NullableText(validate=ma.validate.Length(max=1000))


class LotListQuerySchema(PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    customer_id = ma.fields.UUID()
    product_id = ma.fields.UUID()
    status = ma.fields.String(validate=ma.validate.OneOf(LOT_STATUSES))
    expired = ma.fields.Boolean()
    expires_before = ma.fields.Date()


class LotSchema(_ProductInfo, AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    product_id = ma.fields.UUID(required=True)
    product_sku = _ProductInfo.product_sku
    product_name = _ProductInfo.product_name
    customer_id = ma.fields.UUID(required=True)
    customer_name = _ProductInfo.customer_name
    lot_code = ma.fields.String(required=True)
    manufactured_on = ma.fields.Date(allow_none=True, required=True)
    expires_on = ma.fields.Date(allow_none=True, required=True)
    is_expired = ma.fields.Function(
        lambda lot: lot.expires_on is not None and lot.expires_on < today_utc(), required=True
    )
    status = ma.fields.String(required=True)
    notes = ma.fields.String(allow_none=True, required=True)


LotPageSchema = page_schema(LotSchema, "LotPage")


# --------------------------------------------------------------------------- serials
class SerialCreateSchema(InputSchema):
    product_id = ma.fields.UUID(required=True)
    serial_number = TrimmedString(
        required=True, validate=[ma.validate.Length(min=1, max=128), *CODE]
    )
    status = ma.fields.String(load_default="ACTIVE", validate=ma.validate.OneOf(SERIAL_STATUSES))
    notes = NullableText(validate=ma.validate.Length(max=1000))


class SerialUpdateSchema(InputSchema):
    status = ma.fields.String(validate=ma.validate.OneOf(SERIAL_STATUSES))
    # Input only (required to reactivate a BLOCKED serial); stored in the audit event.
    status_reason = status_reason_field()
    notes = NullableText(validate=ma.validate.Length(max=1000))


class SerialListQuerySchema(PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    customer_id = ma.fields.UUID()
    product_id = ma.fields.UUID()
    status = ma.fields.String(validate=ma.validate.OneOf(SERIAL_STATUSES))


class SerialSchema(_ProductInfo, AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    product_id = ma.fields.UUID(required=True)
    product_sku = _ProductInfo.product_sku
    product_name = _ProductInfo.product_name
    customer_id = ma.fields.UUID(required=True)
    customer_name = _ProductInfo.customer_name
    serial_number = ma.fields.String(required=True)
    status = ma.fields.String(required=True)
    registered_at = ma.fields.DateTime(required=True)
    notes = ma.fields.String(allow_none=True, required=True)


SerialPageSchema = page_schema(SerialSchema, "SerialPage")
