"""Shipment, package, tracking and dispatch schemas (Etapa 6)."""

from __future__ import annotations

from decimal import Decimal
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
from app.modules.orders.schemas import DestinationOutSchema, DestinationSchema
from app.modules.products.schemas import PositiveDecimal
from app.modules.shipments.models import (
    DISPATCH_DOCUMENT_TYPES,
    DISPATCH_STATUSES,
    PACKAGE_TYPES,
    SHIPMENT_STATUSES,
)

WEIGHT = Decimal("0.001")
MAX_PACKAGE_ITEMS = 200
MAX_DISPATCH_SHIPMENTS = 200


def fmt_quantity(value: Decimal | None) -> str:
    return str((value or Decimal(0)).quantize(Decimal("0.001")))


def _weight(value: Decimal | None) -> str:
    return str((value or Decimal(0)).quantize(WEIGHT))


class _DateRangeMixin:
    date_from = ma.fields.Date()
    date_to = ma.fields.Date()

    @ma.validates_schema
    def _dates(self, data: dict[str, Any], **_kwargs: Any) -> None:
        if data.get("date_from") and data.get("date_to") and data["date_to"] < data["date_from"]:
            raise ma.ValidationError("Debe ser posterior a la fecha desde.", "date_to")


def _masked(obj: Any) -> bool:
    """True when the viewer is an external (customer / carrier) user: no internal audit names."""
    return bool(getattr(obj, "view_masked", False))


# --------------------------------------------------------------------------- shipments (input)
class ShipmentCreateSchema(InputSchema):
    carrier_id = ma.fields.UUID(required=True)
    carrier_service_id = ma.fields.UUID(required=True)
    destination = ma.fields.Nested(DestinationSchema, allow_none=True, load_default=None)
    notes = NullableText(validate=ma.validate.Length(max=1000))


class ShipmentUpdateSchema(InputSchema):
    carrier_id = ma.fields.UUID()
    carrier_service_id = ma.fields.UUID()
    destination = ma.fields.Nested(DestinationSchema, allow_none=True)
    external_reference = NullableText(validate=ma.validate.Length(max=100))
    notes = NullableText(validate=ma.validate.Length(max=1000))

    @ma.validates_schema
    def _not_empty(self, data: dict[str, Any], **_kwargs: Any) -> None:
        if not data:
            raise ma.ValidationError("Indique al menos un campo.")


class ShipmentListQuerySchema(_DateRangeMixin, PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    customer_id = ma.fields.UUID()
    warehouse_id = ma.fields.UUID()
    order_id = ma.fields.UUID()
    carrier_id = ma.fields.UUID()
    status = ma.fields.String(validate=ma.validate.OneOf(SHIPMENT_STATUSES))
    dispatch_id = ma.fields.UUID()
    delivery_state = ma.fields.String(
        validate=ma.validate.OneOf(["pending"]),
        metadata={
            "description": "`pending`: en reparto o con entrega fallida/parcial y pendiente."
        },
    )


class ShipmentReasonSchema(InputSchema):
    reason = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=500))


class ShipmentReturnSchema(InputSchema):
    location_id = ma.fields.UUID(required=True)
    reason = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=500))
    notes = NullableText(validate=ma.validate.Length(max=1000))


# --------------------------------------------------------------------------- packages (input)
class PackageItemInputSchema(InputSchema):
    order_line_id = ma.fields.UUID(required=True)
    lot_id = ma.fields.UUID(allow_none=True, load_default=None)
    serial_id = ma.fields.UUID(allow_none=True, load_default=None)
    quantity = QuantityField(required=True)


def _items_field(required: bool) -> ma.fields.List:
    return ma.fields.List(
        ma.fields.Nested(PackageItemInputSchema),
        required=required,
        validate=ma.validate.Length(
            min=1, max=MAX_PACKAGE_ITEMS, error=f"Entre 1 y {MAX_PACKAGE_ITEMS} ítems."
        ),
    )


class PackageCreateSchema(InputSchema):
    package_type = ma.fields.String(required=True, validate=ma.validate.OneOf(PACKAGE_TYPES))
    weight_kg = PositiveDecimal(places=3, max_digits=10, required=True, allow_none=False)
    length_cm = PositiveDecimal(places=2, max_digits=8)
    width_cm = PositiveDecimal(places=2, max_digits=8)
    height_cm = PositiveDecimal(places=2, max_digits=8)
    label = NullableText(validate=ma.validate.Length(max=100))
    items = _items_field(required=True)


