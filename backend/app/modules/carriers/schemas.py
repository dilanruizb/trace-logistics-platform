"""Carrier schemas (Etapa 6): carriers, services, contacts and coverage."""

from __future__ import annotations

import re
from typing import Any

import marshmallow as ma

from app.core.schemas import (
    AuditFieldsSchema,
    InputSchema,
    NullableText,
    PageQuerySchema,
    TrimmedString,
    page_schema,
)
from app.modules.carriers.models import CARRIER_CODE_PATTERN, INTEGRATION_TYPES, SERVICE_TYPES
from app.modules.products.schemas import PositiveDecimal

COUNTRY_CODE = ma.validate.Regexp(r"^[A-Z]{2}$", error="Código ISO de 2 letras mayúsculas.")
MAX_COVERAGE_ROWS = 500
_URL = re.compile(r"^https?://[^\s]+$", re.IGNORECASE)


def _tracking_url(value: str | None) -> None:
    if value is None:
        return
    if "{tracking}" not in value:
        raise ma.ValidationError("Debe contener el marcador {tracking}.")
    if not _URL.match(value):
        raise ma.ValidationError("Debe ser una URL http(s).")


def _website(value: str | None) -> None:
    if value is not None and not _URL.match(value):
        raise ma.ValidationError("Debe ser una URL http(s).")


class _CarrierFields(InputSchema):
    name = TrimmedString(validate=ma.validate.Length(min=1, max=200))
    trade_name = NullableText(validate=ma.validate.Length(max=200))
    tax_id = NullableText(validate=ma.validate.Length(max=30))
    email = NullableText(
        validate=[ma.validate.Length(max=254), ma.validate.Email(error="Email inválido.")]
    )
    phone = NullableText(validate=ma.validate.Length(max=40))
    address = NullableText(validate=ma.validate.Length(max=300))
    city = NullableText(validate=ma.validate.Length(max=120))
    province = NullableText(validate=ma.validate.Length(max=120))
    country_code = ma.fields.String(validate=COUNTRY_CODE)
    website = NullableText(validate=[ma.validate.Length(max=255), _website])
    notes = NullableText(validate=ma.validate.Length(max=1000))
    integration_type = ma.fields.String(validate=ma.validate.OneOf(INTEGRATION_TYPES))
    tracking_url_template = NullableText(validate=[ma.validate.Length(max=500), _tracking_url])


class CarrierCreateSchema(_CarrierFields):
    code = TrimmedString(
        required=True,
        validate=ma.validate.Regexp(
            CARRIER_CODE_PATTERN, error="Mayúsculas, números, guion y guion bajo (2 a 20)."
        ),
    )
    name = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=200))


class CarrierUpdateSchema(_CarrierFields):
    """``code`` is immutable: sending it is a 422 (unknown field)."""


class CarrierListQuerySchema(PageQuerySchema):
    q = TrimmedString(validate=ma.validate.Length(max=100))
    is_active = ma.fields.Boolean()
    province = TrimmedString(validate=ma.validate.Length(max=120))


class ServiceCreateSchema(InputSchema):
    code = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=20))
    name = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=120))
    service_type = ma.fields.String(
        load_default="STANDARD", validate=ma.validate.OneOf(SERVICE_TYPES)
    )
    max_weight_kg = PositiveDecimal(places=3, max_digits=10)
    max_packages = ma.fields.Integer(
        allow_none=True, strict=True, validate=ma.validate.Range(min=1, max=100000)
    )
    is_active = ma.fields.Boolean(load_default=True)


class ServiceUpdateSchema(InputSchema):
    code = TrimmedString(validate=ma.validate.Length(min=1, max=20))
    name = TrimmedString(validate=ma.validate.Length(min=1, max=120))
    service_type = ma.fields.String(validate=ma.validate.OneOf(SERVICE_TYPES))
    max_weight_kg = PositiveDecimal(places=3, max_digits=10)
    max_packages = ma.fields.Integer(
        allow_none=True, strict=True, validate=ma.validate.Range(min=1, max=100000)
    )
    is_active = ma.fields.Boolean()


class CarrierContactCreateSchema(InputSchema):
    name = TrimmedString(required=True, validate=ma.validate.Length(min=1, max=200))
    role = NullableText(validate=ma.validate.Length(max=120))
    email = NullableText(
        validate=[ma.validate.Length(max=254), ma.validate.Email(error="Email inválido.")]
    )
    phone = NullableText(validate=ma.validate.Length(max=40))
    is_primary = ma.fields.Boolean(load_default=False)


class CarrierContactUpdateSchema(InputSchema):
    name = TrimmedString(validate=ma.validate.Length(min=1, max=200))
    role = NullableText(validate=ma.validate.Length(max=120))
    email = NullableText(
        validate=[ma.validate.Length(max=254), ma.validate.Email(error="Email inválido.")]
    )
    phone = NullableText(validate=ma.validate.Length(max=40))
    is_primary = ma.fields.Boolean()


