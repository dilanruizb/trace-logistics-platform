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

# Etapa 4 (head revision c33d2ddfd479).
INVENTORY_TABLES = {
    "warehouses",
    "locations",
    "receipt_orders",
    "receipt_order_lines",
    "receipts",
    "receipt_lines",
    "receipt_line_serials",
    "receipt_evidences",
    "receipt_discrepancies",
    "inventory_balances",
    "inventory_movements",
    "inventory_transfers",
    "inventory_transfer_lines",
    "inventory_reservations",
    "inventory_reservation_allocations",
}
INVENTORY_TRIGGERS = {
    "trg_warehouses_integrity",
    "trg_locations_integrity",
    "trg_inventory_movements_immutable",
    "trg_inventory_movements_tracking",
    "trg_inventory_balances_tracking",
    "trg_inventory_transfer_lines_tracking",
    "trg_receipt_lines_tracking",
}
INVENTORY_FUNCTIONS = {
    "trace_format_number",
    "warehouses_integrity_check",
    "locations_integrity_check",
    "inventory_movements_immutable",
    "inventory_tracking_check",
}
INVENTORY_SEQUENCES = {
    "receipt_order_number_seq",
    "receipt_number_seq",
    "discrepancy_number_seq",
    "inventory_movement_number_seq",
    "inventory_transfer_number_seq",
    "inventory_reservation_number_seq",
}


# Etapa 5 (head revision 389430d4cde6).
ORDER_TABLES = {
    "approval_policies",
    "operation_requests",
    "operation_request_lines",
    "request_attachments",
    "request_approvals",
    "orders",
    "order_lines",
    "order_events",
    "picking_orders",
    "picking_lines",
    "picking_differences",
}
ORDER_TRIGGERS = {
    "trg_request_approvals_immutable",
    "trg_order_events_immutable",
    "trg_picking_lines_tracking",
    "trg_picking_differences_tracking",
}
ORDER_FUNCTIONS = {"trace_append_only"}
ORDER_SEQUENCES = {
    "operation_request_number_seq",
    "order_number_seq",
    "picking_order_number_seq",
    "picking_difference_number_seq",
}


# Etapa 6 (head revision 6a1f0c9d2e47).
SHIPMENT_TABLES = {
    "carriers",
    "carrier_services",
    "carrier_contacts",
    "carrier_coverage",
    "dispatches",
    "dispatch_documents",
    "shipments",
    "shipment_packages",
    "shipment_items",
    "shipment_tracking_events",
}
SHIPMENT_TRIGGERS = {
    "trg_carriers_code_immutable",
    "trg_users_carrier_immutable",
    "trg_shipment_tracking_events_immutable",
}
SHIPMENT_SEQUENCES = {"shipment_number_seq", "package_number_seq", "dispatch_number_seq"}


# Etapa 7 (head revision 7b3e5a1c8d02).
DELIVERY_TABLES = {
    "delivery_attempts",
    "delivery_attempt_items",
    "delivery_evidences",
    "delivery_reschedules",
}
DELIVERY_TRIGGERS = {
    "trg_delivery_attempts_integrity",
    "trg_delivery_attempts_immutable",
    "trg_delivery_attempt_items_immutable",
    "trg_delivery_attempt_items_integrity",
    "trg_delivery_reschedules_immutable",
    "trg_delivery_reschedules_integrity",
    "trg_delivery_evidences_integrity",
    "trg_shipment_items_delivery",
    "trg_order_lines_delivery",
    "trg_shipments_delivery",
}
DELIVERY_SEQUENCES = {"delivery_attempt_number_seq"}

# Etapa 8 (head revision 8c4d6e2f9a13).
INCIDENT_TABLES = {
    "incident_types",
    "incidents",
    "incident_events",
    "incident_comments",
    "incident_resolutions",
    "incident_evidences",
}
INCIDENT_TRIGGERS = {
    "trg_incident_types_integrity",
    "trg_incidents_integrity",
    "trg_incident_events_immutable",
    "trg_incident_comments_immutable",
    "trg_incident_resolutions_integrity",
    "trg_incident_evidences_integrity",
}
INCIDENT_FUNCTIONS = {
    "incident_types_integrity_check",
    "incidents_integrity_check",
    "incident_resolutions_integrity_check",
    "incident_evidences_integrity_check",
}
INCIDENT_SEQUENCES = {"incident_number_seq"}

