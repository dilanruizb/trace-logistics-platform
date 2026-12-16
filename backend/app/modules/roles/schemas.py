"""Role/permission schemas."""

from __future__ import annotations

import marshmallow as ma

from app.core.schemas import InputSchema, TrimmedString

ROLE_NAME_RE = r"^[A-Z][A-Z0-9_]*$"
_PERMISSION_CODES = ma.fields.List(
    ma.fields.String(validate=ma.validate.Length(min=1, max=80)),
    required=True,
    validate=ma.validate.Length(max=200),
)


class RoleCreateSchema(InputSchema):
    name = TrimmedString(
        required=True,
        validate=[
            ma.validate.Length(min=1, max=50),
            ma.validate.Regexp(
                ROLE_NAME_RE, error="Use mayúsculas, números y guion bajo (ej. JEFE_DEPOSITO)."
            ),
        ],
    )
    description = TrimmedString(
        allow_none=True, load_default=None, validate=ma.validate.Length(max=255)
    )
    permission_codes = _PERMISSION_CODES


class RolePermissionsSchema(InputSchema):
    permission_codes = _PERMISSION_CODES


class RoleSchema(ma.Schema):
    id = ma.fields.Integer(required=True)
    name = ma.fields.String(required=True)
    description = ma.fields.String(allow_none=True, required=True)
    is_system_role = ma.fields.Boolean(required=True)
    is_active = ma.fields.Boolean(required=True)
    permissions = ma.fields.Function(
        lambda role: sorted(p.code for p in role.permissions), required=True
    )


class PermissionSchema(ma.Schema):
    id = ma.fields.Integer(required=True)
    code = ma.fields.String(required=True)
    description = ma.fields.String(required=True)
