"""Decisión 9 (2026-12-16) — sensitive operations are audited in MongoDB (after the commit) with
actor and customer; rejected operations leave no event."""

from __future__ import annotations

import pytest

from tests.catalog_helpers import create_lot
from tests.helpers import assert_error, mongo_events
from tests.inventory_helpers import (
    API,
    create_order,
    create_product,
    ok,
    receive,
    setup_warehouse,
    stocked,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


def _post(client, headers, path, body, status=201):
    return ok(client.post(f"{API}{path}", json=body, headers=headers), status)


def _single(event_type, customer_id):
    events = mongo_events(event_type)
    assert len(events) == 1, (event_type, events)
    event = events[0]
    assert event["customer_id"] == str(customer_id), event
    assert event["actor_user_id"], event
    assert event["occurred_at"] and event["event_id"]
    return event


def test_sensitive_operations_are_audited(client, admin_headers, demo_data):
    andina = demo_data["andina"]
    admin_id = str(demo_data["users"]["admin@trace.local"])
    wh = setup_warehouse(client, admin_headers, "DEP1")
    dst = setup_warehouse(client, admin_headers, "DEP2")
    product = create_product(client, admin_headers, andina, sku="AUD-1")
    pid = product["id"]

    # Receipt (with overage + damaged) -> receipt.registered.
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(pid, 10)])
    receipt = ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"order_line_id": order["lines"][0]["id"], "quantity": "11", "damaged_quantity": "1"}],
            key="qa-audit-key-1",
        ),
        201,
    )
    event = _single("receipt.registered", andina)
    assert event["actor_user_id"] == admin_id
    assert event["payload"]["receipt_id"] == receipt["id"]
    assert event["payload"]["idempotency_key"] == "qa-audit-key-1"
    assert event["payload"]["discrepancies"] == 2

    # Resolution.
    by_type = {d["discrepancy_type"]: d for d in receipt["discrepancies"]}
    _post(
        client,
        admin_headers,
        f"/discrepancies/{by_type['OVERAGE']['id']}/resolve",
        {"resolution": "RELEASE_TO_AVAILABLE", "notes": "Aceptado por el cliente"},
        200,
    )
    event = _single("discrepancy.resolved", andina)
    assert event["payload"]["resolution"] == "RELEASE_TO_AVAILABLE"
    assert event["payload"]["notes"] == "Aceptado por el cliente"

    # Adjustment and its reversal.
    [adjustment] = _post(
        client,
        admin_headers,
        "/inventory/adjustments",
        {"product_id": pid, "location_id": wh["P02"], "quantity_delta": "3", "reason": "Conteo"},
    )
    event = _single("inventory.adjusted", andina)
    assert event["payload"]["quantity_delta"] == "3.000" and event["payload"]["reason"] == "Conteo"
    assert event["payload"]["movements"][0]["movement_id"] == adjustment["id"]
    _post(
        client,
        admin_headers,
        f"/inventory/movements/{adjustment['id']}/reverse",
        {"reason": "Conteo erróneo"},
    )
    event = _single("inventory.movement_reversed", andina)
    assert event["payload"]["movements"][0]["movement_type"] == "REVERSAL"

    # Relocation, status change, issue.
    key = {"product_id": pid, "location_id": wh["P01"]}
    _post(
        client,
        admin_headers,
        "/inventory/relocations",
        {**key, "to_location_id": wh["P03"], "quantity": "1"},
    )
    _single("inventory.relocated", andina)
    _post(
        client,
        admin_headers,
        "/inventory/status-changes",
        {
            **key,
            "quantity": "1",
            "from_status": "AVAILABLE",
            "to_status": "BLOCKED",
            "reason": "QA",
        },
    )
    _single("inventory.status_changed", andina)
    _post(client, admin_headers, "/inventory/issues", {**key, "quantity": "1", "reason": "Muestra"})
    _single("inventory.issued", andina)

    # Reservations: created, released, consumed.
    reservation_body = {
        "product_id": pid,
        "warehouse_id": wh["warehouse"],
        "quantity": "2",
        "reference_type": "order",
    }
    first = _post(
        client,
        admin_headers,
        "/inventory/reservations",
        {**reservation_body, "reference_id": "R-1"},
    )
    second = _post(
        client,
        admin_headers,
        "/inventory/reservations",
        {**reservation_body, "reference_id": "R-2"},
    )
    assert len(mongo_events("inventory.reservation_created")) == 2
    _post(
        client,
        admin_headers,
        f"/inventory/reservations/{first['id']}/release",
        {"reason": "Anulado"},
        200,
    )
    _single("inventory.reservation_released", andina)
    _post(
        client,
        admin_headers,
        f"/inventory/reservations/{second['id']}/consume",
        {"reason": "Despacho"},
        200,
    )
    _single("inventory.reservation_consumed", andina)

    # Transfers: dispatched, received, cancelled.
    transfer_body = {
        "to_location_id": dst["P01"],
        "lines": [{"product_id": pid, "from_location_id": wh["P01"], "quantity": "1"}],
    }
    received = _post(client, admin_headers, "/inventory/transfers", transfer_body)
    cancelled = _post(client, admin_headers, "/inventory/transfers", transfer_body)
    assert len(mongo_events("inventory.transfer_dispatched")) == 2
    _post(client, admin_headers, f"/inventory/transfers/{received['id']}/receive", {}, 200)
    event = _single("inventory.transfer_received", andina)
    assert event["payload"]["transfer_id"] == received["id"]
    _post(
        client,
        admin_headers,
        f"/inventory/transfers/{cancelled['id']}/cancel",
        {"reason": "Error de carga"},
        200,
    )
    _single("inventory.transfer_cancelled", andina)

    # Location blocking and lot reactivation.
    ok(
        client.patch(
            f"{API}/locations/{wh['P03']}", json={"outbound_blocked": True}, headers=admin_headers
        )
    )
    event = mongo_events("location.block_changed")[0]
    assert event["actor_user_id"] == admin_id
    assert event["payload"]["after"]["outbound_blocked"] is True

    lotted = create_product(client, admin_headers, andina, sku="AUD-LOT", tracking_type="LOT")
    lot = create_lot(client, admin_headers, lotted["id"], "L-AUD")
    ok(
        client.patch(
            f"{API}/lots/{lot['id']}", json={"status": "QUARANTINE"}, headers=admin_headers
        )
    )
    ok(
        client.patch(
            f"{API}/lots/{lot['id']}",
            json={"status": "ACTIVE", "status_reason": "Análisis aprobado"},
            headers=admin_headers,
        )
    )
    event = _single("lot.reactivated", andina)
    assert event["payload"]["previous_status"] == "QUARANTINE"
    assert event["payload"]["reason"] == "Análisis aprobado"

    # Closing an order.
    second_order = create_order(client, admin_headers, andina, wh["warehouse"], [(pid, 5)])
    ok(
        receive(
            client,
            admin_headers,
            second_order["id"],
            wh["P01"],
            [{"order_line_id": second_order["lines"][0]["id"], "quantity": "1"}],
        ),
        201,
    )
    _post(
        client,
        admin_headers,
        f"/receipt-orders/{second_order['id']}/close",
        {"reason": "Proveedor sin stock"},
        200,
    )
    _single("receipt_order.closed", andina)


