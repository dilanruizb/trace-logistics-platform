"""Publication of ``audit_log`` to MongoDB (collection ``audit_events``): outbox by watermark.

Contract (see ``docs/etapa9-auditoria-contrato.md``):

- PostgreSQL stays the source of truth; Mongo is a query/analytics projection.
- ``publish`` reads ``audit_log`` by increasing ``id`` after the watermark
  (``audit_publication.last_audit_id``), only rows older than ``MIN_AGE_SECONDS`` (so ids of slower
  transactions that commit out of order are not skipped), upserts them by ``_id = audit_id`` and
  advances the watermark **only after Mongo confirmed the whole batch**. At-least-once delivery +
  idempotent upsert = no duplicates; if Mongo fails nothing advances and nothing is lost.
- ``reconcile`` compares a range of ids with Mongo and republishes what is missing or different;
  it never moves the watermark.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from bson import encode as bson_encode
from bson.errors import BSONError
from pymongo import UpdateOne
from pymongo.errors import PyMongoError

from app.core.events import AUDIT_EVENTS_COLLECTION
from app.extensions import db, mongo
from app.modules.audit.models import AuditLog, AuditPublication

logger = logging.getLogger(__name__)

MIN_AGE_SECONDS = 30
DEFAULT_BATCH = 500
MAX_BATCH = 5000


class PublicationError(Exception):
    """Mongo (or its serialization) failed: the watermark was not advanced."""


@dataclass
class PublishResult:
    published: int = 0
    batches: int = 0
    last_audit_id: int = 0
    pending_young: bool = False
    skipped_locked: bool = False
    errors: list[str] = field(default_factory=list)


def _document(row: AuditLog) -> dict[str, Any]:
    """BSON document of one audit row (``_id`` is added by the caller)."""
    document: dict[str, Any] = {
        "id": row.id,
        "audit_id": str(row.audit_id),
        "occurred_at": row.occurred_at,
        "entity_type": row.entity_type,
        "entity_id": str(row.entity_id),
        "operation": row.operation,
        "event_type": row.event_type,
        "customer_id": str(row.customer_id) if row.customer_id else None,
        "actor_user_id": str(row.actor_user_id) if row.actor_user_id else None,
        "actor_type": row.actor_type,
        "source": row.source,
        "request_id": row.request_id,
        "ip_address": row.ip_address,
        "status_from": row.status_from,
        "status_to": row.status_to,
        "changes": row.changes,
        "redacted_columns": list(row.redacted_columns or []),
        "prev_hash": row.prev_hash,
        "row_hash": row.row_hash,
    }
    try:
        bson_encode(document)
    except (BSONError, OverflowError):
        # e.g. an integer beyond 64 bits inside ``changes``: keep the row publishable.
        document["changes"] = {"_json": json.dumps(row.changes, default=str)}
    return document


def _operation(row: AuditLog, now: datetime) -> UpdateOne:
    document = _document(row)
    return UpdateOne(
        {"_id": str(row.audit_id)},
        {"$set": document, "$setOnInsert": {"published_at": now}},
        upsert=True,
    )


def _upsert(rows: list[AuditLog]) -> None:
    if not rows:
        return
    now = datetime.now(UTC)
    try:
        result = mongo.db[AUDIT_EVENTS_COLLECTION].bulk_write(
            [_operation(row, now) for row in rows], ordered=False
        )
    except (PyMongoError, BSONError, RuntimeError, OverflowError) as exc:
        raise PublicationError(f"MongoDB no confirmó el lote: {exc}") from exc
    if not result.acknowledged:
        raise PublicationError("MongoDB no confirmó el lote (sin acuse de escritura).")


def _watermark_row(*, lock: bool) -> AuditPublication | None:
    stmt = sa.select(AuditPublication).where(AuditPublication.id == 1)
    if lock:
        stmt = stmt.with_for_update(skip_locked=True).execution_options(populate_existing=True)
    return db.session.scalar(stmt)


def publish(batch_size: int = DEFAULT_BATCH, max_batches: int | None = None) -> PublishResult:
    """Publish pending rows batch by batch. Each batch: lock the watermark (another publisher in
    progress -> stop), read, upsert to Mongo, advance the watermark, commit.

    Raises :class:`PublicationError` when Mongo fails; what earlier batches published stays
    published and the watermark points at the last confirmed batch."""
    batch_size = max(1, min(batch_size, MAX_BATCH))
    result = PublishResult()
    cutoff_age = timedelta(seconds=MIN_AGE_SECONDS)
    while max_batches is None or result.batches < max_batches:
        row = _watermark_row(lock=True)
        if row is None:
            db.session.rollback()
            exists = db.session.scalar(sa.select(sa.func.count()).select_from(AuditPublication))
            if not exists:
                raise PublicationError("Falta la fila de audit_publication (migración).")
            result.skipped_locked = True  # another publisher holds the watermark
            return result
        result.last_audit_id = row.last_audit_id
        rows = list(
            db.session.scalars(
                sa.select(AuditLog)
                .where(AuditLog.id > row.last_audit_id)
                .order_by(AuditLog.id)
                .limit(batch_size)
            )
        )
        cutoff = datetime.now(UTC) - cutoff_age
        ready: list[AuditLog] = []
        for audit_row in rows:
            if audit_row.occurred_at > cutoff:
                result.pending_young = True
                break
            ready.append(audit_row)
        if not ready:
            db.session.rollback()
            return result
        try:
            _upsert(ready)
        except PublicationError:
            db.session.rollback()
            raise
        new_mark = ready[-1].id
        row.last_audit_id = new_mark
        db.session.commit()
        result.last_audit_id = new_mark
        result.published += len(ready)
        result.batches += 1
        if len(ready) < batch_size or result.pending_young:
            return result
    return result


@dataclass
class ReconcileResult:
    checked: int = 0
    missing: int = 0
    mismatched: int = 0
    republished: int = 0


def reconcile(from_id: int, to_id: int, batch_size: int = DEFAULT_BATCH) -> ReconcileResult:
    """Republish the rows with ``from_id <= id <= to_id`` that Mongo lacks or holds with another
    ``row_hash``. Idempotent. Raises :class:`PublicationError` when Mongo fails."""
    batch_size = max(1, min(batch_size, MAX_BATCH))
    result = ReconcileResult()
    cursor = from_id - 1
    while True:
        rows = list(
            db.session.scalars(
                sa.select(AuditLog)
                .where(AuditLog.id > cursor, AuditLog.id <= to_id)
                .order_by(AuditLog.id)
                .limit(batch_size)
            )
        )
        if not rows:
            break
        cursor = rows[-1].id
        ids = [str(item.audit_id) for item in rows]
        try:
            present = {
                doc["_id"]: doc.get("row_hash")
                for doc in mongo.db[AUDIT_EVENTS_COLLECTION].find(
                    {"_id": {"$in": ids}}, {"row_hash": 1}
                )
            }
        except (PyMongoError, RuntimeError) as exc:
            raise PublicationError(f"MongoDB no respondió: {exc}") from exc
        todo: list[AuditLog] = []
        for item in rows:
            key = str(item.audit_id)
            if key not in present:
                result.missing += 1
                todo.append(item)
            elif present[key] != item.row_hash:
                result.mismatched += 1
                todo.append(item)
        result.checked += len(rows)
        _upsert(todo)
        result.republished += len(todo)
        db.session.rollback()  # read-only: release the snapshot between batches
    return result


def stats() -> dict[str, Any]:
    """Counters of ``audit_log``, the watermark and (when reachable) the Mongo projection."""
    total, last_id, last_at = db.session.execute(
        sa.select(sa.func.count(), sa.func.max(AuditLog.id), sa.func.max(AuditLog.occurred_at))
    ).one()
    mark = db.session.scalar(sa.select(AuditPublication.last_audit_id)) or 0
    cutoff = datetime.now(UTC) - timedelta(seconds=MIN_AGE_SECONDS)
    pending = int(db.session.scalar(sa.select(sa.func.count()).where(AuditLog.id > mark)) or 0)
    pending_ready = int(
        db.session.scalar(
            sa.select(sa.func.count()).where(AuditLog.id > mark, AuditLog.occurred_at <= cutoff)
        )
        or 0
    )
    by_source = dict(
        db.session.execute(
            sa.select(AuditLog.source, sa.func.count()).group_by(AuditLog.source)
        ).all()
    )
    by_actor = dict(
        db.session.execute(
            sa.select(AuditLog.actor_type, sa.func.count()).group_by(AuditLog.actor_type)
        ).all()
    )
    try:
        mongo_count: int | None = mongo.db[AUDIT_EVENTS_COLLECTION].count_documents({})
    except (PyMongoError, RuntimeError):
        mongo_count = None
    return {
        "total": int(total or 0),
        "last_id": last_id,
        "last_occurred_at": last_at.isoformat() if last_at else None,
        "watermark": int(mark),
        "pending": pending,
        "pending_publishable": pending_ready,
        "by_source": by_source,
        "by_actor_type": by_actor,
        "mongo_documents": mongo_count,
    }
