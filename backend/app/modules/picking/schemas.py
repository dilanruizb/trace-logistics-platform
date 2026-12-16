"""Picking orders, picking lines and picking differences schemas (Etapa 5)."""

from __future__ import annotations

from typing import Any

import marshmallow as ma

from app.core.schemas import (
    AuditFieldsSchema,
    InputSchema,
    NullableText,
    PageQuerySchema,
    QuantityField,
    TrimmedString,
    UserRefSchema,
    page_schema,
    quantity_out,
)
from app.modules.orders.models import MAX_REQUEST_LINES
from app.modules.picking.models import PICKING_DIFFERENCE_REASONS, PICKING_ORDER_STATUSES


def _attr(path: str) -> ma.fields.Function:
    def getter(obj: Any) -> Any:
        for part in path.split("."):
            if obj is None:
                return None
            obj = getattr(obj, part)
        return obj

    return ma.fields.Function(getter, required=True, allow_none=True)


# --------------------------------------------------------------------------- input
class PickingOrderCreateSchema(InputSchema):
    staging_location_id = ma.fields.UUID(required=True)
    assigned_to_id = ma.fields.UUID(allow_none=True)
    line_ids = ma.fields.List(
        ma.fields.UUID(), validate=ma.validate.Length(min=1, max=MAX_REQUEST_LINES)
    )


class AssignSchema(InputSchema):
    assigned_to_id = ma.fields.UUID(required=True)


class PickConfirmSchema(InputSchema):
    picked_quantity = QuantityField(required=True, allow_zero=True)
    lot_id = ma.fields.UUID(allow_none=True)
    serial_id = ma.fields.UUID(allow_none=True)
    from_location_id = ma.fields.UUID(allow_none=True)
    difference_reason = ma.fields.String(
        allow_none=True, validate=ma.validate.OneOf(PICKING_DIFFERENCE_REASONS)
    )
    difference_notes = NullableText(validate=ma.validate.Length(max=500))


class PickingCancelSchema(InputSchema):
    reason = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=500))


class PickingListQuerySchema(PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    status = ma.fields.String(validate=ma.validate.OneOf(PICKING_ORDER_STATUSES))
    assigned_to_me = ma.fields.Boolean()
    order_id = ma.fields.UUID()


class DifferenceListQuerySchema(PageQuerySchema):
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    order_id = ma.fields.UUID()
    reviewed = ma.fields.Boolean()


class DifferenceReviewSchema(InputSchema):
    notes = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=500))


# --------------------------------------------------------------------------- output
class PickingLineSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    order_line_id = ma.fields.UUID(required=True)
    product_id = ma.fields.UUID(required=True)
    product_sku = _attr("product.sku")
    product_name = _attr("product.name")
    unit_of_measure = _attr("product.unit_of_measure")
    lot_id = ma.fields.UUID(allow_none=True, required=True)
    lot_code = _attr("lot.lot_code")
    lot_expires_on = ma.fields.Function(
        lambda line: line.lot.expires_on.isoformat() if line.lot and line.lot.expires_on else None,
        required=True,
        allow_none=True,
    )
    serial_id = ma.fields.UUID(allow_none=True, required=True)
    serial_number = _attr("serial.serial_number")
    from_location_id = ma.fields.UUID(required=True)
    from_location_code = _attr("from_location.full_code")
    quantity_to_pick = quantity_out()
    picked_quantity = quantity_out()
    short_quantity = quantity_out()
    status = ma.fields.String(required=True)
    difference_reason = ma.fields.String(allow_none=True, required=True)
    difference_notes = ma.fields.String(allow_none=True, required=True)
    picked_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    picked_at = ma.fields.DateTime(allow_none=True, required=True)
    sequence = ma.fields.Integer(required=True)


class PickingOrderSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    order_id = ma.fields.UUID(required=True)
    order_number = _attr("order.number")
    customer_id = ma.fields.UUID(required=True)
    customer_name = _attr("customer.business_name")
    warehouse_id = ma.fields.UUID(required=True)
    warehouse_code = _attr("warehouse.code")
    staging_location_id = ma.fields.UUID(required=True)
    staging_location_code = _attr("staging_location.full_code")
    status = ma.fields.String(required=True)
    assigned_to = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    started_at = ma.fields.DateTime(allow_none=True, required=True)
    completed_at = ma.fields.DateTime(allow_none=True, required=True)
    cancelled_reason = ma.fields.String(allow_none=True, required=True)
    lines = ma.fields.List(ma.fields.Nested(PickingLineSchema), required=True)


PickingOrderPageSchema = page_schema(PickingOrderSchema, "PickingOrderPage")


class _ProductRef(ma.Schema):
    id = ma.fields.UUID(required=True)
    sku = ma.fields.String(required=True)
    name = ma.fields.String(required=True)


class _LotRef(ma.Schema):
    id = ma.fields.UUID(required=True)
    lot_code = ma.fields.String(required=True)


class _SerialRef(ma.Schema):
    id = ma.fields.UUID(required=True)
    serial_number = ma.fields.String(required=True)


class _LocationRef(ma.Schema):
    id = ma.fields.UUID(required=True)
    code = ma.fields.Function(lambda location: location.full_code, required=True)
    full_code = ma.fields.String(required=True)


class PickingDifferenceSchema(ma.Schema):
    """Flat references (contract, aclaración 5) plus the same references as small objects."""

    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    picking_order_id = ma.fields.UUID(required=True)
    picking_number = _attr("picking_order.number")
    order_id = ma.fields.UUID(required=True)
    order_number = _attr("order.number")
    customer_id = ma.fields.UUID(required=True)
    customer_name = _attr("customer.business_name")
    product_id = ma.fields.UUID(required=True)
    product_sku = _attr("product.sku")
    product_name = _attr("product.name")
    lot_id = ma.fields.UUID(allow_none=True, required=True)
    lot_code = _attr("lot.lot_code")
    serial_id = ma.fields.UUID(allow_none=True, required=True)
    serial_number = _attr("serial.serial_number")
    location_id = ma.fields.UUID(required=True)
    location_code = _attr("location.full_code")
    product = ma.fields.Nested(_ProductRef, required=True)
    lot = ma.fields.Nested(_LotRef, allow_none=True, required=True)
    serial = ma.fields.Nested(_SerialRef, allow_none=True, required=True)
    location = ma.fields.Nested(_LocationRef, required=True)
    expected_quantity = quantity_out()
    picked_quantity = quantity_out()
    missing_quantity = quantity_out()
    reason = ma.fields.String(required=True)
    notes = ma.fields.String(allow_none=True, required=True)
    reported_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    reported_at = ma.fields.DateTime(required=True)
    reviewed = ma.fields.Boolean(required=True)
    reviewed_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    reviewed_at = ma.fields.DateTime(allow_none=True, required=True)
    review_notes = ma.fields.String(allow_none=True, required=True)


PickingDifferencePageSchema = page_schema(PickingDifferenceSchema, "PickingDifferencePage")
