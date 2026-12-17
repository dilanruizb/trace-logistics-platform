"""Inventory schemas: balances, summary, movements, operations, transfers and reservations."""

from __future__ import annotations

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
from app.modules.inventory.models import (
    MOVEMENT_TYPES,
    RESERVATION_REFERENCE_TYPE_PATTERN,
    RESERVATION_STATUSES,
    STOCK_STATUSES,
    TRANSFER_STATUSES,
)

ADJUSTABLE_STATUSES = ("AVAILABLE", "BLOCKED", "INSPECTION")
ZERO = "0.000"


def _attr(path: str) -> ma.fields.Function:
    """Read a dotted attribute path, ``None`` if any step is missing."""

    def getter(obj: Any) -> Any:
        for part in path.split("."):
            if obj is None:
                return None
            obj = getattr(obj, part)
        return obj

    return ma.fields.Function(getter, required=True, allow_none=True)


def _required_text(max_length: int = 500, min_length: int = 1) -> TrimmedString:
    return TrimmedString(required=True, validate=ma.validate.Length(min=min_length, max=max_length))


# --------------------------------------------------------------------------- balances
class BalanceListQuerySchema(PageQuerySchema):
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    location_id = ma.fields.UUID()
    product_id = ma.fields.UUID()
    lot_id = ma.fields.UUID()
    serial_id = ma.fields.UUID()
    stock_status = ma.fields.String(validate=ma.validate.OneOf(STOCK_STATUSES))
    q = TrimmedString(validate=ma.validate.Length(max=100))
    include_zero = ma.fields.Boolean(load_default=False)


def _available(balance: Any) -> str:
    if balance.stock_status != "AVAILABLE":
        return ZERO
    return str((balance.quantity - balance.reserved_quantity).quantize(Decimal("0.001")))


class BalanceSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    customer_id = ma.fields.UUID(required=True)
    customer_name = _attr("customer.business_name")
    product_id = ma.fields.UUID(required=True)
    product_sku = _attr("product.sku")
    product_name = _attr("product.name")
    unit_of_measure = _attr("product.unit_of_measure")
    warehouse_id = ma.fields.UUID(required=True)
    warehouse_code = _attr("warehouse.code")
    location_id = ma.fields.UUID(required=True)
    location_code = _attr("location.full_code")
    lot_id = ma.fields.UUID(allow_none=True, required=True)
    lot_code = _attr("lot.lot_code")
    lot_expires_on = ma.fields.Function(
        lambda b: b.lot.expires_on.isoformat() if b.lot and b.lot.expires_on else None,
        required=True,
        allow_none=True,
    )
    serial_id = ma.fields.UUID(allow_none=True, required=True)
    serial_number = _attr("serial.serial_number")
    stock_status = ma.fields.String(required=True)
    quantity = quantity_out()
    reserved_quantity = quantity_out()
    available_quantity = ma.fields.Function(_available, required=True)
    updated_at = ma.fields.DateTime(required=True)


BalancePageSchema = page_schema(BalanceSchema, "InventoryBalancePage")


class SummaryQuerySchema(PageQuerySchema):
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    product_id = ma.fields.UUID()
    q = TrimmedString(validate=ma.validate.Length(max=100))


class SummarySchema(ma.Schema):
    customer_id = ma.fields.UUID(required=True)
    customer_name = ma.fields.String(required=True)
    product_id = ma.fields.UUID(required=True)
    product_sku = ma.fields.String(required=True)
    product_name = ma.fields.String(required=True)
    unit_of_measure = ma.fields.String(required=True)
    warehouse_id = ma.fields.UUID(required=True)
    warehouse_code = ma.fields.String(required=True)
    physical_quantity = quantity_out()
    available_quantity = quantity_out()
    reserved_quantity = quantity_out()
    blocked_quantity = quantity_out()
    inspection_quantity = quantity_out()
    in_transit_quantity = quantity_out()
    outbound_in_transit_quantity = quantity_out(
        metadata={
            "description": "Despachado desde el depósito y aún no entregado ni devuelto "
            "(no forma parte de la existencia física)."
        }
    )


SummaryPageSchema = page_schema(SummarySchema, "InventorySummaryPage")


