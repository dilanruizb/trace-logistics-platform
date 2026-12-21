"""Application configuration, read from environment variables."""

from __future__ import annotations

import os
import tempfile
from datetime import timedelta
from pathlib import Path
from typing import ClassVar

# backend/uploads (ignored by git); in the container the backend lives in /app.
DEFAULT_UPLOAD_DIR = str(Path(__file__).resolve().parents[2] / "uploads")
EVIDENCE_MAX_UPLOAD_BYTES = 10 * 1024 * 1024
# Whole request limit: the 10 MB file plus the multipart envelope and the form fields.
MAX_REQUEST_BYTES = EVIDENCE_MAX_UPLOAD_BYTES + 1024 * 1024

INSECURE_SECRET_VALUES = frozenset({"", "change-me", "changeme", "secret", "dev"})
MIN_SECRET_LENGTH = 32


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(f"La variable de entorno {name} debe ser un entero.") from exc


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    value = raw.lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise RuntimeError(f"La variable de entorno {name} debe ser booleana (true/false).")


def _env_list(name: str, default: str = "") -> list[str]:
    raw = _env(name, default) or ""
    return [item.strip() for item in raw.split(",") if item.strip()]


def parse_carrier_secrets(raw: str | None) -> dict[str, str]:
    """``"ACME=s1,OTHER=s2"`` -> ``{"ACME": "s1", "OTHER": "s2"}`` (bad items skipped)."""
    secrets: dict[str, str] = {}
    for item in (raw or "").split(","):
        code, separator, secret = item.partition("=")
        code, secret = code.strip().upper(), secret.strip()
        if separator and code and secret:
            secrets[code] = secret
    return secrets


