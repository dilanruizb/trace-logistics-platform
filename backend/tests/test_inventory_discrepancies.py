"""Etapa 4 — discrepancy resolutions and their effect on balances and movements."""

from __future__ import annotations

import pytest

from tests.helpers import ANDINA_USER, OPERATOR, PLATA_USER, assert_error, mongo_events
from tests.inventory_helpers import (
    API,
    balances,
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
def scenario(client, admin_headers, demo_data):
    """One receipt with an OVERAGE (2 in INSPECTION), a DAMAGED (3 BLOCKED) and an
    UNEXPECTED_PRODUCT (4 in INSPECTION); 5 AVAILABLE units. Then the order is closed with a
    SHORTAGE for a second expected product."""
    andina = demo_data["andina"]
    wh = setup_warehouse(client, admin_headers)
    main = create_product(client, admin_headers, andina, sku="MAIN")
    damaged = create_product(client, admin_headers, andina, sku="DAMAGED")
    missing = create_product(client, admin_headers, andina, sku="MISSING")
    extra = create_product(client, admin_headers, andina, sku="EXTRA")
    order = create_order(
        client,
        admin_headers,
        andina,
        wh["warehouse"],
        [(main["id"], 5), (damaged["id"], 3), (missing["id"], 6)],
    )
    receipt = ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [
                {"product_id": main["id"], "quantity": "7"},
                {"product_id": damaged["id"], "quantity": "0", "damaged_quantity": "3"},
                {"product_id": extra["id"], "quantity": "4"},
            ],
        ),
        201,
    )
    ok(
        client.post(
            f"{API}/receipt-orders/{order['id']}/close",
            json={"reason": "Faltante del proveedor"},
            headers=admin_headers,
        )
    )
    by_type = {
        d["discrepancy_type"]: d
        for d in discrepancies(client, admin_headers, receipt_order_id=order["id"])
    }
    assert set(by_type) == {"OVERAGE", "DAMAGED", "UNEXPECTED_PRODUCT", "SHORTAGE"}
    return {
        "wh": wh,
        "order": order,
        "receipt": receipt,
        "products": {"main": main, "damaged": damaged, "missing": missing, "extra": extra},
        "disc": by_type,
    }


def _resolve(client, headers, discrepancy_id, resolution, notes="Resuelto por QA"):
    return client.post(
        f"{API}/discrepancies/{discrepancy_id}/resolve",
        json={"resolution": resolution, "notes": notes},
        headers=headers,
    )


def _qty(client, headers, product_id) -> dict[str, str]:
    return {
        row["stock_status"]: row["quantity"]
        for row in balances(client, headers, product_id=product_id)
    }


def _disc_movements(client, headers, discrepancy_id):
    return movements(client, headers, reference_type="discrepancy", reference_id=discrepancy_id)


def test_overage_release_to_available(client, admin_headers, scenario):
    disc = scenario["disc"]["OVERAGE"]
    product_id = scenario["products"]["main"]["id"]
    resolved = ok(_resolve(client, admin_headers, disc["id"], "RELEASE_TO_AVAILABLE"))
    assert resolved["status"] == "RESOLVED" and resolved["resolution"] == "RELEASE_TO_AVAILABLE"
    assert resolved["resolved_by"]["full_name"] == "Admin TRACE"
    assert resolved["resolution_notes"] == "Resuelto por QA" and resolved["resolved_at"]
    assert _qty(client, admin_headers, product_id) == {"AVAILABLE": "7.000"}
    [move] = _disc_movements(client, admin_headers, disc["id"])
    assert move["movement_type"] == "STATUS_CHANGE"
    assert (move["from_status"], move["to_status"], move["quantity"]) == (
        "INSPECTION",
        "AVAILABLE",
        "2.000",
    )
    assert move["reference_number"] == disc["number"] and move["reason"] == "Resuelto por QA"
    assert mongo_events("discrepancy.resolved")[0]["payload"]["resolution"] == (
        "RELEASE_TO_AVAILABLE"
    )