# Etapa 9 (head revision 9d5e7f3a0b24): audit_log + one trg_audit_<table> trigger per audited table.
AUDIT_TABLES = {"audit_log", "audit_publication"}
AUDIT_FUNCTIONS = {"trace_audit_row", "trace_audit_row_hash", "audit_publication_guard"}
AUDIT_STRUCTURAL_TRIGGERS = {"trg_audit_log_immutable", "trg_audit_publication_guard"}
AUDIT_PERMISSION_CODES = {"audit.verify", "traceability.read"}
# Etapa 10 (head revision ae6f8a4b1c35): report_exports (append-only, audited) + reports.export.
REPORT_TABLES = {"report_exports"}
REPORT_TRIGGERS = {"trg_report_exports_immutable", "trg_audit_report_exports"}
# Etapa 11 (head revision b3c7d1e9f402): notifications + outbound integrations, 2 permissions.
NOTIFICATION_TABLES = {
    "notification_outbox",
    "notifications",
    "notification_preferences",
    "notification_deliveries",
    "integration_endpoints",
    "integration_deliveries",
}
# Only configuration tables are audited; the high-volume technical ones are deliberately not.
NOTIFICATION_TRIGGERS = {"trg_audit_integration_endpoints", "trg_audit_notification_preferences"}
NOTIFICATION_NOT_AUDITED = {
    "trg_audit_notification_outbox",
    "trg_audit_notifications",
    "trg_audit_notification_deliveries",
    "trg_audit_integration_deliveries",
}
NOTIFICATION_PERMISSION_CODES = {"notifications.read", "integrations.manage"}
INCIDENT_CONSTRAINTS = {
    "uq_picking_orders_id_customer_id",
    "uq_receipt_discrepancies_id_customer_id",
}
SYSTEM_INCIDENT_TYPES = {
    "SHORTAGE",
    "OVERAGE",
    "DAMAGED_GOODS",
    "INVENTORY_DIFFERENCE",
    "PICKING_ERROR",
    "DISPATCH_ERROR",
    "FAILED_DELIVERY",
    "DELAY",
    "LOSS",
    "DOCUMENT_ISSUE",
    "TRANSPORT_ISSUE",
}


def _sequences(url) -> set[str]:
    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            return set(
                conn.execute(
                    sa.text("SELECT sequencename FROM pg_sequences WHERE schemaname = 'public'")
                ).scalars()
            )
    finally:
        engine.dispose()


def _scalar(url, sql: str, **params):
    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            return conn.execute(sa.text(sql), params).scalar()
    finally:
        engine.dispose()


def _products_function_source(url) -> str:
    return _scalar(url, "SELECT prosrc FROM pg_proc WHERE proname = 'products_integrity_check'")


def _assert_at_head(state: dict) -> None:
    assert state["version"] == _head()
    assert state["tables"] >= (
        EXPECTED_TABLES
        | CATALOG_TABLES
        | INVENTORY_TABLES
        | ORDER_TABLES
        | SHIPMENT_TABLES
        | DELIVERY_TABLES
        | INCIDENT_TABLES
        | AUDIT_TABLES
        | REPORT_TABLES
        | NOTIFICATION_TABLES
    )
    assert "trg_user_roles_customer_scope" in state["triggers"]
    assert state["triggers"] >= (
        CATALOG_TRIGGERS
        | INVENTORY_TRIGGERS
        | ORDER_TRIGGERS
        | SHIPMENT_TRIGGERS
        | DELIVERY_TRIGGERS
        | INCIDENT_TRIGGERS
        | AUDIT_STRUCTURAL_TRIGGERS
        | REPORT_TRIGGERS
        | NOTIFICATION_TRIGGERS
    )
    assert any(t.startswith("trg_audit_") for t in state["triggers"])
    assert "user_roles_customer_scope" in state["functions"]
    assert state["functions"] >= (
        INVENTORY_FUNCTIONS | ORDER_FUNCTIONS | INCIDENT_FUNCTIONS | AUDIT_FUNCTIONS
    )
    assert state["counts"]["permissions"] == 59
    assert state["counts"]["system_roles"] == 10
    assert state["counts"]["role_permissions"] > 0


def test_upgrade_downgrade_upgrade(temp_db_url):
    _flask_db(temp_db_url, "upgrade")
    first = _state(temp_db_url)
    _assert_at_head(first)
    assert _sequences(temp_db_url) >= (
        INVENTORY_SEQUENCES
        | ORDER_SEQUENCES
        | SHIPMENT_SEQUENCES
        | DELIVERY_SEQUENCES
        | INCIDENT_SEQUENCES
    )
    # The migration seeds the 11 system incident types (reference data).
    system_types = _scalar(
        temp_db_url,
        "SELECT string_agg(code, ',') FROM incident_types WHERE is_system AND is_active",
    )
    assert set(system_types.split(",")) == SYSTEM_INCIDENT_TYPES
    # The migration creates the default global approval policy (1 approval, no self-approval).
    policy = _scalar(
        temp_db_url,
        "SELECT required_approvals::text || '/' || requires_approval::text || '/' || "
        "allow_self_approval::text FROM approval_policies "
        "WHERE customer_id IS NULL AND request_type IS NULL AND is_active",
    )
    assert policy == "1/true/false"
    assert "FROM order_lines" in _products_function_source(temp_db_url)

    _flask_db(temp_db_url, "downgrade", "base")
    empty = _state(temp_db_url)
    assert empty["version"] is None
    assert empty["tables"] == set()
    assert empty["functions"] == set() and empty["triggers"] == set()
    assert _sequences(temp_db_url) == set()

    _flask_db(temp_db_url, "upgrade")
    second = _state(temp_db_url)
    _assert_at_head(second)
    assert second["counts"] == first["counts"]


