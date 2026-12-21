"""Reports, indicators and portal schemas (``/api/v1/reports``, ``/indicators``, ``/portal``)."""

from __future__ import annotations

import marshmallow as ma

from app.core.schemas import InputSchema, TrimmedString

MAX_PAGE_NUMBER = 1_000_000
REPORT_DEFAULT_PAGE_SIZE = 50
REPORT_MAX_PAGE_SIZE = 200
PORTAL_DEFAULT_PAGE_SIZE = 20
EXPORT_FORMATS = ("csv", "xlsx")
DOCUMENT_KINDS = (
    "request_attachment",
    "receipt_evidence",
    "delivery_evidence",
    "incident_evidence",
)


class ReportFilterSchema(InputSchema):
    """Common filters of section 4 of the contract (all optional)."""

    date_from = ma.fields.Date()
    date_to = ma.fields.Date()
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    product_id = ma.fields.UUID()
    status = TrimmedString(validate=ma.validate.Length(min=1, max=30))
    carrier_id = ma.fields.UUID()
    operation_type = TrimmedString(validate=ma.validate.Length(min=1, max=30))


class ReportQuerySchema(ReportFilterSchema):
    page = ma.fields.Integer(load_default=1, validate=ma.validate.Range(min=1, max=MAX_PAGE_NUMBER))
    page_size = ma.fields.Integer(
        load_default=REPORT_DEFAULT_PAGE_SIZE,
        validate=ma.validate.Range(min=1, max=REPORT_MAX_PAGE_SIZE),
    )


class ReportExportQuerySchema(ReportFilterSchema):
    format = ma.fields.String(load_default="csv", validate=ma.validate.OneOf(EXPORT_FORMATS))


class IndicatorQuerySchema(InputSchema):
    date_from = ma.fields.Date()
    date_to = ma.fields.Date()
    customer_id = ma.fields.UUID()


class PortalOverviewQuerySchema(InputSchema):
    customer_id = ma.fields.UUID()


class PortalDocumentsQuerySchema(InputSchema):
    customer_id = ma.fields.UUID()
    kind = ma.fields.String(validate=ma.validate.OneOf(DOCUMENT_KINDS))
    page = ma.fields.Integer(load_default=1, validate=ma.validate.Range(min=1, max=MAX_PAGE_NUMBER))
    page_size = ma.fields.Integer(
        load_default=PORTAL_DEFAULT_PAGE_SIZE,
        validate=ma.validate.Range(min=1, max=REPORT_MAX_PAGE_SIZE),
    )


# --------------------------------------------------------------------------- responses
class ReportColumnSchema(ma.Schema):
    key = ma.fields.String(required=True)
    label = ma.fields.String(required=True)
    type = ma.fields.String(
        required=True,
        validate=ma.validate.OneOf(("string", "integer", "decimal", "date", "datetime")),
    )


class ReportCatalogItemSchema(ma.Schema):
    code = ma.fields.String(required=True)
    name = ma.fields.String(required=True)
    description = ma.fields.String(required=True)
    audience = ma.fields.String(required=True, validate=ma.validate.OneOf(("internal", "both")))
    filters = ma.fields.List(ma.fields.String(), required=True)
    columns = ma.fields.List(ma.fields.Nested(ReportColumnSchema), required=True)


class ReportResultSchema(ma.Schema):
    code = ma.fields.String(required=True)
    name = ma.fields.String(required=True)
    columns = ma.fields.List(ma.fields.Nested(ReportColumnSchema), required=True)
    rows = ma.fields.List(ma.fields.Dict(), required=True)
    total = ma.fields.Integer(required=True)
    page = ma.fields.Integer(required=True)
    page_size = ma.fields.Integer(required=True)
    summary = ma.fields.Dict(required=True)
    filters_applied = ma.fields.Dict(required=True)
    filters_ignored = ma.fields.List(ma.fields.String(), required=True)
    generated_at = ma.fields.DateTime(required=True)


class IndicatorPeriodSchema(ma.Schema):
    date_from = ma.fields.Date(allow_none=True)
    date_to = ma.fields.Date(allow_none=True)


class IndicatorSchema(ma.Schema):
    code = ma.fields.String(required=True)
    name = ma.fields.String(required=True)
    value = ma.fields.Float(allow_none=True, required=True)
    unit = ma.fields.String(required=True)
    formula = ma.fields.String(required=True)
    numerator = ma.fields.Float(allow_none=True)
    denominator = ma.fields.Float(allow_none=True)
    sample_size = ma.fields.Integer(required=True)
    period = ma.fields.Nested(IndicatorPeriodSchema, required=True)
    available = ma.fields.Boolean(required=True)
    basis = ma.fields.String(required=True)
    note = ma.fields.String(allow_none=True)
    breakdown = ma.fields.Dict(keys=ma.fields.String(), values=ma.fields.Integer())


class PortalStockSchema(ma.Schema):
    on_hand = ma.fields.String(required=True)
    available = ma.fields.String(required=True)
    reserved = ma.fields.String(required=True)
    blocked = ma.fields.String(required=True)
    inspection = ma.fields.String(required=True)


class PortalOverviewSchema(ma.Schema):
    stock = ma.fields.Nested(PortalStockSchema, required=True)
    open_orders = ma.fields.Integer(required=True)
    shipments_in_transit = ma.fields.Integer(required=True)
    recent_deliveries = ma.fields.List(ma.fields.Dict(), required=True)
    open_incidents = ma.fields.Integer(required=True)
    generated_at = ma.fields.DateTime(required=True)


class PortalDocumentSchema(ma.Schema):
    kind = ma.fields.String(required=True)
    id = ma.fields.UUID(required=True)
    file_name = ma.fields.String(required=True)
    content_type = ma.fields.String(required=True)
    size_bytes = ma.fields.Integer(required=True)
    created_at = ma.fields.DateTime(required=True)
    reference = ma.fields.String(allow_none=True, required=True)


class PortalDocumentPageSchema(ma.Schema):
    items = ma.fields.List(ma.fields.Nested(PortalDocumentSchema), required=True)
    page = ma.fields.Integer(required=True)
    page_size = ma.fields.Integer(required=True)
    total = ma.fields.Integer(required=True)
    pages = ma.fields.Integer(required=True)
