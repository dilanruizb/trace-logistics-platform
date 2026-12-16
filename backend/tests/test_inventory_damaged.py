"""Decisión 3 (2026-12-16) — damaged units count as received to complete the order, enter
BLOCKED with a DAMAGED discrepancy, are never reservable, and the discrepancy is resolved whatever
the order status (partially received, received or closed)."""

from __future__ import annotations

import pytest

from tests.helpers import assert_error, mongo_events
from tests.inventory_helpers import (
    API,
    balances,
    create_order,
    create_product,
    discrepancies,
    ok,
    receive,
    setup_warehouse,
    summary_row,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, demo_data["andina"], sku="DAN-1")
    return {"wh": wh, "andina": demo_data["andina"], "pid": product["id"]}


def _order(client, headers, env, *lines):
    return create_order(client, headers, env["andina"], env["wh"]["warehouse"], list(lines))


def _receive(client, headers, env, order, good, damaged, index=0):
    return ok(
        receive(
            client,
            headers,
            order["id"],
            env["wh"]["P01"],
            [
                {
                    "order_line_id": order["lines"][index]["id"],
                    "quantity": str(good),
                    "damaged_quantity": str(damaged),
                }
            ],
        ),
        201,
    )


def _reserve(client, headers, env, quantity, ref="PED-1"):
    return client.post(
        f"{API}/inventory/reservations",
        json={
            "product_id": env["pid"],
            "warehouse_id": env["wh"]["warehouse"],
            "quantity": str(quantity),
            "reference_type": "order",
            "reference_id": ref,
        },
        headers=headers,
    )


def _resolve(client, headers, disc_id, resolution):
    return client.post(
        f"{API}/discrepancies/{disc_id}/resolve",
        json={"resolution": resolution, "notes": "Resolución de QA"},
        headers=headers,
    )


def _order_now(client, headers, order):
    return ok(client.get(f"{API}/receipt-orders/{order['id']}", headers=headers))


def test_damaged_units_complete_the_order(client, admin_headers, env):
    order = _order(client, admin_headers, env, (env["pid"], 5))
    receipt = _receive(client, admin_headers, env, order, good=3, damaged=2)
    current = _order_now(client, admin_headers, order)
    assert current["status"] == "RECEIVED"
    [line] = current["lines"]
    assert (
        line["received_quantity"],
        line["accepted_quantity"],
        line["damaged_quantity"],
        line["overage_quantity"],
        line["pending_quantity"],
    ) == ("5.000", "3.000", "2.000", "0.000", "0.000")
    assert current["open_discrepancies_count"] == 1
    [disc] = receipt["discrepancies"]
    assert (disc["discrepancy_type"], disc["held_status"], disc["quantity"], disc["status"]) == (
        "DAMAGED",
        "BLOCKED",
        "2.000",
        "OPEN",
    )
    by_status = {r["stock_status"]: r["quantity"] for r in balances(client, admin_headers)}
    assert by_status == {"AVAILABLE": "3.000", "BLOCKED": "2.000"}
    row = summary_row(client, admin_headers, env["pid"], env["wh"]["warehouse"])
    assert (row["physical_quantity"], row["available_quantity"], row["blocked_quantity"]) == (
        "5.000",
        "3.000",
        "2.000",
    )
    # A completed order admits no further receipts.
    assert_error(
        receive(
            client,
            admin_headers,
            order["id"],
            env["wh"]["P01"],
            [{"order_line_id": order["lines"][0]["id"], "quantity": "1"}],
        ),
        409,
        "receipt_order_not_open",
    )


def test_only_damaged_units_complete_the_order(client, admin_headers, env):
    order = _order(client, admin_headers, env, (env["pid"], 2))
    _receive(client, admin_headers, env, order, good=0, damaged=2)
    current = _order_now(client, admin_headers, order)
    assert current["status"] == "RECEIVED"
    assert current["lines"][0]["pending_quantity"] == "0.000"
    assert [r["stock_status"] for r in balances(client, admin_headers)] == ["BLOCKED"]


