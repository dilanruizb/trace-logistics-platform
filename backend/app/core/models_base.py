"""Reusable SQLAlchemy mixins shared by every module's models.

Owned by the database engineer. Timestamps are ``timestamptz`` (stored in UTC) and filled by the
database (``now()``), so they are consistent regardless of the application server clock.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column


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