class PackageUpdateSchema(InputSchema):
    package_type = ma.fields.String(validate=ma.validate.OneOf(PACKAGE_TYPES))
    weight_kg = PositiveDecimal(places=3, max_digits=10, allow_none=False)
    length_cm = PositiveDecimal(places=2, max_digits=8)
    width_cm = PositiveDecimal(places=2, max_digits=8)
    height_cm = PositiveDecimal(places=2, max_digits=8)
    label = NullableText(validate=ma.validate.Length(max=100))
    items = _items_field(required=False)


# --------------------------------------------------------------------------- packages (output)
class PackageItemSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    order_line_id = ma.fields.UUID(required=True)
    product_id = ma.fields.UUID(required=True)
    product_sku = ma.fields.Function(lambda item: item.product.sku, required=True)
    product_name = ma.fields.Function(lambda item: item.product.name, required=True)
    lot_id = ma.fields.UUID(allow_none=True, required=True)
    lot_code = ma.fields.Function(
        lambda item: item.lot.lot_code if item.lot is not None else None, allow_none=True
    )
    serial_id = ma.fields.UUID(allow_none=True, required=True)
    serial_number = ma.fields.Function(
        lambda item: item.serial.serial_number if item.serial is not None else None,
        allow_none=True,
    )
    quantity = ma.fields.Decimal(places=3, as_string=True, required=True)


class PackageSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    shipment_id = ma.fields.UUID(required=True)
    package_type = ma.fields.String(required=True)
    weight_kg = ma.fields.Function(lambda p: _weight(p.weight_kg), required=True)
    length_cm = ma.fields.Decimal(as_string=True, allow_none=True, required=True)
    width_cm = ma.fields.Decimal(as_string=True, allow_none=True, required=True)
    height_cm = ma.fields.Decimal(as_string=True, allow_none=True, required=True)
    volume_m3 = ma.fields.Decimal(as_string=True, allow_none=True, required=True)
    label = ma.fields.String(allow_none=True, required=True)
    items = ma.fields.List(ma.fields.Nested(PackageItemSchema), required=True)


class ItemSummarySchema(ma.Schema):
    order_line_id = ma.fields.UUID(required=True)
    product_id = ma.fields.UUID(required=True)
    product_sku = ma.fields.String(required=True)
    product_name = ma.fields.String(required=True)
    quantity = ma.fields.Decimal(places=3, as_string=True, required=True)


# --------------------------------------------------------------------------- shipments (output)
def _hidden(obj: Any, value: Any) -> Any:
    return None if _masked(obj) else value


def _audit_user(attr: str) -> ma.fields.Function:
    def getter(obj: Any) -> Any:
        user = getattr(obj, attr)
        if user is None or _masked(obj):
            return None
        return UserRefSchema().dump(user)

    return ma.fields.Function(getter, required=True, allow_none=True)


class ShipmentSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    tracking_code = ma.fields.String(required=True)
    external_reference = ma.fields.String(allow_none=True, required=True)
    order_id = ma.fields.UUID(required=True)
    order_number = ma.fields.Function(lambda s: s.order_number, required=True)
    customer_id = ma.fields.UUID(required=True)
    customer_name = ma.fields.Function(lambda s: s.customer.business_name, required=True)
    warehouse_id = ma.fields.UUID(required=True)
    warehouse_code = ma.fields.Function(lambda s: s.warehouse.code, required=True)
    carrier_id = ma.fields.UUID(allow_none=True, required=True)
    carrier_name = ma.fields.Function(
        lambda s: s.carrier.name if s.carrier is not None else None, allow_none=True, required=True
    )
    carrier_service_id = ma.fields.UUID(allow_none=True, required=True)
    carrier_service_name = ma.fields.Function(
        lambda s: s.carrier_service.name if s.carrier_service is not None else None,
        allow_none=True,
        required=True,
    )
    status = ma.fields.String(required=True)
    destination = ma.fields.Function(
        lambda s: DestinationOutSchema().dump(s.destination) if s.destination else None,
        allow_none=True,
        required=True,
    )
    dispatch_id = ma.fields.Function(
        lambda s: _hidden(s, str(s.dispatch_id) if s.dispatch_id else None),
        allow_none=True,
        required=True,
    )
    dispatch_number = ma.fields.Function(
        lambda s: _hidden(s, s.dispatch.number if s.dispatch is not None else None),
        allow_none=True,
        required=True,
    )
    dispatched_at = ma.fields.DateTime(allow_none=True, required=True)
    total_weight_kg = ma.fields.Function(lambda s: _weight(s.total_weight_kg), required=True)
    packages_count = ma.fields.Integer(required=True)
    notes = ma.fields.Function(lambda s: _hidden(s, s.notes), allow_none=True, required=True)
    cancelled_reason = ma.fields.String(allow_none=True, required=True)
    packages = ma.fields.List(ma.fields.Nested(PackageSchema), required=True)
    items_summary = ma.fields.List(ma.fields.Nested(ItemSummarySchema), required=True)
    tracking_url = ma.fields.String(allow_none=True, required=True)
    # Etapa 7: pending_quantity is 0 for shipments not on the road (pending, ready, cancelled...).
    delivered_quantity = ma.fields.Function(
        lambda s: fmt_quantity(s.delivered_quantity_total), required=True
    )
    pending_quantity = ma.fields.Function(
        lambda s: fmt_quantity(s.pending_quantity_total), required=True
    )
    delivery_attempts_count = ma.fields.Function(
        lambda s: s.delivery_attempts_count_total, required=True
    )
    scheduled_for = ma.fields.Function(
        lambda s: s.scheduled_for_date.isoformat() if s.scheduled_for_date else None,
        allow_none=True,
        required=True,
    )
    created_at = ma.fields.DateTime(required=True)
    updated_at = ma.fields.DateTime(required=True)
    created_by = _audit_user("created_by")
    updated_by = _audit_user("updated_by")


