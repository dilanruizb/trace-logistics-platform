"""Product categories.

``customer_id`` NULL = general category (shared by every customer). A child category always
belongs to the same scope as its parent, or is customer specific under a general parent.
Cycles, scope and depth are validated by the service and enforced by a trigger.
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import AuditUserMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.extensions import db

MAX_CATEGORY_DEPTH = 6  # levels (root = level 1)


class Category(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    __tablename__ = "product_categories"
    __table_args__ = (
        sa.CheckConstraint("length(trim(name)) > 0", name="name_not_blank"),
        sa.CheckConstraint("parent_id IS NULL OR parent_id <> id", name="not_own_parent"),
        sa.Index(
            "uq_product_categories_scope_parent_name",
            "customer_id",
            "parent_id",
            sa.text("lower(name)"),
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )

    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid,
        sa.ForeignKey("product_categories.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(sa.String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )

    customer = relationship("Customer", lazy="selectin")
    parent = relationship("Category", remote_side="Category.id", lazy="select")
