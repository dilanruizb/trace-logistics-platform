"""Receipt orders, receipts, evidences and discrepancies schemas (Etapa 4)."""

from __future__ import annotations

from datetime import UTC
from decimal import Decimal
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
from app.modules.receipts.models import (
    DISCREPANCY_RESOLUTIONS,
    DISCREPANCY_STATUSES,
    DISCREPANCY_TYPES,
    RECEIPT_ORDER_STATUSES,
)

QUANTUM = Decimal("0.001")
CODE = ma.validate.Regexp(r"^[!-~]+$", error="Sin espacios ni caracteres especiales.")


def _attr(path: str) -> ma.fields.Function:
    def getter(obj: Any) -> Any:
        for part in path.split("."):
            if obj is None:
                return None
            obj = getattr(obj, part)
        return obj

    return ma.fields.Function(getter, required=True, allow_none=True)


# --------------------------------------------------------------------------- receipt orders
class ReceiptOrderLineCreateSchema(InputSchema):
    product_id = ma.fields.UUID(required=True)
    expected_quantity = QuantityField(required=True)
    notes = NullableText(validate=ma.validate.Length(max=500))


class _OrderHeader(InputSchema):
    supplier_reference = NullableText(validate=ma.validate.Length(max=100))
    expected_date = ma.fields.Date(allow_none=True)
    notes = NullableText(validate=ma.validate.Length(max=1000))


class ReceiptOrderCreateSchema(_OrderHeader):
    customer_id = ma.fields.UUID(
        metadata={"description": "Obligatorio para internos; los externos quedan forzados."}
    )
    warehouse_id = ma.fields.UUID(required=True)
    supplier_name = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=200))
    lines = ma.fields.List(
        ma.fields.Nested(ReceiptOrderLineCreateSchema),
        required=True,
        validate=ma.validate.Length(min=1, max=200),
    )


class ReceiptOrderUpdateSchema(_OrderHeader):
    supplier_name = TrimmedString(validate=ma.validate.Length(min=1, max=200))


class ReceiptOrderCloseSchema(InputSchema):
    reason = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=500))