ShipmentPageSchema = page_schema(ShipmentSchema, "ShipmentPage")


# --------------------------------------------------------------------------- tracking
class TrackingEventCreateSchema(InputSchema):
    status = ma.fields.String(
        required=True,
        allow_none=True,
        validate=ma.validate.OneOf(["IN_TRANSIT", "OUT_FOR_DELIVERY"]),
        metadata={"description": "null = nota sin cambio de estado."},
    )
    occurred_at = ma.fields.AwareDateTime(allow_none=True, load_default=None)
    location_text = NullableText(validate=ma.validate.Length(max=200))
    notes = NullableText(validate=ma.validate.Length(max=1000))


class TrackingEventSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    shipment_id = ma.fields.UUID(required=True)
    status = ma.fields.String(required=True)
    event_type = ma.fields.String(required=True)
    occurred_at = ma.fields.DateTime(required=True)
    location_text = ma.fields.String(allow_none=True, required=True)
    notes = ma.fields.String(allow_none=True, required=True)
    source = ma.fields.String(required=True)
    recorded_by = _audit_user("recorded_by")
    external_event_id = ma.fields.String(allow_none=True, required=True)
    created_at = ma.fields.DateTime(required=True)


class TrackingSchema(ma.Schema):
    items = ma.fields.List(ma.fields.Nested(TrackingEventSchema), required=True)


# --------------------------------------------------------------------------- dispatches (input)
class DispatchCreateSchema(InputSchema):
    warehouse_id = ma.fields.UUID(required=True)
    carrier_id = ma.fields.UUID(required=True)
    scheduled_at = ma.fields.AwareDateTime(allow_none=True, load_default=None)
    vehicle_plate = NullableText(validate=ma.validate.Length(max=20))
    driver_name = NullableText(validate=ma.validate.Length(max=120))
    notes = NullableText(validate=ma.validate.Length(max=1000))
    shipment_ids = ma.fields.List(
        ma.fields.UUID(),
        load_default=list,
        validate=ma.validate.Length(max=MAX_DISPATCH_SHIPMENTS),
    )


class DispatchShipmentsSchema(InputSchema):
    shipment_ids = ma.fields.List(
        ma.fields.UUID(),
        required=True,
        validate=ma.validate.Length(min=1, max=MAX_DISPATCH_SHIPMENTS),
    )


class DispatchConfirmSchema(InputSchema):
    dispatched_at = ma.fields.AwareDateTime(allow_none=True, load_default=None)
    notes = NullableText(validate=ma.validate.Length(max=1000))


