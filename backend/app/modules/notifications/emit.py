"""Transactional outbox hook: ``emit()`` is called by business services at the end of a
successful operation and inserts the event IN THE SAME TRANSACTION (the caller commits).

Idempotent: ``dedupe_key`` is UNIQUE and the insert is ``ON CONFLICT DO NOTHING`` (a duplicate does
not abort the surrounding transaction). The payload must be minimal: ids, numbers and statuses,
never personal data nor data of other customers.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.extensions import db
from app.modules.notifications.models import EVENT_TYPES, NotificationOutbox


def _jsonable(payload: dict[str, Any] | None) -> dict[str, Any]:
    return json.loads(json.dumps(payload or {}, default=str))


def emit(
    event_type: str,
    customer_id: uuid.UUID | None,
    entity_type: str,
    entity_id: uuid.UUID,
    payload: dict[str, Any] | None = None,
    *,
    dedupe_token: str | uuid.UUID | None = None,
) -> bool:
    """Insert one outbox row; return ``True`` if it was inserted, ``False`` if it was a duplicate.

    ``dedupe_token`` distinguishes repeated legitimate events of the same entity (for example each
    status change of a shipment); the key is ``event_type:entity_type:entity_id[:token]``.
    """
    if event_type not in EVENT_TYPES:
        raise ValueError(f"Tipo de evento de notificación desconocido: {event_type!r}.")
    key = f"{event_type}:{entity_type}:{entity_id}"
    if dedupe_token is not None:
        key = f"{key}:{dedupe_token}"
    result = db.session.execute(
        pg_insert(NotificationOutbox)
        .values(
            id=uuid.uuid4(),
            event_type=event_type,
            customer_id=customer_id,
            entity_type=entity_type,
            entity_id=entity_id,
            payload=_jsonable(payload),
            dedupe_key=key[:200],
        )
        .on_conflict_do_nothing(constraint="uq_notification_outbox_dedupe_key")
        .returning(NotificationOutbox.id)
    )
    return result.first() is not None