# --------------------------------------------------------------------------- movements
class MovementListQuerySchema(PageQuerySchema):
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    location_id = ma.fields.UUID()
    product_id = ma.fields.UUID()
    lot_id = ma.fields.UUID()
    serial_id = ma.fields.UUID()
    movement_type = ma.fields.String(validate=ma.validate.OneOf(MOVEMENT_TYPES))
    reference_type = TrimmedString(validate=ma.validate.Length(max=30))
    reference_id = TrimmedString(validate=ma.validate.Length(max=64))
    date_from = ma.fields.Date()
    date_to = ma.fields.Date()

    @ma.validates_schema
    def _dates(self, data: dict[str, Any], **_kwargs: Any) -> None:
        if data.get("date_from") and data.get("date_to") and data["date_to"] < data["date_from"]:
            raise ma.ValidationError("Debe ser posterior a la fecha desde.", "date_to")


class MovementSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    movement_type = ma.fields.String(required=True)
    customer_id = ma.fields.UUID(required=True)
    customer_name = _attr("customer.business_name")
    product_id = ma.fields.UUID(required=True)
    product_sku = _attr("product.sku")
    product_name = _attr("product.name")
    lot_id = ma.fields.UUID(allow_none=True, required=True)
    lot_code = _attr("lot.lot_code")
    serial_id = ma.fields.UUID(allow_none=True, required=True)
    serial_number = _attr("serial.serial_number")
    quantity = quantity_out()
    from_location_id = ma.fields.UUID(allow_none=True, required=True)
    from_location_code = _attr("from_location.full_code")
    from_status = ma.fields.String(allow_none=True, required=True)
    to_location_id = ma.fields.UUID(allow_none=True, required=True)
    to_location_code = _attr("to_location.full_code")
    to_status = ma.fields.String(allow_none=True, required=True)
    reason = ma.fields.String(allow_none=True, required=True)
    reference_type = ma.fields.String(allow_none=True, required=True)
    reference_id = ma.fields.String(allow_none=True, required=True)
    reference_number = ma.fields.String(allow_none=True, required=True)
    reverses_movement_id = ma.fields.UUID(allow_none=True, required=True)
    reversed_by_movement_id = ma.fields.UUID(allow_none=True, required=True)
    created_at = ma.fields.DateTime(required=True)
    created_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)


MovementPageSchema = page_schema(MovementSchema, "InventoryMovementPage")


class MovementReverseSchema(InputSchema):
    reason = _required_text()


# --------------------------------------------------------------------------- operations
class _BalanceKeyInput(InputSchema):
    customer_id = ma.fields.UUID(
        metadata={"description": "Usuarios internos (los externos no operan)."}
    )
    product_id = ma.fields.UUID(required=True)
    lot_id = ma.fields.UUID(allow_none=True)
    serial_id = ma.fields.UUID(allow_none=True)
    location_id = ma.fields.UUID(required=True)


class RelocationCreateSchema(_BalanceKeyInput):
    to_location_id = ma.fields.UUID(required=True)
    quantity = QuantityField(required=True)
    stock_status = ma.fields.String(
        load_default="AVAILABLE", validate=ma.validate.OneOf(STOCK_STATUSES)
    )
    reason = NullableText(validate=ma.validate.Length(max=500))


class StatusChangeCreateSchema(_BalanceKeyInput):
    quantity = QuantityField(required=True)
    from_status = ma.fields.String(required=True, validate=ma.validate.OneOf(STOCK_STATUSES))
    to_status = ma.fields.String(required=True, validate=ma.validate.OneOf(STOCK_STATUSES))
    reason = _required_text()


class IssueCreateSchema(_BalanceKeyInput):
    quantity = QuantityField(required=True)
    stock_status = ma.fields.String(
        load_default="AVAILABLE", validate=ma.validate.OneOf(STOCK_STATUSES)
    )
    reason = _required_text()


class AdjustmentCreateSchema(_BalanceKeyInput):
    stock_status = ma.fields.String(
        load_default="AVAILABLE", validate=ma.validate.OneOf(ADJUSTABLE_STATUSES)
    )
    quantity_delta = QuantityField(required=True, allow_negative=True)
    reason = _required_text(min_length=5)


# --------------------------------------------------------------------------- transfers
class TransferLineCreateSchema(InputSchema):
    product_id = ma.fields.UUID(required=True)
    lot_id = ma.fields.UUID(allow_none=True)
    serial_id = ma.fields.UUID(allow_none=True)
    from_location_id = ma.fields.UUID(required=True)
    quantity = QuantityField(required=True)


class TransferCreateSchema(InputSchema):
    customer_id = ma.fields.UUID()
    to_location_id = ma.fields.UUID(required=True)
    notes = NullableText(validate=ma.validate.Length(max=1000))
    lines = ma.fields.List(
        ma.fields.Nested(TransferLineCreateSchema),
        required=True,
        validate=ma.validate.Length(min=1, max=200),
    )


