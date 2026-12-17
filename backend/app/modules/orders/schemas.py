"""Operation requests, orders and availability schemas (Etapa 5)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import marshmallow as ma
from webargs.fields import DelimitedList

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
from app.modules.orders.models import (
    MAX_REQUEST_LINES,
    ORDER_STATUSES,
    ORDER_TYPES,
    PRIORITIES,
    REQUEST_STATUSES,
    REQUEST_TYPES,
)

QUANTUM = Decimal("0.001")
ZERO = Decimal("0.000")


def _attr(path: str) -> ma.fields.Function:
    def getter(obj: Any) -> Any:
        for part in path.split("."):
            if obj is None:
                return None
            obj = getattr(obj, part)
        return obj

    return ma.fields.Function(getter, required=True, allow_none=True)


def _qty(value: Decimal) -> str:
    return str(max(value, ZERO).quantize(QUANTUM))


class _DateRangeMixin:
    date_from = ma.fields.Date()
    date_to = ma.fields.Date()

    @ma.validates_schema
    def _dates(self, data: dict[str, Any], **_kwargs: Any) -> None:
        if data.get("date_from") and data.get("date_to") and data["date_to"] < data["date_from"]:
            raise ma.ValidationError("Debe ser posterior a la fecha desde.", "date_to")


# --------------------------------------------------------------------------- requests (input)
class DestinationSchema(InputSchema):
    recipient_name = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=200))
    address = NullableText(validate=ma.validate.Length(max=300))
    city = NullableText(validate=ma.validate.Length(max=120))
    province = NullableText(validate=ma.validate.Length(max=120))
    postal_code = NullableText(validate=ma.validate.Length(max=20))
    country_code = NullableText(
        validate=ma.validate.Regexp(r"^[A-Z]{2}$", error="Código ISO de 2 letras mayúsculas.")
    )
    phone = NullableText(validate=ma.validate.Length(max=50))
    email = NullableText(
        validate=[ma.validate.Length(max=254), ma.validate.Email(error="Email inválido.")]
    )

    @ma.post_load
    def _defaults(self, data: dict[str, Any], **_kwargs: Any) -> dict[str, Any]:
        result = {
            name: data.get(name)
            for name in (
                "recipient_name",
                "address",
                "city",
                "province",
                "postal_code",
                "country_code",
                "phone",
                "email",
            )
        }
        result["country_code"] = result["country_code"] or "AR"
        return result


class RequestLineInputSchema(InputSchema):
    product_id = ma.fields.UUID(required=True)
    lot_id = ma.fields.UUID(allow_none=True)
    quantity = QuantityField(required=True)
    notes = NullableText(validate=ma.validate.Length(max=500))


def _lines_field(required: bool) -> ma.fields.List:
    return ma.fields.List(
        ma.fields.Nested(RequestLineInputSchema),
        required=required,
        validate=ma.validate.Length(
            min=1, max=MAX_REQUEST_LINES, error=f"Entre 1 y {MAX_REQUEST_LINES} líneas."
        ),
    )


class RequestUpdateSchema(InputSchema):
    request_type = ma.fields.String(validate=ma.validate.OneOf(REQUEST_TYPES))
    warehouse_id = ma.fields.UUID()
    priority = ma.fields.String(validate=ma.validate.OneOf(PRIORITIES))
    required_date = ma.fields.Date(allow_none=True)
    destination = ma.fields.Nested(DestinationSchema, allow_none=True)
    supplier_name = NullableText(validate=ma.validate.Length(max=200))
    notes = NullableText(validate=ma.validate.Length(max=1000))
    lines = _lines_field(required=False)


class RequestCreateSchema(RequestUpdateSchema):
    customer_id = ma.fields.UUID(
        metadata={"description": "Obligatorio para internos; los externos quedan forzados."}
    )
    request_type = ma.fields.String(required=True, validate=ma.validate.OneOf(REQUEST_TYPES))
    warehouse_id = ma.fields.UUID(required=True)
    priority = ma.fields.String(load_default="NORMAL", validate=ma.validate.OneOf(PRIORITIES))
    lines = _lines_field(required=True)


class ReasonSchema(InputSchema):
    reason = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=500))


class RequestListQuerySchema(_DateRangeMixin, PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    request_type = ma.fields.String(validate=ma.validate.OneOf(REQUEST_TYPES))
    status = ma.fields.String(validate=ma.validate.OneOf(REQUEST_STATUSES))
    priority = ma.fields.String(validate=ma.validate.OneOf(PRIORITIES))
    requested_by_me = ma.fields.Boolean()


class AttachmentFormSchema(InputSchema):
    description = NullableText(validate=ma.validate.Length(max=500))


class AttachmentFileSchema(InputSchema):
    file = ma.fields.Raw(required=True, metadata={"type": "string", "format": "binary"})


# --------------------------------------------------------------------------- requests (output)
class RequestLineSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    product_id = ma.fields.UUID(required=True)
    product_sku = _attr("product.sku")
    product_name = _attr("product.name")
    unit_of_measure = _attr("product.unit_of_measure")
    tracking_type = _attr("product.tracking_type")
    lot_id = ma.fields.UUID(allow_none=True, required=True)
    lot_code = _attr("lot.lot_code")
    quantity = quantity_out()
    notes = ma.fields.String(allow_none=True, required=True)


class AttachmentSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    file_name = ma.fields.String(required=True)
    content_type = ma.fields.String(required=True)
    size_bytes = ma.fields.Integer(required=True)
    sha256 = ma.fields.String(required=True)
    description = ma.fields.String(allow_none=True, required=True)
    uploaded_at = ma.fields.DateTime(required=True)
    uploaded_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)


class ApprovalSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    request_id = ma.fields.UUID(required=True)
    request_version = ma.fields.Integer(required=True)
    approver = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    decision = ma.fields.String(required=True)
    notes = ma.fields.String(allow_none=True, required=True)
    rejection_reason = ma.fields.String(allow_none=True, required=True)
    decided_at = ma.fields.DateTime(required=True)
    counts = ma.fields.Function(
        lambda approval: approval.request_version == approval.request.version, required=True
    )


class DestinationOutSchema(ma.Schema):
    recipient_name = ma.fields.String(allow_none=True, required=True)
    address = ma.fields.String(allow_none=True, required=True)
    city = ma.fields.String(allow_none=True, required=True)
    province = ma.fields.String(allow_none=True, required=True)
    postal_code = ma.fields.String(allow_none=True, required=True)
    country_code = ma.fields.String(allow_none=True, required=True)
    phone = ma.fields.String(allow_none=True, required=True)
    email = ma.fields.String(allow_none=True, required=True)


def _destination(obj: Any) -> dict[str, Any] | None:
    if obj.destination is None:
        return None
    return DestinationOutSchema().dump(obj.destination)


class RequestSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    customer_id = ma.fields.UUID(required=True)
    customer_name = _attr("customer.business_name")
    request_type = ma.fields.String(required=True)
    warehouse_id = ma.fields.UUID(required=True)
    warehouse_code = _attr("warehouse.code")
    priority = ma.fields.String(required=True)
    required_date = ma.fields.Date(allow_none=True, required=True)
    status = ma.fields.String(required=True)
    version = ma.fields.Integer(required=True)
    requested_by = ma.fields.Nested(UserRefSchema, required=True)
    submitted_at = ma.fields.DateTime(allow_none=True, required=True)
    destination = ma.fields.Function(_destination, required=True, allow_none=True)
    supplier_name = ma.fields.String(allow_none=True, required=True)
    notes = ma.fields.String(allow_none=True, required=True)
    lines = ma.fields.List(ma.fields.Nested(RequestLineSchema), required=True)
    attachments = ma.fields.List(ma.fields.Nested(AttachmentSchema), required=True)
    approvals = ma.fields.List(ma.fields.Nested(ApprovalSchema), required=True)
    # Frozen when submitted; while DRAFT the policy that would apply now (preview).
    required_approvals = ma.fields.Function(
        lambda r: r.required_approvals if r.required_approvals is not None else r.policy_preview[0],
        required=True,
    )
    self_approval_allowed = ma.fields.Function(
        lambda r: (
            r.self_approval_allowed if r.self_approval_allowed is not None else r.policy_preview[1]
        ),
        required=True,
    )
    order_id = _attr("order.id")
    order_number = _attr("order.number")
    receipt_order_id = ma.fields.UUID(allow_none=True, required=True)
    receipt_order_number = _attr("receipt_order.number")
    cancelled_reason = ma.fields.String(allow_none=True, required=True)
    rejection_reason = ma.fields.String(allow_none=True, required=True)


RequestPageSchema = page_schema(RequestSchema, "OperationRequestPage")


class WarehouseOptionSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    code = ma.fields.String(required=True)
    name = ma.fields.String(required=True)
    city = ma.fields.String(allow_none=True, required=True)


# --------------------------------------------------------------------------- availability
class AvailabilityQuerySchema(InputSchema):
    customer_id = ma.fields.UUID(required=True)
    warehouse_id = ma.fields.UUID(required=True)
    product_ids = DelimitedList(ma.fields.UUID(), validate=ma.validate.Length(max=200))
    lot_id = ma.fields.UUID()


class AvailabilityLotSchema(ma.Schema):
    lot_id = ma.fields.UUID(required=True)
    lot_code = ma.fields.String(required=True)
    expires_on = ma.fields.Date(allow_none=True, required=True)
    available_quantity = quantity_out()


class ProductAvailabilitySchema(ma.Schema):
    product_id = ma.fields.UUID(required=True)
    product_sku = ma.fields.String(required=True)
    product_name = ma.fields.String(required=True)
    unit_of_measure = ma.fields.String(required=True)
    available_quantity = quantity_out()
    excluded_outbound_blocked = quantity_out()
    excluded_expired = quantity_out()
    excluded_not_active_lot = quantity_out()
    excluded_dispatch_staging = quantity_out()
    lots = ma.fields.List(ma.fields.Nested(AvailabilityLotSchema), required=True)


class AvailabilityResponseSchema(ma.Schema):
    items = ma.fields.List(ma.fields.Nested(ProductAvailabilitySchema), required=True)


# --------------------------------------------------------------------------- orders
class OrderListQuerySchema(_DateRangeMixin, PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    status = ma.fields.String(validate=ma.validate.OneOf(ORDER_STATUSES))
    order_type = ma.fields.String(validate=ma.validate.OneOf(ORDER_TYPES))
    priority = ma.fields.String(validate=ma.validate.OneOf(PRIORITIES))


class CloseShortLineSchema(InputSchema):
    line_id = ma.fields.UUID(required=True)
    quantity = QuantityField(required=True)


class CloseShortSchema(InputSchema):
    reason = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=500))
    lines = ma.fields.List(
        ma.fields.Nested(CloseShortLineSchema),
        validate=ma.validate.Length(min=1, max=MAX_REQUEST_LINES),
    )


def reserved_open(line: Any) -> Decimal:
    """ACTIVE reservation of the line not yet picked (picked goods stay reserved at dispatch)."""
    reservation = line.reservation
    if reservation is None or reservation.status != "ACTIVE":
        return ZERO
    return max(reservation.quantity - max(line.picked_quantity - line.shipped_quantity, ZERO), ZERO)


def pending(line: Any) -> Decimal:
    return max(line.approved_quantity - line.picked_quantity - line.short_quantity, ZERO)


class OrderLineSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    product_id = ma.fields.UUID(required=True)
    product_sku = _attr("product.sku")
    product_name = _attr("product.name")
    unit_of_measure = _attr("product.unit_of_measure")
    tracking_type = _attr("product.tracking_type")
    lot_id = ma.fields.UUID(allow_none=True, required=True)
    lot_code = _attr("lot.lot_code")
    requested_quantity = quantity_out()
    approved_quantity = quantity_out()
    reserved_quantity = ma.fields.Function(lambda line: _qty(reserved_open(line)), required=True)
    picked_quantity = quantity_out()
    shipped_quantity = quantity_out()
    returned_quantity = quantity_out()
    short_quantity = quantity_out()
    pending_quantity = ma.fields.Function(lambda line: _qty(pending(line)), required=True)
    reservation_id = ma.fields.UUID(allow_none=True, required=True)


class PickingRefSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    status = ma.fields.String(required=True)


class ShipmentRefSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    tracking_code = ma.fields.String(required=True)
    status = ma.fields.String(required=True)


class OrderSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    request_id = ma.fields.UUID(required=True)
    request_number = _attr("request.number")
    customer_id = ma.fields.UUID(required=True)
    customer_name = _attr("customer.business_name")
    order_type = ma.fields.String(required=True)
    warehouse_id = ma.fields.UUID(required=True)
    warehouse_code = _attr("warehouse.code")
    priority = ma.fields.String(required=True)
    required_date = ma.fields.Date(allow_none=True, required=True)
    destination = ma.fields.Function(_destination, required=True, allow_none=True)
    status = ma.fields.String(required=True)
    notes = ma.fields.String(allow_none=True, required=True)
    lines = ma.fields.List(ma.fields.Nested(OrderLineSchema), required=True)
    picking_orders = ma.fields.List(
        ma.fields.Nested(PickingRefSchema), attribute="picking_refs", required=True
    )
    shipments = ma.fields.List(ma.fields.Nested(ShipmentRefSchema), required=True)
    ready_for_dispatch = ma.fields.Boolean(required=True)
    cancelled_reason = ma.fields.String(allow_none=True, required=True)


OrderPageSchema = page_schema(OrderSchema, "OrderPage")


class SkippedLineSchema(ma.Schema):
    line_id = ma.fields.UUID(required=True)
    code = ma.fields.String(required=True)
    message = ma.fields.String(required=True)


class OrderAllocationSchema(OrderSchema):
    skipped = ma.fields.List(ma.fields.Nested(SkippedLineSchema), required=True)


class OrderEventSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    event_type = ma.fields.String(required=True)
    from_status = ma.fields.String(allow_none=True, required=True)
    to_status = ma.fields.String(allow_none=True, required=True)
    actor = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    notes = ma.fields.String(allow_none=True, required=True)
    data = ma.fields.Dict(required=True)
    created_at = ma.fields.DateTime(required=True)


class OrderHistorySchema(ma.Schema):
    items = ma.fields.List(ma.fields.Nested(OrderEventSchema), required=True)


class ReadinessCheckSchema(ma.Schema):
    code = ma.fields.String(required=True)
    ok = ma.fields.Boolean(required=True)
    message = ma.fields.String(required=True)


class DispatchReadinessSchema(ma.Schema):
    ready = ma.fields.Boolean(required=True)
    checks = ma.fields.List(ma.fields.Nested(ReadinessCheckSchema), required=True)
