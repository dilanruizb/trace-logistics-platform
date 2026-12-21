"""Shared pytest fixtures.

Requires TEST_DATABASE_URL (PostgreSQL, with migrations applied: ``APP_ENV=testing flask db
upgrade``) and MONGO_URI to point at reachable services (``docker compose exec backend pytest``
sets them via compose.yaml).

Database fixtures never hold an application context while the test runs: each test-client
request gets its own app context (and SQLAlchemy session), like in production. Use
``with app.app_context():`` explicitly for direct database access in a test.
"""

from __future__ import annotations

import os
import uuid

import pytest
import sqlalchemy as sa

from app import create_app
from app.extensions import db, mongo

DEMO_PASSWORD = "Trace-Demo-2026!"

# Tables with per-test data (reference data -- permissions, system roles -- is preserved).
TRANSACTIONAL_TABLES = (
    # Etapa 11: notifications, outbox and outbound integrations (also emptied by the cascades of
    # ``users`` / ``customers``; listed explicitly so the reset does not depend on them).
    "integration_deliveries",
    "integration_endpoints",
    "notification_deliveries",
    "notifications",
    "notification_preferences",
    "notification_outbox",
    # Etapa 8: incidents. ``incident_types`` is reference data (the 11 system types seeded by the
    # migration): it is NOT listed here, but ``TRUNCATE users ... CASCADE`` also empties it (it
    # has audit FKs to users), so ``_reset_state`` restores the snapshot of the system types.
    "incident_evidences",
    "incident_resolutions",
    "incident_comments",
    "incident_events",
    "incidents",
    # Etapa 7: delivery attempts, evidences and reschedules.
    "delivery_reschedules",
    "delivery_evidences",
    "delivery_attempt_items",
    "delivery_attempts",
    # Etapa 6: shipments, dispatches and carriers (users.carrier_id is cleared by TRUNCATE users).
    "shipment_tracking_events",
    "shipment_items",
    "shipment_packages",
    "shipments",
    "dispatch_documents",
    "dispatches",
    "carrier_coverage",
    "carrier_contacts",
    "carrier_services",
    "carriers",
    # Etapa 5: requests, approvals, orders and picking (approval_policies: the migration's default
    # global policy is captured in ``_reference_snapshot`` and restored by ``_reset_state``).
    "picking_differences",
    "picking_lines",
    "picking_orders",
    "order_events",
    "order_lines",
    "orders",
    "request_approvals",
    "request_attachments",
    "operation_request_lines",
    "operation_requests",
    "approval_policies",
    # Etapa 4: warehouses, receipts and inventory (also restarts the owned number sequences).
    "inventory_reservation_allocations",
    "inventory_reservations",
    "inventory_transfer_lines",
    "inventory_transfers",
    "inventory_movements",
    "inventory_balances",
    "receipt_discrepancies",
    "receipt_evidences",
    "receipt_line_serials",
    "receipt_lines",
    "receipts",
    "receipt_order_lines",
    "receipt_orders",
    "locations",
    "warehouses",
    # Etapas 2-3.
    "auth_login_attempts",
    "auth_refresh_tokens",
    "auth_sessions",
    "user_roles",
    "users",
    "product_serials",
    "product_lots",
    "product_identifiers",
    "products",
    "product_categories",
    "customer_contacts",
    "customers",
)


# The system incident types seeded by migration 8c4d6e2f9a13 (used only when the database has none
# at snapshot time, e.g. because an earlier run truncated them):
# (code, name, default_priority, requires_closure_approval).
SYSTEM_INCIDENT_TYPES = (
    ("SHORTAGE", "Faltantes", "HIGH", False),
    ("OVERAGE", "Sobrantes", "NORMAL", False),
    ("DAMAGED_GOODS", "Mercadería dañada", "HIGH", False),
    ("INVENTORY_DIFFERENCE", "Diferencias de inventario", "NORMAL", False),
    ("PICKING_ERROR", "Error de preparación", "NORMAL", False),
    ("DISPATCH_ERROR", "Error de despacho", "HIGH", False),
    ("FAILED_DELIVERY", "Entrega fallida", "NORMAL", False),
    ("DELAY", "Demora", "NORMAL", False),
    ("LOSS", "Pérdida", "CRITICAL", True),
    ("DOCUMENT_ISSUE", "Problemas documentales", "LOW", False),
    ("TRANSPORT_ISSUE", "Problemas de transporte", "NORMAL", False),
)


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "migrations: runs Alembic against a temporary database (slower)"
    )