SEED_STAGE6_SQL = """
INSERT INTO customers (id, business_name, tax_identifier)
    VALUES ('00000000-0000-4000-8000-000000000001', 'Cliente', 'T-1');
INSERT INTO warehouses (id, code, name)
    VALUES ('00000000-0000-4000-8000-000000000002', 'DEP1', 'Depósito');
INSERT INTO locations (id, warehouse_id, location_type, code, full_code, is_storable)
    VALUES ('00000000-0000-4000-8000-000000000003', '00000000-0000-4000-8000-000000000002',
            'ZONE', 'A', 'DEP1/A', false);
INSERT INTO products (id, customer_id, sku, name, unit_of_measure)
    VALUES ('00000000-0000-4000-8000-000000000004', '00000000-0000-4000-8000-000000000001',
            'SKU-1', 'Producto', 'UNIT');
INSERT INTO carriers (id, code, name)
    VALUES ('00000000-0000-4000-8000-000000000005', 'TRANS1', 'Transportista');
INSERT INTO users (id, email, password_hash, first_name, last_name, carrier_id)
    VALUES ('00000000-0000-4000-8000-000000000006', 'carrier@trace.local', 'x', 'C', 'U',
            '00000000-0000-4000-8000-000000000005');
INSERT INTO users (id, email, password_hash, first_name, last_name)
    VALUES ('00000000-0000-4000-8000-000000000007', 'interno@trace.local', 'x', 'I', 'U');
INSERT INTO operation_requests (id, customer_id, request_type, warehouse_id, requested_by_id)
    VALUES ('00000000-0000-4000-8000-000000000008', '00000000-0000-4000-8000-000000000001',
            'PICKUP', '00000000-0000-4000-8000-000000000002',
            '00000000-0000-4000-8000-000000000007');
INSERT INTO operation_request_lines (id, request_id, customer_id, product_id, quantity)
    VALUES ('00000000-0000-4000-8000-00000000000b', '00000000-0000-4000-8000-000000000008',
            '00000000-0000-4000-8000-000000000001', '00000000-0000-4000-8000-000000000004', 5);
INSERT INTO orders (id, request_id, customer_id, order_type, warehouse_id, status)
    VALUES ('00000000-0000-4000-8000-000000000009', '00000000-0000-4000-8000-000000000008',
            '00000000-0000-4000-8000-000000000001', 'PICKUP',
            '00000000-0000-4000-8000-000000000002', 'SHIPPED');
INSERT INTO order_lines (id, order_id, customer_id, request_line_id, product_id,
                         requested_quantity, approved_quantity, picked_quantity, shipped_quantity)
    VALUES ('00000000-0000-4000-8000-00000000000a', '00000000-0000-4000-8000-000000000009',
            '00000000-0000-4000-8000-000000000001', '00000000-0000-4000-8000-00000000000b',
            '00000000-0000-4000-8000-000000000004', 5, 5, 5, 5);
INSERT INTO order_events (id, order_id, customer_id, event_type, from_status, to_status)
    VALUES ('00000000-0000-4000-8000-00000000000c', '00000000-0000-4000-8000-000000000009',
            '00000000-0000-4000-8000-000000000001', 'STATUS_CHANGE', 'PICKED', 'SHIPPED');
INSERT INTO inventory_movements (id, movement_type, customer_id, product_id, quantity,
                                 from_location_id, from_status)
    VALUES ('00000000-0000-4000-8000-00000000000d', 'SHIPMENT_OUT',
            '00000000-0000-4000-8000-000000000001', '00000000-0000-4000-8000-000000000004', 5,
            '00000000-0000-4000-8000-000000000003', 'AVAILABLE');
INSERT INTO inventory_movements (id, movement_type, customer_id, product_id, quantity,
                                 to_location_id, to_status)
    VALUES ('00000000-0000-4000-8000-00000000000e', 'RETURN_IN',
            '00000000-0000-4000-8000-000000000001', '00000000-0000-4000-8000-000000000004', 2,
            '00000000-0000-4000-8000-000000000003', 'INSPECTION');
"""


def _seed_stage6_rows(url) -> None:
    engine = sa.create_engine(url)
    try:
        with engine.begin() as conn:
            for statement in SEED_STAGE6_SQL.split(";\n"):
                if statement.strip():
                    conn.execute(sa.text(statement))
    finally:
        engine.dispose()


