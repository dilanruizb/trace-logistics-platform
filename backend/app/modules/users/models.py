"""Users, roles and permissions (RBAC with per-customer scope)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.extensions import db

if TYPE_CHECKING:
    from app.modules.carriers.models import Carrier
    from app.modules.customers.models import Customer


class User(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Platform user.

    ``customer_id`` and ``carrier_id`` both NULL = internal user (logistics operator staff);
    ``customer_id`` NOT NULL = external user of that customer; ``carrier_id`` NOT NULL = external
    user of that carrier (Etapa 6). They are mutually exclusive (``ck_users_scope_exclusive``) and
    ``carrier_id`` is immutable once created (``trg_users_carrier_immutable``). Which roles a
    carrier user may hold (only CARRIER) is enforced by the services, not by the database.
    """

    __tablename__ = "users"
    __table_args__ = (
        sa.CheckConstraint("email = lower(email)", name="email_lowercase"),
        sa.CheckConstraint("customer_id IS NULL OR carrier_id IS NULL", name="scope_exclusive"),
    )

    email: Mapped[str] = mapped_column(sa.String(254), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    first_name: Mapped[str] = mapped_column(sa.String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(sa.String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )
    is_verified: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.text("false")
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    carrier_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("carriers.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    last_login_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )

    customer: Mapped[Customer | None] = relationship(foreign_keys=[customer_id])
    carrier: Mapped[Carrier | None] = relationship(foreign_keys=[carrier_id])
    role_assignments: Mapped[list[UserRole]] = relationship(
        back_populates="user",
        foreign_keys="UserRole.user_id",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @property
    def is_internal(self) -> bool:
        return self.customer_id is None and self.carrier_id is None

    @property
    def is_carrier_user(self) -> bool:
        return self.carrier_id is not None

    def __repr__(self) -> str:
        return f"<User {self.id} {self.email}>"


class Permission(db.Model):
    """Atomic permission (``<resource>.<action>``). Endpoints require permissions, never roles."""

    __tablename__ = "permissions"
    __table_args__ = (sa.CheckConstraint("code ~ '^[a-z_]+\\.[a-z_]+$'", name="code_format"),)

    id: Mapped[int] = mapped_column(sa.Integer, sa.Identity(), primary_key=True)
    code: Mapped[str] = mapped_column(sa.String(80), nullable=False, unique=True)
    description: Mapped[str] = mapped_column(sa.String(255), nullable=False)

    def __repr__(self) -> str:
        return f"<Permission {self.code}>"


class RolePermission(db.Model):
    """Association role <-> permission."""

    __tablename__ = "role_permissions"

    role_id: Mapped[int] = mapped_column(
        sa.Integer, sa.ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )
    permission_id: Mapped[int] = mapped_column(
        sa.Integer,
        sa.ForeignKey("permissions.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )


class Role(TimestampMixin, db.Model):
    """Named set of permissions. Master data: deactivated with ``is_active``."""

    __tablename__ = "roles"
    __table_args__ = (sa.CheckConstraint("name ~ '^[A-Z][A-Z0-9_]*$'", name="name_format"),)

    id: Mapped[int] = mapped_column(sa.Integer, sa.Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(sa.String(50), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(sa.String(255), nullable=True)
    is_system_role: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.text("false")
    )
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )

    permissions: Mapped[list[Permission]] = relationship(
        secondary="role_permissions", order_by="Permission.code"
    )

    def __repr__(self) -> str:
        return f"<Role {self.name}>"


class UserRole(CreatedAtMixin, db.Model):
    """Role assigned to a user, globally (``customer_id`` NULL) or for a single customer.

    The database enforces (trigger ``trg_user_roles_customer_scope``) that external users can only
    hold roles scoped to their own customer.
    """

    __tablename__ = "user_roles"
    __table_args__ = (
        sa.UniqueConstraint(
            "user_id",
            "role_id",
            "customer_id",
            name="uq_user_roles_user_id_role_id_customer_id",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[int] = mapped_column(sa.Integer, sa.Identity(), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role_id: Mapped[int] = mapped_column(
        sa.Integer, sa.ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    assigned_by_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    user: Mapped[User] = relationship(back_populates="role_assignments", foreign_keys=[user_id])
    role: Mapped[Role] = relationship()
    customer: Mapped[Customer | None] = relationship(foreign_keys=[customer_id])
    assigned_by: Mapped[User | None] = relationship(foreign_keys=[assigned_by_id])

    def __repr__(self) -> str:
        return (
            f"<UserRole {self.id} user={self.user_id} role={self.role_id} "
            f"customer={self.customer_id}>"
        )
