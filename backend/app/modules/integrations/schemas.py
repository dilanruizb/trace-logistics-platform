"""Marshmallow schemas for outbound integrations."""

from __future__ import annotations

import re

import marshmallow as ma

from app.core.schemas import InputSchema, PageQuerySchema, TrimmedString, not_blank, page_schema
from app.modules.integrations.models import SECRET_ENV_PATTERN
from app.modules.notifications.models import DELIVERY_STATUSES, EVENT_TYPES

_SECRET_ENV_RE = re.compile(SECRET_ENV_PATTERN)


def _secret_env(value: str) -> None:
    if not _SECRET_ENV_RE.match(value):
        raise ma.ValidationError("Use MAYÚSCULAS, dígitos y guion bajo (empieza con letra).")


class EndpointListQuerySchema(PageQuerySchema):
    customer_id = ma.fields.UUID()
    is_active = ma.fields.Boolean()


class EndpointCreateSchema(InputSchema):
    customer_id = ma.fields.UUID(required=True)
    name = TrimmedString(required=True, validate=[not_blank, ma.validate.Length(max=120)])
    url = TrimmedString(required=True, validate=[not_blank, ma.validate.Length(max=500)])
    event_types = ma.fields.List(
        ma.fields.String(validate=ma.validate.OneOf(EVENT_TYPES)),
        required=True,
        validate=ma.validate.Length(min=1, max=len(EVENT_TYPES)),
    )
    secret_env = ma.fields.String(validate=_secret_env, allow_none=True, load_default=None)
    is_active = ma.fields.Boolean(load_default=True)


class EndpointUpdateSchema(InputSchema):
    name = TrimmedString(validate=[not_blank, ma.validate.Length(max=120)])
    url = TrimmedString(validate=[not_blank, ma.validate.Length(max=500)])
    event_types = ma.fields.List(
        ma.fields.String(validate=ma.validate.OneOf(EVENT_TYPES)),
        validate=ma.validate.Length(min=1, max=len(EVENT_TYPES)),
    )
    secret_env = ma.fields.String(validate=_secret_env, allow_none=True)
    is_active = ma.fields.Boolean()

    @ma.validates_schema
    def _not_empty(self, data: dict, **_: object) -> None:
        if not data:
            raise ma.ValidationError("Indique al menos un campo a modificar.")


class IntegrationEndpointSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    customer_id = ma.fields.UUID(required=True)
    name = ma.fields.String(required=True)
    url = ma.fields.String(required=True)
    event_types = ma.fields.List(ma.fields.String(), required=True)
    secret_env = ma.fields.String(allow_none=True)
    secret_configured = ma.fields.Boolean(required=True)
    is_active = ma.fields.Boolean(required=True)
    created_at = ma.fields.DateTime(required=True)
    updated_at = ma.fields.DateTime(required=True)


EndpointPageSchema = page_schema(IntegrationEndpointSchema, "IntegrationEndpointPage")


class IntegrationTestResultSchema(ma.Schema):
    ok = ma.fields.Boolean(required=True)
    status_code = ma.fields.Integer(allow_none=True)
    error = ma.fields.String(allow_none=True)
    duration_ms = ma.fields.Integer(required=True)
    event_id = ma.fields.String(required=True)


class DeliveryListQuerySchema(PageQuerySchema):
    customer_id = ma.fields.UUID()
    endpoint_id = ma.fields.UUID()
    status = ma.fields.String(validate=ma.validate.OneOf(DELIVERY_STATUSES))
    event_type = ma.fields.String(validate=ma.validate.OneOf(EVENT_TYPES))


class IntegrationDeliverySchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    customer_id = ma.fields.UUID(required=True)
    endpoint_id = ma.fields.UUID(required=True)
    endpoint_name = ma.fields.String(required=True)
    outbox_id = ma.fields.UUID(required=True)
    event_type = ma.fields.String(required=True)
    status = ma.fields.String(required=True)
    attempts = ma.fields.Integer(required=True)
    next_attempt_at = ma.fields.DateTime(allow_none=True)
    last_status_code = ma.fields.Integer(allow_none=True)
    last_error = ma.fields.String(allow_none=True)
    created_at = ma.fields.DateTime(required=True)


IntegrationDeliveryPageSchema = page_schema(IntegrationDeliverySchema, "IntegrationDeliveryPage")


class StatusQuerySchema(InputSchema):
    customer_id = ma.fields.UUID()


class IntegrationStatusSchema(ma.Schema):
    in_app = ma.fields.Dict(required=True)
    email = ma.fields.Dict(required=True)
    webhooks = ma.fields.Dict(required=True)
    outbox = ma.fields.Dict(required=True)
