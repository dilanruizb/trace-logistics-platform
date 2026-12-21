"""Notifications persistence (Etapa 11, ``docs/etapa11-integraciones-contrato.md`` section 1).

- ``notification_outbox``: transactional outbox. Inserted in the SAME transaction as the business
  fact; ``dedupe_key`` UNIQUE makes emission idempotent. Not audited (high volume, technical).
- ``notifications``: in-app inbox, one row per recipient user. Not audited (high volume).
- ``notification_preferences``: per user / event / channel switch. Audited (configuration).
- ``notification_deliveries``: per notification and channel delivery state with retry bookkeeping.
  Not audited (high volume, technical state machine).

All foreign keys are ``ON DELETE RESTRICT``. ``customer_id`` is NULL for internal events.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.extensions import db

NOTIFICATION_CHANNELS = ("in_app", "email")
DELIVERY_STATUSES = ("PENDING", "SENT", "FAILED", "SKIPPED")
EVENT_TYPES = (
    "receipt.confirmed",
    "receipt.discrepancy",
    "order.approved",
    "order.rejected",
    "order.picked",
    "shipment.dispatched",
    "shipment.status_changed",
    "delivery.recorded",
    "incident.opened",
    "incident.resolved",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class NotificationOutbox(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """Pending domain event to fan out. ``processed_at IS NULL`` = still to process."""

    __tablename__ = "notification_outbox"
    __table_args__ = (
        sa.UniqueConstraint("dedupe_key", name="uq_notification_outbox_dedupe_key"),
        sa.Index(
            "ix_notification_outbox_unprocessed",
            "created_at",
            postgresql_where=sa.text("processed_at IS NULL"),
        ),
        sa.CheckConstraint("length(trim(event_type)) > 0", name="event_type_not_blank"),
        sa.CheckConstraint("length(trim(dedupe_key)) > 0", name="dedupe_key_not_blank"),
        sa.CheckConstraint("jsonb_typeof(payload) = 'object'", name="payload_is_object"),
    )

    event_type: Mapped[str] = mapped_column(sa.String(60), nullable=False)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    entity_type: Mapped[str] = mapped_column(sa.String(60), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa.text("'{}'::jsonb")
    )
    dedupe_key: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    processed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)


class Notification(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """In-app notification for one user. ``read_at IS NULL`` = unread."""

    __tablename__ = "notifications"
    __table_args__ = (
        sa.Index("ix_notifications_user_created", "user_id", "created_at"),
        sa.Index(
            "ix_notifications_user_unread",
            "user_id",
            "created_at",
            postgresql_where=sa.text("read_at IS NULL"),
        ),
        sa.CheckConstraint("length(trim(event_type)) > 0", name="event_type_not_blank"),
        sa.CheckConstraint("length(trim(title)) > 0", name="title_not_blank"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    event_type: Mapped[str] = mapped_column(sa.String(60), nullable=False)
    title: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    body: Mapped[str] = mapped_column(sa.Text, nullable=False, default="", server_default="")
    entity_type: Mapped[str | None] = mapped_column(sa.String(60), nullable=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)

    user = relationship("User", foreign_keys=[user_id], lazy="select")


class NotificationPreference(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Switch for (user, event type, channel). Missing row = default (in_app on, email off)."""

    __tablename__ = "notification_preferences"
    __table_args__ = (
        sa.UniqueConstraint(
            "user_id",
            "event_type",
            "channel",
            name="uq_notification_preferences_user_event_channel",
        ),
        sa.CheckConstraint(_in("channel", NOTIFICATION_CHANNELS), name="channel_valid"),
        sa.CheckConstraint("length(trim(event_type)) > 0", name="event_type_not_blank"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(sa.String(60), nullable=False)
    channel: Mapped[str] = mapped_column(sa.String(10), nullable=False)
    enabled: Mapped[bool] = mapped_column(sa.Boolean, nullable=False)


class NotificationDelivery(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """Delivery of one notification through one channel (retry bookkeeping)."""

    __tablename__ = "notification_deliveries"
    __table_args__ = (
        sa.UniqueConstraint(
            "notification_id", "channel", name="uq_notification_deliveries_notification_channel"
        ),
        sa.Index(
            "ix_notification_deliveries_pending",
            "next_attempt_at",
            postgresql_where=sa.text("status = 'PENDING'"),
        ),
        sa.CheckConstraint(_in("channel", NOTIFICATION_CHANNELS), name="channel_valid"),
        sa.CheckConstraint(_in("status", DELIVERY_STATUSES), name="status_valid"),
        sa.CheckConstraint("attempts >= 0", name="attempts_not_negative"),
    )

    notification_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("notifications.id", ondelete="RESTRICT"), nullable=False
    )
    channel: Mapped[str] = mapped_column(sa.String(10), nullable=False)
    status: Mapped[str] = mapped_column(
        sa.String(10), nullable=False, default="PENDING", server_default="PENDING"
    )
    attempts: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True, server_default=sa.func.now()
    )
    last_error: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