SEED_STAGE7_SQL = """
SET LOCAL session_replication_role = replica;
INSERT INTO customers (id, business_name, tax_identifier)
    VALUES ('00000000-0000-4000-8000-000000007001', 'Cliente 7', 'T-7');
INSERT INTO carriers (id, code, name)
    VALUES ('00000000-0000-4000-8000-000000007002', 'TRANS7', 'Transportista 7');
INSERT INTO shipments (id, tracking_code, order_id, customer_id, warehouse_id, carrier_id,
                       status, dispatch_id, dispatched_at)
    VALUES ('00000000-0000-4000-8000-000000007003', 'TRC000000007',
            '00000000-0000-4000-8000-000000007004', '00000000-0000-4000-8000-000000007001',
            '00000000-0000-4000-8000-000000007005', '00000000-0000-4000-8000-000000007002',
            'DELIVERED', '00000000-0000-4000-8000-000000007006', now()),
           ('00000000-0000-4000-8000-000000007007', 'TRC000000008',
            '00000000-0000-4000-8000-000000007004', '00000000-0000-4000-8000-000000007001',
            '00000000-0000-4000-8000-000000007005', '00000000-0000-4000-8000-000000007002',
            'FAILED_DELIVERY', '00000000-0000-4000-8000-000000007006', now());
INSERT INTO shipment_items (id, package_id, shipment_id, customer_id, order_id, order_line_id,
                            product_id, quantity, delivered_quantity, returned_quantity)
    VALUES ('00000000-0000-4000-8000-000000007008', '00000000-0000-4000-8000-000000007009',
            '00000000-0000-4000-8000-000000007003', '00000000-0000-4000-8000-000000007001',
            '00000000-0000-4000-8000-000000007004', '00000000-0000-4000-8000-00000000700a',
            '00000000-0000-4000-8000-00000000700b', 5, 5, 0);
"""


SEED_STAGE8_SQL = """
SET LOCAL session_replication_role = replica;
INSERT INTO customers (id, business_name, tax_identifier)
    VALUES ('00000000-0000-4000-8000-000000008001', 'Cliente 8', 'T-8');
INSERT INTO users (id, email, password_hash, first_name, last_name)
    VALUES ('00000000-0000-4000-8000-000000008002', 'interno8@trace.local', 'x', 'I', 'U');
INSERT INTO incident_types (id, code, name, default_priority, requires_closure_approval,
                            is_system, is_active)
    VALUES ('00000000-0000-4000-8000-000000008003', 'CUSTOM_TYPE', 'Tipo propio', 'LOW', false,
            false, true);
INSERT INTO incidents (id, number, type_id, customer_id, title, description, priority, status,
                       occurred_at, reporter_id, reopened_count)
    VALUES ('00000000-0000-4000-8000-000000008004', 'INC-000001',
            '00000000-0000-4000-8000-000000008003', '00000000-0000-4000-8000-000000008001',
            'Titulo', 'Descripcion', 'LOW', 'OPEN', now(),
            '00000000-0000-4000-8000-000000008002', 0);
"""


def _grants(url, code: str) -> list[str]:
    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            return list(
                conn.execute(
                    sa.text(
                        "SELECT r.name FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
                        "JOIN permissions p ON p.id = rp.permission_id WHERE p.code = :c "
                        "ORDER BY r.name"
                    ),
                    {"c": code},
                ).scalars()
            )
    finally:
        engine.dispose()


def test_etapa11_upgrade_grants_triggers_and_step_down(temp_db_url):
    """Etapa 11: 6 tables, only the two configuration tables audited, the grants of the two new
    permissions (CARRIER never gets ``notifications.read``), and a clean step down to 57."""
    _flask_db(temp_db_url, "upgrade")
    state = _state(temp_db_url)
    _assert_at_head(state)
    assert state["tables"] >= NOTIFICATION_TABLES
    assert state["triggers"] >= NOTIFICATION_TRIGGERS
    assert not (NOTIFICATION_NOT_AUDITED & state["triggers"])
    assert _grants(temp_db_url, "notifications.read") == sorted(
        [
            "AUDITOR",
            "CUSTOMER_USER",
            "DISPATCH_OPERATOR",
            "LOGISTICS_ADMIN",
            "PICKER",
            "RECEIVING_OPERATOR",
            "SUPER_ADMIN",
            "SUPERVISOR",
            "WAREHOUSE_OPERATOR",
        ]
    )
    assert "CARRIER" not in _grants(temp_db_url, "notifications.read")
    assert _grants(temp_db_url, "integrations.manage") == ["LOGISTICS_ADMIN", "SUPER_ADMIN"]
    # The migration seeds permissions before the triggers exist: nothing is audited on a fresh DB.
    assert _scalar(temp_db_url, "SELECT count(*) FROM audit_log") == 0
    # Constraints of the new tables are enforced by the database.
    engine = sa.create_engine(temp_db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                sa.text(
                    "INSERT INTO customers (id, business_name, tax_identifier) "
                    "VALUES ('00000000-0000-4000-8000-0000000b1101', 'Cliente E11', 'T-11')"
                )
            )
        for sql in (
            "INSERT INTO notification_outbox (id, event_type, entity_type, entity_id, dedupe_key, "
            "payload) VALUES (gen_random_uuid(), 'x', 'e', gen_random_uuid(), 'k', '[]'::jsonb)",
            "INSERT INTO integration_endpoints (id, customer_id, name, url) VALUES "
            "(gen_random_uuid(), '00000000-0000-4000-8000-0000000b1101', 'n', 'ftp://x.test/')",
            "INSERT INTO integration_endpoints (id, customer_id, name, url, secret_env) VALUES "
            "(gen_random_uuid(), '00000000-0000-4000-8000-0000000b1101', 'n', 'https://x.test/', "
            "'minuscula')",
        ):
            with pytest.raises(sa.exc.IntegrityError), engine.begin() as conn:
                conn.execute(sa.text(sql))
    finally:
        engine.dispose()

    _flask_db(temp_db_url, "downgrade")  # Etapa 11 -> Etapa 10
    state = _state(temp_db_url)
    assert state["version"] is not None and state["version"] != _head()
    assert state["counts"]["permissions"] == 57
    assert not (NOTIFICATION_TABLES & state["tables"])
    assert not (NOTIFICATION_TRIGGERS & state["triggers"])
    assert (
        _scalar(
            temp_db_url,
            "SELECT count(*) FROM permissions WHERE code = ANY(:codes)",
            codes=sorted(NOTIFICATION_PERMISSION_CODES),
        )
        == 0
    )
    assert state["tables"] >= EXPECTED_TABLES | INCIDENT_TABLES | AUDIT_TABLES | REPORT_TABLES
    assert state["triggers"] >= AUDIT_STRUCTURAL_TRIGGERS | REPORT_TRIGGERS
    assert _scalar(temp_db_url, "SELECT count(*) FROM customers WHERE tax_identifier = 'T-11'") == 1

    _flask_db(temp_db_url, "upgrade")
    _assert_at_head(_state(temp_db_url))
    _flask_db(temp_db_url, "downgrade", "base")  # leaves the shared database empty again


