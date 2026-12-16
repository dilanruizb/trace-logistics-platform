"""Application configuration, read from environment variables."""

from __future__ import annotations

import os
from datetime import timedelta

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


def _env_list(name: str, default: str = "") -> list[str]:
    raw = _env(name, default) or ""
    return [item.strip() for item in raw.split(",") if item.strip()]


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
    JWT_TOKEN_LOCATION = ("headers",)

    def __init__(self) -> None:
        self.SECRET_KEY = _env("SECRET_KEY", "change-me")

        # JWT
        self.JWT_SECRET_KEY = _env("JWT_SECRET_KEY", "change-me")
        self.JWT_ACCESS_TOKEN_EXPIRES = timedelta(minutes=_env_int("JWT_ACCESS_TOKEN_MINUTES", 15))
        self.JWT_REFRESH_TOKEN_EXPIRES = timedelta(days=_env_int("JWT_REFRESH_TOKEN_DAYS", 7))

        # PostgreSQL
        self.SQLALCHEMY_DATABASE_URI = _env(self.DATABASE_URL_ENV)
        self.SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

        # MongoDB
        self.MONGO_URI = _env("MONGO_URI")
        self.MONGO_DB = _env("MONGO_DB", "trace_events")

        # CORS
        self.CORS_ORIGINS = _env_list("CORS_ORIGINS", "http://localhost:5173")

    def validate(self) -> None:
        """Hook for environment-specific startup checks."""


class DevelopmentConfig(Config):
    APP_ENV = "development"
    DEBUG = True


class TestingConfig(Config):
    APP_ENV = "testing"
    TESTING = True
    DATABASE_URL_ENV = "TEST_DATABASE_URL"


class ProductionConfig(Config):
    APP_ENV = "production"

    def validate(self) -> None:
        errors: list[str] = []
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
