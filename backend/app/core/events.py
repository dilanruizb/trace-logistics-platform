"""Event and integration log stores (MongoDB).

MongoDB only holds events/audit trail and external integration payloads; never transactional
data (users, customers, stock...). Writes are best effort: a MongoDB failure is logged and never
breaks the business operation that already committed in PostgreSQL.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from bson.errors import BSONError
from flask import has_request_context, request
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import PyMongoError

from app.core.logging import get_request_id
from app.extensions import mongo

logger = logging.getLogger(__name__)

EVENTS_COLLECTION = "events"
INTEGRATION_LOGS_COLLECTION = "integration_logs"
# Projection of PostgreSQL ``audit_log`` (written only by ``flask audit publish|reconcile``).
AUDIT_EVENTS_COLLECTION = "audit_events"


def _str_or_none(value: Any) -> str | None:
    return None if value is None else str(value)


def _request_metadata() -> dict[str, Any]:
    if not has_request_context():
        return {"request_id": None, "ip_address": None, "user_agent": None}
    user_agent = request.headers.get("User-Agent")
    return {
        "request_id": get_request_id(),
        "ip_address": request.remote_addr,
        "user_agent": user_agent[:255] if user_agent else None,
    }


def _sanitize(value: Any) -> Any:
    """Make payloads BSON friendly (UUIDs/datetimes/sets) without mutating the input."""
    if isinstance(value, dict):
        return {str(k): _sanitize(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [_sanitize(v) for v in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()
    return value


class EventStore:
    """Append-only business/audit events (collection ``events``)."""

    collection_name = EVENTS_COLLECTION

    @classmethod
    def record(
        cls,
        event_type: str,
        *,
        actor_user_id: Any = None,
        customer_id: Any = None,
        payload: dict[str, Any] | None = None,
    ) -> bool:
        document = {
            "event_id": str(uuid.uuid4()),
            "event_type": event_type,
            "occurred_at": datetime.now(UTC),
            "actor_user_id": _str_or_none(actor_user_id),
            "customer_id": _str_or_none(customer_id),
            "payload": _sanitize(payload or {}),
            **_request_metadata(),
        }
        try:
            mongo.db[cls.collection_name].insert_one(document)
            return True
        except (PyMongoError, BSONError, RuntimeError):
            logger.warning(
                "Event store write failed",
                extra={"event_type": event_type},
                exc_info=True,
            )
            return False


class IntegrationLogStore:
    """Raw payloads exchanged with external systems (collection ``integration_logs``)."""

    collection_name = INTEGRATION_LOGS_COLLECTION

    @classmethod
    def record(
        cls,
        source: str,
        direction: str,
        *,
        customer_id: Any = None,
        payload: Any = None,
        status: str | None = None,
        correlation_id: str | None = None,
    ) -> bool:
        document = {
            "log_id": str(uuid.uuid4()),
            "source": source,
            "direction": direction,
            "created_at": datetime.now(UTC),
            "customer_id": _str_or_none(customer_id),
            "status": status,
            "correlation_id": correlation_id,
            "payload": _sanitize(payload),
            "request_id": get_request_id(),
        }
        try:
            mongo.db[cls.collection_name].insert_one(document)
            return True
        except (PyMongoError, BSONError, RuntimeError):
            logger.warning("Integration log write failed", extra={"source": source}, exc_info=True)
            return False


def ensure_indexes() -> dict[str, list[str]]:
    """Create (idempotently) the MongoDB indexes. Raises if MongoDB is unreachable."""
    events = mongo.db[EVENTS_COLLECTION]
    logs = mongo.db[INTEGRATION_LOGS_COLLECTION]
    audit = mongo.db[AUDIT_EVENTS_COLLECTION]
    created = {
        EVENTS_COLLECTION: [
            events.create_index([("event_id", ASCENDING)], unique=True, name="uq_event_id"),
            events.create_index([("occurred_at", DESCENDING)], name="ix_occurred_at"),
            events.create_index(
                [("event_type", ASCENDING), ("occurred_at", DESCENDING)], name="ix_type_time"
            ),
            events.create_index(
                [("customer_id", ASCENDING), ("occurred_at", DESCENDING)],
                name="ix_customer_time",
            ),
            events.create_index(
                [("actor_user_id", ASCENDING), ("occurred_at", DESCENDING)], name="ix_actor_time"
            ),
        ],
        INTEGRATION_LOGS_COLLECTION: [
            logs.create_index([("log_id", ASCENDING)], unique=True, name="uq_log_id"),
            logs.create_index(
                [("source", ASCENDING), ("created_at", DESCENDING)], name="ix_source_time"
            ),
            logs.create_index(
                [("customer_id", ASCENDING), ("created_at", DESCENDING)],
                name="ix_customer_time",
            ),
            logs.create_index([("correlation_id", ASCENDING)], name="ix_correlation_id"),
        ],
        AUDIT_EVENTS_COLLECTION: [
            # ``_id`` is the audit_id (uuid): the upsert key that makes publication idempotent.
            audit.create_index([("id", ASCENDING)], unique=True, name="uq_audit_pg_id"),
            audit.create_index([("occurred_at", DESCENDING)], name="ix_occurred_at"),
            audit.create_index(
                [("entity_type", ASCENDING), ("entity_id", ASCENDING), ("id", ASCENDING)],
                name="ix_entity",
            ),
            audit.create_index(
                [("customer_id", ASCENDING), ("occurred_at", DESCENDING)], name="ix_customer_time"
            ),
            audit.create_index(
                [("event_type", ASCENDING), ("occurred_at", DESCENDING)], name="ix_type_time"
            ),
            audit.create_index(
                [("actor_user_id", ASCENDING), ("occurred_at", DESCENDING)], name="ix_actor_time"
            ),
        ],
    }
    return created
