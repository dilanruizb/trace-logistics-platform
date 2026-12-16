"""Customers (commercial clients of the logistics operator)."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models_base import TimestampMixin, UUIDPrimaryKeyMixin
from app.extensions import db


class Customer(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Commercial client. Master data: deactivated with ``is_active``, never physically deleted."""

    __tablename__ = "customers"
    __table_args__ = (
        sa.CheckConstraint("length(trim(business_name)) > 0", name="business_name_not_blank"),
        sa.CheckConstraint("length(trim(tax_identifier)) > 0", name="tax_identifier_not_blank"),
    )

    business_name: Mapped[str] = mapped_column(sa.String(200), nullable=False, index=True)
    tax_identifier: Mapped[str] = mapped_column(sa.String(32), nullable=False, unique=True)
    email: Mapped[str | None] = mapped_column(sa.String(254), nullable=True)
    phone: Mapped[str | None] = mapped_column(sa.String(40), nullable=True)
    address: Mapped[str | None] = mapped_column(sa.String(300), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )

    def __repr__(self) -> str:
        return f"<Customer {self.id} {self.tax_identifier}>"