@pytest.fixture
def app(tmp_path):
    if not os.environ.get("TEST_DATABASE_URL"):
        pytest.fail("TEST_DATABASE_URL must be set to run the backend test suite.")
    app = create_app("testing")
    # Receipt evidences of each test go to its own temporary directory (removed by pytest).
    app.config["UPLOAD_DIR"] = str(tmp_path / "uploads")
    yield app


@pytest.fixture
def client(app):
    return app.test_client()


def _assert_test_targets(app) -> None:
    db_name = db.engine.url.database or ""
    mongo_name = app.config["MONGO_DB"]
    if not db_name.endswith("_test") or not mongo_name.endswith("_test"):
        pytest.fail(f"Refusing to wipe non-test databases ({db_name!r}, {mongo_name!r}).")


@pytest.fixture(scope="session")
def _reference_snapshot():
    """System roles and their permissions as created by the migration."""
    app = create_app("testing")
    with app.app_context():
        _assert_test_targets(app)
        roles = db.session.execute(
            sa.text(
                "SELECT id, name, description, is_active FROM roles "
                "WHERE is_system_role ORDER BY id"
            )
        ).all()
        if not roles:
            pytest.fail("Reference data missing: run `APP_ENV=testing flask db upgrade`.")
        role_permissions = db.session.execute(
            sa.text(
                "SELECT rp.role_id, rp.permission_id FROM role_permissions rp "
                "JOIN roles r ON r.id = rp.role_id WHERE r.is_system_role"
            )
        ).all()
        # Default global approval policy created by the Etapa 5 migration.
        policies = [
            dict(row._mapping)
            for row in db.session.execute(
                sa.text(
                    "SELECT id, requires_approval, required_approvals, allow_self_approval "
                    "FROM approval_policies "
                    "WHERE customer_id IS NULL AND request_type IS NULL AND is_active"
                )
            )
        ]
        if len(policies) > 1:
            pytest.fail(f"Expected one default global approval policy, found {policies!r}.")
        if not policies:
            # Already removed by an earlier run (TRUNCATE customers ... CASCADE): the values the
            # migration inserts (1 approval, no self-approval).
            policies = [
                {
                    "id": uuid.uuid4(),
                    "requires_approval": True,
                    "required_approvals": 1,
                    "allow_self_approval": False,
                }
            ]
        # System incident types (Etapa 8 reference data).
        incident_types = [
            dict(row._mapping)
            for row in db.session.execute(
                sa.text(
                    "SELECT id, code, name, description, default_priority, "
                    "requires_closure_approval FROM incident_types WHERE is_system ORDER BY code"
                )
            )
        ]
        if {t["code"] for t in incident_types} != {c[0] for c in SYSTEM_INCIDENT_TYPES}:
            incident_types = [
                {
                    "id": uuid.uuid4(),
                    "code": code,
                    "name": name,
                    "description": None,
                    "default_priority": priority,
                    "requires_closure_approval": approval,
                }
                for code, name, priority, approval in SYSTEM_INCIDENT_TYPES
            ]
        db.session.remove()
    return {
        "roles": roles,
        "role_permissions": role_permissions,
        "policies": policies,
        "incident_types": incident_types,
    }


