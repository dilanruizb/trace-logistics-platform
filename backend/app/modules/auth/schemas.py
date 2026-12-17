"""Auth request/response schemas."""

from __future__ import annotations

import marshmallow as ma

from app.core.schemas import InputSchema

LOGIN_PASSWORD_MAX_LENGTH = 1024  # hard cap to bound hashing cost; policy is enforced on set


class LoginSchema(InputSchema):
    @ma.pre_load
    def _normalize_email(self, data, **_kwargs):
        if isinstance(data, dict) and isinstance(data.get("email"), str):
            data = {**data, "email": data["email"].strip()}
        return data

    email = ma.fields.String(
        required=True,
        validate=[ma.validate.Length(min=1, max=254), ma.validate.Email(error="Email inválido.")],
    )
    password = ma.fields.String(
        required=True,
        load_only=True,
        validate=ma.validate.Length(min=1, max=LOGIN_PASSWORD_MAX_LENGTH),
    )


class CustomerRefSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    business_name = ma.fields.String(required=True)


class CarrierRefSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    name = ma.fields.String(required=True)


class MeRoleSchema(ma.Schema):
    id = ma.fields.Integer(required=True)
    name = ma.fields.String(required=True)
    customer_id = ma.fields.UUID(allow_none=True, required=True)


class MeSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    email = ma.fields.String(required=True)
    first_name = ma.fields.String(required=True)
    last_name = ma.fields.String(required=True)
    full_name = ma.fields.String(required=True)
    is_active = ma.fields.Boolean(required=True)
    is_verified = ma.fields.Boolean(required=True)
    user_type = ma.fields.String(
        required=True, validate=ma.validate.OneOf(["internal", "external"])
    )
    customer = ma.fields.Nested(CustomerRefSchema, allow_none=True, required=True)
    carrier = ma.fields.Nested(CarrierRefSchema, allow_none=True, required=True)
    roles = ma.fields.List(ma.fields.Nested(MeRoleSchema), required=True)
    permissions = ma.fields.List(ma.fields.String(), required=True)


class AuthResponseSchema(ma.Schema):
    access_token = ma.fields.String(required=True)
    token_type = ma.fields.String(required=True, metadata={"enum": ["Bearer"]})
    expires_in = ma.fields.Integer(required=True, metadata={"description": "Segundos"})
    user = ma.fields.Nested(MeSchema, required=True)
