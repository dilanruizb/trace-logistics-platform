"""Customer schemas."""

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

_OPTIONAL_TEXT_FIELDS = ("email", "phone", "address")

COUNTRY_CODE = ma.validate.Regexp(r"^[A-Z]{2}$", error="Código de país ISO 3166-1 alfa-2 inválido.")


def _upper_country_code(data: Any) -> Any:
    if isinstance(data, dict) and isinstance(data.get("country_code"), str):
        data = {**data, "country_code": data["country_code"].strip().upper()}
    return data


class _CustomerWriteBase(InputSchema):
    email = TrimmedString(
        allow_none=True,
        validate=[ma.validate.Length(max=254), ma.validate.Email(error="Email inválido.")],
    )
    phone = TrimmedString(allow_none=True, validate=ma.validate.Length(max=40))
    address = TrimmedString(allow_none=True, validate=ma.validate.Length(max=300))
    trade_name = NullableText(validate=ma.validate.Length(max=200))
    city = NullableText(validate=ma.validate.Length(max=120))
    province = NullableText(validate=ma.validate.Length(max=120))
    notes = NullableText(validate=ma.validate.Length(max=1000))

    @ma.pre_load
    def _blank_to_none(self, data: Any, **_kwargs: Any) -> Any:
        if isinstance(data, dict):
            data = dict(data)
            for key in _OPTIONAL_TEXT_FIELDS:
                if isinstance(data.get(key), str) and not data[key].strip():
                    data[key] = None
        return data


class CustomerCreateSchema(_CustomerWriteBase):
    business_name = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=200))
    tax_identifier = TrimmedString(
        required=True,
        validate=[
            ma.validate.Length(min=1, max=32),
            ma.validate.Regexp(r"^[0-9A-Za-z.\- ]+$", error="Identificador fiscal inválido."),
        ],
    )
    country_code = TrimmedString(load_default="AR", validate=COUNTRY_CODE)

    @ma.pre_load
    def _upper_country(self, data: Any, **_kwargs: Any) -> Any:
        return _upper_country_code(data)


class CustomerUpdateSchema(_CustomerWriteBase):
    """tax_identifier is the customer's identity and is not editable."""

    business_name = TrimmedString(validate=ma.validate.Length(min=1, max=200))
    country_code = TrimmedString(validate=COUNTRY_CODE)

    @ma.pre_load
    def _upper_country(self, data: Any, **_kwargs: Any) -> Any:
        return _upper_country_code(data)


class CustomerListQuerySchema(PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    is_active = ma.fields.Boolean()


class CustomerSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    business_name = ma.fields.String(required=True)
    trade_name = ma.fields.String(allow_none=True, required=True)
    tax_identifier = ma.fields.String(required=True)
    email = ma.fields.String(allow_none=True, required=True)
    phone = ma.fields.String(allow_none=True, required=True)
    address = ma.fields.String(allow_none=True, required=True)
    city = ma.fields.String(allow_none=True, required=True)
    province = ma.fields.String(allow_none=True, required=True)
    country_code = ma.fields.String(required=True)
    notes = ma.fields.String(allow_none=True, required=True)
    is_active = ma.fields.Boolean(required=True)


CustomerPageSchema = page_schema(CustomerSchema, "CustomerPage")


# --------------------------------------------------------------------------- contacts
class _ContactWriteBase(InputSchema):
    position = NullableText(validate=ma.validate.Length(max=120))
    email = NullableText(
        validate=[ma.validate.Length(max=254), ma.validate.Email(error="Email inválido.")]
    )
    phone = NullableText(validate=ma.validate.Length(max=40))
    is_primary = ma.fields.Boolean()
    notes = NullableText(validate=ma.validate.Length(max=1000))


class ContactCreateSchema(_ContactWriteBase):
    full_name = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=200))


class ContactUpdateSchema(_ContactWriteBase):
    full_name = TrimmedString(validate=ma.validate.Length(min=1, max=200))
    is_active = ma.fields.Boolean()


class ContactListQuerySchema(InputSchema):
    is_active = ma.fields.Boolean()


class ContactSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    customer_id = ma.fields.UUID(required=True)
    full_name = ma.fields.String(required=True)
    position = ma.fields.String(allow_none=True, required=True)
    email = ma.fields.String(allow_none=True, required=True)
    phone = ma.fields.String(allow_none=True, required=True)
    is_primary = ma.fields.Boolean(required=True)
    is_active = ma.fields.Boolean(required=True)
    notes = ma.fields.String(allow_none=True, required=True)
