"""Password hashing with argon2id (argon2-cffi) and the password policy.

- ``hash_password`` / ``verify_password`` / ``needs_rehash``.
- ``verify_dummy_password`` burns the same CPU time as a real verification, so login takes
  about as long whether the email exists or not (no user enumeration by timing).
"""

from __future__ import annotations

import re
from functools import lru_cache

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from flask import current_app, has_app_context

PASSWORD_MIN_LENGTH = 10
PASSWORD_MAX_LENGTH = 128
_LETTER_RE = re.compile(r"[^\W\d_]", re.UNICODE)
_DIGIT_RE = re.compile(r"\d")
_DUMMY_SECRET = "trace-dummy-password-for-constant-time-1"  # noqa: S105 - not a credential


def _params() -> tuple[tuple[str, int], ...]:
    params = None
    if has_app_context():
        params = current_app.config.get("PASSWORD_HASH_PARAMS")
    return tuple(sorted((params or {}).items()))


@lru_cache(maxsize=4)
def _hasher_for(params: tuple[tuple[str, int], ...]) -> PasswordHasher:
    return PasswordHasher(type=Type.ID, **dict(params))


@lru_cache(maxsize=4)
def _dummy_hash_for(params: tuple[tuple[str, int], ...]) -> str:
    return _hasher_for(params).hash(_DUMMY_SECRET)


def _hasher() -> PasswordHasher:
    return _hasher_for(_params())


def hash_password(password: str) -> str:
    return _hasher().hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher().verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def verify_dummy_password(password: str) -> bool:
    """Verify against a fixed dummy hash (always False). Used when the user does not exist."""
    params = _params()
    verify_password(_dummy_hash_for(params), password)
    return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher().check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def password_policy_errors(password: str) -> list[str]:
    """Return the list of policy violations (empty list = valid)."""
    errors: list[str] = []
    if len(password) < PASSWORD_MIN_LENGTH or len(password) > PASSWORD_MAX_LENGTH:
        errors.append(
            f"La contraseña debe tener entre {PASSWORD_MIN_LENGTH} y "
            f"{PASSWORD_MAX_LENGTH} caracteres."
        )
    if not _LETTER_RE.search(password):
        errors.append("La contraseña debe contener al menos una letra.")
    if not _DIGIT_RE.search(password):
        errors.append("La contraseña debe contener al menos un número.")
    return errors
