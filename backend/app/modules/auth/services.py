"""Authentication business rules: login, refresh-token rotation, logout, current user."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from flask import current_app
from flask_jwt_extended import create_access_token, create_refresh_token, decode_token
from flask_jwt_extended.exceptions import JWTExtendedException
from jwt import PyJWTError
from sqlalchemy.orm import joinedload

from app.core.audit_context import set_actor
from app.core.errors import TooManyRequestsError, UnauthorizedError
from app.core.events import EventStore
from app.core.permissions import AuthContext, build_auth_context, user_can_authenticate
from app.core.security.passwords import (
    hash_password,
    needs_rehash,
    verify_dummy_password,
    verify_password,
)
from app.extensions import db
from app.modules.auth.models import AuthSession, LoginAttempt, RefreshToken
from app.modules.users.models import Role, User, UserRole

logger = logging.getLogger(__name__)

INVALID_CREDENTIALS_MESSAGE = "Email o contraseña incorrectos."
INVALID_REFRESH_MESSAGE = "La sesión no es válida o expiró. Inicie sesión nuevamente."

# Audit event types
EVENT_LOGIN_SUCCEEDED = "auth.login_succeeded"
EVENT_LOGIN_FAILED = "auth.login_failed"
EVENT_LOGIN_RATE_LIMITED = "auth.login_rate_limited"
EVENT_LOGOUT = "auth.logout"
EVENT_LOGOUT_ALL = "auth.logout_all"
EVENT_REFRESH_REUSED = "auth.refresh_token_reused"

# Session revoke reasons (auth_sessions.revoke_reason, max 40 chars)
REVOKE_LOGOUT = "logout"
REVOKE_LOGOUT_ALL = "logout_all"
REVOKE_REUSE = "refresh_token_reused"
REVOKE_USER_INACTIVE = "user_inactive"
REVOKE_USER_DISABLED = "user_disabled"
REVOKE_CUSTOMER_DISABLED = "customer_disabled"


@dataclass(frozen=True)
class ClientInfo:
    ip_address: str | None
    user_agent: str | None


@dataclass(frozen=True)
class AuthResult:
    body: dict[str, Any]
    refresh_token: str


def normalize_email(email: str) -> str:
    return email.strip().lower()


def _now() -> datetime:
    return datetime.now(UTC)


def _invalid_refresh(reason: str) -> UnauthorizedError:
    return UnauthorizedError(
        INVALID_REFRESH_MESSAGE, code="invalid_refresh_token", details={"reason": reason}
    )


# --------------------------------------------------------------------------------------------- #
# Rate limiting
# --------------------------------------------------------------------------------------------- #
def _retry_after_seconds(
    criteria: list[Any], limit: int, window: timedelta, now: datetime
) -> int | None:
    """Seconds until fewer than ``limit`` failures remain in the window (None = not blocked)."""
    nth_recent = db.session.scalar(
        sa.select(LoginAttempt.created_at)
        .where(*criteria)
        .order_by(LoginAttempt.created_at.desc())
        .offset(limit - 1)
        .limit(1)
    )
    if nth_recent is None:
        return None
    remaining = (nth_recent + window - now).total_seconds()
    return max(1, int(remaining) + 1) if remaining > 0 else None


def _check_rate_limit(email: str, ip_address: str | None) -> None:
    config = current_app.config
    window = timedelta(seconds=config["LOGIN_WINDOW_SECONDS"])
    now = db.session.scalar(sa.select(sa.func.now()))
    since = now - window

    # Per email: failures in the window since the last successful login.
    last_success = db.session.scalar(
        sa.select(sa.func.max(LoginAttempt.created_at)).where(
            LoginAttempt.email == email, LoginAttempt.succeeded.is_(True)
        )
    )
    email_since = max(since, last_success) if last_success else since
    waits = [
        _retry_after_seconds(
            [
                LoginAttempt.email == email,
                LoginAttempt.succeeded.is_(False),
                LoginAttempt.created_at > email_since,
            ],
            config["LOGIN_MAX_FAILURES_PER_EMAIL"],
            window,
            now,
        )
    ]
    if ip_address:
        waits.append(
            _retry_after_seconds(
                [
                    LoginAttempt.ip_address == ip_address,
                    LoginAttempt.succeeded.is_(False),
                    LoginAttempt.created_at > since,
                ],
                config["LOGIN_MAX_FAILURES_PER_IP"],
                window,
                now,
            )
        )
    blocked = [w for w in waits if w is not None]
    if blocked:
        retry_after = max(blocked)
        EventStore.record(
            EVENT_LOGIN_RATE_LIMITED, payload={"email": email, "retry_after": retry_after}
        )
        raise TooManyRequestsError(
            "Demasiados intentos de inicio de sesión. Intente nuevamente más tarde.",
            code="too_many_attempts",
            details={"retry_after_seconds": retry_after},
            headers={"Retry-After": str(retry_after)},
        )


# --------------------------------------------------------------------------------------------- #
# Token issuing
# --------------------------------------------------------------------------------------------- #
def _access_expires_in() -> int:
    return int(current_app.config["JWT_ACCESS_TOKEN_EXPIRES"].total_seconds())


def _refresh_lifetime() -> timedelta:
    return current_app.config["JWT_REFRESH_TOKEN_EXPIRES"]


def _issue_tokens(user: User, session: AuthSession, refresh_row: RefreshToken) -> AuthResult:
    claims = {"sid": str(session.id)}
    access_token = create_access_token(identity=str(user.id), additional_claims=claims)
    refresh_token = create_refresh_token(
        identity=str(user.id),
        additional_claims={**claims, "jti": str(refresh_row.jti)},
        expires_delta=refresh_row.expires_at - _now(),
    )
    ctx = build_auth_context(user, session.id)
    body = {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": _access_expires_in(),
        "user": build_me(user, ctx),
    }
    return AuthResult(body=body, refresh_token=refresh_token)


def _new_refresh_row(session: AuthSession) -> RefreshToken:
    row = RefreshToken(jti=uuid.uuid4(), session_id=session.id, expires_at=session.expires_at)
    db.session.add(row)
    return row


# --------------------------------------------------------------------------------------------- #
# Login
# --------------------------------------------------------------------------------------------- #
def login(email: str, password: str, client: ClientInfo) -> AuthResult:
    email = normalize_email(email)
    _check_rate_limit(email, client.ip_address)

    user = db.session.scalar(
        sa.select(User).options(joinedload(User.customer)).where(User.email == email)
    )
    if user is None:
        verify_dummy_password(password)
        failure_reason: str | None = "unknown_user"
    elif not verify_password(user.password_hash, password):
        failure_reason = "bad_password"
    elif not user_can_authenticate(user):
        failure_reason = "inactive"
    else:
        failure_reason = None

    if failure_reason is not None:
        db.session.add(LoginAttempt(email=email, ip_address=client.ip_address, succeeded=False))
        db.session.commit()
        EventStore.record(
            EVENT_LOGIN_FAILED,
            actor_user_id=user.id if user else None,
            customer_id=user.customer_id if user else None,
            payload={"email": email, "reason": failure_reason},
        )
        raise UnauthorizedError(INVALID_CREDENTIALS_MESSAGE, code="invalid_credentials")

    assert user is not None  # noqa: S101 - narrowed above
    set_actor(user.id)  # credentials verified: the audit trail attributes the login to the user
    now = _now()
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = now
    db.session.add(LoginAttempt(email=email, ip_address=client.ip_address, succeeded=True))
    session = AuthSession(
        id=uuid.uuid4(),
        user_id=user.id,
        expires_at=now + _refresh_lifetime(),
        last_used_at=now,
        ip_address=client.ip_address,
        user_agent=client.user_agent,
    )
    db.session.add(session)
    db.session.flush()
    refresh_row = _new_refresh_row(session)
    db.session.commit()

    result = _issue_tokens(user, session, refresh_row)
    EventStore.record(
        EVENT_LOGIN_SUCCEEDED,
        actor_user_id=user.id,
        customer_id=user.customer_id,
        payload={"session_id": session.id},
    )
    return result


# --------------------------------------------------------------------------------------------- #
# Refresh (rotation with reuse detection)
# --------------------------------------------------------------------------------------------- #
def _decode_refresh(token: str | None, csrf: str | None, *, allow_expired: bool = False) -> dict:
    if not token:
        raise _invalid_refresh("missing_token")
    if not csrf:
        raise _invalid_refresh("missing_csrf")
    try:
        claims = decode_token(token, csrf_value=csrf, allow_expired=allow_expired)
    except (PyJWTError, JWTExtendedException) as exc:
        reason = "csrf_mismatch" if type(exc).__name__ == "CSRFError" else "invalid_token"
        raise _invalid_refresh(reason) from exc
    if claims.get("type") != "refresh":
        raise _invalid_refresh("wrong_token_type")
    return claims


def _uuid_claim(claims: dict, key: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(claims.get(key)))
    except (TypeError, ValueError) as exc:
        raise _invalid_refresh("invalid_token") from exc


def _lock_session(session_id: uuid.UUID) -> AuthSession | None:
    return db.session.scalar(
        sa.select(AuthSession)
        .where(AuthSession.id == session_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def refresh(token: str | None, csrf: str | None, client: ClientInfo) -> AuthResult:
    claims = _decode_refresh(token, csrf)
    jti = _uuid_claim(claims, "jti")
    session_id = _uuid_claim(claims, "sid")
    user_id = _uuid_claim(claims, "sub")

    # Serialize concurrent refreshes of the same family: lock the session, then the token.
    session = _lock_session(session_id)
    if session is None or session.user_id != user_id:
        db.session.rollback()
        raise _invalid_refresh("unknown_session")
    token_row = db.session.scalar(
        sa.select(RefreshToken)
        .where(RefreshToken.jti == jti, RefreshToken.session_id == session_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    set_actor(user_id)  # the session belongs to this user (checked above)
    now = _now()
    if token_row is None:
        db.session.rollback()
        raise _invalid_refresh("unknown_token")
    if session.revoked_at is not None:
        db.session.rollback()
        raise _invalid_refresh("session_revoked")
    if session.expires_at <= now or token_row.expires_at <= now:
        db.session.rollback()
        raise _invalid_refresh("expired")

    if token_row.used_at is not None or token_row.revoked_at is not None:
        # A rotated token presented again: assume theft and kill the whole family.
        session.revoked_at = now
        session.revoke_reason = REVOKE_REUSE
        db.session.commit()
        user = db.session.get(User, user_id)
        EventStore.record(
            EVENT_REFRESH_REUSED,
            actor_user_id=user_id,
            customer_id=user.customer_id if user else None,
            payload={"session_id": session_id, "jti": jti, "ip_address": client.ip_address},
        )
        raise UnauthorizedError(
            "Se detectó la reutilización de un token de sesión. La sesión fue revocada.",
            code="refresh_token_reused",
        )

    user = db.session.scalar(
        sa.select(User).options(joinedload(User.customer)).where(User.id == user_id)
    )
    if not user_can_authenticate(user):
        session.revoked_at = now
        session.revoke_reason = REVOKE_USER_INACTIVE
        db.session.commit()
        raise _invalid_refresh("user_inactive")

    token_row.used_at = now
    session.last_used_at = now
    session.expires_at = now + _refresh_lifetime()  # sliding session lifetime
    new_row = _new_refresh_row(session)
    db.session.commit()
    assert user is not None  # noqa: S101 - checked by user_can_authenticate
    return _issue_tokens(user, session, new_row)


# --------------------------------------------------------------------------------------------- #
# Logout
# --------------------------------------------------------------------------------------------- #
def logout(token: str | None, csrf: str | None) -> None:
    """Revoke the session of the refresh cookie. No cookie (or unusable token) -> no-op."""
    if not token:
        return
    try:
        claims = _decode_refresh(token, csrf, allow_expired=True)
    except UnauthorizedError as exc:
        if exc.details.get("reason") in {"missing_csrf", "csrf_mismatch"}:
            raise
        return  # forged/garbled token: nothing to revoke, cookies are cleared anyway
    session_id = _uuid_claim(claims, "sid")
    session = _lock_session(session_id)
    if session is None or session.revoked_at is not None:
        db.session.rollback()
        return
    session.revoked_at = _now()
    session.revoke_reason = REVOKE_LOGOUT
    db.session.commit()
    user = db.session.get(User, session.user_id)
    EventStore.record(
        EVENT_LOGOUT,
        actor_user_id=session.user_id,
        customer_id=user.customer_id if user else None,
        payload={"session_id": session_id},
    )


def revoke_user_sessions(user_ids: list[uuid.UUID] | uuid.UUID, reason: str) -> int:
    """Revoke every active session of the given user(s). Does NOT commit."""
    ids = [user_ids] if isinstance(user_ids, uuid.UUID) else list(user_ids)
    if not ids:
        return 0
    result = db.session.execute(
        sa.update(AuthSession)
        .where(AuthSession.user_id.in_(ids), AuthSession.revoked_at.is_(None))
        .values(revoked_at=sa.func.now(), revoke_reason=reason)
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)


def logout_all(ctx: AuthContext) -> int:
    count = revoke_user_sessions(ctx.user_id, REVOKE_LOGOUT_ALL)
    db.session.commit()
    EventStore.record(
        EVENT_LOGOUT_ALL,
        actor_user_id=ctx.user_id,
        customer_id=ctx.owner_customer_id,
        payload={"revoked_sessions": count},
    )
    return count


# --------------------------------------------------------------------------------------------- #
# Current user
# --------------------------------------------------------------------------------------------- #
def build_me(user: User, ctx: AuthContext) -> dict[str, Any]:
    rows = db.session.execute(
        sa.select(Role.id, Role.name, UserRole.customer_id)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user.id, Role.is_active.is_(True))
        .order_by(Role.name, UserRole.id)
    ).all()
    customer = user.customer
    carrier = user.carrier
    return {
        "id": user.id,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "full_name": f"{user.first_name} {user.last_name}".strip(),
        "is_active": user.is_active,
        "is_verified": user.is_verified,
        "user_type": "internal" if user.is_internal else "external",
        "customer": (
            {"id": customer.id, "business_name": customer.business_name} if customer else None
        ),
        "carrier": {"id": carrier.id, "name": carrier.name} if carrier else None,
        "roles": [{"id": rid, "name": name, "customer_id": cid} for rid, name, cid in rows],
        "permissions": ctx.permission_codes,
    }


def get_me(ctx: AuthContext) -> dict[str, Any]:
    user = db.session.scalar(
        sa.select(User).options(joinedload(User.customer)).where(User.id == ctx.user_id)
    )
    assert user is not None  # noqa: S101 - authenticate_request loaded it
    return build_me(user, ctx)