def _reset_state(app, snapshot) -> None:
    with app.app_context():
        _assert_test_targets(app)
        db.session.execute(
            sa.text(f"TRUNCATE {', '.join(TRANSACTIONAL_TABLES)} RESTART IDENTITY CASCADE")
        )
        db.session.execute(sa.text("DELETE FROM roles WHERE NOT is_system_role"))
        for role in snapshot["roles"]:
            db.session.execute(
                sa.text("UPDATE roles SET description = :d, is_active = :a WHERE id = :id"),
                {"d": role.description, "a": role.is_active, "id": role.id},
            )
        db.session.execute(sa.text("DELETE FROM role_permissions"))
        if snapshot["role_permissions"]:
            db.session.execute(
                sa.text("INSERT INTO role_permissions (role_id, permission_id) VALUES (:r, :p)"),
                [{"r": r, "p": p} for r, p in snapshot["role_permissions"]],
            )
        db.session.execute(
            sa.text(
                "INSERT INTO approval_policies (id, customer_id, request_type, requires_approval, "
                "required_approvals, allow_self_approval, is_active) "
                "VALUES (:id, NULL, NULL, :requires_approval, :required_approvals, "
                ":allow_self_approval, true)"
            ),
            snapshot["policies"],
        )
        # TRUNCATE users ... CASCADE emptied incident_types (audit FKs): restore the system types
        # (active, as seeded by the migration); tests that create types clean up by themselves
        # or are wiped by that cascade.
        db.session.execute(
            sa.text(
                "INSERT INTO incident_types (id, code, name, description, default_priority, "
                "requires_closure_approval, is_system, is_active) "
                "VALUES (:id, :code, :name, :description, :default_priority, "
                ":requires_closure_approval, true, true) ON CONFLICT (code) DO NOTHING"
            ),
            snapshot["incident_types"],
        )
        db.session.execute(
            sa.text("UPDATE incident_types SET is_active = true WHERE is_system AND NOT is_active")
        )
        # Etapa 9: the restoration above (role_permissions, policies, incident types) fired the
        # audit triggers. ``audit_log`` is append-only (no UPDATE/DELETE) but TRUNCATE does not
        # fire row triggers: start every test with an empty registry (identity restarted) and the
        # publication watermark of the migration (the singleton row, ``last_audit_id = 0``).
        db.session.execute(sa.text("TRUNCATE audit_log RESTART IDENTITY"))
        db.session.execute(sa.text("TRUNCATE audit_publication"))
        db.session.execute(
            sa.text("INSERT INTO audit_publication (id, last_audit_id) VALUES (1, 0)")
        )
        db.session.commit()
        for name in mongo.db.list_collection_names():
            mongo.db.drop_collection(name)
        db.session.remove()


@pytest.fixture
def clean_db(app, _reference_snapshot):
    """Empty transactional tables and Mongo test database before (and after) the test."""
    _reset_state(app, _reference_snapshot)
    yield
    _reset_state(app, _reference_snapshot)


@pytest.fixture
def demo_data(app, clean_db):
    """Demo seed (customers, users, roles) on a clean database. Returns ids by key."""
    from app.modules.customers.models import Customer
    from app.modules.users.models import User
    from app.seeds import seed_demo

    with app.app_context():
        seed_demo(DEMO_PASSWORD)
        users = {u.email: u.id for u in db.session.scalars(sa.select(User))}
        customers = {c.tax_identifier: c.id for c in db.session.scalars(sa.select(Customer))}
        db.session.remove()
    return {
        "users": users,
        "andina": customers["30-71000001-1"],
        "plata": customers["30-71000002-9"],
    }


@pytest.fixture
def login(client):
    """``login(email, password=DEMO_PASSWORD)`` -> (status, json). Cookies stay in ``client``."""

    def _login(email: str, password: str = DEMO_PASSWORD, **kwargs):
        response = client.post(
            "/api/v1/auth/login", json={"email": email, "password": password}, **kwargs
        )
        return response

    return _login


@pytest.fixture
def auth_headers(login):
    """``auth_headers(email)`` -> {"Authorization": "Bearer ..."} for a demo user."""

    def _headers(email: str, password: str = DEMO_PASSWORD) -> dict[str, str]:
        response = login(email, password)
        assert response.status_code == 200, response.get_json()
        return {"Authorization": f"Bearer {response.get_json()['access_token']}"}

    return _headers


@pytest.fixture
def admin_headers(auth_headers):
    """Bearer headers of the demo SUPER_ADMIN (admin@trace.local)."""
    return auth_headers("admin@trace.local")


