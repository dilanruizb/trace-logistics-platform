"""Incident, type, comment, evidence and resolution schemas (Etapa 8)."""

from __future__ import annotations

from typing import Any

import marshmallow as ma

from app.core.schemas import (
    InputSchema,
    NullableText,
    PageQuerySchema,
    QuantityField,
    TrimmedString,
    UserRefSchema,
    page_schema,
)
from app.modules.incidents.models import (
    COMPENSATION_REFERENCE_TYPES,
    EVENT_TYPES,
    EVIDENCE_TYPES,
    INCIDENT_CODE_PATTERN,
    INCIDENT_STATUSES,
    PRIORITIES,
    RESOLUTION_RESULTS,
)

RELATED_TYPES = (
    "RECEIPT_ORDER",
    "RECEIPT",
    "RECEIPT_DISCREPANCY",
    "ORDER",
    "PICKING_ORDER",
    "SHIPMENT",
    "DELIVERY_ATTEMPT",
    "DISPATCH",
)


# --------------------------------------------------------------------------- types (input)
class IncidentTypeCreateSchema(InputSchema):
    code = TrimmedString(
        required=True,
        validate=ma.validate.Regexp(
            INCIDENT_CODE_PATTERN,
            error="Mayúsculas, números y «_»; empieza con letra; de 3 a 40 caracteres.",
        ),
    )
    name = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=120))
    description = NullableText(validate=ma.validate.Length(max=500), load_default=None)
    default_priority = ma.fields.String(
        load_default="NORMAL", validate=ma.validate.OneOf(PRIORITIES)
    )
    requires_closure_approval = ma.fields.Boolean(load_default=False)


class IncidentTypeUpdateSchema(InputSchema):
    name = TrimmedString(validate=ma.validate.Length(min=1, max=120))
    description = NullableText(validate=ma.validate.Length(max=500))
    default_priority = ma.fields.String(validate=ma.validate.OneOf(PRIORITIES))
    requires_closure_approval = ma.fields.Boolean()

    @ma.validates_schema
    def _not_empty(self, data: dict[str, Any], **_kwargs: Any) -> None:
        if not data:
            raise ma.ValidationError("Indique al menos un campo para modificar.")


class IncidentTypeListQuerySchema(InputSchema):
    is_active = ma.fields.Boolean()


# --------------------------------------------------------------------------- incidents (input)
class IncidentRelatedInputSchema(InputSchema):
    type = ma.fields.String(required=True, validate=ma.validate.OneOf(RELATED_TYPES))
    id = ma.fields.UUID(required=True)


class IncidentCreateSchema(InputSchema):
    type_id = ma.fields.UUID(required=True)
    customer_id = ma.fields.UUID(allow_none=True, load_default=None)
    warehouse_id = ma.fields.UUID(allow_none=True, load_default=None)
    title = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=200))
    description = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=4000))
    priority = ma.fields.String(
        allow_none=True, load_default=None, validate=ma.validate.OneOf(PRIORITIES)
    )
    occurred_at = ma.fields.AwareDateTime(allow_none=True, load_default=None)
    related = ma.fields.Nested(IncidentRelatedInputSchema, allow_none=True, load_default=None)
    product_id = ma.fields.UUID(allow_none=True, load_default=None)
    lot_id = ma.fields.UUID(allow_none=True, load_default=None)
    serial_id = ma.fields.UUID(allow_none=True, load_default=None)
    quantity = QuantityField(allow_none=True, load_default=None)
    assignee_id = ma.fields.UUID(allow_none=True, load_default=None)


class IncidentListQuerySchema(PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    status = ma.fields.String(validate=ma.validate.OneOf(INCIDENT_STATUSES))
    type_id = ma.fields.UUID()
    priority = ma.fields.String(validate=ma.validate.OneOf(PRIORITIES))
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    assignee_id = ma.fields.UUID()
    reporter_id = ma.fields.UUID()
    mine = ma.fields.Boolean()
    open_only = ma.fields.Boolean()
    related_type = ma.fields.String(validate=ma.validate.OneOf(RELATED_TYPES))
    related_id = ma.fields.UUID()
    product_id = ma.fields.UUID()
    date_from = ma.fields.Date()
    date_to = ma.fields.Date()

    @ma.validates_schema
    def _rules(self, data: dict[str, Any], **_kwargs: Any) -> None:
        if data.get("related_id") and not data.get("related_type"):
            raise ma.ValidationError("Indique también related_type.", "related_type")
        if data.get("date_from") and data.get("date_to") and data["date_to"] < data["date_from"]:
            raise ma.ValidationError("Debe ser posterior a la fecha desde.", "date_to")


class IncidentSummaryQuerySchema(InputSchema):
    customer_id = ma.fields.UUID()


class IncidentAssigneeQuerySchema(InputSchema):
    customer_id = ma.fields.UUID()


class IncidentAssignSchema(InputSchema):
    assignee_id = ma.fields.UUID(required=True)
    comment = NullableText(validate=ma.validate.Length(max=1000))


class IncidentTransitionSchema(InputSchema):
    status = ma.fields.String(required=True, validate=ma.validate.OneOf(INCIDENT_STATUSES))
    comment = NullableText(validate=ma.validate.Length(max=1000))


class IncidentPrioritySchema(InputSchema):
    priority = ma.fields.String(required=True, validate=ma.validate.OneOf(PRIORITIES))
    reason = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=500))