class DispatchListQuerySchema(_DateRangeMixin, PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    warehouse_id = ma.fields.UUID()
    carrier_id = ma.fields.UUID()
    status = ma.fields.String(validate=ma.validate.OneOf(DISPATCH_STATUSES))


class DocumentFormSchema(InputSchema):
    document_type = ma.fields.String(
        required=True, validate=ma.validate.OneOf(DISPATCH_DOCUMENT_TYPES)
    )
    description = NullableText(validate=ma.validate.Length(max=500))


class DocumentFileSchema(InputSchema):
    file = ma.fields.Raw(required=True, metadata={"type": "string", "format": "binary"})


# --------------------------------------------------------------------------- dispatches (output)
class DispatchShipmentRefSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    tracking_code = ma.fields.String(required=True)
    order_number = ma.fields.Function(lambda s: s.order_number, required=True)
    customer_name = ma.fields.Function(lambda s: s.customer.business_name, required=True)
    status = ma.fields.String(required=True)
    packages_count = ma.fields.Integer(required=True)
    total_weight_kg = ma.fields.Function(lambda s: _weight(s.total_weight_kg), required=True)


class DocumentSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    document_type = ma.fields.String(required=True)
    file_name = ma.fields.String(required=True)
    content_type = ma.fields.String(required=True)
    size_bytes = ma.fields.Integer(required=True)
    description = ma.fields.String(allow_none=True, required=True)
    uploaded_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    uploaded_at = ma.fields.DateTime(required=True)


class DispatchSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    warehouse_id = ma.fields.UUID(required=True)
    warehouse_code = ma.fields.Function(lambda d: d.warehouse.code, required=True)
    carrier_id = ma.fields.UUID(required=True)
    carrier_name = ma.fields.Function(lambda d: d.carrier.name, required=True)
    scheduled_at = ma.fields.DateTime(allow_none=True, required=True)
    status = ma.fields.String(required=True)
    dispatched_at = ma.fields.DateTime(allow_none=True, required=True)
    responsible = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    vehicle_plate = ma.fields.String(allow_none=True, required=True)
    driver_name = ma.fields.String(allow_none=True, required=True)
    notes = ma.fields.String(allow_none=True, required=True)
    cancelled_reason = ma.fields.String(allow_none=True, required=True)
    shipments = ma.fields.List(
        ma.fields.Nested(DispatchShipmentRefSchema), attribute="view_shipments", required=True
    )
    total_packages = ma.fields.Integer(required=True)
    total_weight_kg = ma.fields.Function(lambda d: _weight(d.total_weight), required=True)
    documents = ma.fields.List(ma.fields.Nested(DocumentSchema), required=True)
    created_at = ma.fields.DateTime(required=True)
    updated_at = ma.fields.DateTime(required=True)
    created_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)
    updated_by = ma.fields.Nested(UserRefSchema, allow_none=True, required=True)


DispatchPageSchema = page_schema(DispatchSchema, "DispatchPage")


class ManifestItemSchema(ma.Schema):
    product_sku = ma.fields.String(required=True)
    product_name = ma.fields.String(required=True)
    lot_code = ma.fields.String(allow_none=True, required=True)
    serial_number = ma.fields.String(allow_none=True, required=True)
    quantity = ma.fields.Decimal(places=3, as_string=True, required=True)


class ManifestPackageSchema(ma.Schema):
    number = ma.fields.String(required=True)
    package_type = ma.fields.String(required=True)
    weight_kg = ma.fields.String(required=True)
    items = ma.fields.List(ma.fields.Nested(ManifestItemSchema), required=True)


class ManifestShipmentSchema(ma.Schema):
    number = ma.fields.String(required=True)
    tracking_code = ma.fields.String(required=True)
    order_number = ma.fields.String(required=True)
    customer_name = ma.fields.String(required=True)
    destination = ma.fields.Nested(DestinationOutSchema, allow_none=True, required=True)
    packages = ma.fields.List(ma.fields.Nested(ManifestPackageSchema), required=True)
    total_weight_kg = ma.fields.String(required=True)


class ManifestDispatchSchema(ma.Schema):
    number = ma.fields.String(required=True)
    warehouse_code = ma.fields.String(required=True)
    scheduled_at = ma.fields.DateTime(allow_none=True, required=True)
    dispatched_at = ma.fields.DateTime(allow_none=True, required=True)
    vehicle_plate = ma.fields.String(allow_none=True, required=True)
    driver_name = ma.fields.String(allow_none=True, required=True)


class ManifestCarrierSchema(ma.Schema):
    code = ma.fields.String(required=True)
    name = ma.fields.String(required=True)


class ManifestSchema(ma.Schema):
    dispatch = ma.fields.Nested(ManifestDispatchSchema, required=True)
    carrier = ma.fields.Nested(ManifestCarrierSchema, required=True)
    shipments = ma.fields.List(ma.fields.Nested(ManifestShipmentSchema), required=True)
    total_packages = ma.fields.Integer(required=True)
    total_weight_kg = ma.fields.String(required=True)


# --------------------------------------------------------------------------- webhook
class WebhookRejectedSchema(ma.Schema):
    external_event_id = ma.fields.String(allow_none=True, required=True)
    code = ma.fields.String(required=True)
    message = ma.fields.String(required=True)


class WebhookResultSchema(ma.Schema):
    accepted = ma.fields.List(ma.fields.String(), required=True)
    rejected = ma.fields.List(ma.fields.Nested(WebhookRejectedSchema), required=True)
