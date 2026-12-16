"""Approval decisions and approval policy schemas (Etapa 5)."""

from __future__ import annotations

import marshmallow as ma

from app.core.schemas import (
    AuditFieldsSchema,
    InputSchema,
    NullableText,
    PageQuerySchema,
    QuantityField,
    TrimmedString,
    page_schema,
)
from app.modules.approvals.models import MAX_REQUIRED_APPROVALS, REQUEST_TYPES
from app.modules.orders.models import MAX_REQUEST_LINES, PRIORITIES


# --------------------------------------------------------------------------- decisions
class ApprovedLineSchema(InputSchema):
    line_id = ma.fields.UUID(required=True)
    approved_quantity = QuantityField(required=True, allow_zero=True)


class ApproveSchema(InputSchema):
    notes = NullableText(validate=ma.validate.Length(max=1000))
    lines = ma.fields.List(
        ma.fields.Nested(ApprovedLineSchema), validate=ma.validate.Length(max=MAX_REQUEST_LINES)
    )


class RejectSchema(InputSchema):
    rejection_reason = TrimmedString(required=True, validate=ma.validate.Length(min=5, max=500))
    notes = NullableText(validate=ma.validate.Length(max=1000))


class PendingQuerySchema(PageQuerySchema):
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    request_type = ma.fields.String(validate=ma.validate.OneOf(REQUEST_TYPES))
    priority = ma.fields.String(validate=ma.validate.OneOf(PRIORITIES))


# --------------------------------------------------------------------------- policies
_REQUIRED_RANGE = ma.validate.Range(min=1, max=MAX_REQUIRED_APPROVALS)


class PolicyUpdateSchema(InputSchema):
    requires_approval = ma.fields.Boolean()
    required_approvals = ma.fields.Integer(strict=True, validate=_REQUIRED_RANGE)
    allow_self_approval = ma.fields.Boolean()


class PolicyCreateSchema(InputSchema):
    customer_id = ma.fields.UUID(
        allow_none=True,
        load_default=None,
        metadata={"description": "null = política por defecto para todos los clientes."},
    )
    request_type = ma.fields.String(
        allow_none=True,
        load_default=None,
        validate=ma.validate.OneOf(REQUEST_TYPES),
        metadata={"description": "null = todos los tipos."},
    )
    requires_approval = ma.fields.Boolean(load_default=True)
    required_approvals = ma.fields.Integer(strict=True, load_default=1, validate=_REQUIRED_RANGE)
    allow_self_approval = ma.fields.Boolean(load_default=False)


class PolicyListQuerySchema(PageQuerySchema):
    customer_id = ma.fields.UUID()
    request_type = ma.fields.String(validate=ma.validate.OneOf(REQUEST_TYPES))
    is_active = ma.fields.Boolean()


class PolicySchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    customer_id = ma.fields.UUID(allow_none=True, required=True)
    customer_name = ma.fields.Function(
        lambda p: p.customer.business_name if p.customer else None,
        required=True,
        allow_none=True,
    )
    request_type = ma.fields.String(allow_none=True, required=True)
    requires_approval = ma.fields.Boolean(required=True)
    required_approvals = ma.fields.Integer(required=True)
    allow_self_approval = ma.fields.Boolean(required=True)
    is_active = ma.fields.Boolean(required=True)


PolicyPageSchema = page_schema(PolicySchema, "ApprovalPolicyPage")