class TransferReceiveSchema(InputSchema):
    location_id = ma.fields.UUID(allow_none=True)


class TransferCancelSchema(InputSchema):
    reason = _required_text()


class TransferListQuerySchema(PageQuerySchema):
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    status = ma.fields.String(validate=ma.validate.OneOf(TRANSFER_STATUSES))


class TransferLineSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    product_id = ma.fields.UUID(required=True)
    product_sku = _attr("product.sku")
    product_name = _attr("product.name")
    lot_id = ma.fields.UUID(allow_none=True, required=True)
    lot_code = _attr("lot.lot_code")
    serial_id = ma.fields.UUID(allow_none=True, required=True)
    serial_number = _attr("serial.serial_number")
    from_location_id = ma.fields.UUID(required=True)
    from_location_code = _attr("from_location.full_code")
    quantity = quantity_out()


class TransferSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    customer_id = ma.fields.UUID(required=True)
    customer_name = _attr("customer.business_name")
    from_warehouse_id = ma.fields.UUID(required=True)
    from_warehouse_code = _attr("from_warehouse.code")
    to_warehouse_id = ma.fields.UUID(required=True)
    to_warehouse_code = _attr("to_warehouse.code")
    to_location_id = ma.fields.UUID(required=True)
    to_location_code = _attr("to_location.full_code")
    status = ma.fields.String(required=True)
    notes = ma.fields.String(allow_none=True, required=True)
    dispatched_at = ma.fields.DateTime(required=True)
    dispatched_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    received_at = ma.fields.DateTime(allow_none=True, required=True)
    received_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    lines = ma.fields.List(ma.fields.Nested(TransferLineSchema), required=True)


TransferPageSchema = page_schema(TransferSchema, "TransferPage")


# --------------------------------------------------------------------------- reservations
class ReservationCreateSchema(InputSchema):
    customer_id = ma.fields.UUID()
    product_id = ma.fields.UUID(required=True)
    warehouse_id = ma.fields.UUID(required=True)
    quantity = QuantityField(required=True)
    lot_id = ma.fields.UUID(allow_none=True)
    reference_type = TrimmedString(
        required=True,
        validate=ma.validate.Regexp(
            RESERVATION_REFERENCE_TYPE_PATTERN,
            error="De 2 a 30 letras minúsculas o guion bajo (p. ej. manual, order).",
        ),
    )
    reference_id = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=64))
    notes = NullableText(validate=ma.validate.Length(max=500))


class ReservationActionSchema(InputSchema):
    reason = NullableText(validate=ma.validate.Length(max=500))


class ReservationListQuerySchema(PageQuerySchema):
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    product_id = ma.fields.UUID()
    status = ma.fields.String(validate=ma.validate.OneOf(RESERVATION_STATUSES))
    reference_type = TrimmedString(validate=ma.validate.Length(max=30))
    reference_id = TrimmedString(validate=ma.validate.Length(max=64))


class AllocationSchema(ma.Schema):
    balance_id = ma.fields.UUID(required=True)
    location_id = ma.fields.UUID(required=True)
    location_code = _attr("location.full_code")
    lot_id = ma.fields.UUID(allow_none=True, required=True)
    lot_code = _attr("lot.lot_code")
    serial_id = ma.fields.UUID(allow_none=True, required=True)
    serial_number = _attr("serial.serial_number")
    quantity = quantity_out()


class ReservationSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    customer_id = ma.fields.UUID(required=True)
    customer_name = _attr("customer.business_name")
    product_id = ma.fields.UUID(required=True)
    product_sku = _attr("product.sku")
    product_name = _attr("product.name")
    warehouse_id = ma.fields.UUID(required=True)
    warehouse_code = _attr("warehouse.code")
    lot_id = ma.fields.UUID(allow_none=True, required=True)
    lot_code = _attr("lot.lot_code")
    quantity = quantity_out()
    status = ma.fields.String(required=True)
    reference_type = ma.fields.String(required=True)
    reference_id = ma.fields.String(required=True)
    order_id = ma.fields.Function(
        lambda r: getattr(r, "order_id", None), allow_none=True, required=True
    )
    order_number = ma.fields.Function(
        lambda r: getattr(r, "order_number", None), allow_none=True, required=True
    )
    notes = ma.fields.String(allow_none=True, required=True)
    allocations = ma.fields.List(ma.fields.Nested(AllocationSchema), required=True)
    released_at = ma.fields.DateTime(allow_none=True, required=True)
    consumed_at = ma.fields.DateTime(allow_none=True, required=True)


ReservationPageSchema = page_schema(ReservationSchema, "ReservationPage")
