"""Reusable SQLAlchemy mixins shared by every module's models.

Owned by the database engineer. Timestamps are ``timestamptz`` (stored in UTC) and filled by the
database (``now()``), so they are consistent regardless of the application server clock.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, relationship


class UUIDPrimaryKeyMixin:
    """``id`` UUID primary key generated in Python (``uuid4``)."""

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, primary_key=True, default=uuid.uuid4, sort_order=-100
    )


class CreatedAtMixin:
    """``created_at`` timestamptz NOT NULL, filled by the database."""

    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now(), sort_order=100
    )


class TimestampMixin(CreatedAtMixin):
    """``created_at`` / ``updated_at`` timestamptz NOT NULL; ``updated_at`` refreshed on UPDATE."""

    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
        sort_order=101,
    )


class AuditUserMixin:
    """``created_by_id`` / ``updated_by_id``: users that created and last modified the row.

    ``ON DELETE SET NULL`` (users are deactivated, not deleted, but the audit trail must never block
    a deletion of a user). The full history lives in the event store.
    """

    @declared_attr
    def created_by_id(cls) -> Mapped[uuid.UUID | None]:
        return mapped_column(
            sa.Uuid,
            sa.ForeignKey("users.id", ondelete="SET NULL", use_alter=True),
            nullable=True,
            sort_order=102,
        )

    @declared_attr
    def updated_by_id(cls) -> Mapped[uuid.UUID | None]:
        return mapped_column(
            sa.Uuid,
            sa.ForeignKey("users.id", ondelete="SET NULL", use_alter=True),
            nullable=True,
            sort_order=103,
        )

    @declared_attr
    def created_by(cls) -> Mapped[Any]:
        return relationship("User", foreign_keys=[cls.created_by_id], lazy="selectin")  # type: ignore[list-item]

    @declared_attr
    def updated_by(cls) -> Mapped[Any]:
        return relationship("User", foreign_keys=[cls.updated_by_id], lazy="selectin")  # type: ignore[list-item]
