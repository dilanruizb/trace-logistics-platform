"""Alembic migrations: upgrade / downgrade / upgrade on a throw-away database, and no drift.

A temporary database ``<test db>_mig_<random>`` is created on the same PostgreSQL server and
dropped afterwards. The migrations run through the real CLI (``flask db ...``) in a subprocess.
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from app.extensions import db

BACKEND_DIR = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = BACKEND_DIR / "migrations"

pytestmark = pytest.mark.migrations


def _head() -> str:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    heads = ScriptDirectory.from_config(config).get_heads()
    assert len(heads) == 1, f"multiple heads: {heads}"
    return heads[0]


@pytest.fixture(scope="module")
def temp_db_url():
    base_url = sa.engine.make_url(os.environ["TEST_DATABASE_URL"])
    name = f"{base_url.database}_mig_{uuid.uuid4().hex[:8]}"
    admin = sa.create_engine(base_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(sa.text(f'CREATE DATABASE "{name}"'))
    url = base_url.set(database=name)
    try:
        yield url
    finally:
        with admin.connect() as conn:
            conn.execute(
                sa.text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :n AND pid <> pg_backend_pid()"
                ),
                {"n": name},
            )
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{name}"'))
        admin.dispose()


def _flask_db(url, *args: str) -> subprocess.CompletedProcess:
    env = {
        **os.environ,
        "APP_ENV": "testing",
        "TEST_DATABASE_URL": url.render_as_string(hide_password=False),
    }
    result = subprocess.run(  # noqa: S603 - fixed command, test-only
        [sys.executable, "-m", "flask", "--app", "run", "db", *args],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    return result


def _state(url) -> dict:
    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            tables = set(
                conn.execute(
                    sa.text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                ).scalars()
            )
            version = None
            if "alembic_version" in tables:
                version = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
            functions = set(
                conn.execute(
                    sa.text(
                        "SELECT p.proname FROM pg_proc p "
                        "JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public'"
                    )
                ).scalars()
            )
            triggers = set(
                conn.execute(
                    sa.text("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")
                ).scalars()
            )
            counts = {}
            if "permissions" in tables:
                counts["permissions"] = conn.execute(
                    sa.text("SELECT count(*) FROM permissions")
                ).scalar()
                counts["system_roles"] = conn.execute(
                    sa.text("SELECT count(*) FROM roles WHERE is_system_role")
                ).scalar()
                counts["role_permissions"] = conn.execute(
                    sa.text("SELECT count(*) FROM role_permissions")
                ).scalar()
    finally:
        engine.dispose()
    return {
        "tables": tables - {"alembic_version"},
        "version": version,
        "functions": functions,
        "triggers": triggers,
        "counts": counts,
    }


EXPECTED_TABLES = {
    "customers",
    "users",
    "roles",
    "permissions",
    "role_permissions",
    "user_roles",
    "auth_sessions",
    "auth_refresh_tokens",
    "auth_login_attempts",
}

# Etapa 3 (head revision 298de03d897b).
CATALOG_TABLES = {
    "customer_contacts",
    "product_categories",
    "products",
    "product_identifiers",
    "product_lots",
    "product_serials",
}
CATALOG_TRIGGERS = {
    "trg_product_categories_hierarchy",
    "trg_products_integrity",
    "trg_product_identifiers_product",
    "trg_product_lots_product",
    "trg_product_serials_product",
}


def _assert_at_head(state: dict) -> None:
    assert state["version"] == _head()
    assert state["tables"] >= EXPECTED_TABLES | CATALOG_TABLES
    assert "trg_user_roles_customer_scope" in state["triggers"]
    assert state["triggers"] >= CATALOG_TRIGGERS
    assert "user_roles_customer_scope" in state["functions"]
    assert state["counts"]["permissions"] == 27
    assert state["counts"]["system_roles"] == 10
    assert state["counts"]["role_permissions"] > 0


def test_upgrade_downgrade_upgrade(temp_db_url):
    _flask_db(temp_db_url, "upgrade")
    first = _state(temp_db_url)
    _assert_at_head(first)

    _flask_db(temp_db_url, "downgrade", "base")
    empty = _state(temp_db_url)
    assert empty["version"] is None
    assert empty["tables"] == set()
    assert empty["functions"] == set() and empty["triggers"] == set()

    _flask_db(temp_db_url, "upgrade")
    second = _state(temp_db_url)
    _assert_at_head(second)
    assert second["counts"] == first["counts"]


def test_step_down_and_up_one_revision(temp_db_url):
    _flask_db(temp_db_url, "upgrade")
    _flask_db(temp_db_url, "downgrade")  # default: -1
    state = _state(temp_db_url)
    assert state["version"] is not None and state["version"] != _head()
    # One step down removes only the catalogue (Etapa 3); the Etapa 2 schema stays.
    assert not (CATALOG_TABLES & state["tables"])
    assert state["tables"] >= EXPECTED_TABLES
    assert not (CATALOG_TRIGGERS & state["triggers"])
    assert state["counts"]["permissions"] == 20

    _flask_db(temp_db_url, "upgrade")
    _assert_at_head(_state(temp_db_url))


def test_models_match_migrations(app, temp_db_url):
    """Autogenerate finds no difference between the models and the migrated schema."""
    _flask_db(temp_db_url, "upgrade")
    engine = sa.create_engine(temp_db_url)
    try:
        with app.app_context(), engine.connect() as conn:
            context = MigrationContext.configure(conn, opts={"compare_type": True})
            diff = compare_metadata(context, db.metadata)
    finally:
        engine.dispose()
    assert diff == []


def test_test_database_is_at_head(app):
    with app.app_context():
        version = db.session.scalar(sa.text("SELECT version_num FROM alembic_version"))
        db.session.remove()
    assert version == _head()
