"""Marshmallow schemas for notifications and preferences."""

from __future__ import annotations

import marshmallow as ma

from app.core.schemas import InputSchema, PageQuerySchema, page_schema
from app.modules.notifications.models import EVENT_TYPES, NOTIFICATION_CHANNELS


class NotificationListQuerySchema(PageQuerySchema):
    unread_only = ma.fields.Boolean(load_default=False)
    event_type = ma.fields.String(validate=ma.validate.OneOf(EVENT_TYPES))


class NotificationSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    event_type = ma.fields.String(required=True)
    title = ma.fields.String(required=True)
    body = ma.fields.String(required=True)
    entity_type = ma.fields.String(allow_none=True)
    entity_id = ma.fields.UUID(allow_none=True)
    customer_id = ma.fields.UUID(allow_none=True)
    created_at = ma.fields.DateTime(required=True)
    read_at = ma.fields.DateTime(allow_none=True)


NotificationPageSchema = page_schema(NotificationSchema, "NotificationPage")


class UnreadCountSchema(ma.Schema):
    unread = ma.fields.Integer(required=True)


class ReadAllResultSchema(ma.Schema):
    updated = ma.fields.Integer(required=True)


class PreferenceItemSchema(ma.Schema):
    event_type = ma.fields.String(required=True, metadata={"enum": list(EVENT_TYPES)})
    channel = ma.fields.String(required=True, metadata={"enum": list(NOTIFICATION_CHANNELS)})
    enabled = ma.fields.Boolean(required=True)
    is_default = ma.fields.Boolean(required=True)


class PreferencesSchema(ma.Schema):
    items = ma.fields.List(ma.fields.Nested(PreferenceItemSchema), required=True)
    email_available = ma.fields.Boolean(required=True)


class PreferenceInputSchema(InputSchema):
    event_type = ma.fields.String(required=True, validate=ma.validate.OneOf(EVENT_TYPES))
    channel = ma.fields.String(required=True, validate=ma.validate.OneOf(NOTIFICATION_CHANNELS))
    enabled = ma.fields.Boolean(required=True)


class PreferencesUpdateSchema(InputSchema):
    items = ma.fields.List(
        ma.fields.Nested(PreferenceInputSchema),
        required=True,
        validate=ma.validate.Length(min=1, max=len(EVENT_TYPES) * len(NOTIFICATION_CHANNELS)),
    )

    @ma.validates_schema
    def _no_duplicates(self, data: dict, **_: object) -> None:
        keys = [(i["event_type"], i["channel"]) for i in data["items"]]
        if len(keys) != len(set(keys)):
            raise ma.ValidationError("Hay combinaciones evento/canal repetidas.", "items")