@pytest.fixture
def make_user(client, auth_headers, admin_headers):
    """``make_user(email, permissions=None, role=None, customer_id=None, role_scope=None)``.

    Creates (as SUPER_ADMIN) a user, optionally a custom role with ``permissions`` (or uses the
    existing role named ``role``), assigns it and logs in. Returns ``(user_id, headers)``.
    """
    from tests.helpers import TEST_PASSWORD, assign_role, create_role, create_user, role_ids

    counter = {"n": 0}

    def _make(
        email: str,
        permissions: list[str] | None = None,
        *,
        role: str | None = None,
        customer_id=None,
        role_scope=None,
    ):
        user_id = create_user(client, admin_headers, email, customer_id=customer_id)
        role_id = None
        if permissions is not None:
            counter["n"] += 1
            role_id = create_role(client, admin_headers, f"QA_ROLE_{counter['n']}", permissions)
        elif role is not None:
            role_id = role_ids(client, admin_headers)[role]
        if role_id is not None:
            assign_role(client, admin_headers, user_id, role_id, role_scope)
        return user_id, auth_headers(email, TEST_PASSWORD)

    return _make


@pytest.fixture
def inventory_consistent(app, clean_db):
    """After the test: every balance equals the sum of its movements and reserved quantities
    equal the active reservation allocations (``inventory.services.check_consistency``)."""
    yield
    from tests.inventory_helpers import check_consistency

    differences = check_consistency(app)
    assert differences == [], differences


@pytest.fixture
def inc(client, auth_headers, make_user, demo_data):
    """Actors of the incident tests (``tests.incidents_helpers.build_env``)."""
    from tests.incidents_helpers import build_env

    return build_env(client, auth_headers, make_user, demo_data)


@pytest.fixture
def itypes(client, inc):
    """System incident types by code (``{"LOSS": {...}, ...}``)."""
    from tests.incidents_helpers import types_by_code

    return types_by_code(client, inc["admin"])


@pytest.fixture(scope="module")
def world(_reference_snapshot, tmp_path_factory):
    """Etapa 9: ONE end-to-end dataset per test module (built through the real API: receipts,
    picked order split into two shipments, deliveries, incidents), for read-only tests of the audit
    and traceability endpoints. Modules that use it must not use ``clean_db`` (it would wipe it).

    Returns ``{"app", "client", "headers": {...}, "pre_audit_id": <last id before the API
    calls>, ...ids...}``. Access tokens last 15 minutes: do not log in again for assertions that
    count audit rows (login updates ``users.last_login_at``, which is audited)."""
    from app.modules.customers.models import Customer
    from app.seeds import seed_demo
    from tests.audit_helpers import build_world

    app = create_app("testing")
    app.config["UPLOAD_DIR"] = str(tmp_path_factory.mktemp("world-uploads"))
    _reset_state(app, _reference_snapshot)
    with app.app_context():
        seed_demo(DEMO_PASSWORD)
        customers = {c.tax_identifier: c.id for c in db.session.scalars(sa.select(Customer))}
        db.session.remove()
    demo = {"andina": customers["30-71000001-1"], "plata": customers["30-71000002-9"]}
    client = app.test_client()
    with app.app_context():
        pre = db.session.scalar(sa.text("SELECT coalesce(max(id), 0) FROM audit_log"))
        db.session.remove()
    data = build_world(client, demo)
    data.update(app=app, client=client, pre_audit_id=int(pre))
    try:
        yield data
    finally:
        _reset_state(app, _reference_snapshot)


@pytest.fixture(scope="module")
def rworld(_reference_snapshot, tmp_path_factory):
    """Etapa 10: ONE end-to-end dataset per test module with fixed timestamps (see
    ``tests.reports_helpers``) for the read-only report / indicator / portal tests. Modules that
    use it must not use ``clean_db``. Tests that export add rows to ``report_exports``."""
    from app.modules.customers.models import Customer
    from app.seeds import seed_demo
    from tests.reports_helpers import build_reports_world

    app = create_app("testing")
    app.config["UPLOAD_DIR"] = str(tmp_path_factory.mktemp("reports-uploads"))
    _reset_state(app, _reference_snapshot)
    with app.app_context():
        seed_demo(DEMO_PASSWORD)
        customers = {c.tax_identifier: c.id for c in db.session.scalars(sa.select(Customer))}
        db.session.remove()
    demo = {"andina": customers["30-71000001-1"], "plata": customers["30-71000002-9"]}
    client = app.test_client()
    data = build_reports_world(app, client, demo)
    try:
        yield data
    finally:
        _reset_state(app, _reference_snapshot)