def test_events_carry_the_customer_of_the_operation(client, admin_headers, demo_data):
    """A/B: each event belongs to the customer whose goods were touched."""
    wh = setup_warehouse(client, admin_headers)
    for customer, sku, location in (
        (demo_data["andina"], "EV-A", wh["P01"]),
        (demo_data["plata"], "EV-B", wh["P02"]),
    ):
        product = create_product(client, admin_headers, customer, sku=sku)
        stocked(client, admin_headers, customer, wh["warehouse"], location, product["id"], 2)
        _post(
            client,
            admin_headers,
            "/inventory/issues",
            {
                "customer_id": str(customer),
                "product_id": product["id"],
                "location_id": location,
                "quantity": "1",
                "reason": "Muestra",
            },
        )
    events = mongo_events("inventory.issued")
    assert sorted(e["customer_id"] for e in events) == sorted(
        [str(demo_data["andina"]), str(demo_data["plata"])]
    )
    assert {e["customer_id"] for e in mongo_events("receipt.registered")} == {
        str(demo_data["andina"]),
        str(demo_data["plata"]),
    }


def test_rejected_operations_are_not_audited(client, admin_headers, demo_data):
    andina = demo_data["andina"]
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, andina, sku="EV-NO")
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P01"], product["id"], 2)
    before = {
        name: len(mongo_events(name))
        for name in (
            "inventory.issued",
            "inventory.adjusted",
            "inventory.reservation_created",
            "receipt.registered",
            "lot.reactivated",
        )
    }
    key = {"product_id": product["id"], "location_id": wh["P01"]}
    assert_error(
        client.post(
            f"{API}/inventory/issues",
            json={**key, "quantity": "5", "reason": "x"},
            headers=admin_headers,
        ),
        409,
        "insufficient_stock",
    )
    assert_error(
        client.post(
            f"{API}/inventory/adjustments",
            json={**key, "quantity_delta": "-5", "reason": "Conteo"},
            headers=admin_headers,
        ),
        409,
    )
    assert_error(
        client.post(
            f"{API}/inventory/reservations",
            json={
                "product_id": product["id"],
                "warehouse_id": wh["warehouse"],
                "quantity": "9",
                "reference_type": "order",
                "reference_id": "R-X",
            },
            headers=admin_headers,
        ),
        409,
        "insufficient_stock",
    )
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 1)])
    assert_error(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"order_line_id": order["lines"][0]["id"], "quantity": "1"}],
            key=None,
        ),
        428,
        "idempotency_key_required",
    )
    lotted = create_product(client, admin_headers, andina, sku="EV-LOT", tracking_type="LOT")
    lot = create_lot(client, admin_headers, lotted["id"], "L-EV")
    ok(client.patch(f"{API}/lots/{lot['id']}", json={"status": "BLOCKED"}, headers=admin_headers))
    assert_error(
        client.patch(f"{API}/lots/{lot['id']}", json={"status": "ACTIVE"}, headers=admin_headers),
        422,
    )
    after = {name: len(mongo_events(name)) for name in before}
    assert after == before
