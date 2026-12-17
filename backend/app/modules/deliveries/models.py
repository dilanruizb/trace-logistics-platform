"""Delivery attempts (INT), their items, evidences and reschedules (Etapa 7).

A delivery attempt is what the carrier (or an internal operator) declares about ONE visit to the
destination of a shipment. Attempts, their items and the reschedules are append-only
(``trace_append_only`` triggers); an evidence can never be deleted: only its voiding trio
(``voided_at`` / ``voided_by_id`` / ``void_reason``) can be set, once
(``trg_delivery_evidences_integrity``).

Ownership through composite FKs (same approach as Etapas 4-6):

- an attempt repeats ``customer_id`` and points to ``(shipment_id, customer_id)``; its
  ``carrier_id`` must be the shipment's carrier and the shipment must have left the warehouse
  (``trg_delivery_attempts_integrity``, also bounds ``attempted_at``);
- an attempt item points to ``(attempt_id, customer_id)`` and ``(shipment_item_id, customer_id)``;
  that the item belongs to the SAME shipment as the attempt is checked by
  ``trg_delivery_attempt_items_integrity`` (the contract has no ``shipment_id`` column there);
- evidences and reschedules point to ``(attempt_id, shipment_id, customer_id)``.

Locations are always what the user declared (``location_source = 'DECLARED'``), never verified.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import CreatedAtMixin, UUIDPrimaryKeyMixin
from app.extensions import db

ATTEMPT_RESULTS = ("DELIVERED", "PARTIAL", "FAILED")
FAILURE_REASONS = (
    "ABSENT",
    "WRONG_ADDRESS",
    "REFUSED",
    "ADDRESS_INACCESSIBLE",
    "CLOSED",
    "OTHER",
)
EVIDENCE_TYPES = ("SIGNATURE", "PHOTO", "DOCUMENT")
EVIDENCE_IMAGE_CONTENT_TYPES = ("image/jpeg", "image/png", "image/webp")
EVIDENCE_MAX_BYTES = 10 * 1024 * 1024
LOCATION_SOURCE_DECLARED = "DECLARED"
# Tolerance (seconds) for ``attempted_at`` in the future (clock skew) - also in the trigger.
ATTEMPT_FUTURE_TOLERANCE_SECONDS = 30

QTY = sa.Numeric(18, 3)
COORD = sa.Numeric(9, 6)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def number_default(prefix: str, sequence: str) -> sa.TextClause:
    """Server default ``<prefix>000001`` from a sequence (text as PostgreSQL reflects it)."""
    return sa.text(f"trace_format_number('{prefix}'::text, nextval('{sequence}'::regclass))")


def _coordinates_checks(lat: str, lon: str) -> tuple[sa.CheckConstraint, ...]:
    return (
        sa.CheckConstraint(f"({lat} IS NULL) = ({lon} IS NULL)", name="coordinates_pair"),
        sa.CheckConstraint(
            f"({lat} IS NULL OR ({lat} BETWEEN -90 AND 90)) "
            f"AND ({lon} IS NULL OR ({lon} BETWEEN -180 AND 180))",
            name="coordinates_range",
        ),
    )


class DeliveryAttempt(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """One declared delivery attempt (INT-000001). Immutable."""

    __tablename__ = "delivery_attempts"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["shipment_id", "customer_id"],
            ["shipments.id", "shipments.customer_id"],
            name="fk_delivery_attempts_shipment_owner",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("number", name="uq_delivery_attempts_number"),
        sa.UniqueConstraint(
            "shipment_id", "attempt_number", name="uq_delivery_attempts_shipment_attempt"
        ),
        sa.UniqueConstraint(
            "customer_id", "idempotency_key", name="uq_delivery_attempts_customer_idempotency"
        ),
        sa.UniqueConstraint("id", "customer_id", name="uq_delivery_attempts_id_customer_id"),
        sa.UniqueConstraint(
            "id", "shipment_id", "customer_id", name="uq_delivery_attempts_id_shipment_customer"
        ),
        sa.Index("ix_delivery_attempts_shipment_attempted", "shipment_id", "attempted_at"),
        sa.Index("ix_delivery_attempts_customer_attempted", "customer_id", "attempted_at"),
        sa.Index("ix_delivery_attempts_carrier_attempted", "carrier_id", "attempted_at"),
        sa.CheckConstraint("attempt_number > 0", name="attempt_number_positive"),
        sa.CheckConstraint(_in("result", ATTEMPT_RESULTS), name="result_valid"),
        sa.CheckConstraint(
            "failure_reason IS NULL OR " + _in("failure_reason", FAILURE_REASONS),
            name="failure_reason_valid",
        ),
        sa.CheckConstraint(
            "result NOT IN ('DELIVERED', 'PARTIAL') "
            "OR (receiver_name IS NOT NULL AND length(trim(receiver_name)) > 0)",
            name="receiver_required",
        ),
        sa.CheckConstraint(
            "(result = 'DELIVERED' AND failure_reason IS NULL) "
            "OR (result IN ('PARTIAL', 'FAILED') AND failure_reason IS NOT NULL)",
            name="failure_reason_coherent",
        ),
        sa.CheckConstraint(
            "receiver_name IS NULL OR length(trim(receiver_name)) > 0",
            name="receiver_name_not_blank",
        ),
        sa.CheckConstraint("jsonb_typeof(delivery_address) = 'object'", name="address_is_object"),
        sa.CheckConstraint("location_source = 'DECLARED'", name="location_source_declared"),
        *_coordinates_checks("declared_latitude", "declared_longitude"),
        sa.CheckConstraint(
            "length(idempotency_key) BETWEEN 8 AND 64", name="idempotency_key_length"
        ),
    )

    number: Mapped[str] = mapped_column(
        sa.String(20),
        nullable=False,
        server_default=number_default("INT-", "delivery_attempt_number_seq"),
    )
    shipment_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    carrier_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("carriers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    attempt_number: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    result: Mapped[str] = mapped_column(sa.String(10), nullable=False)
    receiver_name: Mapped[str | None] = mapped_column(sa.String(200), nullable=True)
    receiver_document: Mapped[str | None] = mapped_column(sa.String(50), nullable=True)
    receiver_relationship: Mapped[str | None] = mapped_column(sa.String(100), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(sa.String(20), nullable=True)
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
    delivery_address: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    declared_latitude: Mapped[Decimal | None] = mapped_column(COORD, nullable=True)
    declared_longitude: Mapped[Decimal | None] = mapped_column(COORD, nullable=True)
    declared_location_text: Mapped[str | None] = mapped_column(sa.String(300), nullable=True)
    location_source: Mapped[str] = mapped_column(
        sa.String(10),
        nullable=False,
        default=LOCATION_SOURCE_DECLARED,
        server_default=LOCATION_SOURCE_DECLARED,
    )
    # RESTRICT (not SET NULL): the row is immutable.
    recorded_by_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    recorded_by_carrier_user: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.text("false")
    )
    idempotency_key: Mapped[str] = mapped_column(sa.String(64), nullable=False)

    recorded_by = relationship("User", foreign_keys=[recorded_by_id], lazy="selectin")
    items: Mapped[list[DeliveryAttemptItem]] = relationship(
        lazy="selectin",
        viewonly=True,
        order_by="DeliveryAttemptItem.id",
        primaryjoin="DeliveryAttempt.id == DeliveryAttemptItem.attempt_id",
        foreign_keys="DeliveryAttemptItem.attempt_id",
    )
    evidences: Mapped[list[DeliveryEvidence]] = relationship(
        lazy="selectin",
        viewonly=True,
        order_by="DeliveryEvidence.uploaded_at, DeliveryEvidence.id",
        primaryjoin="DeliveryAttempt.id == DeliveryEvidence.attempt_id",
        foreign_keys="DeliveryEvidence.attempt_id",
    )


class DeliveryAttemptItem(UUIDPrimaryKeyMixin, db.Model):
    """Quantity of a shipment item delivered in an attempt (> 0). Immutable."""

    __tablename__ = "delivery_attempt_items"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["attempt_id", "customer_id"],
            ["delivery_attempts.id", "delivery_attempts.customer_id"],
            name="fk_delivery_attempt_items_attempt_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["shipment_item_id", "customer_id"],
            ["shipment_items.id", "shipment_items.customer_id"],
            name="fk_delivery_attempt_items_shipment_item_owner",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "attempt_id", "shipment_item_id", name="uq_delivery_attempt_items_attempt_item"
        ),
        sa.CheckConstraint("delivered_quantity > 0", name="delivered_quantity_positive"),
    )

    attempt_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    shipment_item_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    delivered_quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)

    shipment_item = relationship(
        "ShipmentItem",
        lazy="selectin",
        viewonly=True,
        primaryjoin="DeliveryAttemptItem.shipment_item_id == ShipmentItem.id",
        foreign_keys=[shipment_item_id],
    )


class DeliveryEvidence(UUIDPrimaryKeyMixin, db.Model):
    """File proving a delivery attempt (signature, photo, document). Never deleted.

    The file and its hash remain forever; voiding only records who / when / why.
    """

    __tablename__ = "delivery_evidences"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["attempt_id", "shipment_id", "customer_id"],
            [
                "delivery_attempts.id",
                "delivery_attempts.shipment_id",
                "delivery_attempts.customer_id",
            ],
            name="fk_delivery_evidences_attempt_owner",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("stored_name", name="uq_delivery_evidences_stored_name"),
        sa.Index("ix_delivery_evidences_attempt_uploaded", "attempt_id", "uploaded_at"),
        sa.CheckConstraint(_in("evidence_type", EVIDENCE_TYPES), name="evidence_type_valid"),
        sa.CheckConstraint("length(trim(file_name)) > 0", name="file_name_not_blank"),
        sa.CheckConstraint(
            _in("content_type", EVIDENCE_IMAGE_CONTENT_TYPES)
            + " OR (evidence_type = 'DOCUMENT' AND content_type = 'application/pdf')",
            name="content_type_valid",
        ),
        sa.CheckConstraint(
            f"size_bytes > 0 AND size_bytes <= {EVIDENCE_MAX_BYTES}", name="size_valid"
        ),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        sa.CheckConstraint("location_source = 'DECLARED'", name="location_source_declared"),
        *_coordinates_checks("declared_latitude", "declared_longitude"),
        sa.CheckConstraint(
            "(voided_at IS NULL) = (voided_by_id IS NULL) "
            "AND (voided_at IS NULL) = (void_reason IS NULL) "
            "AND (void_reason IS NULL OR length(trim(void_reason)) > 0)",
            name="void_coherent",
        ),
    )

    attempt_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    shipment_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    evidence_type: Mapped[str] = mapped_column(sa.String(10), nullable=False)
    file_name: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    stored_name: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(sa.String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(sa.BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(sa.CHAR(64), nullable=False)
    description: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    captured_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    declared_latitude: Mapped[Decimal | None] = mapped_column(COORD, nullable=True)
    declared_longitude: Mapped[Decimal | None] = mapped_column(COORD, nullable=True)
    location_source: Mapped[str] = mapped_column(
        sa.String(10),
        nullable=False,
        default=LOCATION_SOURCE_DECLARED,
        server_default=LOCATION_SOURCE_DECLARED,
    )
    uploaded_by_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    voided_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    voided_by_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    void_reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)

    uploaded_by = relationship("User", foreign_keys=[uploaded_by_id], lazy="selectin")
    voided_by = relationship("User", foreign_keys=[voided_by_id], lazy="selectin")


class DeliveryReschedule(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """New delivery date after a failed / partial attempt. Immutable."""

    __tablename__ = "delivery_reschedules"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["from_attempt_id", "shipment_id", "customer_id"],
            [
                "delivery_attempts.id",
                "delivery_attempts.shipment_id",
                "delivery_attempts.customer_id",
            ],
            name="fk_delivery_reschedules_attempt_owner",
            ondelete="RESTRICT",
        ),
        sa.Index("ix_delivery_reschedules_shipment_created", "shipment_id", "created_at"),
        sa.CheckConstraint("reason IS NULL OR length(trim(reason)) > 0", name="reason_not_blank"),
    )

    shipment_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    from_attempt_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    scheduled_for: Mapped[date] = mapped_column(sa.Date, nullable=False)
    reason: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    recorded_by_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    recorded_by = relationship("User", foreign_keys=[recorded_by_id], lazy="selectin")
