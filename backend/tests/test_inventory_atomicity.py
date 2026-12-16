"""Decisión 7 (2026-12-16) — every operation is one transaction: a receipt whose last line is
invalid leaves nothing (balances, movements, discrepancies, lots, serials, receipt lines, order
quantities or status, events); the same for multi-line transfers."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tests.catalog_helpers import create_lot
from tests.helpers import assert_error, mongo_events
from tests.inventory_helpers import (
    API,
    balances,
    create_order,
    create_product,
    ok,
    receive,
    setup_warehouse,
    stocked,
    table_counts,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, demo_data):
    andina, plata = demo_data["andina"], demo_data["plata"]
    wh = setup_warehouse(client, admin_headers)
    plain = create_product(client, admin_headers, andina, sku="AT-PLAIN")
    lotted = create_product(client, admin_headers, andina, sku="AT-LOT", tracking_type="LOT")
    serial = create_product(client, admin_headers, andina, sku="AT-SER", tracking_type="SERIAL")
    unexpected = create_product(client, admin_headers, andina, sku="AT-EXTRA")
    foreign = create_product(client, admin_headers, plata, sku="AT-PLATA")
    existing_lot = create_lot(
        client,
        admin_headers,
        lotted["id"],
        "L-EXIST",
        expires_on=(date.today() + timedelta(days=90)).isoformat(),
    )
    # A serial already in stock (another order).
    stocked(
        client,
        admin_headers,
        andina,
        wh["warehouse"],
        wh["P03"],
        serial["id"],
        1,
        serial_numbers=["SN-STOCK"],
    )
    order = create_order(
        client,
        admin_headers,
        andina,
        wh["warehouse"],
        [(plain["id"], 10), (lotted["id"], 5), (serial["id"], 2)],
    )
    # First partial receipt: the order is PARTIALLY_RECEIVED with 2 accepted units.
    ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"order_line_id": order["lines"][0]["id"], "quantity": "2"}],
        ),
        201,
    )
    ok(
        client.patch(
            f"{API}/locations/{wh['P02']}", json={"inbound_blocked": True}, headers=admin_headers
        )
    )
    return {
        "wh": wh,
        "order": order,
        "plain": plain,
        "lotted": lotted,
        "serial": serial,
        "unexpected": unexpected,
        "foreign": foreign,
        "existing_lot": existing_lot,
    }


def _valid_lines(env):
    plain, lotted, _ = env["order"]["lines"]
    return [
        # 8 accepted + 3 overage (INSPECTION, OVERAGE) + 1 damaged (BLOCKED, DAMAGED)
        {"order_line_id": plain["id"], "quantity": "11", "damaged_quantity": "1"},
        # a lot that does not exist yet
        {
            "order_line_id": lotted["id"],
            "quantity": "5",
            "lot_code": "L-NUEVO",
            "expires_on": (date.today() + timedelta(days=200)).isoformat(),
        },
        # unexpected product -> INSPECTION + UNEXPECTED_PRODUCT
        {"product_id": env["unexpected"]["id"], "quantity": "2"},
    ]


def _bad_line(env, kind):
    serial_line = env["order"]["lines"][2]["id"]
    if kind == "serial_in_stock":
        return {
            "order_line_id": serial_line,
            "quantity": "2",
            "serial_numbers": ["SN-NEW", "SN-STOCK"],
        }, (
            409,
            "serial_in_stock",
        )
    if kind == "location_inbound_blocked":
        return {
            "order_line_id": serial_line,
            "quantity": "2",
            "serial_numbers": ["SN-NEW", "SN-NEW2"],
            "location_id": env["wh"]["P02"],
        }, (409, "location_inbound_blocked")
    if kind == "lot_mismatch":
        return {
            "product_id": env["lotted"]["id"],
            "quantity": "1",
            "lot_code": "L-EXIST",
            "expires_on": (date.today() + timedelta(days=1)).isoformat(),
        }, (409, "lot_mismatch")
    if kind == "foreign_product":
        return {"product_id": env["foreign"]["id"], "quantity": "1"}, (422, None)
    if kind == "location_not_storable":
        return {
            "order_line_id": serial_line,
            "quantity": "2",
            "serial_numbers": ["SN-NEW", "SN-NEW2"],
            "location_id": env["wh"]["level"],
        }, (422, "location_not_storable")
    raise AssertionError(kind)


def _order_state(client, headers, env):
    order = ok(client.get(f"{API}/receipt-orders/{env['order']['id']}", headers=headers))
    return {
        "status": order["status"],
        "receipts_count": order["receipts_count"],
        "open_discrepancies_count": order["open_discrepancies_count"],
        "lines": [
            (
                line["accepted_quantity"],
                line["damaged_quantity"],
                line["overage_quantity"],
                line["pending_quantity"],
            )
            for line in order["lines"]
        ],
    }


@pytest.mark.parametrize(
    "kind",
    [
        "serial_in_stock",
        "location_inbound_blocked",
        "lot_mismatch",
        "foreign_product",
        "location_not_storable",
    ],
)
def test_receipt_with_invalid_last_line_leaves_nothing(app, client, admin_headers, env, kind):
    counts = table_counts(app)
    state = _order_state(client, admin_headers, env)
    stock = balances(client, admin_headers)
    events = len(mongo_events("receipt.registered"))
    assert state["status"] == "PARTIALLY_RECEIVED"

    bad, (status, code) = _bad_line(env, kind)
    response = receive(
        client, admin_headers, env["order"]["id"], env["wh"]["P01"], [*_valid_lines(env), bad]
    )
    assert_error(response, status, code)

    assert table_counts(app) == counts
    assert _order_state(client, admin_headers, env) == state
    assert balances(client, admin_headers) == stock
    lots = ok(
        client.get(
            f"{API}/lots", query_string={"product_id": env["lotted"]["id"]}, headers=admin_headers
        )
    )["items"]
    assert [lot["lot_code"] for lot in lots] == ["L-EXIST"]
    serials = ok(
        client.get(
            f"{API}/serials",
            query_string={"product_id": env["serial"]["id"]},
            headers=admin_headers,
        )
    )["items"]
    assert [s["serial_number"] for s in serials] == ["SN-STOCK"]
    assert len(mongo_events("receipt.registered")) == events

    # Fixed, the very same lines are received in one go (nothing half-applied blocks them).
    good_tail = {
        "order_line_id": env["order"]["lines"][2]["id"],
        "quantity": "2",
        "serial_numbers": ["SN-NEW", "SN-NEW2"],
    }
    receipt = ok(
        receive(
            client,
            admin_headers,
            env["order"]["id"],
            env["wh"]["P01"],
            [*_valid_lines(env), good_tail],
        ),
        201,
    )
    assert len(receipt["lines"]) == 4
    assert sorted(d["discrepancy_type"] for d in receipt["discrepancies"]) == [
        "DAMAGED",
        "OVERAGE",
        "UNEXPECTED_PRODUCT",
    ]
    assert _order_state(client, admin_headers, env)["status"] == "RECEIVED"


def test_transfer_with_invalid_last_line_leaves_nothing(app, client, admin_headers, demo_data):
    andina = demo_data["andina"]
    src = setup_warehouse(client, admin_headers, "DEP1")
    dst = setup_warehouse(client, admin_headers, "DEP2")
    first = create_product(client, admin_headers, andina, sku="TR-1")
    second = create_product(client, admin_headers, andina, sku="TR-2")
    stocked(client, admin_headers, andina, src["warehouse"], src["P01"], first["id"], 5)
    stocked(client, admin_headers, andina, src["warehouse"], src["P02"], second["id"], 1)
    counts = table_counts(app)
    stock = balances(client, admin_headers)
    response = client.post(
        f"{API}/inventory/transfers",
        json={
            "to_location_id": dst["P01"],
            "lines": [
                {"product_id": first["id"], "from_location_id": src["P01"], "quantity": "5"},
                {"product_id": second["id"], "from_location_id": src["P02"], "quantity": "2"},
            ],
        },
        headers=admin_headers,
    )
    assert_error(response, 409, "insufficient_stock")
    assert table_counts(app) == counts
    assert balances(client, admin_headers) == stock
    assert mongo_events("inventory.transfer_dispatched") == []