def test_overage_keep_blocked_moves_inspection_to_blocked(client, admin_headers, scenario):
    disc = scenario["disc"]["OVERAGE"]
    ok(_resolve(client, admin_headers, disc["id"], "KEEP_BLOCKED"))
    assert _qty(client, admin_headers, scenario["products"]["main"]["id"]) == {
        "AVAILABLE": "5.000",
        "BLOCKED": "2.000",
    }
    [move] = _disc_movements(client, admin_headers, disc["id"])
    assert (move["from_status"], move["to_status"]) == ("INSPECTION", "BLOCKED")


def test_damaged_keep_blocked_has_no_movement(client, admin_headers, scenario):
    disc = scenario["disc"]["DAMAGED"]
    ok(_resolve(client, admin_headers, disc["id"], "KEEP_BLOCKED"))
    assert _qty(client, admin_headers, scenario["products"]["damaged"]["id"]) == {
        "BLOCKED": "3.000"
    }
    assert _disc_movements(client, admin_headers, disc["id"]) == []


def test_damaged_release_to_available(client, admin_headers, scenario):
    disc = scenario["disc"]["DAMAGED"]
    ok(_resolve(client, admin_headers, disc["id"], "RELEASE_TO_AVAILABLE"))
    assert _qty(client, admin_headers, scenario["products"]["damaged"]["id"]) == {
        "AVAILABLE": "3.000"
    }
    [move] = _disc_movements(client, admin_headers, disc["id"])
    assert (move["from_status"], move["to_status"]) == ("BLOCKED", "AVAILABLE")


def test_damaged_write_off_issues_from_blocked(client, admin_headers, scenario):
    disc = scenario["disc"]["DAMAGED"]
    product_id = scenario["products"]["damaged"]["id"]
    ok(_resolve(client, admin_headers, disc["id"], "WRITE_OFF"))
    assert _qty(client, admin_headers, product_id) == {}
    [move] = _disc_movements(client, admin_headers, disc["id"])
    assert move["movement_type"] == "ISSUE" and move["from_status"] == "BLOCKED"
    assert move["to_location_id"] is None and move["quantity"] == "3.000"
    assert summary_row(client, admin_headers, product_id, scenario["wh"]["warehouse"]) is None


def test_unexpected_return_to_supplier(client, admin_headers, scenario):
    disc = scenario["disc"]["UNEXPECTED_PRODUCT"]
    ok(_resolve(client, admin_headers, disc["id"], "RETURN_TO_SUPPLIER"))
    assert _qty(client, admin_headers, scenario["products"]["extra"]["id"]) == {}
    [move] = _disc_movements(client, admin_headers, disc["id"])
    assert move["movement_type"] == "ISSUE" and move["from_status"] == "INSPECTION"


def test_shortage_accept_without_movement(client, admin_headers, scenario):
    disc = scenario["disc"]["SHORTAGE"]
    for resolution in ("RELEASE_TO_AVAILABLE", "KEEP_BLOCKED", "WRITE_OFF", "RETURN_TO_SUPPLIER"):
        assert_error(
            _resolve(client, admin_headers, disc["id"], resolution), 422, "invalid_resolution"
        )
    resolved = ok(_resolve(client, admin_headers, disc["id"], "ACCEPT_SHORTAGE"))
    assert resolved["resolution"] == "ACCEPT_SHORTAGE"
    assert _disc_movements(client, admin_headers, disc["id"]) == []
    assert balances(client, admin_headers, product_id=scenario["products"]["missing"]["id"]) == []


@pytest.mark.parametrize("kind", ["OVERAGE", "DAMAGED", "UNEXPECTED_PRODUCT"])
def test_accept_shortage_only_for_shortages(client, admin_headers, scenario, kind):
    disc = scenario["disc"][kind]
    assert_error(
        _resolve(client, admin_headers, disc["id"], "ACCEPT_SHORTAGE"), 422, "invalid_resolution"
    )
    assert discrepancies(client, admin_headers, status="OPEN", discrepancy_type=kind)


def test_already_resolved_conflicts(client, admin_headers, scenario):
    disc = scenario["disc"]["OVERAGE"]
    ok(_resolve(client, admin_headers, disc["id"], "WRITE_OFF"))
    assert_error(
        _resolve(client, admin_headers, disc["id"], "RELEASE_TO_AVAILABLE"),
        409,
        "discrepancy_already_resolved",
    )
    assert len(_disc_movements(client, admin_headers, disc["id"])) == 1
    order = ok(client.get(f"{API}/receipt-orders/{scenario['order']['id']}", headers=admin_headers))
    assert order["open_discrepancies_count"] == 3