def test_step_down_etapa10_removes_report_exports_and_keeps_the_rest(temp_db_url):
    """Stepping down the Etapa 10 revision: 56 permissions (``reports.export`` and its grants go
    away, ``reports.read`` stays), ``report_exports`` and its two triggers go away; Etapas 2-9 stay.
    Going up again recreates them and grants ``reports.export`` to the roles that read reports."""
    _flask_db(temp_db_url, "upgrade")
    _assert_at_head(_state(temp_db_url))
    grants_sql = (
        "SELECT r.name FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
        "JOIN permissions p ON p.id = rp.permission_id WHERE p.code = 'reports.export' "
        "ORDER BY r.name"
    )
    engine = sa.create_engine(temp_db_url)
    try:
        with engine.connect() as conn:
            granted = conn.execute(sa.text(grants_sql)).scalars().all()
            readers = (
                conn.execute(
                    sa.text(
                        "SELECT r.name FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
                        "JOIN permissions p ON p.id = rp.permission_id "
                        "WHERE p.code = 'reports.read' ORDER BY r.name"
                    )
                )
                .scalars()
                .all()
            )
    finally:
        engine.dispose()
    assert granted == readers and len(granted) == 5

    _flask_db(temp_db_url, "downgrade")  # Etapa 11 -> Etapa 10
    _flask_db(temp_db_url, "downgrade")  # Etapa 10 -> Etapa 9
    state = _state(temp_db_url)
    assert state["version"] is not None and state["version"] != _head()
    assert state["counts"]["permissions"] == 56
    assert not (REPORT_TABLES & state["tables"])
    assert not (REPORT_TRIGGERS & state["triggers"])
    assert (
        _scalar(temp_db_url, "SELECT count(*) FROM permissions WHERE code = 'reports.export'") == 0
    )
    assert _scalar(temp_db_url, "SELECT count(*) FROM permissions WHERE code = 'reports.read'") == 1
    assert state["tables"] >= EXPECTED_TABLES | INCIDENT_TABLES | AUDIT_TABLES
    assert state["triggers"] >= AUDIT_STRUCTURAL_TRIGGERS

    _flask_db(temp_db_url, "upgrade")
    _assert_at_head(_state(temp_db_url))
    _flask_db(temp_db_url, "downgrade", "base")  # leaves the shared database empty again


def test_fresh_upgrade_leaves_an_empty_audit_log(temp_db_url):
    """Migrations seed reference data before the audit triggers exist: a freshly upgraded database
    has no audit rows (the grants of ``reports.export`` must not be audited by the migration)."""
    _flask_db(temp_db_url, "upgrade")
    try:
        assert _scalar(temp_db_url, "SELECT count(*) FROM audit_log") == 0
    finally:
        _flask_db(temp_db_url, "downgrade", "base")


