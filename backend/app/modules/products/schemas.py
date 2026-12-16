"""Product and identifier schemas."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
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
from app.modules.lots.schemas import LotSchema, SerialSchema
from app.modules.products.models import (
    BARCODE_FORMATS,
    IDENTIFIER_TYPES,
    SKU_PATTERN,
    TRACKING_TYPES,
    UNITS_OF_MEASURE,
)


class PositiveDecimal(ma.fields.Decimal):
    """Positive decimal with at most ``places`` decimals and ``max_digits`` digits in total.

    Accepts numbers or strings (``"1,5"`` is accepted as ``1.5``) and is dumped as a string so the
    API never loses precision.
    """

    def __init__(self, places: int, max_digits: int, **kwargs: Any) -> None:
        kwargs.setdefault("allow_none", True)
        super().__init__(as_string=True, **kwargs)
        self.max_places = places
        self.max_digits = max_digits

    def _deserialize(self, value: Any, attr: str | None, data: Any, **kwargs: Any) -> Decimal:
        if isinstance(value, str):
            value = value.strip().replace(",", ".")
        if isinstance(value, bool):
            raise self.make_error("invalid")
        try:
            number = Decimal(str(value))
        except (InvalidOperation, ValueError) as exc:
            raise self.make_error("invalid") from exc
        if not number.is_finite():
            raise self.make_error("special")
        if number <= 0:
            raise ma.ValidationError("Debe ser mayor que cero.")
        exponent = number.as_tuple().exponent
        if isinstance(exponent, int) and exponent < -self.max_places:
            raise ma.ValidationError(f"Admite como máximo {self.max_places} decimales.")
        if number >= Decimal(10) ** (self.max_digits - self.max_places):
            raise ma.ValidationError("El valor es demasiado grande.")
        return number


class ProductRefSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    sku = ma.fields.String(required=True)
    name = ma.fields.String(required=True)
    customer_id = ma.fields.UUID(required=True)
    customer_name = ma.fields.Function(lambda p: p.customer.business_name, required=True)
    is_active = ma.fields.Boolean(required=True)
    tracking_type = ma.fields.String(required=True)


# --------------------------------------------------------------------------- products
class _ProductWriteBase(InputSchema):
    description = NullableText(validate=ma.validate.Length(max=2000))
    brand = NullableText(validate=ma.validate.Length(max=120))
    model = NullableText(validate=ma.validate.Length(max=120))
    category_id = ma.fields.UUID(allow_none=True)
    internal_code = NullableText(
        validate=[
            ma.validate.Length(max=64),
            ma.validate.Regexp(r"^[!-~]+$", error="Sin espacios ni caracteres especiales."),
        ]
    )
    weight_kg = PositiveDecimal(places=3, max_digits=12)
    length_cm = PositiveDecimal(places=2, max_digits=10)
    width_cm = PositiveDecimal(places=2, max_digits=10)
    height_cm = PositiveDecimal(places=2, max_digits=10)
    volume_m3 = PositiveDecimal(places=6, max_digits=14)
    requires_expiration = ma.fields.Boolean()


class ProductCreateSchema(_ProductWriteBase):
    customer_id = ma.fields.UUID(
        metadata={"description": "Obligatorio para usuarios internos; externos: su cliente."}
    )
    sku = TrimmedString(
        required=True,
        validate=[
            ma.validate.Length(min=1, max=64),
            ma.validate.Regexp(
                SKU_PATTERN,
                error="Solo letras, números y . _ / - (sin espacios; empieza con letra o número).",
            ),
        ],
    )
    name = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=200))
    unit_of_measure = ma.fields.String(required=True, validate=ma.validate.OneOf(UNITS_OF_MEASURE))
    tracking_type = ma.fields.String(
        load_default="NONE", validate=ma.validate.OneOf(TRACKING_TYPES)
    )


class ProductUpdateSchema(_ProductWriteBase):
    """``customer_id`` and ``sku`` are not editable (unknown fields -> 422)."""

    name = TrimmedString(validate=ma.validate.Length(min=1, max=200))
    unit_of_measure = ma.fields.String(validate=ma.validate.OneOf(UNITS_OF_MEASURE))
    tracking_type = ma.fields.String(validate=ma.validate.OneOf(TRACKING_TYPES))


class ProductTransferSchema(InputSchema):
    target_customer_id = ma.fields.UUID(required=True)
    reason = TrimmedString(required=True, validate=ma.validate.Length(min=10, max=500))
    category_id = ma.fields.UUID(allow_none=True)


class ProductListQuerySchema(PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    customer_id = ma.fields.UUID()
    category_id = ma.fields.UUID()
    include_subcategories = ma.fields.Boolean(load_default=False)
    tracking_type = ma.fields.String(validate=ma.validate.OneOf(TRACKING_TYPES))
    is_active = ma.fields.Boolean()


class ProductSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    customer_id = ma.fields.UUID(required=True)
    customer_name = ma.fields.Function(lambda p: p.customer.business_name, required=True)
    sku = ma.fields.String(required=True)
    name = ma.fields.String(required=True)
    description = ma.fields.String(allow_none=True, required=True)
    brand = ma.fields.String(allow_none=True, required=True)
    model = ma.fields.String(allow_none=True, required=True)
    category_id = ma.fields.UUID(allow_none=True, required=True)
    category_name = ma.fields.Function(
        lambda p: p.category.name if p.category else None, required=True
    )
    category_path = ma.fields.String(allow_none=True, required=True)
    internal_code = ma.fields.String(allow_none=True, required=True)
    unit_of_measure = ma.fields.String(required=True)
    weight_kg = ma.fields.Decimal(as_string=True, allow_none=True, required=True)
    length_cm = ma.fields.Decimal(as_string=True, allow_none=True, required=True)
    width_cm = ma.fields.Decimal(as_string=True, allow_none=True, required=True)
    height_cm = ma.fields.Decimal(as_string=True, allow_none=True, required=True)
    volume_m3 = ma.fields.Decimal(as_string=True, allow_none=True, required=True)
    tracking_type = ma.fields.String(required=True)
    requires_expiration = ma.fields.Boolean(required=True)
    is_active = ma.fields.Boolean(required=True)
    identifiers_count = ma.fields.Integer(required=True)
    lots_count = ma.fields.Integer(required=True)
    serials_count = ma.fields.Integer(required=True)


ProductPageSchema = page_schema(ProductSchema, "ProductPage")


# --------------------------------------------------------------------------- identifiers
class IdentifierCreateSchema(InputSchema):
    identifier_type = ma.fields.String(required=True, validate=ma.validate.OneOf(IDENTIFIER_TYPES))
    barcode_format = ma.fields.String(allow_none=True, validate=ma.validate.OneOf(BARCODE_FORMATS))
    value = NullableText(validate=ma.validate.Length(max=64))
    is_primary = ma.fields.Boolean(load_default=False)
    notes = NullableText(validate=ma.validate.Length(max=500))


class IdentifierUpdateSchema(InputSchema):
    """The value of an identifier is never edited: deactivate it and register a new one."""

    is_primary = ma.fields.Boolean()
    is_active = ma.fields.Boolean()
    notes = NullableText(validate=ma.validate.Length(max=500))


class IdentifierListQuerySchema(InputSchema):
    is_active = ma.fields.Boolean()


class IdentifierSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    product_id = ma.fields.UUID(required=True)
    customer_id = ma.fields.UUID(required=True)
    identifier_type = ma.fields.String(required=True)
    barcode_format = ma.fields.String(allow_none=True, required=True)
    value = ma.fields.String(required=True)
    is_primary = ma.fields.Boolean(required=True)
    is_active = ma.fields.Boolean(required=True)
    notes = ma.fields.String(allow_none=True, required=True)


class LookupQuerySchema(InputSchema):
    code = ma.fields.String(required=True, validate=ma.validate.Length(min=1, max=200))
    customer_id = ma.fields.UUID()


class ScanMatchSchema(ma.Schema):
    match_type = ma.fields.String(required=True)
    product = ma.fields.Nested(ProductRefSchema, required=True)
    identifier = ma.fields.Nested(IdentifierSchema, allow_none=True, required=True)
    lot = ma.fields.Nested(LotSchema, allow_none=True, required=True)
    serial = ma.fields.Nested(SerialSchema, allow_none=True, required=True)


class LookupResultSchema(ma.Schema):
    code = ma.fields.String(required=True)
    matches = ma.fields.List(ma.fields.Nested(ScanMatchSchema), required=True)
