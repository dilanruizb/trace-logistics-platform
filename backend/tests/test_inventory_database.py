"""Etapa 4 — PostgreSQL guarantees of migration c33d2ddfd479 (triggers, CHECK, UNIQUE), checked
directly by SQL so they hold even if the application layer is bypassed."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests.inventory_helpers import (
    API,
    balances,
    create_product,
    movements,
    ok,
    setup_warehouse,
    stocked,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, demo_data["andina"])
    serial = create_product(
        client, admin_headers, demo_data["andina"], sku="SER", tracking_type="SERIAL"
    )
    stocked(
        client, admin_headers, demo_data["andina"], wh["warehouse"], wh["P01"], product["id"], 5
    )
    stocked(
        client,
        admin_headers,
        demo_data["andina"],
        wh["warehouse"],
        wh["P02"],
        serial["id"],
        1,
        serial_numbers=["SN-1"],
    )
    [issue] = ok(
        client.post(
            f"{API}/inventory/issues",
            json={
                "product_id": product["id"],
                "location_id": wh["P01"],
                "quantity": "1",
                "reason": "x",
            },
            headers=admin_headers,
        ),
        201,
    )
    ok(
        client.post(
            f"{API}/inventory/movements/{issue['id']}/reverse",
            json={"reason": "Corrección"},
            headers=admin_headers,
        ),
        201,
    )
    return {
        "wh": wh,
        "pid": product["id"],
        "serial_pid": serial["id"],
        "serial_row": balances(client, admin_headers, product_id=serial["id"])[0],
        "issue": issue,
        "receipt_move": movements(
            client, admin_headers, product_id=product["id"], movement_type="RECEIPT"
        )[0],
    }


@pytest.fixture
def conn(app):
    with app.app_context():
        connection = db.engine.connect()
        outer = connection.begin()
        try:
            yield connection
        finally:
            outer.rollback()
            connection.close()
            db.session.remove()


def _violation(conn, sql: str, **params) -> str | None:
    savepoint = conn.begin_nested()
    with pytest.raises(IntegrityError) as excinfo:
        conn.execute(sa.text(sql), params)
    savepoint.rollback()
    return excinfo.value.orig.diag.constraint_name


def test_warehouse_code_and_location_structure_immutable(conn, env):
    wh = env["wh"]
    assert (
        _violation(conn, "UPDATE warehouses SET code = 'OTRO' WHERE id = :id", id=wh["warehouse"])
        == "trg_warehouses_code_immutable"
    )
    for sql in (
        "UPDATE locations SET code = 'P99' WHERE id = :id",
        "UPDATE locations SET parent_id = NULL WHERE id = :id",
        "UPDATE locations SET location_type = 'SPECIAL' WHERE id = :id",
    ):
        assert _violation(conn, sql, id=wh["P01"]) == "trg_locations_structure_immutable"


def test_location_hierarchy_trigger(conn, env):
    wh = env["wh"]
    constraint = _violation(
        conn,
        "INSERT INTO locations (id, warehouse_id, parent_id, location_type, code, full_code, "
        "is_storable, inbound_blocked, outbound_blocked, is_active, created_at, updated_at) "
        "VALUES (gen_random_uuid(), "
        ":w, :p, 'ZONE', 'Z9', 'DEP1/A/01/E1/N1/Z9', false, false, false, true, now(), now())",
        w=wh["warehouse"],
        p=wh["level"],
    )
    assert constraint == "trg_locations_hierarchy"
    constraint = _violation(
        conn,
        "INSERT INTO locations (id, warehouse_id, parent_id, location_type, code, full_code, "
        "is_storable, inbound_blocked, outbound_blocked, is_active, created_at, updated_at) "
        "VALUES (gen_random_uuid(), "
        ":w, :p, 'POSITION', 'P9', 'DEP1/MAL/P9', true, false, false, true, now(), now())",
        w=wh["warehouse"],
        p=wh["level"],
    )
    assert constraint == "trg_locations_full_code"


def test_balances_only_on_storable_locations_and_tracking(conn, env):
    wh = env["wh"]
    assert (
        _violation(
            conn,
            "UPDATE inventory_balances SET location_id = :zone WHERE product_id = :p",
            zone=wh["zone"],
            p=env["pid"],
        )
        == "trg_inventory_balances_location_not_storable"
    )
    assert (
        _violation(
            conn,
            "UPDATE inventory_balances SET serial_id = NULL WHERE product_id = :p",
            p=env["serial_pid"],
        )
        == "trg_inventory_balances_tracking"
    )


def test_serial_in_stock_only_once(conn, env):
    row = env["serial_row"]
    constraint = _violation(
        conn,
        "INSERT INTO inventory_balances (id, customer_id, product_id, warehouse_id, location_id, "
        "serial_id, stock_status, quantity, reserved_quantity, version, created_at, updated_at) "
        "SELECT gen_random_uuid(), customer_id, product_id, warehouse_id, :loc, serial_id, "
        "'BLOCKED', 1, 0, 1, now(), now() FROM inventory_balances WHERE id = :id",
        loc=env["wh"]["P03"],
        id=row["id"],
    )
    assert constraint == "uq_inventory_balances_serial_in_stock"
    assert (
        _violation(conn, "UPDATE inventory_balances SET quantity = 2 WHERE id = :id", id=row["id"])
        == "ck_inventory_balances_serial_single_unit"
    )


def test_single_reversal_and_reserved_only_available(conn, env):
    constraint = _violation(
        conn,
        "INSERT INTO inventory_movements (id, movement_type, customer_id, product_id, quantity, "
        "to_location_id, to_status, reverses_movement_id, created_at) "
        "SELECT gen_random_uuid(), 'REVERSAL', customer_id, product_id, quantity, "
        "from_location_id, from_status, id, now() FROM inventory_movements WHERE id = :id",
        id=env["issue"]["id"],
    )
    assert constraint == "uq_inventory_movements_single_reversal"
    constraint = _violation(
        conn,
        "UPDATE inventory_balances SET stock_status = 'BLOCKED', reserved_quantity = 1 "
        "WHERE product_id = :p",
        p=env["pid"],
    )
    assert constraint is not None and constraint.startswith("ck_inventory_balances")
    constraint = _violation(
        conn, "DELETE FROM inventory_movements WHERE id = :id", id=env["receipt_move"]["id"]
    )
    assert constraint == "trg_inventory_movements_immutable"
