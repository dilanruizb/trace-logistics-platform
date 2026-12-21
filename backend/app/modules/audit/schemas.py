"""Audit schemas (``/api/v1/audit``). Query schemas reject unknown parameters (422)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import marshmallow as ma

from app.core.schemas import InputSchema, PageQuerySchema, TrimmedString, page_schema
from app.modules.audit.models import AUDIT_OPERATIONS

SOURCES_FILTER = ("API", "CLI", "WEBHOOK", "MIGRATION", "UNKNOWN")
MAX_INTEGRITY_ROWS = 10_000
DEFAULT_INTEGRITY_ROWS = 1_000


class FlexibleDateTime(ma.fields.Field):
    """ISO date (``2026-03-01``) or datetime. Always timezone aware (UTC when naive).

    ``upper=True`` returns an **exclusive** upper bound: the next midnight for a plain date (the
    whole day is included) or the instant plus one microsecond for a datetime (inclusive)."""

    def __init__(self, *, upper: bool = False, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.upper = upper

    def _deserialize(self, value: Any, attr: str | None, data: Any, **kwargs: Any) -> datetime:
        if not isinstance(value, str) or not value.strip():
            raise ma.ValidationError("Fecha inválida (use AAAA-MM-DD o ISO 8601).")
        text = value.strip()
        try:
            if len(text) == 10:
                day = date.fromisoformat(text)
                start = datetime(day.year, day.month, day.day, tzinfo=UTC)
                return start + timedelta(days=1) if self.upper else start
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ma.ValidationError("Fecha inválida (use AAAA-MM-DD o ISO 8601).") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed + timedelta(microseconds=1) if self.upper else parsed


class AuditEventListQuerySchema(PageQuerySchema):
    entity_type = TrimmedString(validate=ma.validate.Length(min=1, max=63))
    entity_id = ma.fields.UUID()
    event_type = TrimmedString(validate=ma.validate.Length(min=1, max=100))
    operation = ma.fields.String(validate=ma.validate.OneOf(AUDIT_OPERATIONS))
    actor_id = ma.fields.UUID()
    customer_id = ma.fields.UUID()
    source = ma.fields.String(validate=ma.validate.OneOf(SOURCES_FILTER))
    request_id = TrimmedString(validate=ma.validate.Length(min=1, max=64))
    status_to = TrimmedString(validate=ma.validate.Length(min=1, max=40))
    date_from = FlexibleDateTime()
    date_to = FlexibleDateTime(upper=True)
    q = TrimmedString(validate=ma.validate.Length(min=1, max=100))


class AuditEntityQuerySchema(PageQuerySchema):
    """History of one entity: more rows per page by default (chronological)."""

    page_size = ma.fields.Integer(load_default=50, validate=ma.validate.Range(min=1, max=100))


class AuditIntegrityQuerySchema(InputSchema):
    entity_type = TrimmedString(validate=ma.validate.Length(min=1, max=63))
    entity_id = ma.fields.UUID()
    last = ma.fields.Integer(
        load_default=DEFAULT_INTEGRITY_ROWS,
        validate=ma.validate.Range(min=1, max=MAX_INTEGRITY_ROWS),
    )

    @ma.validates_schema
    def _entity_pair(self, data: dict[str, Any], **_: Any) -> None:
        if ("entity_type" in data) != ("entity_id" in data):
            raise ma.ValidationError("Indique entity_type y entity_id juntos.", "entity_id")


class AuditActorSchema(ma.Schema):
    id = ma.fields.UUID(required=True)
    full_name = ma.fields.String(required=True)


class AuditEventSchema(ma.Schema):
    """Row of the listing: no ``changes`` and no hashes (see the detail)."""

    audit_id = ma.fields.UUID(required=True)
    occurred_at = ma.fields.DateTime(required=True)
    entity_type = ma.fields.String(required=True)
    entity_id = ma.fields.UUID(required=True)
    operation = ma.fields.String(required=True)
    event_type = ma.fields.String(required=True)
    customer_id = ma.fields.UUID(allow_none=True, required=True)
    customer_name = ma.fields.String(allow_none=True, required=True)
    actor_user_id = ma.fields.UUID(allow_none=True, required=True)
    actor = ma.fields.Nested(AuditActorSchema, allow_none=True, required=True)
    actor_type = ma.fields.String(required=True)
    source = ma.fields.String(required=True)
    request_id = ma.fields.String(allow_none=True, required=True)
    ip_address = ma.fields.String(allow_none=True, required=True)
    status_from = ma.fields.String(allow_none=True, required=True)
    status_to = ma.fields.String(allow_none=True, required=True)
    redacted_columns = ma.fields.List(ma.fields.String(), required=True)


class AuditEventDetailSchema(AuditEventSchema):
    """Detail / entity history: includes the diff and the hash chain."""

    changes = ma.fields.Dict(keys=ma.fields.String(), required=True)
    prev_hash = ma.fields.String(allow_none=True, required=True)
    row_hash = ma.fields.String(required=True)


AuditEventPageSchema = page_schema(AuditEventSchema, "AuditEventPage")
AuditEventDetailPageSchema = page_schema(AuditEventDetailSchema, "AuditEventDetailPage")


class AuditEntityTypeSchema(ma.Schema):
    entity_type = ma.fields.String(required=True)
    label = ma.fields.String(required=True)


class AuditEntityTypeListSchema(ma.Schema):
    items = ma.fields.List(ma.fields.Nested(AuditEntityTypeSchema), required=True)


class AuditBrokenSchema(ma.Schema):
    audit_id = ma.fields.UUID(required=True)
    reason = ma.fields.String(required=True)


class AuditIntegritySchema(ma.Schema):
    checked = ma.fields.Integer(required=True)
    ok = ma.fields.Boolean(required=True)
    first_broken = ma.fields.Nested(AuditBrokenSchema, allow_none=True, required=True)