class Config:
    """Base configuration shared by every environment.

    Values are read from the environment when the class is instantiated (not at import
    time), so each ``create_app()`` call sees the current environment.
    """

    APP_ENV = "development"
    DEBUG = False
    TESTING = False
    DATABASE_URL_ENV = "DATABASE_URL"

    # OpenAPI / flask-smorest
    API_TITLE = "TRACE API"
    API_VERSION = "v1"
    OPENAPI_VERSION = "3.0.3"
    OPENAPI_URL_PREFIX = "/api/docs"
    OPENAPI_JSON_PATH = "openapi.json"
    OPENAPI_SWAGGER_UI_PATH = "/swagger"
    OPENAPI_SWAGGER_UI_URL = "https://cdn.jsdelivr.net/npm/swagger-ui-dist/"

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # JWT: the access token travels ONLY in ``Authorization: Bearer`` (enforced per endpoint);
    # the refresh token travels ONLY in an HttpOnly cookie scoped to /api/v1/auth, protected by
    # flask-jwt-extended's double-submit CSRF (cookie ``trace_csrf_refresh`` + ``X-CSRF-TOKEN``).
    JWT_TOKEN_LOCATION = ("headers", "cookies")
    JWT_HEADER_NAME = "Authorization"
    JWT_HEADER_TYPE = "Bearer"
    JWT_REFRESH_COOKIE_NAME = "trace_refresh_token"
    JWT_REFRESH_COOKIE_PATH = "/api/v1/auth"
    JWT_COOKIE_SAMESITE = "Strict"
    JWT_SESSION_COOKIE = False
    JWT_COOKIE_CSRF_PROTECT = True
    JWT_CSRF_IN_COOKIES = True
    JWT_CSRF_CHECK_FORM = False
    JWT_REFRESH_CSRF_COOKIE_NAME = "trace_csrf_refresh"
    JWT_REFRESH_CSRF_COOKIE_PATH = "/"
    JWT_REFRESH_CSRF_HEADER_NAME = "X-CSRF-TOKEN"
    # Access cookies are never set; keep their names distinct anyway.
    JWT_ACCESS_COOKIE_NAME = "trace_access_token_unused"
    JWT_ACCESS_CSRF_COOKIE_NAME = "trace_csrf_access_unused"

    # Default for JWT_COOKIE_SECURE when the env var is not set (overridden per environment).
    COOKIE_SECURE_DEFAULT = False

    # Password hashing (argon2id). ``None`` = argon2-cffi defaults (RFC 9106 low-memory profile).
    PASSWORD_HASH_PARAMS: ClassVar[dict[str, int] | None] = None

    # Demo seed password default (only honoured outside production).
    SEED_DEMO_PASSWORD_DEFAULT: str | None = "Trace-Demo-2026!"  # noqa: S105 - dev/test only

    def __init__(self) -> None:
        self.SECRET_KEY = _env("SECRET_KEY", "change-me")

        # JWT
        self.JWT_SECRET_KEY = _env("JWT_SECRET_KEY", "change-me")
        self.JWT_ACCESS_TOKEN_EXPIRES = timedelta(minutes=_env_int("JWT_ACCESS_TOKEN_MINUTES", 15))
        self.JWT_REFRESH_TOKEN_EXPIRES = timedelta(days=_env_int("JWT_REFRESH_TOKEN_DAYS", 7))
        self.JWT_COOKIE_SECURE = _env_bool("JWT_COOKIE_SECURE", self.COOKIE_SECURE_DEFAULT)

        # Login rate limiting (failed attempts in a sliding window)
        self.LOGIN_MAX_FAILURES_PER_EMAIL = _env_int("LOGIN_MAX_FAILURES_PER_EMAIL", 5)
        self.LOGIN_MAX_FAILURES_PER_IP = _env_int("LOGIN_MAX_FAILURES_PER_IP", 20)
        self.LOGIN_WINDOW_SECONDS = _env_int("LOGIN_WINDOW_SECONDS", 15 * 60)

        # Number of trusted reverse proxies in front of the app (X-Forwarded-For). 0 = none:
        # the client IP (used for login rate limiting and audit) is the socket peer address.
        self.TRUSTED_PROXY_COUNT = _env_int("TRUSTED_PROXY_COUNT", 0)

        # Logging
        self.LOG_LEVEL = (_env("LOG_LEVEL", "INFO") or "INFO").upper()

        # Demo seed
        self.SEED_DEMO_PASSWORD = _env("SEED_DEMO_PASSWORD", self.SEED_DEMO_PASSWORD_DEFAULT)

        # PostgreSQL
        self.SQLALCHEMY_DATABASE_URI = _env(self.DATABASE_URL_ENV)
        # hide_parameters: never echo bound SQL parameters (emails, hashes) into logs/tracebacks.
        self.SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "hide_parameters": not self.DEBUG}

        # MongoDB
        self.MONGO_URI = _env("MONGO_URI")
        self.MONGO_DB = self._mongo_db_name()

        # CORS
        self.CORS_ORIGINS = _env_list("CORS_ORIGINS", "http://localhost:5173")

        # Carrier tracking webhooks (Etapa 6): ``CODE=secret,CODE2=secret2``. Empty = none: the
        # webhook answers 404 for every carrier. Secrets are never logged nor returned.
        self.CARRIER_WEBHOOK_SECRETS = parse_carrier_secrets(_env("CARRIER_WEBHOOK_SECRETS"))

        # File uploads (receipt evidences). Requests above MAX_CONTENT_LENGTH -> 413.
        self.UPLOAD_DIR = _env("UPLOAD_DIR", self._default_upload_dir())
        self.MAX_CONTENT_LENGTH = MAX_REQUEST_BYTES
        self.EVIDENCE_MAX_BYTES = EVIDENCE_MAX_UPLOAD_BYTES

        # Deliveries (Etapa 7): failed / partial attempts allowed before a shipment can only be
        # returned (no more reschedules). At least 1.
        self.DELIVERY_MAX_ATTEMPTS = max(1, _env_int("DELIVERY_MAX_ATTEMPTS", 3))

        # Reports (Etapa 10): an export with more rows than this -> 422 ``export_too_large``.
        self.EXPORT_MAX_ROWS = max(1, _env_int("EXPORT_MAX_ROWS", 50000))

        # Notifications (Etapa 11). Email only through SMTP: without ``SMTP_HOST`` the email
        # channel is disabled and deliveries are SKIPPED (never reported as sent).
        self.SMTP_HOST = _env("SMTP_HOST")
        self.SMTP_PORT = _env_int("SMTP_PORT", 587)
        self.SMTP_USER = _env("SMTP_USER")
        self.SMTP_PASSWORD = _env("SMTP_PASSWORD")
        self.SMTP_FROM = _env("SMTP_FROM")
        self.SMTP_STARTTLS = _env_bool("SMTP_STARTTLS", True)
        self.NOTIFY_MAX_ATTEMPTS = max(1, _env_int("NOTIFY_MAX_ATTEMPTS", 6))
        self.NOTIFY_BATCH_SIZE = max(1, _env_int("NOTIFY_BATCH_SIZE", 50))
        self.NOTIFY_POLL_SECONDS = max(1, _env_int("NOTIFY_POLL_SECONDS", 5))
        self.NOTIFY_TIMEOUT_SECONDS = max(1, _env_int("NOTIFY_TIMEOUT_SECONDS", 10))

        # Outbound webhooks (Etapa 11). Private/loopback/link-local destinations are blocked
        # unless ``INTEGRATIONS_ALLOW_PRIVATE_HOSTS`` (never allowed in production). ``https`` is
        # mandatory in production.
        self.INTEGRATIONS_ALLOW_PRIVATE_HOSTS = _env_bool("INTEGRATIONS_ALLOW_PRIVATE_HOSTS", False)
        self.INTEGRATIONS_REQUIRE_HTTPS = self.APP_ENV == "production"

    def _default_upload_dir(self) -> str:
        return DEFAULT_UPLOAD_DIR

    def _mongo_db_name(self) -> str:
        return _env("MONGO_DB", "trace_events") or "trace_events"

    def validate(self) -> None:
        """Hook for environment-specific startup checks."""