def test_step_down_etapa9_removes_audit_and_keeps_the_rest(temp_db_url):
    """Stepping down the Etapa 9 revision: 54 permissions (``audit.read`` is older and stays),
    ``audit_log`` / ``audit_publication``, the three audit functions and every ``trg_audit_*``
    trigger go away; Etapas 2-8 and their data stay. Going up again recreates them."""
    _flask_db(temp_db_url, "upgrade")
    _assert_at_head(_state(temp_db_url))
    engine = sa.create_engine(temp_db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                sa.text(
                    "INSERT INTO customers (id, business_name, tax_identifier) "
                    "VALUES (gen_random_uuid(), 'Cliente E9', 'T-9')"
                )
            )
            audited = conn.execute(sa.text("SELECT count(*) FROM audit_log")).scalar()
    finally:
        engine.dispose()
    assert audited == 1  # the trigger wrote the INSERT of the customer
    assert (
        _scalar(
            temp_db_url,
            "SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'trg\\_audit\\_%' "
            "AND NOT tgisinternal",
        )
        >= 50
    )

    _flask_db(temp_db_url, "downgrade")  # Etapa 11 -> Etapa 10
    _flask_db(temp_db_url, "downgrade")  # Etapa 10 -> Etapa 9
    _flask_db(temp_db_url, "downgrade")  # Etapa 9 -> Etapa 8
    state = _state(temp_db_url)
    assert state["version"] is not None and state["version"] != _head()
    assert state["counts"]["permissions"] == 54
    assert not (AUDIT_TABLES & state["tables"])
    assert not (AUDIT_FUNCTIONS & state["functions"])
    assert not (AUDIT_STRUCTURAL_TRIGGERS & state["triggers"])
    assert not any(t.startswith("trg_audit_") for t in state["triggers"])
    assert (
        _scalar(
            temp_db_url,
            "SELECT count(*) FROM permissions WHERE code = ANY(:codes)",
            codes=sorted(AUDIT_PERMISSION_CODES),
        )
        == 0
    )
    # audit.read predates Etapa 9: it and its grants stay.
    assert _scalar(temp_db_url, "SELECT count(*) FROM permissions WHERE code = 'audit.read'") == 1
    assert (
        _scalar(
            temp_db_url,
            "SELECT count(*) FROM role_permissions rp "
            "JOIN permissions p ON p.id = rp.permission_id "
            "WHERE p.code = 'audit.read'",
        )
        == 3
    )
    # Etapas 2-8 stay, and so does the shared append-only function of the earlier histories.
    assert state["tables"] >= (
        EXPECTED_TABLES
        | CATALOG_TABLES
        | INVENTORY_TABLES
        | ORDER_TABLES
        | SHIPMENT_TABLES
        | DELIVERY_TABLES
        | INCIDENT_TABLES
    )
    assert state["triggers"] >= (
        CATALOG_TRIGGERS | INVENTORY_TRIGGERS | ORDER_TRIGGERS | SHIPMENT_TRIGGERS
    )
    assert "trace_append_only" in state["functions"]
    assert _scalar(temp_db_url, "SELECT count(*) FROM customers WHERE tax_identifier = 'T-9'") == 1

    _flask_db(temp_db_url, "upgrade")
    _assert_at_head(_state(temp_db_url))
    assert _scalar(temp_db_url, "SELECT count(*) FROM audit_log") == 0
    assert _scalar(temp_db_url, "SELECT last_audit_id FROM audit_publication WHERE id = 1") == 0
    _flask_db(temp_db_url, "downgrade", "base")  # leaves the shared database empty again


def test_step_down_etapa8_removes_incidents_and_keeps_the_rest(temp_db_url):
    """Stepping down the Etapa 8 revision: 48 permissions (and their grants); the six incident
    tables with their triggers, functions and the sequence, plus the two ownership unique
    constraints, go away; Etapas 2-7 (and their data) stay. Going up again re-seeds the 11 system
    incident types (reference data) and the 6 permissions."""
    _flask_db(temp_db_url, "upgrade")
    _assert_at_head(_state(temp_db_url))
    engine = sa.create_engine(temp_db_url)
    try:
        with engine.begin() as conn:  # integrity is checked by the triggers of the app, not here
            for statement in SEED_STAGE8_SQL.split(";\n"):
                if statement.strip():
                    conn.execute(sa.text(statement))
    finally:
        engine.dispose()

    _flask_db(temp_db_url, "downgrade")  # Etapa 11 -> Etapa 10
    _flask_db(temp_db_url, "downgrade")  # Etapa 10 -> Etapa 9
    _flask_db(temp_db_url, "downgrade")  # Etapa 9 -> Etapa 8
    _flask_db(temp_db_url, "downgrade")  # Etapa 8 -> Etapa 7
    state = _state(temp_db_url)
    assert state["version"] is not None and state["version"] != _head()
    assert state["counts"]["permissions"] == 48
    assert not (INCIDENT_TABLES & state["tables"])
    assert not (INCIDENT_TRIGGERS & state["triggers"])
    assert not (INCIDENT_FUNCTIONS & state["functions"])
    assert not (INCIDENT_SEQUENCES & _sequences(temp_db_url))
    assert state["tables"] >= (
        EXPECTED_TABLES
        | CATALOG_TABLES
        | INVENTORY_TABLES
        | ORDER_TABLES
        | SHIPMENT_TABLES
        | DELIVERY_TABLES
    )
    assert state["triggers"] >= (
        CATALOG_TRIGGERS
        | INVENTORY_TRIGGERS
        | ORDER_TRIGGERS
        | SHIPMENT_TRIGGERS
        | DELIVERY_TRIGGERS
    )
    assert (
        _scalar(temp_db_url, "SELECT count(*) FROM permissions WHERE code LIKE 'incidents.%'") == 0
    )
    assert (
        _scalar(
            temp_db_url,
            "SELECT count(*) FROM pg_constraint WHERE conname = ANY(:names)",
            names=sorted(INCIDENT_CONSTRAINTS),
        )
        == 0
    )
    # Data of other modules is untouched.
    assert _scalar(temp_db_url, "SELECT count(*) FROM customers WHERE tax_identifier = 'T-8'") == 1
    assert _scalar(temp_db_url, "SELECT count(*) FROM users") == 1

    _flask_db(temp_db_url, "upgrade")
    _assert_at_head(_state(temp_db_url))
    assert _scalar(temp_db_url, "SELECT count(*) FROM incident_types") == 11
    assert _scalar(temp_db_url, "SELECT count(*) FROM incidents") == 0
    _flask_db(temp_db_url, "downgrade", "base")  # leaves the shared database empty again