def test_damaged_beyond_expected_still_blocked(client, admin_headers, env):
    """More damaged than expected: all of them BLOCKED (no AVAILABLE), order RECEIVED."""
    order = _order(client, admin_headers, env, (env["pid"], 2))
    receipt = _receive(client, admin_headers, env, order, good=1, damaged=3)
    assert _order_now(client, admin_headers, order)["status"] == "RECEIVED"
    by_status = {r["stock_status"]: r["quantity"] for r in balances(client, admin_headers)}
    assert by_status["BLOCKED"] == "3.000"
    assert {d["discrepancy_type"] for d in receipt["discrepancies"]} >= {"DAMAGED"}


def test_partial_damaged_keeps_order_partially_received(client, admin_headers, env):
    order = _order(client, admin_headers, env, (env["pid"], 10))
    _receive(client, admin_headers, env, order, good=3, damaged=2)
    current = _order_now(client, admin_headers, order)
    assert current["status"] == "PARTIALLY_RECEIVED"
    assert current["lines"][0]["pending_quantity"] == "5.000"


def test_damaged_stock_is_not_reservable(client, admin_headers, env):
    order = _order(client, admin_headers, env, (env["pid"], 5))
    _receive(client, admin_headers, env, order, good=3, damaged=2)
    error = assert_error(_reserve(client, admin_headers, env, 4), 409, "insufficient_stock")
    assert error["details"]["available"] == "3.000"
    reservation = ok(_reserve(client, admin_headers, env, 3), 201)
    assert {a["location_id"] for a in reservation["allocations"]} == {env["wh"]["P01"]}
    [blocked] = [r for r in balances(client, admin_headers) if r["stock_status"] == "BLOCKED"]
    assert blocked["reserved_quantity"] == "0.000"
    assert_error(_reserve(client, admin_headers, env, 1, ref="PED-2"), 409, "insufficient_stock")


def test_released_damaged_stock_becomes_reservable(client, admin_headers, env):
    order = _order(client, admin_headers, env, (env["pid"], 5))
    receipt = _receive(client, admin_headers, env, order, good=3, damaged=2)
    ok(_resolve(client, admin_headers, receipt["discrepancies"][0]["id"], "RELEASE_TO_AVAILABLE"))
    reservation = ok(_reserve(client, admin_headers, env, 5), 201)
    assert reservation["quantity"] == "5.000"


def test_damaged_serials_are_blocked_and_not_reservable(client, admin_headers, env):
    product = create_product(
        client, admin_headers, env["andina"], sku="DAN-SER", tracking_type="SERIAL"
    )
    order = create_order(
        client, admin_headers, env["andina"], env["wh"]["warehouse"], [(product["id"], 2)]
    )
    ok(
        receive(
            client,
            admin_headers,
            order["id"],
            env["wh"]["P01"],
            [
                {
                    "order_line_id": order["lines"][0]["id"],
                    "quantity": "1",
                    "damaged_quantity": "1",
                    "serial_numbers": ["SN-OK", "SN-ROTO"],
                }
            ],
        ),
        201,
    )
    assert _order_now(client, admin_headers, order)["status"] == "RECEIVED"
    by_serial = {
        r["serial_number"]: r["stock_status"]
        for r in balances(client, admin_headers, product_id=product["id"])
    }
    assert by_serial == {"SN-OK": "AVAILABLE", "SN-ROTO": "BLOCKED"}
    body = {
        "product_id": product["id"],
        "warehouse_id": env["wh"]["warehouse"],
        "reference_type": "order",
    }
    ok(
        client.post(
            f"{API}/inventory/reservations",
            json={**body, "quantity": "1", "reference_id": "S-1"},
            headers=admin_headers,
        ),
        201,
    )
    assert_error(
        client.post(
            f"{API}/inventory/reservations",
            json={**body, "quantity": "1", "reference_id": "S-2"},
            headers=admin_headers,
        ),
        409,
        "insufficient_stock",
    )