class DevelopmentConfig(Config):
    APP_ENV = "development"
    DEBUG = True


class TestingConfig(Config):
    APP_ENV = "testing"
    TESTING = True
    DATABASE_URL_ENV = "TEST_DATABASE_URL"
    # Fast argon2 parameters: tests hash many passwords. Never used outside testing.
    PASSWORD_HASH_PARAMS: ClassVar[dict[str, int] | None] = {
        "time_cost": 1,
        "memory_cost": 8 * 1024,
        "parallelism": 1,
    }

    def _mongo_db_name(self) -> str:
        return _env("MONGO_TEST_DB", "trace_events_test") or "trace_events_test"

    def _default_upload_dir(self) -> str:
        # Never write test files next to the real evidences.
        return str(Path(tempfile.gettempdir()) / "trace-test-uploads")


class ProductionConfig(Config):
    APP_ENV = "production"
    COOKIE_SECURE_DEFAULT = True
    SEED_DEMO_PASSWORD_DEFAULT = None

    def __init__(self) -> None:
        super().__init__()
        # Swagger UI (served from a CDN) is opt-in in production; the OpenAPI JSON stays available.
        if not _env_bool("API_DOCS_ENABLED", False):
            self.OPENAPI_SWAGGER_UI_PATH = None

    def validate(self) -> None:
        errors: list[str] = []
        if self.SECRET_KEY and self.SECRET_KEY == self.JWT_SECRET_KEY:
            errors.append("JWT_SECRET_KEY debe ser distinto de SECRET_KEY.")
        if not self.JWT_COOKIE_SECURE:
            errors.append("JWT_COOKIE_SECURE debe ser true en producción (cookies solo por HTTPS).")
        if not self.CORS_ORIGINS:
            errors.append("CORS_ORIGINS es obligatorio en producción.")
        for origin in self.CORS_ORIGINS:
            if origin == "*" or not origin.startswith("https://"):
                errors.append(
                    f"CORS_ORIGINS solo admite orígenes https explícitos (recibido {origin!r})."
                )
        for key in ("SECRET_KEY", "JWT_SECRET_KEY"):
            value = getattr(self, key) or ""
            if value.lower() in INSECURE_SECRET_VALUES:
                errors.append(f"{key} no está definido o usa un valor por defecto inseguro.")
            elif len(value) < MIN_SECRET_LENGTH:
                errors.append(f"{key} debe tener al menos {MIN_SECRET_LENGTH} caracteres.")
        if not self.SQLALCHEMY_DATABASE_URI:
            errors.append("DATABASE_URL es obligatorio en producción.")
        if not self.MONGO_URI:
            errors.append("MONGO_URI es obligatorio en producción.")
        if self.INTEGRATIONS_ALLOW_PRIVATE_HOSTS:
            errors.append("INTEGRATIONS_ALLOW_PRIVATE_HOSTS no se admite en producción.")
        if errors:
            raise RuntimeError("Configuración de producción inválida: " + " ".join(errors))


CONFIG_BY_NAME: dict[str, type[Config]] = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def get_config(config_name: str | None = None) -> Config:
    """Build and validate the config for ``config_name`` (defaults to ``APP_ENV``)."""
    name = (config_name or _env("APP_ENV", "development") or "development").lower()
    try:
        config_class = CONFIG_BY_NAME[name]
    except KeyError as exc:
        valid = ", ".join(CONFIG_BY_NAME)
        raise RuntimeError(f"APP_ENV inválido: {name!r}. Valores válidos: {valid}.") from exc
    config = config_class()
    config.validate()
    return config
