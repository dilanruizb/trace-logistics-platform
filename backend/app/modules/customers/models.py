"""Customers (commercial clients of the logistics operator) and their contacts."""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models_base import AuditUserMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.extensions import db


class Customer(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Commercial client. Master data: deactivated with ``is_active``, never physically deleted."""

    __tablename__ = "customers"
    __table_args__ = (
        sa.CheckConstraint("length(trim(business_name)) > 0", name="business_name_not_blank"),
        sa.CheckConstraint("length(trim(tax_identifier)) > 0", name="tax_identifier_not_blank"),
        sa.CheckConstraint("country_code ~ '^[A-Z]{2}$'", name="country_code_format"),
    )

    business_name: Mapped[str] = mapped_column(sa.String(200), nullable=False, index=True)
    trade_name: Mapped[str | None] = mapped_column(sa.String(200), nullable=True)
    tax_identifier: Mapped[str] = mapped_column(sa.String(32), nullable=False, unique=True)
    email: Mapped[str | None] = mapped_column(sa.String(254), nullable=True)
    phone: Mapped[str | None] = mapped_column(sa.String(40), nullable=True)
    address: Mapped[str | None] = mapped_column(sa.String(300), nullable=True)
    city: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    province: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    country_code: Mapped[str] = mapped_column(
        sa.String(2), nullable=False, default="AR", server_default="AR"
    )
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )

    def __repr__(self) -> str:
        return f"<Customer {self.id} {self.tax_identifier}>"


class CustomerContact(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Contact person of a customer. At most one active primary contact per customer."""

    __tablename__ = "customer_contacts"
    __table_args__ = (
        sa.CheckConstraint("length(trim(full_name)) > 0", name="full_name_not_blank"),
        sa.CheckConstraint("NOT is_primary OR is_active", name="primary_must_be_active"),
        sa.Index(
            "uq_customer_contacts_primary",
            "customer_id",
            unique=True,
            postgresql_where=sa.text("is_primary"),
        ),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    full_name: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    position: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    email: Mapped[str | None] = mapped_column(sa.String(254), nullable=True)
    phone: Mapped[str | None] = mapped_column(sa.String(40), nullable=True)
    is_primary: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.text("false")
    )
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )
    notes: Mapped[str | None] = mapped_column(sa.String(1000), nullable=True)
