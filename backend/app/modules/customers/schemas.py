"""Customer schemas."""

from __future__ import annotations

from typing import Any

import marshmallow as ma

from app.core.schemas import InputSchema, PageQuerySchema, TrimmedString, page_schema

_OPTIONAL_TEXT_FIELDS = ("email", "phone", "address")


class _CustomerWriteBase(InputSchema):
    email = TrimmedString(
        allow_none=True,
        validate=[ma.validate.Length(max=254), ma.validate.Email(error="Email inválido.")],
    )
    phone = TrimmedString(allow_none=True, validate=ma.validate.Length(max=40))
    address = TrimmedString(allow_none=True, validate=ma.validate.Length(max=300))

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


class CustomerUpdateSchema(_CustomerWriteBase):
    """tax_identifier is the customer's identity and is not editable."""

    business_name = TrimmedString(validate=ma.validate.Length(min=1, max=200))


class CustomerListQuerySchema(PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    is_active = ma.fields.Boolean()


class CustomerSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    business_name = ma.fields.String(required=True)
    tax_identifier = ma.fields.String(required=True)
    email = ma.fields.String(allow_none=True, required=True)
    phone = ma.fields.String(allow_none=True, required=True)
    address = ma.fields.String(allow_none=True, required=True)
    is_active = ma.fields.Boolean(required=True)
    created_at = ma.fields.DateTime(required=True)
    updated_at = ma.fields.DateTime(required=True)


CustomerPageSchema = page_schema(CustomerSchema, "CustomerPage")
