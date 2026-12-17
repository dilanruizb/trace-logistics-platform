"""Etapa 4 — demo seed of warehouses/locations and the ``flask inventory check`` command."""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.inventory_helpers import create_product, setup_warehouse, stocked


def _scalar(app, sql: str, **params):
    with app.app_context():
        value = db.session.scalar(sa.text(sql), params)
        db.session.remove()
    return value


@pytest.mark.usefixtures("clean_db")
def test_seed_demo_creates_warehouses_idempotently(app):
    runner = app.test_cli_runner()
    first = runner.invoke(args=["seed", "demo"])
    second = runner.invoke(args=["seed", "demo"])
    assert first.exit_code == 0, first.output
    assert second.exit_code == 0, second.output
    assert "warehouses=2" in first.output and "warehouses=0" in second.output
    assert _scalar(app, "SELECT count(*) FROM warehouses") == 2
    # 14 per warehouse since Etapa 6 (+ DESPACHO since Etapa 5 and DEVOLUCIONES, the RETURNS
    # special location).
    assert _scalar(app, "SELECT count(*) FROM locations") == 28
    assert (
        _scalar(
            app,
            "SELECT count(DISTINCT warehouse_id) FROM locations "
            "WHERE special_purpose = 'DISPATCH' AND code = 'DESPACHO'",
        )
        == 2
    )
    # Master data only: no stock, receipts or movements.
    for table in ("inventory_balances", "inventory_movements", "receipts", "receipt_orders"):
        assert _scalar(app, f"SELECT count(*) FROM {table}") == 0  # noqa: S608 - fixed names
    # Each warehouse points its default receiving location to its RECEIVING special location.
    rows = _scalar(
        app,
        "SELECT count(*) FROM warehouses w JOIN locations l "
        "ON l.id = (w.settings->>'default_receiving_location_id')::uuid "
        "WHERE l.special_purpose = 'RECEIVING' AND l.warehouse_id = w.id",
    )
    assert rows == 2
    # DESPACHO holds picked goods until dispatch: storable as well.
    assert _scalar(app, "SELECT count(*) FROM locations WHERE is_storable") == 18


@pytest.mark.usefixtures("demo_data")
def test_inventory_check_command(app, client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, demo_data["andina"])
    stocked(
        client, admin_headers, demo_data["andina"], wh["warehouse"], wh["P01"], product["id"], 4
    )
    runner = app.test_cli_runner()

    result = runner.invoke(args=["inventory", "check"])
    assert result.exit_code == 0, result.output
    assert "Inventario consistente" in result.output

    # Tamper with a balance behind the API: the check reports it and exits with an error.
    with app.app_context():
        db.session.execute(sa.text("UPDATE inventory_balances SET quantity = quantity + 1"))
        db.session.commit()
        db.session.remove()
    result = runner.invoke(args=["inventory", "check"])
    assert result.exit_code != 0
    assert '"balance_quantity": "5.000"' in result.output
    assert '"movements_quantity": "4.000"' in result.output
    from tests.inventory_helpers import check_consistency

    [difference] = check_consistency(app)
    assert difference["kind"] == "quantity" and difference["product_id"] == product["id"]
    # Restore so the shared teardown stays clean.
    with app.app_context():
        db.session.execute(sa.text("UPDATE inventory_balances SET quantity = quantity - 1"))
        db.session.commit()
        db.session.remove()
    assert check_consistency(app) == []
