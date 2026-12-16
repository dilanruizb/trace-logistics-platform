"""Lots (batches) and serial numbers. Both belong to a product and to its owner customer."""

from __future__ import annotations

import uuid
from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import AuditUserMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.extensions import db

LOT_STATUSES = ("ACTIVE", "QUARANTINE", "BLOCKED", "INACTIVE")
SERIAL_STATUSES = ("ACTIVE", "BLOCKED", "INACTIVE")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Lot(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    __tablename__ = "product_lots"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_product_lots_product_owner",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        # Target of the (lot_id, product_id) FKs of receipts and inventory (Etapa 4).
        sa.UniqueConstraint("id", "product_id", name="uq_product_lots_id_product_id"),
        sa.Index(
            "uq_product_lots_product_code", "product_id", sa.text("upper(lot_code)"), unique=True
        ),
        sa.CheckConstraint("lot_code ~ '^[!-~]+$'", name="lot_code_format"),
        sa.CheckConstraint(_in("status", LOT_STATUSES), name="status_valid"),
        sa.CheckConstraint(
            "manufactured_on IS NULL OR expires_on IS NULL OR expires_on >= manufactured_on",
            name="expires_after_manufactured",
        ),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    lot_code: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    manufactured_on: Mapped[date | None] = mapped_column(sa.Date, nullable=True)
    expires_on: Mapped[date | None] = mapped_column(sa.Date, nullable=True, index=True)
    status: Mapped[str] = mapped_column(
        sa.String(12), nullable=False, default="ACTIVE", server_default="ACTIVE"
    )
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)

    product = relationship(
        "Product",
        lazy="selectin",
        viewonly=True,
        primaryjoin="Lot.product_id == Product.id",
        foreign_keys=[product_id],
    )


class Serial(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    __tablename__ = "product_serials"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_product_serials_product_owner",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        # Target of the (serial_id, product_id) FKs of receipts and inventory (Etapa 4).
        sa.UniqueConstraint("id", "product_id", name="uq_product_serials_id_product_id"),
        sa.Index(
            "uq_product_serials_product_number",
            "product_id",
            sa.text("upper(serial_number)"),
            unique=True,
        ),
        sa.CheckConstraint("serial_number ~ '^[!-~]+$'", name="serial_number_format"),
        sa.CheckConstraint(_in("status", SERIAL_STATUSES), name="status_valid"),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    serial_number: Mapped[str] = mapped_column(sa.String(128), nullable=False)
    status: Mapped[str] = mapped_column(
        sa.String(12), nullable=False, default="ACTIVE", server_default="ACTIVE"
    )
    registered_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)

    product = relationship(
        "Product",
        lazy="selectin",
        viewonly=True,
        primaryjoin="Serial.product_id == Product.id",
        foreign_keys=[product_id],
    )