@pytest.mark.parametrize(
    "body",
    [
        {"resolution": "WRITE_OFF", "notes": "abc"},  # notes too short
        {"resolution": "WRITE_OFF"},
        {"resolution": "DESTROY", "notes": "Resuelto por QA"},
        {"resolution": "WRITE_OFF", "notes": "Resuelto por QA", "extra": 1},
    ],
)
def test_resolve_validation(client, admin_headers, scenario, body):
    disc = scenario["disc"]["OVERAGE"]
    assert_error(
        client.post(f"{API}/discrepancies/{disc['id']}/resolve", json=body, headers=admin_headers),
        422,
    )


def test_held_stock_cannot_leave_by_generic_issue(client, admin_headers, scenario):
    """Held goods are not operable: a generic issue gets 409 ``stock_held_by_discrepancy`` (the
    discrepancy would become irresoluble) and the resolution still works."""
    disc = scenario["disc"]["UNEXPECTED_PRODUCT"]
    product_id = scenario["products"]["extra"]["id"]
    error = assert_error(
        client.post(
            f"{API}/inventory/issues",
            json={
                "product_id": product_id,
                "location_id": scenario["wh"]["P01"],
                "quantity": "4",
                "stock_status": "INSPECTION",
                "reason": "Devolución manual",
            },
            headers=admin_headers,
        ),
        409,
        "stock_held_by_discrepancy",
    )
    assert error["details"]["held"] == "4.000" and error["details"]["operable"] == "0.000"
    assert _qty(client, admin_headers, product_id) == {"INSPECTION": "4.000"}
    still = discrepancies(client, admin_headers, discrepancy_type="UNEXPECTED_PRODUCT")
    assert still[0]["status"] == "OPEN"
    ok(_resolve(client, admin_headers, disc["id"], "WRITE_OFF"))
    assert _qty(client, admin_headers, product_id) == {}


def _held_error(response, held: str, operable: str) -> None:
    error = assert_error(response, 409, "stock_held_by_discrepancy")
    assert (error["details"]["held"], error["details"]["operable"]) == (held, operable)


def test_held_stock_cannot_change_status(client, admin_headers, scenario):
    product_id = scenario["products"]["main"]["id"]
    body = {
        "product_id": product_id,
        "location_id": scenario["wh"]["P01"],
        "from_status": "INSPECTION",
        "to_status": "AVAILABLE",
        "quantity": "1",
        "reason": "Liberación manual",
    }
    post = lambda: client.post(f"{API}/inventory/status-changes", json=body, headers=admin_headers)  # noqa: E731
    _held_error(post(), "2.000", "0.000")
    body["to_status"] = "BLOCKED"
    _held_error(post(), "2.000", "0.000")
    assert _qty(client, admin_headers, product_id) == {"AVAILABLE": "5.000", "INSPECTION": "2.000"}
    # The resolution moves the held goods (INSPECTION -> BLOCKED) and stops holding them.
    ok(_resolve(client, admin_headers, scenario["disc"]["OVERAGE"]["id"], "KEEP_BLOCKED"))
    assert _qty(client, admin_headers, product_id) == {"AVAILABLE": "5.000", "BLOCKED": "2.000"}
    ok(
        client.post(
            f"{API}/inventory/status-changes",
            json={**body, "from_status": "BLOCKED", "to_status": "AVAILABLE", "quantity": "2"},
            headers=admin_headers,
        ),
        201,
    )
    assert _qty(client, admin_headers, product_id) == {"AVAILABLE": "7.000"}


def test_held_stock_cannot_be_relocated(client, admin_headers, scenario):
    product_id = scenario["products"]["damaged"]["id"]
    response = client.post(
        f"{API}/inventory/relocations",
        json={
            "product_id": product_id,
            "location_id": scenario["wh"]["P01"],
            "to_location_id": scenario["wh"]["P02"],
            "stock_status": "BLOCKED",
            "quantity": "3",
            "reason": "Reubicación",
        },
        headers=admin_headers,
    )
    _held_error(response, "3.000", "0.000")
    rows = balances(client, admin_headers, product_id=product_id)
    assert [(r["location_id"], r["quantity"]) for r in rows] == [(scenario["wh"]["P01"], "3.000")]
    ok(_resolve(client, admin_headers, scenario["disc"]["DAMAGED"]["id"], "RELEASE_TO_AVAILABLE"))
    assert _qty(client, admin_headers, product_id) == {"AVAILABLE": "3.000"}


