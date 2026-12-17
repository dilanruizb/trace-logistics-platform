"""Delivery attempt, evidence and reschedule schemas (Etapa 7)."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import marshmallow as ma

from app.core.schemas import InputSchema, NullableText, QuantityField, TrimmedString, UserRefSchema
from app.modules.deliveries.models import (
    ATTEMPT_RESULTS,
    EVIDENCE_TYPES,
    FAILURE_REASONS,
    LOCATION_SOURCE_DECLARED,
)

MAX_ATTEMPT_ITEMS = 500
MAX_EVIDENCES_PER_ATTEMPT = 5
COORDINATE_STEP = Decimal("0.000001")


class Coordinate(ma.fields.Decimal):
    """Declared latitude / longitude: number or string, rounded to 6 decimals, range checked."""

    def __init__(self, *, limit: int, **kwargs: Any) -> None:
        kwargs.setdefault("allow_none", True)
        kwargs.setdefault("load_default", None)
        super().__init__(
            as_string=True,
            validate=ma.validate.Range(min=-limit, max=limit, error=f"Entre -{limit} y {limit}."),
            **kwargs,
        )

    def _deserialize(self, value: Any, attr: str | None, data: Any, **kwargs: Any) -> Decimal:
        if isinstance(value, bool):
            raise self.make_error("invalid")
        number = super()._deserialize(value, attr, data, **kwargs)
        if not number.is_finite():
            raise self.make_error("special")
        return number.quantize(COORDINATE_STEP, rounding=ROUND_HALF_UP)


class _DeclaredLocationMixin:
    declared_latitude = Coordinate(limit=90)
    declared_longitude = Coordinate(limit=180)

    @ma.validates_schema
    def _coordinates_pair(self, data: dict[str, Any], **_kwargs: Any) -> None:
        if (data.get("declared_latitude") is None) != (data.get("declared_longitude") is None):
            raise ma.ValidationError(
                "Indique latitud y longitud juntas.",
                "declared_longitude"
                if data.get("declared_longitude") is None
                else "declared_latitude",
            )


# --------------------------------------------------------------------------- attempt (input)
class AttemptItemInputSchema(InputSchema):
    shipment_item_id = ma.fields.UUID(required=True)
    delivered_quantity = QuantityField(required=True)


class AttemptEvidenceInputSchema(_DeclaredLocationMixin, InputSchema):
    field = TrimmedString(required=True, validate=ma.validate.Regexp(r"^file\d{1,3}$"))
    evidence_type = ma.fields.String(required=True, validate=ma.validate.OneOf(EVIDENCE_TYPES))
    description = NullableText(validate=ma.validate.Length(max=500))
    captured_at = ma.fields.AwareDateTime(allow_none=True, load_default=None)


class AttemptDataSchema(_DeclaredLocationMixin, InputSchema):
    """The ``data`` JSON of ``POST /shipments/{id}/delivery-attempts`` (multipart)."""

    result = ma.fields.String(required=True, validate=ma.validate.OneOf(ATTEMPT_RESULTS))
    attempted_at = ma.fields.AwareDateTime(allow_none=True, load_default=None)
    receiver_name = NullableText(validate=ma.validate.Length(max=200))
    receiver_document = NullableText(validate=ma.validate.Length(max=50))
    receiver_relationship = NullableText(validate=ma.validate.Length(max=100))
    failure_reason = ma.fields.String(
        allow_none=True, load_default=None, validate=ma.validate.OneOf(FAILURE_REASONS)
    )
    notes = NullableText(validate=ma.validate.Length(max=1000))
    declared_location_text = NullableText(validate=ma.validate.Length(max=300))
    items = ma.fields.List(
        ma.fields.Nested(AttemptItemInputSchema),
        allow_none=True,
        load_default=None,
        validate=ma.validate.Length(max=MAX_ATTEMPT_ITEMS),
    )
    evidences = ma.fields.List(
        ma.fields.Nested(AttemptEvidenceInputSchema),
        load_default=list,
        validate=ma.validate.Length(max=MAX_EVIDENCES_PER_ATTEMPT),
    )

    @ma.validates_schema
    def _result_rules(self, data: dict[str, Any], **_kwargs: Any) -> None:
        result = data.get("result")
        errors: dict[str, list[str]] = {}
        if result in ("DELIVERED", "PARTIAL") and not data.get("receiver_name"):
            errors["receiver_name"] = ["El nombre de quien recibe es obligatorio."]
        if result in ("PARTIAL", "FAILED") and not data.get("failure_reason"):
            errors["failure_reason"] = ["El motivo es obligatorio."]
        if result == "DELIVERED" and data.get("failure_reason"):
            errors["failure_reason"] = ["Una entrega completa no lleva motivo de falla."]
        if result == "PARTIAL" and not data.get("items"):
            errors["items"] = ["Una entrega parcial debe indicar las cantidades entregadas."]
        if result == "FAILED" and data.get("items"):
            errors["items"] = ["Un intento fallido no entrega ítems."]
        if errors:
            raise ma.ValidationError(errors)

    @ma.validates_schema
    def _unique_references(self, data: dict[str, Any], **_kwargs: Any) -> None:
        fields = [evidence["field"] for evidence in data.get("evidences") or []]
        if len(fields) != len(set(fields)):
            raise ma.ValidationError("Un archivo no puede usarse en dos evidencias.", "evidences")


class DeliveryEvidenceFormSchema(_DeclaredLocationMixin, InputSchema):
    """Form fields of ``POST /delivery-attempts/{id}/evidences`` (multipart, file in ``file``)."""

    evidence_type = ma.fields.String(required=True, validate=ma.validate.OneOf(EVIDENCE_TYPES))
    description = NullableText(validate=ma.validate.Length(max=500))
    captured_at = ma.fields.AwareDateTime(allow_none=True, load_default=None)


class DeliveryEvidenceFileSchema(InputSchema):
    file = ma.fields.Raw(required=True, metadata={"type": "string", "format": "binary"})


class DeliveryEvidenceVoidSchema(InputSchema):
    reason = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=500))


class RescheduleSchema(InputSchema):
    scheduled_for = ma.fields.Date(required=True)
    reason = NullableText(validate=ma.validate.Length(max=500))

    @ma.validates("scheduled_for")
    def _not_far_future(self, value: date, **_kwargs: Any) -> None:
        if value.year > 2100:
            raise ma.ValidationError("La fecha no es válida.")


# --------------------------------------------------------------------------- output
def _masked(obj: Any) -> bool:
    """True for customer users: no notes, no audit names."""
    return bool(getattr(obj, "view_masked", False))


def _declared_location(obj: Any) -> dict[str, Any]:
    latitude, longitude = obj.declared_latitude, obj.declared_longitude
    return {
        "latitude": None if latitude is None else str(latitude),
        "longitude": None if longitude is None else str(longitude),
        "text": getattr(obj, "declared_location_text", None),
        "source": LOCATION_SOURCE_DECLARED,
    }


class DeclaredLocationSchema(ma.Schema):
    latitude = ma.fields.String(allow_none=True, required=True)
    longitude = ma.fields.String(allow_none=True, required=True)
    text = ma.fields.String(allow_none=True, required=True)
    source = ma.fields.String(required=True)


def _user_out(attr: str) -> ma.fields.Function:
    def getter(obj: Any) -> Any:
        user = getattr(obj, attr, None)
        if user is None or _masked(obj):
            return None
        return UserRefSchema().dump(user)

    return ma.fields.Function(getter, allow_none=True, required=True)


class DeliveryEvidenceSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    evidence_type = ma.fields.String(required=True)
    file_name = ma.fields.String(required=True)
    content_type = ma.fields.String(required=True)
    size_bytes = ma.fields.Integer(required=True)
    sha256 = ma.fields.String(required=True)
    description = ma.fields.String(allow_none=True, required=True)
    captured_at = ma.fields.DateTime(required=True)
    declared_location = ma.fields.Function(
        lambda e: DeclaredLocationSchema().dump(_declared_location(e)), required=True
    )
    uploaded_by = _user_out("uploaded_by")
    uploaded_at = ma.fields.DateTime(required=True)
    voided = ma.fields.Function(lambda e: e.voided_at is not None, required=True)
    voided_at = ma.fields.DateTime(allow_none=True, required=True)
    void_reason = ma.fields.Function(
        lambda e: None if getattr(e, "view_hide_void_reason", False) else e.void_reason,
        allow_none=True,
        required=True,
    )


class AttemptItemSchema(ma.Schema):
    shipment_item_id = ma.fields.UUID(required=True)
    product_sku = ma.fields.Function(lambda i: i.shipment_item.product.sku, required=True)
    product_name = ma.fields.Function(lambda i: i.shipment_item.product.name, required=True)
    delivered_quantity = ma.fields.Decimal(places=3, as_string=True, required=True)


class ShipmentRefSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)


class DeliveryAttemptSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    attempt_number = ma.fields.Integer(required=True)
    shipment = ma.fields.Function(
        lambda a: {"id": str(a.shipment_id), "number": a.shipment_number}, required=True
    )
    result = ma.fields.String(required=True)
    attempted_at = ma.fields.DateTime(required=True)
    receiver_name = ma.fields.String(allow_none=True, required=True)
    receiver_document = ma.fields.String(allow_none=True, required=True)
    receiver_relationship = ma.fields.String(allow_none=True, required=True)
    failure_reason = ma.fields.String(allow_none=True, required=True)
    notes = ma.fields.Function(
        lambda a: None if _masked(a) else a.notes, allow_none=True, required=True
    )
    delivery_address = ma.fields.Function(
        lambda a: a.delivery_address or None, allow_none=True, required=True
    )
    declared_location = ma.fields.Function(
        lambda a: DeclaredLocationSchema().dump(_declared_location(a)), required=True
    )
    recorded_by = _user_out("recorded_by")
    recorded_by_carrier_user = ma.fields.Boolean(required=True)
    items = ma.fields.List(ma.fields.Nested(AttemptItemSchema), required=True)
    evidences = ma.fields.List(ma.fields.Nested(DeliveryEvidenceSchema), required=True)
    created_at = ma.fields.DateTime(required=True)


class DeliveryAttemptsSchema(ma.Schema):
    items = ma.fields.List(ma.fields.Nested(DeliveryAttemptSchema), required=True)


class DeliveryItemSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    package_number = ma.fields.Function(lambda i: i.package.number, required=True)
    product_sku = ma.fields.Function(lambda i: i.product.sku, required=True)
    product_name = ma.fields.Function(lambda i: i.product.name, required=True)
    lot_code = ma.fields.Function(
        lambda i: i.lot.lot_code if i.lot is not None else None, allow_none=True, required=True
    )
    serial_number = ma.fields.Function(
        lambda i: i.serial.serial_number if i.serial is not None else None,
        allow_none=True,
        required=True,
    )
    quantity = ma.fields.Decimal(places=3, as_string=True, required=True)
    delivered_quantity = ma.fields.Decimal(places=3, as_string=True, required=True)
    returned_quantity = ma.fields.Decimal(places=3, as_string=True, required=True)
    pending_quantity = ma.fields.Function(
        lambda i: str(
            max(i.quantity - i.delivered_quantity - i.returned_quantity, Decimal(0)).quantize(
                Decimal("0.001")
            )
        ),
        required=True,
    )


class DeliveryShipmentSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    number = ma.fields.String(required=True)
    tracking_code = ma.fields.String(required=True)
    status = ma.fields.String(required=True)


class DeliverySchema(ma.Schema):
    """``GET /shipments/{id}/delivery`` (also the answer of the reschedule)."""

    shipment = ma.fields.Nested(DeliveryShipmentSchema, required=True)
    items = ma.fields.List(ma.fields.Nested(DeliveryItemSchema), required=True)
    attempts_used = ma.fields.Integer(required=True)
    max_attempts = ma.fields.Integer(required=True)
    can_record = ma.fields.Boolean(required=True)
    can_reschedule = ma.fields.Boolean(required=True)
    scheduled_for = ma.fields.Function(
        lambda d: d["scheduled_for"].isoformat() if d["scheduled_for"] else None,
        allow_none=True,
        required=True,
    )
    attempts = ma.fields.List(ma.fields.Nested(DeliveryAttemptSchema), required=True)
