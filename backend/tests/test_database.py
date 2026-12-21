"""Database-level guarantees: CHECK/UNIQUE constraints, scope trigger, FK actions, reference data.

Each test runs inside an outer transaction that is rolled back; expected violations run in
SAVEPOINTs so the transaction stays usable.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.extensions import db

PERMISSION_CATALOG = {
    "users.read",
    "users.create",
    "users.update",
    "users.disable",
    "roles.read",
    "roles.manage",
    "roles.assign",
    "customers.read",
    "customers.create",
    "customers.update",
    "customers.disable",
    "products.read",
    "inventory.read",
    "inventory.move",
    "receipts.create",
    "orders.create",
    "shipments.read",
    "shipments.manage",
    "reports.read",
    "audit.read",
}

# Etapa 3 (migration 298de03d897b): catalogue permissions.
CATALOG_PERMISSIONS = {
    "products.create",
    "products.update",
    "products.disable",
    "products.transfer_owner",
    "categories.manage",
    "identifiers.manage",
    "lots.manage",
}
# Etapa 4 (migration c33d2ddfd479): warehouses, receipts and inventory permissions.
INVENTORY_PERMISSIONS = {
    "warehouses.read",
    "warehouses.manage",
    "receipts.read",
    "discrepancies.resolve",
    "inventory.adjust",
    "inventory.reserve",
    # Decisión del responsable (2026-12-16): reactivation of blocked/quarantined lots and serials.
    "lots.release",
}
# Etapa 5 (migration 389430d4cde6): requests, approvals, orders and picking permissions.
ORDER_PERMISSIONS = {
    "requests.read",
    "approvals.decide",
    "approvals.manage",
    "orders.read",
    "orders.manage",
    "picking.read",
    "picking.manage",
    "picking.execute",
}
# Etapa 6 (migration 6a1f0c9d2e47): carriers and shipment tracking permissions.
SHIPMENT_PERMISSIONS = {"carriers.read", "carriers.manage", "shipments.track"}
# Etapa 7 (migration 7b3e5a1c8d02): deliveries and evidences permissions.
DELIVERY_PERMISSIONS = {"deliveries.read", "deliveries.record", "deliveries.manage"}
# Etapa 8 (migration 8c4d6e2f9a13): incidents permissions.
INCIDENT_PERMISSIONS = {
    "incidents.read",
    "incidents.create",
    "incidents.manage",
    "incidents.approve_closure",
    "incidents.reopen",
    "incidents.configure",
}
AUDIT_PERMISSIONS = {"audit.verify", "traceability.read"}
# Etapa 10 (migration ae6f8a4b1c35): export of reports (granted wherever reports.read was).
REPORT_PERMISSIONS = {"reports.export"}
# Etapa 11 (migration b3c7d1e9f402): own notifications (every role but CARRIER) and the management
# of outbound integrations (SUPER_ADMIN and LOGISTICS_ADMIN only).
NOTIFICATION_PERMISSIONS = {"notifications.read", "integrations.manage"}
PERMISSION_CATALOG = (
    PERMISSION_CATALOG
    | AUDIT_PERMISSIONS
    | CATALOG_PERMISSIONS
    | INVENTORY_PERMISSIONS
    | ORDER_PERMISSIONS
    | SHIPMENT_PERMISSIONS
    | DELIVERY_PERMISSIONS
    | INCIDENT_PERMISSIONS
    | REPORT_PERMISSIONS
    | NOTIFICATION_PERMISSIONS
)

SYSTEM_ROLES = {
    "SUPER_ADMIN": PERMISSION_CATALOG,
    "LOGISTICS_ADMIN": PERMISSION_CATALOG - {"roles.manage", "audit.verify"},
    "SUPERVISOR": (CATALOG_PERMISSIONS - {"products.transfer_owner"})
    | INVENTORY_PERMISSIONS
    | (ORDER_PERMISSIONS - {"approvals.manage"})
    | {
        "users.read",
        "customers.read",
        "products.read",
        "inventory.read",
        "inventory.move",
        "receipts.create",
        "orders.create",
        "shipments.read",
        "shipments.manage",
        "reports.read",
        "reports.export",
        "carriers.read",
        "shipments.track",
        "traceability.read",
    }
    | DELIVERY_PERMISSIONS
    | (INCIDENT_PERMISSIONS - {"incidents.configure"}),
    "RECEIVING_OPERATOR": {
        "customers.read",
        "products.read",
        "inventory.read",
        "receipts.create",
        "identifiers.manage",
        "lots.manage",
        "warehouses.read",
        "receipts.read",
        "requests.read",
        "traceability.read",
    },
    "WAREHOUSE_OPERATOR": {
        "customers.read",
        "products.read",
        "inventory.read",
        "inventory.move",
        "identifiers.manage",
        "warehouses.read",
        "receipts.read",
        "orders.read",
        "picking.read",
        "picking.execute",
        "traceability.read",
    },
    "PICKER": {
        "products.read",
        "inventory.read",
        "warehouses.read",
        "orders.read",
        "picking.read",
        "picking.execute",
        "traceability.read",
    },
    "DISPATCH_OPERATOR": {
        "customers.read",
        "products.read",
        "inventory.read",
        "shipments.read",
        "shipments.manage",
        "warehouses.read",
        "orders.read",
        "picking.read",
        "carriers.read",
        "shipments.track",
    }
    | DELIVERY_PERMISSIONS
    | {"incidents.read", "incidents.create", "incidents.manage", "traceability.read"},
    "CARRIER": {"shipments.read", "shipments.track", "deliveries.read", "deliveries.record"},
    "AUDITOR": {
        "users.read",
        "roles.read",
        "customers.read",
        "products.read",
        "inventory.read",
        "shipments.read",
        "reports.read",
        "reports.export",
        "audit.read",
        "warehouses.read",
        "receipts.read",
        "requests.read",
        "orders.read",
        "picking.read",
        "carriers.read",
        "deliveries.read",
        "incidents.read",
        "audit.verify",
        "traceability.read",
    },
    "CUSTOMER_USER": {
        "customers.read",
        "products.read",
        "inventory.read",
        "orders.create",
        "shipments.read",
        "reports.read",
        "reports.export",
        "receipts.read",
        "requests.read",
        "orders.read",
        "deliveries.read",
        "incidents.read",
        "incidents.create",
        "traceability.read",
    },
}

for _role in SYSTEM_ROLES:
    if _role not in ("SUPER_ADMIN", "LOGISTICS_ADMIN", "CARRIER"):
        SYSTEM_ROLES[_role] = SYSTEM_ROLES[_role] | {"notifications.read"}


@pytest.fixture
def conn(app, clean_db):
    with app.app_context():
        connection = db.engine.connect()
        outer = connection.begin()
        try:
            yield connection
        finally:
            outer.rollback()
            connection.close()


def _violation(conn, sql: str, params: dict | None = None):
    """Run ``sql`` in a savepoint, expect an IntegrityError and return the driver error."""
    savepoint = conn.begin_nested()
    with pytest.raises(IntegrityError) as excinfo:
        conn.execute(sa.text(sql), params or {})
    savepoint.rollback()
    return excinfo.value.orig


def _constraint(error) -> str | None:
    return error.diag.constraint_name


def _customer(conn, tax: str = "T-1") -> uuid.UUID:
    cid = uuid.uuid4()
    conn.execute(
        sa.text("INSERT INTO customers (id, business_name, tax_identifier) VALUES (:id, 'C', :t)"),
        {"id": cid, "t": tax},
    )
    return cid


def _user(conn, email: str, customer_id=None) -> uuid.UUID:
    uid = uuid.uuid4()
    conn.execute(
        sa.text(
            "INSERT INTO users (id, email, password_hash, first_name, last_name, customer_id) "
            "VALUES (:id, :e, 'x', 'F', 'L', :c)"
        ),
        {"id": uid, "e": email, "c": customer_id},
    )
    return uid


def _role_id(conn, name: str) -> int:
    return conn.execute(sa.text("SELECT id FROM roles WHERE name = :n"), {"n": name}).scalar_one()


def _assign(conn, user_id, role_id, customer_id=None, assigned_by=None) -> int:
    return conn.execute(
        sa.text(
            "INSERT INTO user_roles (user_id, role_id, customer_id, assigned_by_id) "
            "VALUES (:u, :r, :c, :a) RETURNING id"
        ),
        {"u": user_id, "r": role_id, "c": customer_id, "a": assigned_by},
    ).scalar_one()


def _count(conn, sql: str, params: dict | None = None) -> int:
    return conn.execute(sa.text(sql), params or {}).scalar_one()


# ----------------------------------------------------------------------------- reference data
def test_permission_catalog_present(conn):
    rows = conn.execute(sa.text("SELECT code, description FROM permissions")).all()
    assert {r.code for r in rows} == PERMISSION_CATALOG
    assert all(r.description for r in rows)


def test_system_roles_and_permissions_present(conn):
    rows = conn.execute(
        sa.text(
            "SELECT r.name, r.is_system_role, r.is_active, p.code FROM roles r "
            "LEFT JOIN role_permissions rp ON rp.role_id = r.id "
            "LEFT JOIN permissions p ON p.id = rp.permission_id"
        )
    ).all()
    mapping: dict[str, set[str]] = {}
    for row in rows:
        assert row.is_system_role and row.is_active
        mapping.setdefault(row.name, set()).add(row.code)
    assert mapping == SYSTEM_ROLES


# ----------------------------------------------------------------------------- users
def test_user_email_must_be_lowercase(conn):
    error = _violation(
        conn,
        "INSERT INTO users (id, email, password_hash, first_name, last_name) "
        "VALUES (gen_random_uuid(), 'Mayus@Trace.local', 'x', 'F', 'L')",
    )
    assert _constraint(error) == "ck_users_email_lowercase"


def test_user_email_is_unique(conn):
    _user(conn, "dup@trace.local")
    error = _violation(
        conn,
        "INSERT INTO users (id, email, password_hash, first_name, last_name) "
        "VALUES (gen_random_uuid(), 'dup@trace.local', 'x', 'F', 'L')",
    )
    assert _constraint(error) == "uq_users_email"


def test_user_defaults(conn):
    uid = _user(conn, "def@trace.local")
    row = conn.execute(
        sa.text("SELECT is_active, is_verified, created_at, updated_at FROM users WHERE id = :id"),
        {"id": uid},
    ).one()
    assert row.is_active is True and row.is_verified is False
    assert row.created_at is not None and row.updated_at is not None


# ----------------------------------------------------------------------------- customers
@pytest.mark.parametrize(
    ("business_name", "tax", "constraint"),
    [
        ("   ", "T-9", "ck_customers_business_name_not_blank"),
        ("C", "  ", "ck_customers_tax_identifier_not_blank"),
    ],
)
def test_customer_blank_checks(conn, business_name, tax, constraint):
    error = _violation(
        conn,
        "INSERT INTO customers (id, business_name, tax_identifier) "
        "VALUES (gen_random_uuid(), :b, :t)",
        {"b": business_name, "t": tax},
    )
    assert _constraint(error) == constraint


def test_customer_tax_identifier_unique(conn):
    _customer(conn, "T-1")
    error = _violation(
        conn,
        "INSERT INTO customers (id, business_name, tax_identifier) "
        "VALUES (gen_random_uuid(), 'D', 'T-1')",
    )
    assert _constraint(error) == "uq_customers_tax_identifier"


# ----------------------------------------------------------------------------- roles / permissions
@pytest.mark.parametrize("name", ["lower", "1ABC", "CON ESPACIO", "A-B"])
def test_role_name_format(conn, name):
    error = _violation(conn, "INSERT INTO roles (name) VALUES (:n)", {"n": name})
    assert _constraint(error) == "ck_roles_name_format"


def test_role_name_unique(conn):
    error = _violation(conn, "INSERT INTO roles (name) VALUES ('PICKER')")
    assert _constraint(error) == "uq_roles_name"


@pytest.mark.parametrize("code", ["Users.read", "users", "users.read.all", "users-read"])
def test_permission_code_format(conn, code):
    error = _violation(
        conn, "INSERT INTO permissions (code, description) VALUES (:c, 'd')", {"c": code}
    )
    assert _constraint(error) == "ck_permissions_code_format"


# ----------------------------------------------------------------------------- user_roles
def test_user_roles_unique_with_nulls_not_distinct(conn):
    uid = _user(conn, "u@trace.local")
    picker = _role_id(conn, "PICKER")
    cid = _customer(conn)
    _assign(conn, uid, picker)  # global

    error = _violation(
        conn,
        "INSERT INTO user_roles (user_id, role_id, customer_id) VALUES (:u, :r, NULL)",
        {"u": uid, "r": picker},
    )
    assert _constraint(error) == "uq_user_roles_user_id_role_id_customer_id"

    _assign(conn, uid, picker, cid)  # same role scoped to a customer is a different row
    error = _violation(
        conn,
        "INSERT INTO user_roles (user_id, role_id, customer_id) VALUES (:u, :r, :c)",
        {"u": uid, "r": picker, "c": cid},
    )
    assert _constraint(error) == "uq_user_roles_user_id_role_id_customer_id"


def test_scope_trigger_rejects_external_user_with_other_or_global_scope(conn):
    andina, plata = _customer(conn, "A-1"), _customer(conn, "P-1")
    external = _user(conn, "ext@andina.test", andina)
    picker = _role_id(conn, "PICKER")

    for scope in (None, plata):
        error = _violation(
            conn,
            "INSERT INTO user_roles (user_id, role_id, customer_id) VALUES (:u, :r, :c)",
            {"u": external, "r": picker, "c": scope},
        )
        assert error.sqlstate == "23514"
        assert _constraint(error) == "trg_user_roles_customer_scope"

    assignment = _assign(conn, external, picker, andina)  # own customer: OK
    error = _violation(
        conn,
        "UPDATE user_roles SET customer_id = :c WHERE id = :id",
        {"c": plata, "id": assignment},
    )
    assert _constraint(error) == "trg_user_roles_customer_scope"


def test_scope_trigger_allows_internal_users_any_scope(conn):
    andina, plata = _customer(conn, "A-1"), _customer(conn, "P-1")
    internal = _user(conn, "int@trace.local")
    picker = _role_id(conn, "PICKER")

    _assign(conn, internal, picker)
    _assign(conn, internal, picker, andina)
    _assign(conn, internal, picker, plata)
    assert _count(conn, "SELECT count(*) FROM user_roles WHERE user_id = :u", {"u": internal}) == 3


# ----------------------------------------------------------------------------- foreign keys
def test_fk_restrict_customer_with_users(conn):
    cid = _customer(conn)
    _user(conn, "ext@c.test", cid)
    error = _violation(conn, "DELETE FROM customers WHERE id = :id", {"id": cid})
    assert _constraint(error) == "fk_users_customer_id_customers"


def test_fk_restrict_customer_with_scoped_assignments(conn):
    cid = _customer(conn)
    _assign(conn, _user(conn, "int@trace.local"), _role_id(conn, "PICKER"), cid)
    error = _violation(conn, "DELETE FROM customers WHERE id = :id", {"id": cid})
    assert _constraint(error) == "fk_user_roles_customer_id_customers"


def test_fk_restrict_role_in_use(conn):
    _assign(conn, _user(conn, "int@trace.local"), _role_id(conn, "PICKER"))
    error = _violation(conn, "DELETE FROM roles WHERE name = 'PICKER'")
    assert _constraint(error) == "fk_user_roles_role_id_roles"


def test_fk_customer_must_exist(conn):
    error = _violation(
        conn,
        "INSERT INTO users (id, email, password_hash, first_name, last_name, customer_id) "
        "VALUES (gen_random_uuid(), 'x@x.test', 'x', 'F', 'L', gen_random_uuid())",
    )
    assert _constraint(error) == "fk_users_customer_id_customers"


def test_fk_cascade_user_deletion(conn):
    uid = _user(conn, "borrar@trace.local")
    _assign(conn, uid, _role_id(conn, "PICKER"))
    sid = uuid.uuid4()
    conn.execute(
        sa.text(
            "INSERT INTO auth_sessions (id, user_id, expires_at) "
            "VALUES (:s, :u, now() + interval '1 day')"
        ),
        {"s": sid, "u": uid},
    )
    conn.execute(
        sa.text(
            "INSERT INTO auth_refresh_tokens (jti, session_id, expires_at) "
            "VALUES (gen_random_uuid(), :s, now() + interval '1 day')"
        ),
        {"s": sid},
    )

    conn.execute(sa.text("DELETE FROM users WHERE id = :u"), {"u": uid})

    assert _count(conn, "SELECT count(*) FROM user_roles WHERE user_id = :u", {"u": uid}) == 0
    assert _count(conn, "SELECT count(*) FROM auth_sessions WHERE user_id = :u", {"u": uid}) == 0
    assert (
        _count(conn, "SELECT count(*) FROM auth_refresh_tokens WHERE session_id = :s", {"s": sid})
        == 0
    )


def test_fk_cascade_role_permissions_and_set_null_assigned_by(conn):
    conn.execute(sa.text("INSERT INTO roles (name) VALUES ('TEMPORAL')"))
    temp = _role_id(conn, "TEMPORAL")
    conn.execute(
        sa.text(
            "INSERT INTO role_permissions (role_id, permission_id) SELECT :r, id FROM permissions"
        ),
        {"r": temp},
    )
    conn.execute(sa.text("DELETE FROM roles WHERE id = :r"), {"r": temp})
    assert (
        _count(conn, "SELECT count(*) FROM role_permissions WHERE role_id = :r", {"r": temp}) == 0
    )

    assigner = _user(conn, "asignador@trace.local")
    target = _user(conn, "destino@trace.local")
    assignment = _assign(conn, target, _role_id(conn, "PICKER"), assigned_by=assigner)
    conn.execute(sa.text("DELETE FROM users WHERE id = :u"), {"u": assigner})
    assigned_by = conn.execute(
        sa.text("SELECT assigned_by_id FROM user_roles WHERE id = :id"), {"id": assignment}
    ).scalar_one()
    assert assigned_by is None


# ----------------------------------------------------------------------------- auth tables
def test_auth_session_expiry_check(conn):
    uid = _user(conn, "s@trace.local")
    error = _violation(
        conn,
        "INSERT INTO auth_sessions (id, user_id, expires_at) "
        "VALUES (gen_random_uuid(), :u, now() - interval '1 second')",
        {"u": uid},
    )
    assert _constraint(error) == "ck_auth_sessions_expires_after_created"


def test_expected_indexes_exist(conn):
    indexes = set(
        conn.execute(
            sa.text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
        ).scalars()
    )
    for table_column in (
        "users_customer_id",
        "user_roles_user_id",
        "user_roles_customer_id",
        "auth_sessions_user_id",
        "auth_refresh_tokens_session_id",
        "role_permissions_permission_id",
        "customers_business_name",
    ):
        assert any(table_column in name for name in indexes), table_column
