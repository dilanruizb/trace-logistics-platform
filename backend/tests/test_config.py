import pytest

from app import create_app
from app.core import config as config_module
from app.core.config import ProductionConfig, get_config

STRONG = "x" * 48


@pytest.fixture
def prod_env(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", STRONG)
    monkeypatch.setenv("JWT_SECRET_KEY", STRONG + "jwt")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost:5432/trace")
    monkeypatch.setenv("MONGO_URI", "mongodb://u:p@localhost:27017/?authSource=admin")
    monkeypatch.setenv("CORS_ORIGINS", "https://trace.example.com")
    monkeypatch.delenv("JWT_COOKIE_SECURE", raising=False)
    monkeypatch.delenv("API_DOCS_ENABLED", raising=False)
    return monkeypatch


@pytest.mark.parametrize("key", ["SECRET_KEY", "JWT_SECRET_KEY"])
@pytest.mark.parametrize("value", ["change-me", "too-short-secret", ""])
def test_production_rejects_insecure_secrets(prod_env, key, value):
    prod_env.setenv(key, value)

    with pytest.raises(RuntimeError, match=key):
        get_config("production")


def test_production_rejects_missing_secret(prod_env):
    prod_env.delenv("JWT_SECRET_KEY")

    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        get_config("production")


@pytest.mark.parametrize("key", ["DATABASE_URL", "MONGO_URI"])
def test_production_requires_connection_strings(prod_env, key):
    prod_env.delenv(key)

    with pytest.raises(RuntimeError, match=key):
        get_config("production")


def test_production_app_does_not_start_with_default_secrets(prod_env):
    prod_env.setenv("SECRET_KEY", "change-me")

    with pytest.raises(RuntimeError):
        create_app("production")


def test_production_accepts_strong_secrets(prod_env):
    config = get_config("production")

    assert isinstance(config, ProductionConfig)
    assert config.SECRET_KEY == STRONG
    assert config.DEBUG is False


def test_production_app_starts_with_strong_secrets(prod_env):
    app = create_app("production")

    assert app.config["APP_ENV"] == "production"
    assert app.config["TESTING"] is False


def test_testing_config_uses_test_database_url(monkeypatch):
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+psycopg://t:t@db/trace_test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://t:t@db/trace")

    config = get_config("testing")

    assert isinstance(config, config_module.TestingConfig)
    assert config.SQLALCHEMY_DATABASE_URI.endswith("/trace_test")


def test_jwt_lifetimes_from_env(monkeypatch):
    monkeypatch.setenv("JWT_ACCESS_TOKEN_MINUTES", "5")
    monkeypatch.setenv("JWT_REFRESH_TOKEN_DAYS", "2")

    config = get_config("development")

    assert config.JWT_ACCESS_TOKEN_EXPIRES.total_seconds() == 5 * 60
    assert config.JWT_REFRESH_TOKEN_EXPIRES.days == 2


def test_cors_origins_parsed_from_comma_list(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "http://a.test, http://b.test ,")

    assert get_config("development").CORS_ORIGINS == ["http://a.test", "http://b.test"]


def test_invalid_app_env_raises():
    with pytest.raises(RuntimeError, match="APP_ENV"):
        get_config("staging")


@pytest.mark.parametrize(
    ("env", "value", "fragment"),
    [
        ("JWT_COOKIE_SECURE", "false", "JWT_COOKIE_SECURE"),
        ("CORS_ORIGINS", "*", "CORS_ORIGINS"),
        ("CORS_ORIGINS", "http://trace.example.com", "CORS_ORIGINS"),
        ("JWT_SECRET_KEY", STRONG, "distinto de SECRET_KEY"),
    ],
)
def test_production_rejects_insecure_cookie_cors_and_shared_secrets(prod_env, env, value, fragment):
    prod_env.setenv(env, value)
    with pytest.raises(RuntimeError, match=fragment):
        get_config("production")


def test_production_hides_swagger_ui_and_sql_parameters(prod_env):
    config = get_config("production")
    assert config.OPENAPI_SWAGGER_UI_PATH is None
    assert config.SQLALCHEMY_ENGINE_OPTIONS["hide_parameters"] is True
    prod_env.setenv("API_DOCS_ENABLED", "true")
    assert get_config("production").OPENAPI_SWAGGER_UI_PATH == "/swagger"