def test_held_stock_cannot_be_adjusted_down(client, admin_headers, scenario):
    product_id = scenario["products"]["damaged"]["id"]
    body = {
        "product_id": product_id,
        "location_id": scenario["wh"]["P01"],
        "stock_status": "BLOCKED",
        "quantity_delta": "-1",
        "reason": "Conteo cíclico",
    }
    response = client.post(f"{API}/inventory/adjustments", json=body, headers=admin_headers)
    _held_error(response, "3.000", "0.000")
    # Stock added on top of the held quantity is operable; the held part is not.
    ok(
        client.post(
            f"{API}/inventory/adjustments",
            json={**body, "quantity_delta": "2"},
            headers=admin_headers,
        ),
        201,
    )
    response = client.post(
        f"{API}/inventory/adjustments",
        json={**body, "quantity_delta": "-3"},
        headers=admin_headers,
    )
    _held_error(response, "3.000", "2.000")
    ok(
        client.post(
            f"{API}/inventory/adjustments",
            json={**body, "quantity_delta": "-2"},
            headers=admin_headers,
        ),
        201,
    )
    assert _qty(client, admin_headers, product_id) == {"BLOCKED": "3.000"}
    ok(_resolve(client, admin_headers, scenario["disc"]["DAMAGED"]["id"], "WRITE_OFF"))
    assert _qty(client, admin_headers, product_id) == {}


def test_reversal_cannot_take_held_stock(client, admin_headers, scenario):
    """Reversing a generic AVAILABLE -> INSPECTION change only takes the operable units."""
    product_id = scenario["products"]["main"]["id"]
    [change] = ok(
        client.post(
            f"{API}/inventory/status-changes",
            json={
                "product_id": product_id,
                "location_id": scenario["wh"]["P01"],
                "from_status": "AVAILABLE",
                "to_status": "INSPECTION",
                "quantity": "1",
                "reason": "Control",
            },
            headers=admin_headers,
        ),
        201,
    )
    # 3 in INSPECTION: 2 held by the OVERAGE, 1 operable -> the reversal of 1 is allowed.
    ok(
        client.post(
            f"{API}/inventory/movements/{change['id']}/reverse",
            json={"reason": "Corrección"},
            headers=admin_headers,
        ),
        201,
    )
    assert _qty(client, admin_headers, product_id) == {"AVAILABLE": "5.000", "INSPECTION": "2.000"}


def test_discrepancy_permissions_and_isolation(client, admin_headers, auth_headers, scenario):
    disc = scenario["disc"]["OVERAGE"]
    # Customer users read their own discrepancies, never resolve.
    andina = auth_headers(ANDINA_USER)
    assert len(discrepancies(client, andina)) == 4
    assert_error(_resolve(client, andina, disc["id"], "WRITE_OFF"), 403)
    plata = auth_headers(PLATA_USER)
    assert discrepancies(client, plata) == []
    assert_error(_resolve(client, plata, disc["id"], "WRITE_OFF"), 403)
    # WAREHOUSE_OPERATOR has receipts.read but not discrepancies.resolve.
    assert_error(
        _resolve(client, auth_headers(OPERATOR), disc["id"], "WRITE_OFF"), 403, "forbidden"
    )
    assert_error(
        _resolve(client, admin_headers, "00000000-0000-0000-0000-000000000001", "WRITE_OFF"),
        404,
    )


def test_scoped_resolver_cannot_resolve_other_customer(
    client, admin_headers, make_user, scenario, demo_data
):
    _, headers = make_user(
        "resolutor.plata@trace.local",
        ["receipts.read", "discrepancies.resolve", "inventory.move"],
        role_scope=demo_data["plata"],
    )
    disc = scenario["disc"]["OVERAGE"]
    assert_error(_resolve(client, headers, disc["id"], "WRITE_OFF"), 404, "not_found")
