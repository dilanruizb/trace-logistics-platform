"""Traceability schemas (``/api/v1/traceability``)."""

from __future__ import annotations

from typing import Any

import marshmallow as ma

from app.core.schemas import InputSchema, TrimmedString, page_schema
from app.modules.audit.schemas import FlexibleDateTime
from app.modules.traceability.builders import TRAJECTORY_KINDS

MAX_PAGE_NUMBER = 1_000_000
TIMELINE_PAGE_SIZE = 200
TIMELINE_MAX_PAGE_SIZE = 500
TRAJECTORY_PAGE_SIZE = 50
TRAJECTORY_MAX_PAGE_SIZE = 200


class TimelineQuerySchema(InputSchema):
    page = ma.fields.Integer(load_default=1, validate=ma.validate.Range(min=1, max=MAX_PAGE_NUMBER))
    page_size = ma.fields.Integer(
        load_default=TIMELINE_PAGE_SIZE,
        validate=ma.validate.Range(min=1, max=TIMELINE_MAX_PAGE_SIZE),
    )


class TrajectoryQuerySchema(InputSchema):
    page = ma.fields.Integer(load_default=1, validate=ma.validate.Range(min=1, max=MAX_PAGE_NUMBER))
    page_size = ma.fields.Integer(
        load_default=TRAJECTORY_PAGE_SIZE,
        validate=ma.validate.Range(min=1, max=TRAJECTORY_MAX_PAGE_SIZE),
    )
    kind = ma.fields.String(validate=ma.validate.OneOf(TRAJECTORY_KINDS))
    date_from = FlexibleDateTime()
    date_to = FlexibleDateTime(upper=True)
    lot_id = ma.fields.UUID()
    serial_id = ma.fields.UUID()
    order = ma.fields.String(load_default="asc", validate=ma.validate.OneOf(("asc", "desc")))

    @ma.pre_load
    def _upper_kind(self, data: Any, **_: Any) -> Any:
        # ``data`` is a (multi)dict view of the query string: copy it before changing a value.
        if hasattr(data, "keys") and isinstance(data.get("kind"), str):
            data = {key: data.get(key) for key in data}
            data["kind"] = data["kind"].strip().upper()
        return data


class SearchQuerySchema(InputSchema):
    q = TrimmedString(required=True, validate=ma.validate.Length(min=2, max=100))


class TraceActorSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    full_name = ma.fields.String(required=True)


class TraceRefSchema(ma.Schema):
    type = ma.fields.String(required=True)
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(allow_none=True, required=True)


class TraceEventSchema(ma.Schema):
    id = ma.fields.String(required=True)
    occurred_at = ma.fields.DateTime(required=True)
    kind = ma.fields.String(required=True)
    title = ma.fields.String(required=True)
    description = ma.fields.String(allow_none=True, required=True)
    ref = ma.fields.Nested(TraceRefSchema, allow_none=True, required=True)
    quantity = ma.fields.String(allow_none=True, required=True)
    warehouse_code = ma.fields.String(allow_none=True, required=True)
    actor = ma.fields.Nested(TraceActorSchema, allow_none=True, required=True)
    data = ma.fields.Dict(keys=ma.fields.String(), required=True)


TimelinePageSchema = page_schema(TraceEventSchema, "TimelinePage")


class OwnerSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    name = ma.fields.String(required=True)


class StockByLocationSchema(ma.Schema):
    warehouse_code = ma.fields.String(required=True)
    location_code = ma.fields.String(required=True)
    stock_status = ma.fields.String(required=True)
    quantity = ma.fields.String(required=True)
    reserved_quantity = ma.fields.String(required=True)


class TrajectorySummarySchema(ma.Schema):
    subject = ma.fields.String(required=True)
    label = ma.fields.String(required=True)
    sku = ma.fields.String(allow_none=True, required=True)
    product_id = ma.fields.UUID(required=True)
    lot_id = ma.fields.UUID(allow_none=True)
    serial_id = ma.fields.UUID(allow_none=True)
    status = ma.fields.String(allow_none=True, required=True)
    owner = ma.fields.Nested(OwnerSchema, allow_none=True, required=True)
    stock_by_location = ma.fields.List(ma.fields.Nested(StockByLocationSchema), allow_none=True)


class TrajectoryPageSchema(page_schema(TraceEventSchema, "TrajectoryEvents")):  # type: ignore[misc]
    summary = ma.fields.Nested(TrajectorySummarySchema, required=True)


class SearchItemSchema(ma.Schema):
    type = ma.fields.String(required=True)
    id = ma.fields.UUID(required=True)
    label = ma.fields.String(required=True)
    number = ma.fields.String(allow_none=True, required=True)
    description = ma.fields.String(allow_none=True, required=True)


class SearchResultSchema(ma.Schema):
    items = ma.fields.List(ma.fields.Nested(SearchItemSchema), required=True)