def test_step_down_etapa7_keeps_delivered_shipments(temp_db_url):
    """Stepping down the Etapa 7 revision: 45 permissions; delivery tables, triggers, sequence and
    quantity columns go away; shipments already DELIVERED / FAILED_DELIVERY are kept as they are
    (both states exist in the Etapa 6 schema); Etapas 2-6 stay."""
    _flask_db(temp_db_url, "upgrade")
    _assert_at_head(_state(temp_db_url))
    engine = sa.create_engine(temp_db_url)
    try:
        with engine.begin() as conn:  # integrity is checked by the triggers of the app, not here
            for statement in SEED_STAGE7_SQL.split(";\n"):
                if statement.strip():
                    conn.execute(sa.text(statement))
    finally:
        engine.dispose()

    _flask_db(temp_db_url, "downgrade")  # Etapa 11 -> Etapa 10
    _flask_db(temp_db_url, "downgrade")  # Etapa 10 -> Etapa 9
    _flask_db(temp_db_url, "downgrade")  # Etapa 9 -> Etapa 8
    _flask_db(temp_db_url, "downgrade")  # Etapa 8 -> Etapa 7
    _flask_db(temp_db_url, "downgrade")  # Etapa 7 -> Etapa 6
    state = _state(temp_db_url)
    assert state["version"] is not None and state["version"] != _head()
    assert state["counts"]["permissions"] == 45
    assert not (DELIVERY_TABLES & state["tables"])
    assert not (DELIVERY_TRIGGERS & state["triggers"])
    assert not (DELIVERY_SEQUENCES & _sequences(temp_db_url))
    assert state["tables"] >= (
        EXPECTED_TABLES | CATALOG_TABLES | INVENTORY_TABLES | ORDER_TABLES | SHIPMENT_TABLES
    )
    assert state["triggers"] >= (
        CATALOG_TRIGGERS | INVENTORY_TRIGGERS | ORDER_TRIGGERS | SHIPMENT_TRIGGERS
    )
    for table, column in (
        ("shipment_items", "delivered_quantity"),
        ("shipment_items", "returned_quantity"),
        ("order_lines", "delivered_quantity"),
    ):
        assert (
            _scalar(
                temp_db_url,
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name = :t AND column_name = :c",
                t=table,
                c=column,
            )
            == 0
        ), (table, column)
    # Delivered / failed shipments are not converted.
    statuses = _scalar(temp_db_url, "SELECT string_agg(status, ',' ORDER BY status) FROM shipments")
    assert statuses == "DELIVERED,FAILED_DELIVERY"
    # The deliveries.* permissions (and their grants) are gone, shipments.* stay.
    assert (
        _scalar(temp_db_url, "SELECT count(*) FROM permissions WHERE code LIKE 'deliveries.%'") == 0
    )
    assert (
        _scalar(temp_db_url, "SELECT count(*) FROM permissions WHERE code = 'shipments.read'") == 1
    )

    _flask_db(temp_db_url, "upgrade")
    state = _state(temp_db_url)
    _assert_at_head(state)
    assert _scalar(temp_db_url, "SELECT count(*) FROM shipments WHERE status = 'DELIVERED'") == 1
    _flask_db(temp_db_url, "downgrade", "base")  # leaves the shared database empty again