class ReceiptOrderListQuerySchema(PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    status = ma.fields.String(validate=ma.validate.OneOf(RECEIPT_ORDER_STATUSES))


def _received(line: Any) -> str:
    total = line.accepted_quantity + line.damaged_quantity + line.overage_quantity
    return str(total.quantize(QUANTUM))


def _pending(line: Any) -> str:
    pending = line.expected_quantity - line.accepted_quantity - line.damaged_quantity
    return str(max(pending, Decimal(0)).quantize(QUANTUM))


class ReceiptOrderLineSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    product_id = ma.fields.UUID(required=True)
    product_sku = _attr("product.sku")
    product_name = _attr("product.name")
    tracking_type = _attr("product.tracking_type")
    expected_quantity = quantity_out()
    received_quantity = ma.fields.Function(_received, required=True)
    accepted_quantity = quantity_out()
    damaged_quantity = quantity_out()
    overage_quantity = quantity_out()
    pending_quantity = ma.fields.Function(_pending, required=True)
    notes = ma.fields.String(allow_none=True, required=True)


class ReceiptOrderSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    customer_id = ma.fields.UUID(required=True)
    customer_name = _attr("customer.business_name")
    warehouse_id = ma.fields.UUID(required=True)
    warehouse_code = _attr("warehouse.code")
    supplier_name = ma.fields.String(required=True)
    supplier_reference = ma.fields.String(allow_none=True, required=True)
    expected_date = ma.fields.Date(allow_none=True, required=True)
    status = ma.fields.String(required=True)
    notes = ma.fields.String(allow_none=True, required=True)
    lines = ma.fields.List(ma.fields.Nested(ReceiptOrderLineSchema), required=True)
    receipts_count = ma.fields.Integer(required=True)
    open_discrepancies_count = ma.fields.Integer(required=True)


ReceiptOrderPageSchema = page_schema(ReceiptOrderSchema, "ReceiptOrderPage")


# --------------------------------------------------------------------------- discrepancies
class DiscrepancySchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    receipt_order_id = ma.fields.UUID(required=True)
    receipt_order_number = _attr("receipt_order.number")
    receipt_id = ma.fields.UUID(allow_none=True, required=True)
    receipt_number = _attr("receipt.number")
    customer_id = ma.fields.UUID(required=True)
    customer_name = _attr("customer.business_name")
    warehouse_id = ma.fields.UUID(required=True)
    product_id = ma.fields.UUID(required=True)
    product_sku = _attr("product.sku")
    product_name = _attr("product.name")
    lot_id = ma.fields.UUID(allow_none=True, required=True)
    lot_code = _attr("lot.lot_code")
    serial_id = ma.fields.UUID(allow_none=True, required=True)
    serial_number = _attr("serial.serial_number")
    discrepancy_type = ma.fields.String(required=True)
    quantity = quantity_out()
    held_status = ma.fields.String(allow_none=True, required=True)
    location_id = ma.fields.UUID(allow_none=True, required=True)
    location_code = _attr("location.full_code")
    status = ma.fields.String(required=True)
    resolution = ma.fields.String(allow_none=True, required=True)
    resolution_notes = ma.fields.String(allow_none=True, required=True)
    resolved_at = ma.fields.DateTime(allow_none=True, required=True)
    resolved_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    created_at = ma.fields.DateTime(required=True)


DiscrepancyPageSchema = page_schema(DiscrepancySchema, "DiscrepancyPage")


class DiscrepancyListQuerySchema(PageQuerySchema):
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    receipt_order_id = ma.fields.UUID()
    status = ma.fields.String(validate=ma.validate.OneOf(DISCREPANCY_STATUSES))
    discrepancy_type = ma.fields.String(validate=ma.validate.OneOf(DISCREPANCY_TYPES))


class DiscrepancyResolveSchema(InputSchema):
    resolution = ma.fields.String(
        required=True, validate=ma.validate.OneOf(DISCREPANCY_RESOLUTIONS)
    )
    notes = TrimmedString(required=True, validate=ma.validate.Length(min=5, max=500))


# --------------------------------------------------------------------------- receipts
class ReceiptLineCreateSchema(InputSchema):
    order_line_id = ma.fields.UUID(allow_none=True)
    product_id = ma.fields.UUID(allow_none=True)
    quantity = QuantityField(required=True, allow_zero=True)
    damaged_quantity = QuantityField(allow_zero=True, load_default=Decimal("0.000"))
    lot_code = NullableText(validate=[ma.validate.Length(max=64), CODE])
    manufactured_on = ma.fields.Date(allow_none=True)
    expires_on = ma.fields.Date(allow_none=True)
    serial_numbers = ma.fields.List(
        TrimmedString(validate=[ma.validate.Length(min=1, max=128), CODE]),
        validate=ma.validate.Length(max=1000),
    )
    location_id = ma.fields.UUID(allow_none=True)
    notes = NullableText(validate=ma.validate.Length(max=500))

    @ma.validates_schema
    def _dates(self, data: dict[str, Any], **_kwargs: Any) -> None:
        made, expires = data.get("manufactured_on"), data.get("expires_on")
        if made and expires and expires < made:
            raise ma.ValidationError(
                "El vencimiento no puede ser anterior a la fabricación.", "expires_on"
            )


class ReceiptCreateSchema(InputSchema):
    location_id = ma.fields.UUID(required=True)
    received_at = ma.fields.AwareDateTime(default_timezone=UTC, allow_none=True)
    notes = NullableText(validate=ma.validate.Length(max=1000))
    lines = ma.fields.List(
        ma.fields.Nested(ReceiptLineCreateSchema),
        required=True,
        validate=ma.validate.Length(min=1, max=200),
    )


class ReceiptListQuerySchema(PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    receipt_order_id = ma.fields.UUID()


class ReceiptLineSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    order_line_id = ma.fields.UUID(allow_none=True, required=True)
    product_id = ma.fields.UUID(required=True)
    product_sku = _attr("product.sku")
    product_name = _attr("product.name")
    lot_id = ma.fields.UUID(allow_none=True, required=True)
    lot_code = _attr("lot.lot_code")
    serial_ids = ma.fields.Function(
        lambda line: [str(s.serial_id) for s in line.serials], required=True
    )
    serial_numbers = ma.fields.Function(
        lambda line: [s.serial.serial_number for s in line.serials], required=True
    )
    quantity = quantity_out()
    damaged_quantity = quantity_out()
    accepted_quantity = quantity_out()
    overage_quantity = quantity_out()
    location_id = ma.fields.UUID(required=True)
    notes = ma.fields.String(allow_none=True, required=True)


class EvidenceSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    receipt_id = ma.fields.UUID(required=True)
    file_name = ma.fields.String(required=True)
    content_type = ma.fields.String(required=True)
    size_bytes = ma.fields.Integer(required=True)
    sha256 = ma.fields.String(required=True)
    description = ma.fields.String(allow_none=True, required=True)
    uploaded_at = ma.fields.DateTime(required=True)
    uploaded_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)


class ReceiptSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    receipt_order_id = ma.fields.UUID(required=True)
    receipt_order_number = _attr("receipt_order.number")
    customer_id = ma.fields.UUID(required=True)
    customer_name = _attr("customer.business_name")
    warehouse_id = ma.fields.UUID(required=True)
    location_id = ma.fields.UUID(required=True)
    location_code = _attr("location.full_code")
    received_at = ma.fields.DateTime(required=True)
    received_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    notes = ma.fields.String(allow_none=True, required=True)
    lines = ma.fields.List(ma.fields.Nested(ReceiptLineSchema), required=True)
    evidences = ma.fields.List(ma.fields.Nested(EvidenceSchema), required=True)
    discrepancies = ma.fields.List(ma.fields.Nested(DiscrepancySchema), required=True)


ReceiptPageSchema = page_schema(ReceiptSchema, "ReceiptPage")


class EvidenceFormSchema(InputSchema):
    description = NullableText(validate=ma.validate.Length(max=500))


class EvidenceFileSchema(InputSchema):
    file = ma.fields.Raw(required=True, metadata={"type": "string", "format": "binary"})
