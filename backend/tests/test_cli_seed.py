"""CLI commands (seed demo, create-admin, mongo init-indexes) and the demo seed itself."""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import assert_error

pytestmark = pytest.mark.usefixtures("clean_db")


def _count(app, sql: str) -> int:
    with app.app_context():
        value = db.session.scalar(sa.text(sql))
        db.session.remove()
    return value


def test_seed_demo_is_idempotent(app):
    runner = app.test_cli_runner()

    first = runner.invoke(args=["seed", "demo"])
    second = runner.invoke(args=["seed", "demo"])

    assert first.exit_code == 0, first.output
    assert second.exit_code == 0, second.output
    assert "Seed demo aplicado" in first.output
    assert _count(app, "SELECT count(*) FROM users") == 6
    assert _count(app, "SELECT count(*) FROM customers") == 2
    assert _count(app, "SELECT count(*) FROM user_roles") == 6
    # Etapa 3: demo catalogue (master data only, idempotent, no invented commercial barcodes).
    assert _count(app, "SELECT count(*) FROM product_categories") == 5
    assert _count(app, "SELECT count(*) FROM products") == 5
    assert _count(app, "SELECT count(*) FROM product_lots") == 2
    assert _count(app, "SELECT count(*) FROM product_serials") == 2
    assert (
        _count(app, "SELECT count(*) FROM product_identifiers WHERE identifier_type <> 'INTERNAL'")
        == 0
    )
    assert "products=5" in first.output and "products=0" in second.output


def test_seed_demo_blocked_in_production(app):
    app.config["APP_ENV"] = "production"

    result = app.test_cli_runner().invoke(args=["seed", "demo"])

    assert result.exit_code != 0
    assert "producción" in result.output
    assert _count(app, "SELECT count(*) FROM users") == 0


def test_seed_demo_requires_password(app):
    app.config["SEED_DEMO_PASSWORD"] = None

    result = app.test_cli_runner().invoke(args=["seed", "demo"])

    assert result.exit_code != 0 and "SEED_DEMO_PASSWORD" in result.output


def test_seed_demo_scopes(app):
    app.test_cli_runner().invoke(args=["seed", "demo"])
    with app.app_context():
        rows = db.session.execute(
            sa.text(
                "SELECT u.email, r.name, c.tax_identifier AS scope, uc.tax_identifier AS owner "
                "FROM user_roles ur JOIN users u ON u.id = ur.user_id "
                "JOIN roles r ON r.id = ur.role_id "
                "LEFT JOIN customers c ON c.id = ur.customer_id "
                "LEFT JOIN customers uc ON uc.id = u.customer_id"
            )
        ).all()
        db.session.remove()
    by_email = {r.email: (r.name, r.scope, r.owner) for r in rows}
    assert by_email == {
        "admin@trace.local": ("SUPER_ADMIN", None, None),
        "supervisor@trace.local": ("SUPERVISOR", None, None),
        "operador@trace.local": ("WAREHOUSE_OPERATOR", "30-71000001-1", None),
        "auditor@trace.local": ("AUDITOR", None, None),
        "cliente.andina@trace.local": ("CUSTOMER_USER", "30-71000001-1", "30-71000001-1"),
        "cliente.plata@trace.local": ("CUSTOMER_USER", "30-71000002-9", "30-71000002-9"),
    }


def test_create_admin(app, client):
    runner = app.test_cli_runner()

    result = runner.invoke(
        args=["users", "create-admin", "--email", "Root@Trace.Local"],
        input="Clave-root-123\nClave-root-123\n",
    )

    assert result.exit_code == 0, result.output
    assert "root@trace.local" in result.output
    response = client.post(
        "/api/v1/auth/login", json={"email": "root@trace.local", "password": "Clave-root-123"}
    )
    assert response.status_code == 200
    assert [r["name"] for r in response.get_json()["user"]["roles"]] == ["SUPER_ADMIN"]

    duplicate = runner.invoke(
        args=["users", "create-admin", "--email", "root@trace.local"],
        input="Clave-root-123\nClave-root-123\n",
    )
    assert duplicate.exit_code != 0 and "Ya existe" in duplicate.output


@pytest.mark.parametrize(
    ("email", "password"),
    [("sin-arroba", "Clave-root-123"), ("ok@trace.local", "corta")],
)
def test_create_admin_validation(app, email, password):
    result = app.test_cli_runner().invoke(
        args=["users", "create-admin", "--email", email], input=f"{password}\n{password}\n"
    )
    assert result.exit_code != 0
    assert _count(app, "SELECT count(*) FROM users") == 0


def test_mongo_init_indexes(app):
    result = app.test_cli_runner().invoke(args=["mongo", "init-indexes"])
    assert result.exit_code == 0, result.output
    assert "events:" in result.output and "uq_event_id" in result.output


def test_unknown_api_route_uses_error_format(client):
    assert_error(client.get("/api/v1/no-existe"), 404, "not_found")
