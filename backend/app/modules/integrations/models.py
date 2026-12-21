"""Outbound integrations persistence (Etapa 11, see docs/etapa11-integraciones-contrato.md).

- ``integration_endpoints``: per-customer webhook configuration. ``secret_env`` is the NAME of the
  environment variable holding the signing secret; the secret is never stored. ``url`` must be
  http(s) (CHECK); "https only in production" is validated by the backend. Audited (configuration).
- ``integration_deliveries``: one webhook delivery per (endpoint, outbox event) with retry
  bookkeeping. Not audited (high volume, technical). ``customer_id`` is denormalised from the
  endpoint (NOT NULL, indexed, tenant filter) and enforced equal by a composite FK.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.extensions import db
from app.modules.notifications.models import DELIVERY_STATUSES

URL_PATTERN = r"^https?://[^[:space:]]+$"
SECRET_ENV_PATTERN = r"^[A-Z][A-Z0-9_]{0,99}$"  # noqa: S105 - regex, not a secret


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class IntegrationEndpoint(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Outbound webhook of a customer. Never deleted, only deactivated."""

    __tablename__ = "integration_endpoints"
    __table_args__ = (
        sa.UniqueConstraint("customer_id", "name", name="uq_integration_endpoints_customer_name"),
        sa.UniqueConstraint("id", "customer_id", name="uq_integration_endpoints_id_customer"),
        sa.CheckConstraint("length(trim(name)) > 0", name="name_not_blank"),
        sa.CheckConstraint(f"url ~ '{URL_PATTERN}'", name="url_http_scheme"),
        sa.CheckConstraint(
            f"secret_env IS NULL OR secret_env ~ '{SECRET_ENV_PATTERN}'", name="secret_env_format"
        ),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(sa.String(120), nullable=False)
    url: Mapped[str] = mapped_column(sa.String(500), nullable=False)
    event_types: Mapped[list[str]] = mapped_column(
        ARRAY(sa.String(60)),
        nullable=False,
        default=list,
        server_default=sa.text("'{}'::varchar[]"),
    )
    secret_env: Mapped[str | None] = mapped_column(sa.String(100), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.true()
    )


class IntegrationDelivery(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """Webhook delivery of one outbox event to one endpoint."""

    __tablename__ = "integration_deliveries"
    __table_args__ = (
        sa.UniqueConstraint(
            "endpoint_id", "outbox_id", name="uq_integration_deliveries_endpoint_outbox"
        ),
        sa.ForeignKeyConstraint(
            ["endpoint_id", "customer_id"],
            ["integration_endpoints.id", "integration_endpoints.customer_id"],
            name="fk_integration_deliveries_endpoint_customer",
            ondelete="RESTRICT",
        ),
        sa.Index("ix_integration_deliveries_outbox_id", "outbox_id"),
        sa.Index(
            "ix_integration_deliveries_pending",
            "next_attempt_at",
            postgresql_where=sa.text("status = 'PENDING'"),
        ),
        sa.CheckConstraint(_in("status", DELIVERY_STATUSES), name="status_valid"),
        sa.CheckConstraint("attempts >= 0", name="attempts_not_negative"),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    endpoint_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    outbox_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("notification_outbox.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        sa.String(10), nullable=False, default="PENDING", server_default="PENDING"
    )
    attempts: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True, server_default=sa.func.now()
    )
    last_status_code: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    last_error: Mapped[str | None] = mapped_column(sa.Text, nullable=True)

    endpoint = relationship(
        "IntegrationEndpoint",
        foreign_keys=[endpoint_id],
        lazy="select",
        primaryjoin="IntegrationDelivery.endpoint_id == IntegrationEndpoint.id",
        viewonly=True,
    )
