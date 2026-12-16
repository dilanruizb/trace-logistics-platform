"""Authentication persistence: sessions (refresh-token families), refresh tokens, login attempts."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import CreatedAtMixin, UUIDPrimaryKeyMixin
from app.extensions import db

if TYPE_CHECKING:
    from app.modules.users.models import User


class AuthSession(UUIDPrimaryKeyMixin, CreatedAtMixin, db.Model):
    """Login session = family of rotated refresh tokens. Revoking it invalidates the family."""

    __tablename__ = "auth_sessions"
    __table_args__ = (sa.CheckConstraint("expires_at > created_at", name="expires_after_created"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    last_used_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(sa.String(40), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(sa.String(255), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(sa.String(45), nullable=True)

    user: Mapped[User] = relationship()
    refresh_tokens: Mapped[list[RefreshToken]] = relationship(
        back_populates="session", cascade="all, delete-orphan", passive_deletes=True
    )

    def __repr__(self) -> str:
        return f"<AuthSession {self.id} user={self.user_id}>"


class RefreshToken(db.Model):
    """Single refresh token (identified by its JWT ``jti``) within a session."""

    __tablename__ = "auth_refresh_tokens"

    jti: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("auth_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    issued_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)

    session: Mapped[AuthSession] = relationship(back_populates="refresh_tokens")

    def __repr__(self) -> str:
        return f"<RefreshToken {self.jti} session={self.session_id}>"


class LoginAttempt(CreatedAtMixin, db.Model):
    """Login attempt (successful or not), used for rate limiting by email and by IP."""

    __tablename__ = "auth_login_attempts"
    __table_args__ = (
        sa.Index("ix_auth_login_attempts_email_created_at", "email", "created_at"),
        sa.Index("ix_auth_login_attempts_ip_address_created_at", "ip_address", "created_at"),
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True)
    email: Mapped[str] = mapped_column(sa.String(254), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(sa.String(45), nullable=True)
    succeeded: Mapped[bool] = mapped_column(sa.Boolean, nullable=False)

    def __repr__(self) -> str:
        return f"<LoginAttempt {self.id} {self.email} ok={self.succeeded}>"