class IncidentCompensationReferenceSchema(InputSchema):
    type = ma.fields.String(required=True, validate=ma.validate.OneOf(COMPENSATION_REFERENCE_TYPES))
    id = ma.fields.UUID(required=True)


class IncidentResolveSchema(InputSchema):
    cause = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=2000))
    corrective_action = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=2000))
    result = ma.fields.String(required=True, validate=ma.validate.OneOf(RESOLUTION_RESULTS))
    notes = NullableText(validate=ma.validate.Length(max=2000))
    compensation_reference = ma.fields.Nested(
        IncidentCompensationReferenceSchema, allow_none=True, load_default=None
    )


class IncidentCloseSchema(InputSchema):
    notes = NullableText(validate=ma.validate.Length(max=2000))


class IncidentReopenSchema(InputSchema):
    reason = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=500))


class IncidentCommentCreateSchema(InputSchema):
    body = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=4000))
    is_internal = ma.fields.Boolean(load_default=False)


class IncidentEvidenceFormSchema(InputSchema):
    evidence_type = ma.fields.String(required=True, validate=ma.validate.OneOf(EVIDENCE_TYPES))
    description = NullableText(validate=ma.validate.Length(max=500))


class IncidentEvidenceFileSchema(InputSchema):
    file = ma.fields.Raw(required=True, metadata={"type": "string", "format": "binary"})


class IncidentEvidenceVoidSchema(InputSchema):
    reason = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=500))


# --------------------------------------------------------------------------- output
def _masked(obj: Any) -> bool:
    """True for customer users: no internal notes / data."""
    return bool(getattr(obj, "view_masked", False))


def _user_out(attr: str) -> ma.fields.Function:
    def getter(obj: Any) -> Any:
        user = getattr(obj, attr, None)
        return None if user is None else UserRefSchema().dump(user)

    return ma.fields.Function(getter, allow_none=True, required=True)


class IncidentTypeSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    code = ma.fields.String(required=True)
    name = ma.fields.String(required=True)
    description = ma.fields.String(allow_none=True, required=True)
    default_priority = ma.fields.String(required=True)
    requires_closure_approval = ma.fields.Boolean(required=True)
    is_system = ma.fields.Boolean(required=True)
    is_active = ma.fields.Boolean(required=True)
    created_at = ma.fields.DateTime(required=True)
    updated_at = ma.fields.DateTime(required=True)


class IncidentTypeListSchema(ma.Schema):
    items = ma.fields.List(ma.fields.Nested(IncidentTypeSchema), required=True)


class IncidentTypeRefSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    code = ma.fields.String(required=True)
    name = ma.fields.String(required=True)


class IncidentRelatedSchema(ma.Schema):
    type = ma.fields.String(required=True)
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(allow_none=True, required=True)
    label = ma.fields.String(allow_none=True, required=True)


def _view(name: str, **kwargs: Any) -> ma.fields.Function:
    """Transient attribute set by the service (``None`` when missing)."""
    return ma.fields.Function(lambda obj: getattr(obj, name, None), allow_none=True, **kwargs)


class IncidentEvidenceSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    evidence_type = ma.fields.String(required=True)
    file_name = ma.fields.String(required=True)
    content_type = ma.fields.String(required=True)
    size_bytes = ma.fields.Integer(required=True)
    sha256 = ma.fields.String(required=True)
    description = ma.fields.String(allow_none=True, required=True)
    uploaded_by = _user_out("uploaded_by")
    uploaded_at = ma.fields.DateTime(required=True)
    voided = ma.fields.Function(lambda e: e.voided_at is not None, required=True)
    voided_at = ma.fields.DateTime(allow_none=True, required=True)
    void_reason = ma.fields.Function(
        lambda e: None if _masked(e) else e.void_reason, allow_none=True, required=True
    )


class ClosureSchema(ma.Schema):
    approved_by = ma.fields.Function(
        lambda r: UserRefSchema().dump(r.closure_approved_by) if r.closure_approved_by else None,
        allow_none=True,
        required=True,
    )
    closed_at = ma.fields.DateTime(required=True, attribute="closure_closed_at")
    notes = ma.fields.Function(
        lambda r: None if _masked(r) else r.closure_notes, allow_none=True, required=True
    )


class IncidentResolutionSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    cause = ma.fields.String(required=True)
    corrective_action = ma.fields.String(required=True)
    result = ma.fields.String(required=True)
    notes = ma.fields.Function(
        lambda r: None if _masked(r) else r.notes, allow_none=True, required=True
    )
    compensation_reference_type = ma.fields.Function(
        lambda r: None if _masked(r) else r.compensation_reference_type,
        allow_none=True,
        required=True,
    )
    compensation_reference_id = ma.fields.Function(
        lambda r: (
            None
            if _masked(r) or r.compensation_reference_id is None
            else str(r.compensation_reference_id)
        ),
        allow_none=True,
        required=True,
    )
    resolved_by = _user_out("resolved_by")
    resolved_at = ma.fields.DateTime(required=True)
    closure = ma.fields.Function(
        lambda r: ClosureSchema().dump(r) if r.closure_closed_at is not None else None,
        allow_none=True,
        required=True,
    )


class IncidentSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    title = ma.fields.String(required=True)
    description = ma.fields.String(required=True)
    type = ma.fields.Nested(IncidentTypeRefSchema, required=True)
    customer_id = ma.fields.UUID(required=True)
    customer_name = _view("view_customer_name", required=True)
    warehouse_id = ma.fields.UUID(allow_none=True, required=True)
    warehouse_code = _view("view_warehouse_code", required=True)
    priority = ma.fields.String(required=True)
    status = ma.fields.String(required=True)
    occurred_at = ma.fields.DateTime(required=True)
    reporter = _user_out("reporter")
    reporter_is_customer = ma.fields.Boolean(required=True)
    assignee = _user_out("assignee")
    related = ma.fields.Function(
        lambda i: (
            IncidentRelatedSchema().dump(i.view_related)
            if getattr(i, "view_related", None)
            else None
        ),
        allow_none=True,
        required=True,
    )
    product_id = ma.fields.UUID(allow_none=True, required=True)
    product_sku = _view("view_product_sku", required=True)
    product_name = _view("view_product_name", required=True)
    lot_id = ma.fields.UUID(allow_none=True, required=True)
    lot_code = _view("view_lot_code", required=True)
    serial_id = ma.fields.UUID(allow_none=True, required=True)
    serial_number = _view("view_serial_number", required=True)
    quantity = ma.fields.Decimal(places=3, as_string=True, allow_none=True, required=True)
    resolved_at = ma.fields.DateTime(allow_none=True, required=True)
    closed_at = ma.fields.DateTime(allow_none=True, required=True)
    reopened_count = ma.fields.Integer(required=True)
    version = ma.fields.Integer(required=True)
    created_at = ma.fields.DateTime(required=True)
    updated_at = ma.fields.DateTime(required=True)


class IncidentDetailSchema(IncidentSchema):
    evidences = ma.fields.Function(
        lambda i: IncidentEvidenceSchema(many=True).dump(i.view_evidences), required=True
    )
    resolutions = ma.fields.Function(
        lambda i: IncidentResolutionSchema(many=True).dump(i.view_resolutions), required=True
    )
    comments_count = ma.fields.Function(lambda i: i.view_comments_count, required=True)
    available_actions = ma.fields.Function(lambda i: i.view_actions, required=True)


IncidentPageSchema = page_schema(IncidentSchema, "IncidentPage")


class IncidentEventSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    event_type = ma.fields.String(required=True, validate=ma.validate.OneOf(EVENT_TYPES))
    from_status = ma.fields.String(allow_none=True, required=True)
    to_status = ma.fields.String(allow_none=True, required=True)
    actor = _user_out("actor")
    is_internal = ma.fields.Boolean(required=True)
    data = ma.fields.Function(lambda e: e.view_data, required=True)
    created_at = ma.fields.DateTime(required=True)


class IncidentTimelineSchema(ma.Schema):
    items = ma.fields.List(ma.fields.Nested(IncidentEventSchema), required=True)


class IncidentCommentSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    author = _user_out("author")
    author_is_customer = ma.fields.Function(
        lambda c: c.author is not None and c.author.customer_id is not None, required=True
    )
    body = ma.fields.String(required=True)
    is_internal = ma.fields.Boolean(required=True)
    created_at = ma.fields.DateTime(required=True)


class IncidentCommentListSchema(ma.Schema):
    items = ma.fields.List(ma.fields.Nested(IncidentCommentSchema), required=True)


class IncidentSummarySchema(ma.Schema):
    total = ma.fields.Integer(required=True)
    by_status = ma.fields.Dict(keys=ma.fields.String(), values=ma.fields.Integer(), required=True)
    by_priority = ma.fields.Dict(keys=ma.fields.String(), values=ma.fields.Integer(), required=True)


class IncidentAssigneeSchema(UserRefSchema):
    """Same ``{id, full_name}`` shape as every other user reference."""


class IncidentAssigneeListSchema(ma.Schema):
    items = ma.fields.List(ma.fields.Nested(IncidentAssigneeSchema), required=True)