# --------------------------------------------------------------------------- resolution vs status
def test_resolve_with_order_partially_received(client, admin_headers, env):
    order = _order(client, admin_headers, env, (env["pid"], 10))
    receipt = _receive(client, admin_headers, env, order, good=2, damaged=2)
    assert _order_now(client, admin_headers, order)["status"] == "PARTIALLY_RECEIVED"
    resolved = ok(
        _resolve(client, admin_headers, receipt["discrepancies"][0]["id"], "KEEP_BLOCKED")
    )
    assert resolved["status"] == "RESOLVED"
    current = _order_now(client, admin_headers, order)
    assert current["status"] == "PARTIALLY_RECEIVED" and current["open_discrepancies_count"] == 0
    # The order goes on receiving.
    _receive(client, admin_headers, env, order, good=6, damaged=0)
    assert _order_now(client, admin_headers, order)["status"] == "RECEIVED"


def test_resolve_with_order_received(client, admin_headers, env):
    order = _order(client, admin_headers, env, (env["pid"], 4))
    receipt = _receive(client, admin_headers, env, order, good=2, damaged=2)
    assert _order_now(client, admin_headers, order)["status"] == "RECEIVED"
    ok(_resolve(client, admin_headers, receipt["discrepancies"][0]["id"], "RELEASE_TO_AVAILABLE"))
    current = _order_now(client, admin_headers, order)
    assert current["status"] == "RECEIVED" and current["open_discrepancies_count"] == 0
    by_status = {r["stock_status"]: r["quantity"] for r in balances(client, admin_headers)}
    assert by_status == {"AVAILABLE": "4.000"}
    [event] = mongo_events("discrepancy.resolved")
    assert event["payload"]["resolution"] == "RELEASE_TO_AVAILABLE"


def test_resolve_with_order_closed(client, admin_headers, env):
    order = _order(client, admin_headers, env, (env["pid"], 10))
    receipt = _receive(client, admin_headers, env, order, good=2, damaged=3)
    ok(
        client.post(
            f"{API}/receipt-orders/{order['id']}/close",
            json={"reason": "El proveedor no envía más"},
            headers=admin_headers,
        )
    )
    current = _order_now(client, admin_headers, order)
    assert current["status"] == "CLOSED" and current["open_discrepancies_count"] == 2
    by_type = {
        d["discrepancy_type"]: d
        for d in discrepancies(client, admin_headers, receipt_order_id=order["id"])
    }
    assert by_type["SHORTAGE"]["quantity"] == "5.000"  # 10 - 2 accepted - 3 damaged
    damaged_id = receipt["discrepancies"][0]["id"]
    ok(_resolve(client, admin_headers, damaged_id, "WRITE_OFF"))
    ok(_resolve(client, admin_headers, by_type["SHORTAGE"]["id"], "ACCEPT_SHORTAGE"))
    current = _order_now(client, admin_headers, order)
    assert current["status"] == "CLOSED" and current["open_discrepancies_count"] == 0
    by_status = {r["stock_status"]: r["quantity"] for r in balances(client, admin_headers)}
    assert by_status == {"AVAILABLE": "2.000"}


def test_resolve_unexpected_with_order_open_lines_pending(client, admin_headers, env):
    """A receipt with only an unexpected product leaves every expected quantity pending; its
    discrepancy is resolved while the order is still awaiting goods."""
    extra = create_product(client, admin_headers, env["andina"], sku="DAN-EXTRA")
    order = _order(client, admin_headers, env, (env["pid"], 3))
    receipt = ok(
        receive(
            client,
            admin_headers,
            order["id"],
            env["wh"]["P01"],
            [{"product_id": extra["id"], "quantity": "2"}],
        ),
        201,
    )
    current = _order_now(client, admin_headers, order)
    assert current["status"] in ("OPEN", "PARTIALLY_RECEIVED")
    assert current["lines"][0]["pending_quantity"] == "3.000"
    ok(_resolve(client, admin_headers, receipt["discrepancies"][0]["id"], "RETURN_TO_SUPPLIER"))
    assert _order_now(client, admin_headers, order)["open_discrepancies_count"] == 0