def test_step_down_etapa6_converts_data(temp_db_url):
    """Stepping down the Etapa 6 revision: 42 permissions, SHIPPED -> PICKED, SHIPMENT_OUT ->
    ISSUE, RETURN_IN -> RECEIPT and users of a carrier deactivated; shipment tables go away."""
    _flask_db(temp_db_url, "upgrade")
    _seed_stage6_rows(temp_db_url)

    _flask_db(temp_db_url, "downgrade")  # Etapa 11 -> Etapa 10
    _flask_db(temp_db_url, "downgrade")  # Etapa 10 -> Etapa 9
    _flask_db(temp_db_url, "downgrade")  # Etapa 9
    _flask_db(temp_db_url, "downgrade")  # Etapa 8
    _flask_db(temp_db_url, "downgrade")  # Etapa 7
    _flask_db(temp_db_url, "downgrade")  # Etapa 6
    state = _state(temp_db_url)
    assert state["version"] is not None and state["version"] != _head()
    assert state["counts"]["permissions"] == 42
    assert not (SHIPMENT_TABLES & state["tables"])
    assert not (SHIPMENT_TRIGGERS & state["triggers"])
    assert not (SHIPMENT_SEQUENCES & _sequences(temp_db_url))
    # Etapas 2-5 stay.
    assert state["tables"] >= (EXPECTED_TABLES | CATALOG_TABLES | INVENTORY_TABLES | ORDER_TABLES)
    assert state["triggers"] >= CATALOG_TRIGGERS | INVENTORY_TRIGGERS | ORDER_TRIGGERS
    assert (
        _scalar(
            temp_db_url,
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_name = 'users' AND column_name = 'carrier_id'",
        )
        == 0
    )
    # Order statuses (also in the immutable event log) go back to PICKED.
    assert _scalar(temp_db_url, "SELECT status FROM orders") == "PICKED"
    assert _scalar(temp_db_url, "SELECT to_status FROM order_events") == "PICKED"
    assert _scalar(temp_db_url, "SELECT from_status FROM order_events") == "PICKED"
    # Movements: SHIPMENT_OUT -> ISSUE, RETURN_IN -> RECEIPT.
    assert (
        _scalar(
            temp_db_url,
            "SELECT movement_type FROM inventory_movements "
            "WHERE id = '00000000-0000-4000-8000-00000000000d'",
        )
        == "ISSUE"
    )
    assert (
        _scalar(
            temp_db_url,
            "SELECT movement_type FROM inventory_movements "
            "WHERE id = '00000000-0000-4000-8000-00000000000e'",
        )
        == "RECEIPT"
    )
    # The movements immutability trigger is back in place.
    assert "trg_inventory_movements_immutable" in state["triggers"]
    # The user of the (dropped) carrier is deactivated; the internal user is untouched.
    assert (
        _scalar(temp_db_url, "SELECT is_active FROM users WHERE email = 'carrier@trace.local'")
        is False
    )
    assert (
        _scalar(temp_db_url, "SELECT is_active FROM users WHERE email = 'interno@trace.local'")
        is True
    )
    # The widened order status list is gone: SHIPPED is no longer valid.
    engine = sa.create_engine(temp_db_url)
    try:
        with engine.connect() as conn, pytest.raises(sa.exc.IntegrityError):
            conn.execute(sa.text("UPDATE orders SET status = 'SHIPPED'"))
    finally:
        engine.dispose()

    _flask_db(temp_db_url, "upgrade")
    _assert_at_head(_state(temp_db_url))


def test_step_down_and_up_one_revision(temp_db_url):
    _flask_db(temp_db_url, "upgrade")
    _flask_db(temp_db_url, "downgrade")  # Etapa 11 -> Etapa 10
    _flask_db(temp_db_url, "downgrade")  # Etapa 10 -> Etapa 9
    _flask_db(temp_db_url, "downgrade")  # Etapa 9
    _flask_db(temp_db_url, "downgrade")  # Etapa 8
    _flask_db(temp_db_url, "downgrade")  # Etapa 7
    _flask_db(temp_db_url, "downgrade")  # Etapa 6
    _flask_db(temp_db_url, "downgrade")  # Etapa 5
    state = _state(temp_db_url)
    assert state["version"] is not None and state["version"] != _head()
    # Two steps down remove shipments and requests/approvals/orders/picking; Etapas 2-4 stay.
    assert not (SHIPMENT_TABLES & state["tables"])
    assert not (ORDER_TABLES & state["tables"])
    assert state["tables"] >= EXPECTED_TABLES | CATALOG_TABLES | INVENTORY_TABLES
    assert not (ORDER_TRIGGERS & state["triggers"])
    assert not (ORDER_FUNCTIONS & state["functions"])
    assert state["triggers"] >= CATALOG_TRIGGERS | INVENTORY_TRIGGERS
    assert state["functions"] >= INVENTORY_FUNCTIONS
    sequences = _sequences(temp_db_url)
    assert not (ORDER_SEQUENCES & sequences) and not (SHIPMENT_SEQUENCES & sequences)
    assert sequences >= INVENTORY_SEQUENCES
    assert not (INCIDENT_TABLES & state["tables"])
    assert state["counts"]["permissions"] == 34
    # products_integrity_check is restored to its Etapa 4 version; orders.create description too.
    source = _products_function_source(temp_db_url)
    assert "FROM receipt_lines" in source
    assert "FROM order_lines" not in source and "FROM picking_lines" not in source
    description = _scalar(
        temp_db_url, "SELECT description FROM permissions WHERE code = 'orders.create'"
    )
    assert description == "Crear pedidos"

    # A third step down removes warehouses/receipts/inventory (Etapa 4); Etapas 2-3 stay.
    _flask_db(temp_db_url, "downgrade")
    state = _state(temp_db_url)
    assert not (INVENTORY_TABLES & state["tables"])
    assert state["tables"] >= EXPECTED_TABLES | CATALOG_TABLES
    assert not (INVENTORY_TRIGGERS & state["triggers"])
    assert not (INVENTORY_FUNCTIONS & state["functions"])
    assert state["triggers"] >= CATALOG_TRIGGERS
    assert not (INVENTORY_SEQUENCES & _sequences(temp_db_url))
    assert state["counts"]["permissions"] == 27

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
