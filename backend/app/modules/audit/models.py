"""Audit persistence: ``audit_log`` (append-only, written by triggers) and ``audit_publication``.

``audit_log`` is NEVER written by the application: the generic trigger function
``trace_audit_row()`` (migration ``9d5e7f3a0b24``) inserts one row per INSERT / relevant UPDATE of
every audited business table (and per DELETE on the tables listed in the migration), in the same
transaction as the change. Rows are immutable
(``trg_audit_log_immutable``).

Per-entity hash chain: ``prev_hash`` is the ``row_hash`` of the previous audit row of the same
``(entity_type, entity_id)`` (NULL for the first one) and ``row_hash`` is
``trace_audit_row_hash(<row>)`` = hex ``sha256`` of the fields below joined with ``chr(31)``
(unit separator), NULL as an empty string, in this order::

    audit_id, occurred_at (UTC, 'YYYY-MM-DD"T"HH24:MI:SS.US'), entity_type, entity_id, operation,
    event_type, customer_id, actor_user_id, actor_type, source, request_id, ip_address,
    status_from, status_to, array_to_string(redacted_columns, ','), changes::text, prev_hash

No foreign keys on purpose: the registry must outlive any referenced row and be insertable
without locking referenced rows. ``customer_id`` is nullable (global entities: roles, carriers,
global users...).

Entities whose primary key is not a uuid (``roles``, ``user_roles``) or that have no ``id``
(``role_permissions``) get a deterministic ``entity_id`` = ``md5('<table>:<pk>')::uuid`` (for
``role_permissions``: ``md5('role_permissions:<role_id>:<permission_id>')::uuid``).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db

AUDIT_OPERATIONS = ("INSERT", "UPDATE", "DELETE")
AUDIT_ACTOR_TYPES = ("USER", "CARRIER_API", "SYSTEM")
AUDIT_SOURCES = ("API", "CLI", "WEBHOOK", "MIGRATION", "UNKNOWN")
HASH_PATTERN = "^[0-9a-f]{64}$"


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class AuditLog(db.Model):
    """One audited fact. Written only by ``trace_audit_row()``; immutable."""

    __tablename__ = "audit_log"
    __table_args__ = (
        sa.Index("ix_audit_log_entity", "entity_type", "entity_id", "id"),
        sa.Index("ix_audit_log_customer_occurred", "customer_id", "occurred_at"),
        sa.Index("ix_audit_log_actor_occurred", "actor_user_id", "occurred_at"),
        sa.Index("ix_audit_log_event_type_occurred", "event_type", "occurred_at"),
        sa.Index("ix_audit_log_occurred_at", "occurred_at"),
        sa.CheckConstraint(_in("operation", AUDIT_OPERATIONS), name="operation_valid"),
        sa.CheckConstraint(_in("actor_type", AUDIT_ACTOR_TYPES), name="actor_type_valid"),
        sa.CheckConstraint(_in("source", AUDIT_SOURCES), name="source_valid"),
        sa.CheckConstraint("jsonb_typeof(changes) = 'object'", name="changes_is_object"),
        sa.CheckConstraint(f"row_hash ~ '{HASH_PATTERN}'", name="row_hash_format"),
        sa.CheckConstraint(
            f"prev_hash IS NULL OR prev_hash ~ '{HASH_PATTERN}'", name="prev_hash_format"
        ),
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(always=False), primary_key=True)
    audit_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, nullable=False, unique=True, server_default=sa.text("gen_random_uuid()")
    )
    occurred_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")
    )
    entity_type: Mapped[str] = mapped_column(sa.String(63), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    operation: Mapped[str] = mapped_column(sa.String(6), nullable=False)
    event_type: Mapped[str] = mapped_column(sa.String(100), nullable=False)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    actor_type: Mapped[str] = mapped_column(
        sa.String(12), nullable=False, server_default=sa.text("'SYSTEM'")
    )
    source: Mapped[str] = mapped_column(
        sa.String(10), nullable=False, server_default=sa.text("'UNKNOWN'")
    )
    request_id: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(sa.String(45), nullable=True)
    status_from: Mapped[str | None] = mapped_column(sa.String(40), nullable=True)
    status_to: Mapped[str | None] = mapped_column(sa.String(40), nullable=True)
    changes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    redacted_columns: Mapped[list[str]] = mapped_column(
        ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'::text[]")
    )
    prev_hash: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    row_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)

    def __repr__(self) -> str:
        return f"<AuditLog {self.id} {self.event_type} {self.entity_id}>"


class AuditPublication(db.Model):
    """Single-row watermark (``id = 1``) of the publication of ``audit_log`` to MongoDB."""

    __tablename__ = "audit_publication"
    __table_args__ = (
        sa.CheckConstraint("id = 1", name="single_row"),
        sa.CheckConstraint("last_audit_id >= 0", name="last_audit_id_not_negative"),
    )

    id: Mapped[int] = mapped_column(sa.SmallInteger, primary_key=True, autoincrement=False)
    last_audit_id: Mapped[int] = mapped_column(
        sa.BigInteger, nullable=False, server_default=sa.text("0")
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
    )
