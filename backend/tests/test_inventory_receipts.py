"""Etapa 4 — receipt orders and receipts (partial, overage, damaged, unexpected, lots, serials)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from tests.helpers import ANDINA_USER, OPERATOR, assert_error, mongo_events
from tests.inventory_helpers import (
    API,
    D,
    balances,
    create_location,
    create_order,
    create_product,
    discrepancies,
    movements,
    ok,
    receive,
    setup_warehouse,
    summary_row,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def wh(client, admin_headers):
    return setup_warehouse(client, admin_headers)


@pytest.fixture
def andina(demo_data):
    return demo_data["andina"]


def _statuses(client, headers, product_id) -> dict[str, str]:
    """{stock_status: quantity} of a product (all locations; one row per status expected)."""
    rows = balances(client, headers, product_id=product_id)
    result: dict[str, str] = {}
    for row in rows:
        assert row["stock_status"] not in result, rows
        result[row["stock_status"]] = row["quantity"]
    return result


# --------------------------------------------------------------------------- orders
def test_create_order_shape_and_numbering(client, admin_headers, wh, andina):
    product = create_product(client, admin_headers, andina)
    order = create_order(
        client,
        admin_headers,
        andina,
        wh["warehouse"],
        [(product["id"], 10)],
        supplier_reference="OC-1",
        expected_date="2026-12-20",
    )
    assert order["number"] == "REC-000001"
    assert order["status"] == "OPEN" and order["customer_name"] == "Distribuidora Andina S.A."
    assert order["warehouse_code"] == "DEP1"
    assert order["receipts_count"] == 0 and order["open_discrepancies_count"] == 0
    line = order["lines"][0]
    assert line["expected_quantity"] == "10.000" and line["pending_quantity"] == "10.000"
    assert line["received_quantity"] == "0.000" and line["tracking_type"] == "NONE"
    assert mongo_events("receipt_order.created")[0]["payload"]["number"] == "REC-000001"
    assert (
        create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 1)])["number"]
        == "REC-000002"
    )


def test_create_order_validations(client, admin_headers, wh, andina, demo_data):
    product = create_product(client, admin_headers, andina)
    kg = create_product(client, admin_headers, andina, sku="KG-1", unit_of_measure="KG")
    other = create_product(client, admin_headers, demo_data["plata"], sku="PLATA-1")
    inactive = create_product(client, admin_headers, andina, sku="OFF")
    ok(client.post(f"{API}/products/{inactive['id']}/disable", headers=admin_headers))

    def post(lines, **extra):
        body = {
            "customer_id": str(andina),
            "warehouse_id": wh["warehouse"],
            "supplier_name": "Proveedor",
            "lines": lines,
            **extra,
        }
        return client.post(f"{API}/receipt-orders", json=body, headers=admin_headers)

    line = {"product_id": product["id"], "expected_quantity": "1"}
    assert_error(post([line, line]), 422, "duplicate_product")
    assert_error(post([{**line, "expected_quantity": "1.5"}]), 422)  # UNIT is discrete
    assert_error(post([{**line, "expected_quantity": "0"}]), 422)
    assert_error(post([{**line, "expected_quantity": "1.0001"}]), 422)
    assert_error(post([{"product_id": other["id"], "expected_quantity": "1"}]), 422)
    assert_error(post([{"product_id": inactive["id"], "expected_quantity": "1"}]), 409)
    assert_error(post([]), 422)
    assert_error(post([line], warehouse_id="00000000-0000-0000-0000-000000000001"), 422)
    assert_error(
        client.post(
            f"{API}/receipt-orders",
            json={"warehouse_id": wh["warehouse"], "supplier_name": "P", "lines": [line]},
            headers=admin_headers,
        ),
        422,
    )
    ok(post([{"product_id": kg["id"], "expected_quantity": "12.250"}]), 201)


def test_order_in_inactive_warehouse(client, admin_headers, andina):
    from tests.inventory_helpers import create_warehouse

    product = create_product(client, admin_headers, andina)
    warehouse = create_warehouse(client, admin_headers, "CERRADO")
    ok(client.post(f"{API}/warehouses/{warehouse['id']}/disable", headers=admin_headers))
    body = {
        "customer_id": str(andina),
        "warehouse_id": warehouse["id"],
        "supplier_name": "P",
        "lines": [{"product_id": product["id"], "expected_quantity": "1"}],
    }
    assert_error(
        client.post(f"{API}/receipt-orders", json=body, headers=admin_headers),
        409,
        "warehouse_inactive",
    )


def test_order_edit_and_cancel_rules(client, admin_headers, wh, andina):
    product = create_product(client, admin_headers, andina)
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 5)])
    url = f"{API}/receipt-orders/{order['id']}"
    assert (
        ok(client.patch(url, json={"supplier_name": "Nuevo"}, headers=admin_headers))[
            "supplier_name"
        ]
        == "Nuevo"
    )
    ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"product_id": product["id"], "quantity": "1"}],
        ),
        201,
    )
    assert_error(
        client.patch(url, json={"supplier_name": "Otro"}, headers=admin_headers),
        409,
        "receipt_order_not_editable",
    )
    assert_error(
        client.post(f"{url}/cancel", headers=admin_headers), 409, "receipt_order_has_receipts"
    )

    second = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 5)])
    cancelled = ok(
        client.post(f"{API}/receipt-orders/{second['id']}/cancel", headers=admin_headers)
    )
    assert cancelled["status"] == "CANCELLED"
    assert_error(
        receive(
            client,
            admin_headers,
            second["id"],
            wh["P01"],
            [{"product_id": product["id"], "quantity": "1"}],
        ),
        409,
        "receipt_order_not_open",
    )


# --------------------------------------------------------------------------- receipts
def test_partial_then_complete_receipt(client, admin_headers, wh, andina):
    product = create_product(client, admin_headers, andina)
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 10)])
    line_id = order["lines"][0]["id"]

    first = ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["receiving"],
            [{"order_line_id": line_id, "quantity": "4"}],
            notes="Primer camión",
        ),
        201,
    )
    assert first["number"] == "RCP-000001" and first["receipt_order_number"] == "REC-000001"
    assert first["location_code"] == "DEP1/RECEPCION"
    assert first["received_by"]["full_name"] == "Admin TRACE"
    assert first["discrepancies"] == [] and first["evidences"] == []
    rline = first["lines"][0]
    assert (rline["quantity"], rline["accepted_quantity"], rline["overage_quantity"]) == (
        "4.000",
        "4.000",
        "0.000",
    )
    state = ok(client.get(f"{API}/receipt-orders/{order['id']}", headers=admin_headers))
    assert state["status"] == "PARTIALLY_RECEIVED" and state["receipts_count"] == 1
    assert state["lines"][0]["pending_quantity"] == "6.000"
    assert state["lines"][0]["received_quantity"] == "4.000"

    ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"product_id": product["id"], "quantity": "6"}],  # matched by product
        ),
        201,
    )
    state = ok(client.get(f"{API}/receipt-orders/{order['id']}", headers=admin_headers))
    assert state["status"] == "RECEIVED" and state["lines"][0]["pending_quantity"] == "0.000"

    rows = balances(client, admin_headers, product_id=product["id"])
    assert sorted((r["location_code"], r["stock_status"], r["quantity"]) for r in rows) == [
        ("DEP1/A/01/E1/N1/P01", "AVAILABLE", "6.000"),
        ("DEP1/RECEPCION", "AVAILABLE", "4.000"),
    ]
    moves = movements(client, admin_headers, product_id=product["id"])
    assert [m["movement_type"] for m in moves] == ["RECEIPT", "RECEIPT"]
    assert {m["number"] for m in moves} == {"MOV-000001", "MOV-000002"}
    assert all(m["reference_type"] == "receipt" and m["from_location_id"] is None for m in moves)
    assert moves[0]["reference_number"] == "RCP-000002"  # newest first
    # A received order no longer accepts receipts (not even overage).
    assert_error(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"order_line_id": line_id, "quantity": "1"}],
        ),
        409,
        "receipt_order_not_open",
    )
    event = mongo_events("receipt.registered")[0]
    assert event["payload"]["number"] == "RCP-000001"


def test_overage_goes_to_inspection(client, admin_headers, wh, andina):
    product = create_product(client, admin_headers, andina)
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 5)])
    receipt = ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"order_line_id": order["lines"][0]["id"], "quantity": "7"}],
        ),
        201,
    )
    assert receipt["lines"][0]["accepted_quantity"] == "5.000"
    assert receipt["lines"][0]["overage_quantity"] == "2.000"
    [disc] = receipt["discrepancies"]
    assert disc["discrepancy_type"] == "OVERAGE" and disc["quantity"] == "2.000"
    assert disc["held_status"] == "INSPECTION" and disc["status"] == "OPEN"
    assert disc["number"] == "DIF-000001" and disc["location_id"] == wh["P01"]

    assert _statuses(client, admin_headers, product["id"]) == {
        "AVAILABLE": "5.000",
        "INSPECTION": "2.000",
    }
    row = summary_row(client, admin_headers, product["id"], wh["warehouse"])
    assert row["physical_quantity"] == "7.000" and row["available_quantity"] == "5.000"
    assert row["inspection_quantity"] == "2.000"
    order_state = ok(client.get(f"{API}/receipt-orders/{order['id']}", headers=admin_headers))
    assert order_state["status"] == "RECEIVED" and order_state["open_discrepancies_count"] == 1
    assert order_state["lines"][0]["overage_quantity"] == "2.000"
    assert order_state["lines"][0]["received_quantity"] == "7.000"
    _assert_not_usable(client, admin_headers, andina, wh, product["id"], available=5)


def test_damaged_goes_to_blocked(client, admin_headers, wh, andina):
    product = create_product(client, admin_headers, andina)
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 10)])
    receipt = ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"order_line_id": order["lines"][0]["id"], "quantity": "6", "damaged_quantity": "2"}],
        ),
        201,
    )
    [disc] = receipt["discrepancies"]
    assert (disc["discrepancy_type"], disc["held_status"], disc["quantity"]) == (
        "DAMAGED",
        "BLOCKED",
        "2.000",
    )
    assert _statuses(client, admin_headers, product["id"]) == {
        "AVAILABLE": "6.000",
        "BLOCKED": "2.000",
    }
    state = ok(client.get(f"{API}/receipt-orders/{order['id']}", headers=admin_headers))
    line = state["lines"][0]
    assert state["status"] == "PARTIALLY_RECEIVED"
    assert line["damaged_quantity"] == "2.000" and line["pending_quantity"] == "2.000"
    row = summary_row(client, admin_headers, product["id"], wh["warehouse"])
    assert row["blocked_quantity"] == "2.000" and row["physical_quantity"] == "8.000"
    assert row["available_quantity"] == "6.000"
    _assert_not_usable(client, admin_headers, andina, wh, product["id"], available=6)


def test_unexpected_product_goes_to_inspection(client, admin_headers, wh, andina):
    expected = create_product(client, admin_headers, andina)
    surprise = create_product(client, admin_headers, andina, sku="SORPRESA")
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(expected["id"], 3)])
    receipt = ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [
                {"order_line_id": order["lines"][0]["id"], "quantity": "3"},
                {"product_id": surprise["id"], "quantity": "4"},
            ],
        ),
        201,
    )
    unexpected_line = receipt["lines"][1]
    assert unexpected_line["order_line_id"] is None
    assert unexpected_line["accepted_quantity"] == "0.000"
    [disc] = receipt["discrepancies"]
    assert disc["discrepancy_type"] == "UNEXPECTED_PRODUCT" and disc["product_sku"] == "SORPRESA"
    assert disc["held_status"] == "INSPECTION" and disc["quantity"] == "4.000"
    assert _statuses(client, admin_headers, surprise["id"]) == {"INSPECTION": "4.000"}
    _assert_not_usable(client, admin_headers, andina, wh, surprise["id"], available=0)
    state = ok(client.get(f"{API}/receipt-orders/{order['id']}", headers=admin_headers))
    assert state["status"] == "RECEIVED" and len(state["lines"]) == 1


def _assert_not_usable(client, headers, customer_id, wh, product_id, *, available: int) -> None:
    """Held quantities are neither reservable nor issuable from AVAILABLE."""
    response = client.post(
        f"{API}/inventory/reservations",
        json={
            "customer_id": str(customer_id),
            "product_id": product_id,
            "warehouse_id": wh["warehouse"],
            "quantity": str(available + 1),
            "reference_type": "manual",
            "reference_id": f"R-{product_id}",
        },
        headers=headers,
    )
    error = assert_error(response, 409, "insufficient_stock")
    assert D(error["details"]["available"]) == available
    response = client.post(
        f"{API}/inventory/issues",
        json={
            "product_id": product_id,
            "location_id": wh["P01"],
            "quantity": str(available + 1),
            "reason": "Prueba de egreso",
        },
        headers=headers,
    )
    assert_error(response, 409, "insufficient_stock")


def test_close_with_shortage(client, admin_headers, wh, andina):
    product = create_product(client, admin_headers, andina)
    other = create_product(client, admin_headers, andina, sku="SKU-2")
    order = create_order(
        client, admin_headers, andina, wh["warehouse"], [(product["id"], 10), (other["id"], 2)]
    )
    ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [
                {"product_id": product["id"], "quantity": "4"},
                {"product_id": other["id"], "quantity": "2"},
            ],
        ),
        201,
    )
    url = f"{API}/receipt-orders/{order['id']}/close"
    assert_error(client.post(url, json={}, headers=admin_headers), 422)
    closed = ok(
        client.post(url, json={"reason": "El proveedor no envía más"}, headers=admin_headers)
    )
    assert closed["status"] == "CLOSED" and closed["open_discrepancies_count"] == 1
    [shortage] = discrepancies(client, admin_headers, receipt_order_id=order["id"])
    assert shortage["discrepancy_type"] == "SHORTAGE" and shortage["quantity"] == "6.000"
    assert shortage["held_status"] is None and shortage["receipt_id"] is None
    assert shortage["location_id"] is None
    # No stock was created for the shortage.
    assert _statuses(client, admin_headers, product["id"]) == {"AVAILABLE": "4.000"}
    assert_error(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"product_id": product["id"], "quantity": "1"}],
        ),
        409,
        "receipt_order_not_open",
    )
    assert_error(client.post(url, json={"reason": "otra vez"}, headers=admin_headers), 409)
    assert mongo_events("receipt_order.closed")[0]["payload"]["shortages"][0]["quantity"] == "6.000"


@pytest.mark.parametrize(
    ("line", "status"),
    [
        ({"quantity": "0"}, 422),  # nothing received
        ({"quantity": "1.5"}, 422),  # UNIT is discrete
        ({"quantity": "-1"}, 422),
        ({"quantity": "1", "lot_code": "L1"}, 422),  # not lot-tracked
        ({"quantity": "1", "serial_numbers": ["S1"]}, 422),  # not serial-tracked
        ({"quantity": "1", "order_line_id": "00000000-0000-0000-0000-000000000001"}, 422),
    ],
)
def test_receipt_line_validations(client, admin_headers, wh, andina, line, status):
    product = create_product(client, admin_headers, andina)
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 5)])
    body = {"product_id": product["id"], **line}
    if "order_line_id" in line:
        body.pop("product_id")
    assert_error(receive(client, admin_headers, order["id"], wh["P01"], [body]), status)


def test_receipt_rejects_future_date_and_other_customer_product(
    client, admin_headers, wh, andina, demo_data
):
    product = create_product(client, admin_headers, andina)
    plata = create_product(client, admin_headers, demo_data["plata"], sku="PLATA-1")
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 5)])
    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    assert_error(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"product_id": product["id"], "quantity": "1"}],
            received_at=future,
        ),
        422,
    )
    assert_error(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"product_id": plata["id"], "quantity": "1"}],
        ),
        422,
    )
    assert balances(client, admin_headers) == []


# --------------------------------------------------------------------------- lots
def test_lot_required_created_and_mismatch(client, admin_headers, wh, andina):
    product = create_product(
        client, admin_headers, andina, tracking_type="LOT", requires_expiration=True
    )
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 10)])
    line_id = order["lines"][0]["id"]

    error = assert_error(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"order_line_id": line_id, "quantity": "2"}],
        ),
        422,
        "tracking_required",
    )
    assert "lot_code" in error["details"]["errors"]["json"]["lines"]["0"]
    # Expiration mandatory for this product when the lot is new.
    assert_error(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"order_line_id": line_id, "quantity": "2", "lot_code": "L-1"}],
        ),
        422,
    )

    first = ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [
                {
                    "order_line_id": line_id,
                    "quantity": "2",
                    "lot_code": "L-1",
                    "expires_on": "2030-01-31",
                }
            ],
        ),
        201,
    )
    assert first["lines"][0]["lot_code"] == "L-1"
    lots = ok(
        client.get(f"{API}/lots", query_string={"product_id": product["id"]}, headers=admin_headers)
    )
    assert [(lot["lot_code"], lot["expires_on"]) for lot in lots["items"]] == [
        ("L-1", "2030-01-31")
    ]

    # Existing lot (case-insensitive) is reused; a different expiration is a mismatch.
    error = assert_error(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [
                {
                    "order_line_id": line_id,
                    "quantity": "1",
                    "lot_code": "l-1",
                    "expires_on": "2031-01-01",
                }
            ],
        ),
        409,
        "lot_mismatch",
    )
    assert "expires_on" in error["details"]["errors"]["json"]["lines"]["0"]
    second = ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"order_line_id": line_id, "quantity": "3", "lot_code": "l-1"}],
        ),
        201,
    )
    assert second["lines"][0]["lot_id"] == first["lines"][0]["lot_id"]
    [row] = balances(client, admin_headers, product_id=product["id"])
    assert row["lot_code"] == "L-1" and row["quantity"] == "5.000"
    assert row["lot_expires_on"] == "2030-01-31"


# --------------------------------------------------------------------------- serials
def test_serials_one_per_unit_and_damaged_last(client, admin_headers, wh, andina):
    product = create_product(client, admin_headers, andina, tracking_type="SERIAL")
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 3)])
    line_id = order["lines"][0]["id"]

    def post(**line):
        return receive(
            client, admin_headers, order["id"], wh["P01"], [{"order_line_id": line_id, **line}]
        )

    assert_error(post(quantity="2"), 422, "tracking_required")
    assert_error(post(quantity="2", serial_numbers=["S1"]), 422)
    assert_error(post(quantity="2", serial_numbers=["S1", "s1"]), 422)  # duplicated in request
    receipt = ok(post(quantity="2", damaged_quantity="1", serial_numbers=["S1", "S2", "S3"]), 201)
    assert receipt["lines"][0]["serial_numbers"] == ["S1", "S2", "S3"]
    [disc] = receipt["discrepancies"]
    assert disc["discrepancy_type"] == "DAMAGED" and disc["serial_number"] == "S3"
    assert disc["quantity"] == "1.000"
    rows = balances(client, admin_headers, product_id=product["id"])
    assert sorted((r["serial_number"], r["stock_status"], r["quantity"]) for r in rows) == [
        ("S1", "AVAILABLE", "1.000"),
        ("S2", "AVAILABLE", "1.000"),
        ("S3", "BLOCKED", "1.000"),
    ]
    serials = ok(
        client.get(
            f"{API}/serials", query_string={"product_id": product["id"]}, headers=admin_headers
        )
    )
    assert serials["total"] == 3

    # A serial with stock cannot be received again (another order).
    order2 = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 1)])
    error = assert_error(
        receive(
            client,
            admin_headers,
            order2["id"],
            wh["P02"],
            [
                {
                    "order_line_id": order2["lines"][0]["id"],
                    "quantity": "1",
                    "serial_numbers": ["s2"],
                }
            ],
        ),
        409,
        "serial_in_stock",
    )
    assert error["details"]["serial_number"] == "S2"


def test_serial_overage_goes_to_inspection(client, admin_headers, wh, andina):
    product = create_product(client, admin_headers, andina, tracking_type="SERIAL")
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 1)])
    receipt = ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [
                {
                    "order_line_id": order["lines"][0]["id"],
                    "quantity": "2",
                    "serial_numbers": ["A", "B"],
                }
            ],
        ),
        201,
    )
    [disc] = receipt["discrepancies"]
    assert disc["discrepancy_type"] == "OVERAGE" and disc["serial_number"] == "B"
    rows = balances(client, admin_headers, product_id=product["id"])
    assert sorted((r["serial_number"], r["stock_status"]) for r in rows) == [
        ("A", "AVAILABLE"),
        ("B", "INSPECTION"),
    ]


# --------------------------------------------------------------------------- lot / serial status
@pytest.mark.parametrize("status", ["QUARANTINE", "BLOCKED", "INACTIVE"])
def test_receipt_rejects_existing_lot_not_active(client, admin_headers, wh, andina, status):
    product = create_product(client, admin_headers, andina, tracking_type="LOT")
    lot = ok(
        client.post(
            f"{API}/lots",
            json={"product_id": product["id"], "lot_code": "L-9"},
            headers=admin_headers,
        ),
        201,
    )
    ok(client.patch(f"{API}/lots/{lot['id']}", json={"status": status}, headers=admin_headers))
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 5)])
    line = {"order_line_id": order["lines"][0]["id"], "quantity": "5", "lot_code": "l-9"}

    error = assert_error(
        receive(client, admin_headers, order["id"], wh["P01"], [line]), 409, "lot_not_active"
    )
    assert error["details"]["status"] == status
    assert "lot_code" in error["details"]["errors"]["json"]["lines"]["0"]
    assert balances(client, admin_headers, product_id=product["id"]) == []
    order_now = ok(client.get(f"{API}/receipt-orders/{order['id']}", headers=admin_headers))
    assert order_now["status"] == "OPEN" and order_now["receipts_count"] == 0

    # Reactivated (with the reason a BLOCKED/QUARANTINE reactivation requires), the lot is
    # received normally.
    reactivation = {"status": "ACTIVE", "status_reason": "Liberado por calidad"}
    ok(client.patch(f"{API}/lots/{lot['id']}", json=reactivation, headers=admin_headers))
    receipt = ok(receive(client, admin_headers, order["id"], wh["P01"], [line]), 201)
    assert receipt["lines"][0]["lot_id"] == lot["id"]


@pytest.mark.parametrize("status", ["BLOCKED", "INACTIVE"])
def test_receipt_rejects_existing_serial_not_active(client, admin_headers, wh, andina, status):
    product = create_product(client, admin_headers, andina, tracking_type="SERIAL")
    serial = ok(
        client.post(
            f"{API}/serials",
            json={"product_id": product["id"], "serial_number": "SN-9"},
            headers=admin_headers,
        ),
        201,
    )
    ok(
        client.patch(
            f"{API}/serials/{serial['id']}", json={"status": status}, headers=admin_headers
        )
    )
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 2)])
    line = {
        "order_line_id": order["lines"][0]["id"],
        "quantity": "2",
        "serial_numbers": ["NEW-1", "sn-9"],
    }

    error = assert_error(
        receive(client, admin_headers, order["id"], wh["P01"], [line]), 409, "serial_not_active"
    )
    assert error["details"]["serial_number"] == "SN-9"
    assert error["details"]["status"] == status
    assert "serial_numbers" in error["details"]["errors"]["json"]["lines"]["0"]
    assert balances(client, admin_headers, product_id=product["id"]) == []

    ok(
        client.patch(
            f"{API}/serials/{serial['id']}",
            json={"status": "ACTIVE", "status_reason": "Liberado por calidad"},
            headers=admin_headers,
        )
    )
    receipt = ok(receive(client, admin_headers, order["id"], wh["P01"], [line]), 201)
    assert receipt["lines"][0]["serial_numbers"] == ["NEW-1", "SN-9"]


# --------------------------------------------------------------------------- locations
def test_receipt_location_rules(client, admin_headers, wh, andina, demo_data):
    product = create_product(client, admin_headers, andina, weight_kg="3")
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 100)])
    line = {"order_line_id": order["lines"][0]["id"], "quantity": "1"}

    def post(header_location, **extra):
        return receive(client, admin_headers, order["id"], header_location, [{**line, **extra}])

    assert_error(post(wh["zone"]), 422, "location_not_storable")
    assert_error(post(wh["level"]), 422, "location_not_storable")

    ok(
        client.patch(
            f"{API}/locations/{wh['P02']}", json={"inbound_blocked": True}, headers=admin_headers
        )
    )
    assert_error(post(wh["P02"]), 409, "location_inbound_blocked")

    # Dedicated to Plata (directly, or through an ancestor).
    ok(
        client.patch(
            f"{API}/locations/{wh['P03']}",
            json={"customer_id": str(demo_data["plata"])},
            headers=admin_headers,
        )
    )
    assert_error(post(wh["P03"]), 409, "location_customer_mismatch")
    other_level = create_location(
        client,
        admin_headers,
        wh["warehouse"],
        "N2",
        "LEVEL",
        wh["shelf"],
        customer_id=demo_data["plata"],
    )
    child = create_location(
        client, admin_headers, wh["warehouse"], "P01", "POSITION", other_level["id"]
    )
    assert_error(post(child["id"]), 409, "location_customer_mismatch")

    # Capacity in units and in weight (current stock + incoming).
    ok(client.patch(f"{API}/locations/{wh['P01']}", json={"max_units": "5"}, headers=admin_headers))
    ok(post(wh["P01"], quantity="4"), 201)
    error = assert_error(post(wh["P01"], quantity="2"), 409, "location_capacity_exceeded")
    assert error["details"]["measure"] == "units"
    ok(
        client.patch(
            f"{API}/locations/{wh['receiving']}",
            json={"max_weight_kg": "10"},
            headers=admin_headers,
        )
    )
    error = assert_error(post(wh["receiving"], quantity="4"), 409, "location_capacity_exceeded")
    assert error["details"]["measure"] == "weight_kg"
    ok(post(wh["receiving"], quantity="3"), 201)

    # Line-level location overrides the header one, and is validated too.
    assert_error(post(wh["inspection"], location_id=wh["zone"]), 422, "location_not_storable")

    # Location of another warehouse and inactive location.
    other = setup_warehouse(client, admin_headers, "DEP2")
    assert_error(post(other["P01"]), 422, "location_warehouse_mismatch")
    inactive = create_location(
        client, admin_headers, wh["warehouse"], "P09", "POSITION", wh["level"]
    )
    ok(client.post(f"{API}/locations/{inactive['id']}/disable", headers=admin_headers))
    assert_error(post(inactive["id"]), 409, "location_inactive")


def test_dedicated_location_accepts_its_customer(client, admin_headers, wh, andina):
    product = create_product(client, admin_headers, andina)
    ok(
        client.patch(
            f"{API}/locations/{wh['level']}",
            json={"customer_id": str(andina)},
            headers=admin_headers,
        )
    )
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 2)])
    ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"product_id": product["id"], "quantity": "2"}],
        ),
        201,
    )


# --------------------------------------------------------------------------- permissions
def test_only_internal_users_register_receipts(client, admin_headers, auth_headers, wh, andina):
    product = create_product(client, admin_headers, andina)
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 2)])
    body = [{"product_id": product["id"], "quantity": "1"}]
    # CUSTOMER_USER: receipts.read only.
    assert_error(receive(client, auth_headers(ANDINA_USER), order["id"], wh["P01"], body), 403)
    # WAREHOUSE_OPERATOR (Andina scope) has no receipts.create.
    assert_error(receive(client, auth_headers(OPERATOR), order["id"], wh["P01"], body), 403)
    # Andina user reads its order.
    seen = ok(client.get(f"{API}/receipt-orders/{order['id']}", headers=auth_headers(ANDINA_USER)))
    assert seen["number"] == order["number"]


def test_external_user_with_receipts_create_cannot_register(
    client, admin_headers, make_user, wh, andina
):
    """A customer user holding receipts.create may create its orders but never confirm goods."""
    product = create_product(client, admin_headers, andina)
    _, headers = make_user(
        "recepcion@andina.test",
        ["receipts.create", "receipts.read", "products.read"],
        customer_id=andina,
        role_scope=andina,
    )
    order = create_order(client, headers, None, wh["warehouse"], [(product["id"], 2)])
    assert order["customer_id"] == str(andina)
    assert_error(
        receive(
            client,
            headers,
            order["id"],
            wh["P01"],
            [{"product_id": product["id"], "quantity": "1"}],
        ),
        403,
        "internal_user_required",
    )
    assert_error(
        client.post(
            f"{API}/receipt-orders/{order['id']}/close", json={"reason": "x"}, headers=headers
        ),
        403,
        "internal_user_required",
    )
