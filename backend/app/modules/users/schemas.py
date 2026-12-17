"""User request/response schemas."""

from __future__ import annotations

import marshmallow as ma

from app.core.schemas import InputSchema, PageQuerySchema, TrimmedString, page_schema
from app.core.security.passwords import password_policy_errors


def _validate_password(value: str) -> None:
    errors = password_policy_errors(value)
    if errors:
        raise ma.ValidationError(errors)


_NAME = [ma.validate.Length(min=1, max=100)]
_EMAIL = [ma.validate.Length(min=3, max=254), ma.validate.Email(error="Email inválido.")]


class UserListQuerySchema(PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    is_active = ma.fields.Boolean()
    customer_id = ma.fields.UUID()


class UserCreateSchema(InputSchema):
    email = TrimmedString(required=True, validate=_EMAIL)
    password = ma.fields.String(required=True, load_only=True, validate=_validate_password)
    first_name = TrimmedString(required=True, validate=_NAME)
    last_name = TrimmedString(required=True, validate=_NAME)
    customer_id = ma.fields.UUID(allow_none=True, load_default=None)
    carrier_id = ma.fields.UUID(
        allow_none=True,
        load_default=None,
        metadata={"description": "Usuario de un transportista (excluyente con customer_id)."},
    )


class UserUpdateSchema(InputSchema):
    """email and customer_id are immutable: sending them is a 422 (unknown field)."""

    first_name = TrimmedString(validate=_NAME)
    last_name = TrimmedString(validate=_NAME)
    is_verified = ma.fields.Boolean()


class RoleAssignmentCreateSchema(InputSchema):
    role_id = ma.fields.Integer(required=True, strict=True, validate=ma.validate.Range(min=1))
    customer_id = ma.fields.UUID(allow_none=True, load_default=None)


class RoleAssignmentSchema(ma.Schema):
    assignment_id = ma.fields.Integer(required=True, attribute="id")
    role_id = ma.fields.Integer(required=True)
    role_name = ma.fields.Function(lambda a: a.role.name, required=True)
    customer_id = ma.fields.UUID(allow_none=True, required=True)


class UserSummarySchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    email = ma.fields.String(required=True)
    first_name = ma.fields.String(required=True)
    last_name = ma.fields.String(required=True)
    full_name = ma.fields.Function(lambda u: f"{u.first_name} {u.last_name}".strip(), required=True)
    is_active = ma.fields.Boolean(required=True)
    is_verified = ma.fields.Boolean(required=True)
    user_type = ma.fields.Function(
        lambda u: "internal" if u.is_internal else "external",
        required=True,
        metadata={"enum": ["internal", "external"]},
    )
    customer_id = ma.fields.UUID(allow_none=True, required=True)
    customer_name = ma.fields.Function(
        lambda u: u.customer.business_name if u.customer is not None else None,
        allow_none=True,
        required=True,
    )
    carrier_id = ma.fields.UUID(allow_none=True, required=True)
    carrier_name = ma.fields.Function(
        lambda u: u.carrier.name if u.carrier is not None else None,
        allow_none=True,
        required=True,
    )
    last_login_at = ma.fields.DateTime(allow_none=True, required=True)
    created_at = ma.fields.DateTime(required=True)


class UserDetailSchema(UserSummarySchema):
    roles = ma.fields.Function(
        lambda u: RoleAssignmentSchema(many=True).dump(
            sorted(u.role_assignments, key=lambda a: (a.role.name, a.id))
        ),
        required=True,
    )


UserPageSchema = page_schema(UserSummarySchema, "UserPage")