class CoverageInputSchema(InputSchema):
    country_code = ma.fields.String(load_default="AR", validate=COUNTRY_CODE)
    province = NullableText(validate=ma.validate.Length(max=120))
    postal_code_from = NullableText(validate=ma.validate.Length(max=12))
    postal_code_to = NullableText(validate=ma.validate.Length(max=12))
    service_id = ma.fields.UUID(allow_none=True, load_default=None)

    @ma.post_load
    def _normalize(self, data: dict[str, Any], **_kwargs: Any) -> dict[str, Any]:
        data.setdefault("province", None)
        data.setdefault("postal_code_from", None)
        data.setdefault("postal_code_to", None)
        low, high = data["postal_code_from"], data["postal_code_to"]
        if (low is None) != (high is None):
            raise ma.ValidationError(
                "Indique ambos límites del rango postal o ninguno.",
                "postal_code_to" if high is None else "postal_code_from",
            )
        if low is not None:
            data["postal_code_from"], data["postal_code_to"] = low.upper(), high.upper()
            if _postal_key(data["postal_code_from"]) > _postal_key(data["postal_code_to"]):
                raise ma.ValidationError(
                    "El límite inferior no puede superar al superior.", "postal_code_to"
                )
        return data


def _postal_key(code: str) -> tuple[int, str]:
    """Numeric codes compare as numbers (``"900" < "1000"``); the rest alphabetically."""
    return (0, f"{int(code):012d}") if code.isdigit() else (1, code)


class CoverageReplaceSchema(InputSchema):
    coverage = ma.fields.List(
        ma.fields.Nested(CoverageInputSchema),
        required=True,
        validate=ma.validate.Length(max=MAX_COVERAGE_ROWS),
    )


class CoversQuerySchema(InputSchema):
    country_code = ma.fields.String(validate=COUNTRY_CODE)
    province = TrimmedString(validate=ma.validate.Length(max=120))
    postal_code = TrimmedString(validate=ma.validate.Length(max=12))
    service_id = ma.fields.UUID()


# --------------------------------------------------------------------------- output
class ServiceSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    code = ma.fields.String(required=True)
    name = ma.fields.String(required=True)
    service_type = ma.fields.String(required=True)
    max_weight_kg = ma.fields.Decimal(as_string=True, allow_none=True, required=True)
    max_packages = ma.fields.Integer(allow_none=True, required=True)
    is_active = ma.fields.Boolean(required=True)


class CarrierContactSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    name = ma.fields.String(required=True)
    role = ma.fields.String(allow_none=True, required=True)
    email = ma.fields.String(allow_none=True, required=True)
    phone = ma.fields.String(allow_none=True, required=True)
    is_primary = ma.fields.Boolean(required=True)


class CoverageSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    country_code = ma.fields.String(required=True)
    province = ma.fields.String(allow_none=True, required=True)
    postal_code_from = ma.fields.String(allow_none=True, required=True)
    postal_code_to = ma.fields.String(allow_none=True, required=True)
    service_id = ma.fields.UUID(allow_none=True, required=True)


class CarrierSchema(AuditFieldsSchema):
    id = ma.fields.UUID(required=True)
    code = ma.fields.String(required=True)
    name = ma.fields.String(required=True)
    trade_name = ma.fields.String(allow_none=True, required=True)
    tax_id = ma.fields.String(allow_none=True, required=True)
    email = ma.fields.String(allow_none=True, required=True)
    phone = ma.fields.String(allow_none=True, required=True)
    address = ma.fields.String(allow_none=True, required=True)
    city = ma.fields.String(allow_none=True, required=True)
    province = ma.fields.String(allow_none=True, required=True)
    country_code = ma.fields.String(required=True)
    website = ma.fields.String(allow_none=True, required=True)
    notes = ma.fields.String(allow_none=True, required=True)
    integration_type = ma.fields.String(required=True)
    tracking_url_template = ma.fields.String(allow_none=True, required=True)
    is_active = ma.fields.Boolean(required=True)
    services = ma.fields.List(ma.fields.Nested(ServiceSchema), required=True)
    contacts = ma.fields.Function(
        lambda carrier: CarrierContactSchema(many=True).dump(
            [contact for contact in carrier.contacts if contact.is_active]
        ),
        required=True,
    )
    coverage = ma.fields.List(ma.fields.Nested(CoverageSchema), required=True)
    users_count = ma.fields.Function(lambda carrier: getattr(carrier, "users_count", 0))


CarrierPageSchema = page_schema(CarrierSchema, "CarrierPage")


class CoversSchema(ma.Schema):
    covered = ma.fields.Boolean(required=True)
    matches = ma.fields.List(ma.fields.Nested(CoverageSchema), required=True)
