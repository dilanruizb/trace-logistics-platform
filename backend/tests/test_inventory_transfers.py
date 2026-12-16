"""Etapa 4 — transfers between warehouses (in transit only at destination, receive, cancel)."""

from __future__ import annotations

import pytest

from tests.helpers import assert_error, mongo_events
from tests.inventory_helpers import (
    API,
    balances,
    create_product,
    movements,
    ok,
    setup_warehouse,
    stocked,
    summary_row,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, demo_data):
    andina = demo_data["andina"]
    src = setup_warehouse(client, admin_headers, "DEP1")
    dst = setup_warehouse(client, admin_headers, "DEP2")
    product = create_product(client, admin_headers, andina)
    stocked(client, admin_headers, andina, src["warehouse"], src["P01"], product["id"], 10)
    return {"andina": andina, "src": src, "dst": dst, "pid": product["id"]}


def _dispatch(client, headers, env, quantity="4", to_location=None, **extra):
    body = {
        "to_location_id": to_location or env["dst"]["receiving"],
        "notes": "Reposición",
        "lines": [
            {"product_id": env["pid"], "from_location_id": env["src"]["P01"], "quantity": quantity}
        ],
        **extra,
    }
    return client.post(f"{API}/inventory/transfers", json=body, headers=headers)


def _sum(client, headers, env, key):
    return summary_row(client, headers, env["pid"], env[key]["warehouse"])


def test_dispatch_puts_goods_in_transit_at_destination(client, admin_headers, env):
    transfer = ok(_dispatch(client, admin_headers, env), 201)
    assert transfer["number"] == "TRF-000001" and transfer["status"] == "IN_TRANSIT"
    assert transfer["from_warehouse_code"] == "DEP1" and transfer["to_warehouse_code"] == "DEP2"
    assert transfer["to_location_code"] == "DEP2/RECEPCION"
    assert transfer["dispatched_by"]["full_name"] == "Admin TRACE"
    assert transfer["lines"][0]["from_location_code"] == "DEP1/A/01/E1/N1/P01"

    src, dst = _sum(client, admin_headers, env, "src"), _sum(client, admin_headers, env, "dst")
    assert src["physical_quantity"] == "6.000" and src["in_transit_quantity"] == "0.000"
    assert dst["physical_quantity"] == "0.000" and dst["in_transit_quantity"] == "4.000"
    assert dst["available_quantity"] == "0.000"
    # Total physical across warehouses is not duplicated: 6 + 0 (4 in transit).
    [out] = movements(client, admin_headers, movement_type="TRANSFER_OUT")
    assert (out["from_status"], out["to_status"]) == ("AVAILABLE", "IN_TRANSIT")
    assert out["to_location_id"] == env["dst"]["receiving"]
    assert out["reference_type"] == "transfer" and out["reference_number"] == "TRF-000001"
    assert mongo_events("inventory.transfer_dispatched")

    # Goods in transit are not reservable at the destination.
    assert_error(
        client.post(
            f"{API}/inventory/reservations",
            json={
                "product_id": env["pid"],
                "warehouse_id": env["dst"]["warehouse"],
                "quantity": "1",
                "reference_type": "manual",
                "reference_id": "X",
            },
            headers=admin_headers,
        ),
        409,
        "insufficient_stock",
    )
    # And the destination warehouse cannot be deactivated while goods travel to it.
    assert_error(
        client.post(f"{API}/warehouses/{env['dst']['warehouse']}/disable", headers=admin_headers),
        409,
        "warehouse_has_stock",
    )


def test_receive_transfer(client, admin_headers, env):
    transfer = ok(_dispatch(client, admin_headers, env), 201)
    url = f"{API}/inventory/transfers/{transfer['id']}/receive"
    assert_error(
        client.post(url, json={"location_id": env["src"]["P02"]}, headers=admin_headers),
        422,
        "location_warehouse_mismatch",
    )
    assert_error(
        client.post(url, json={"location_id": env["dst"]["zone"]}, headers=admin_headers),
        422,
        "location_not_storable",
    )
    received = ok(client.post(url, json={"location_id": env["dst"]["P02"]}, headers=admin_headers))
    assert received["status"] == "RECEIVED" and received["received_at"]
    assert received["received_by"]["full_name"] == "Admin TRACE"
    dst = _sum(client, admin_headers, env, "dst")
    assert dst["physical_quantity"] == "4.000" and dst["available_quantity"] == "4.000"
    assert dst["in_transit_quantity"] == "0.000"
    [row] = balances(client, admin_headers, warehouse_id=env["dst"]["warehouse"])
    assert row["location_code"] == "DEP2/A/01/E1/N1/P02" and row["stock_status"] == "AVAILABLE"
    [move] = movements(client, admin_headers, movement_type="TRANSFER_IN")
    assert (move["from_status"], move["to_status"]) == ("IN_TRANSIT", "AVAILABLE")
    assert_error(client.post(url, json={}, headers=admin_headers), 409, "transfer_not_in_transit")
    assert_error(
        client.post(
            f"{API}/inventory/transfers/{transfer['id']}/cancel",
            json={"reason": "Tarde"},
            headers=admin_headers,
        ),
        409,
        "transfer_not_in_transit",
    )


def test_receive_checks_capacity_at_arrival(client, admin_headers, env):
    ok(
        client.patch(
            f"{API}/locations/{env['dst']['receiving']}",
            json={"max_units": "2"},
            headers=admin_headers,
        )
    )
    transfer = ok(_dispatch(client, admin_headers, env), 201)  # in transit does not occupy
    url = f"{API}/inventory/transfers/{transfer['id']}/receive"
    assert_error(
        client.post(url, json={}, headers=admin_headers), 409, "location_capacity_exceeded"
    )
    ok(client.post(url, json={"location_id": env["dst"]["P01"]}, headers=admin_headers))


def test_cancel_transfer_returns_goods_to_origin(client, admin_headers, env):
    transfer = ok(_dispatch(client, admin_headers, env), 201)
    url = f"{API}/inventory/transfers/{transfer['id']}/cancel"
    assert_error(client.post(url, json={}, headers=admin_headers), 422)
    cancelled = ok(client.post(url, json={"reason": "Error de carga"}, headers=admin_headers))
    assert cancelled["status"] == "CANCELLED"
    src, dst = _sum(client, admin_headers, env, "src"), _sum(client, admin_headers, env, "dst")
    assert src["physical_quantity"] == "10.000" and src["available_quantity"] == "10.000"
    assert dst is None
    [back] = movements(client, admin_headers, movement_type="TRANSFER_IN")
    assert back["to_location_id"] == env["src"]["P01"] and back["reason"] == "Error de carga"


@pytest.mark.parametrize(
    ("override", "status", "code"),
    [
        ({"to_location": "src.P02"}, 422, "same_warehouse"),
        ({"to_location": "dst.zone"}, 422, "location_not_storable"),
        ({"quantity": "11"}, 409, "insufficient_stock"),
        ({"quantity": "0"}, 422, None),
        ({"quantity": "1.5"}, 422, None),
    ],
)
def test_dispatch_errors(client, admin_headers, env, override, status, code):
    to_location = None
    if "to_location" in override:
        key, loc = override["to_location"].split(".")
        to_location = env[key][loc]
    response = _dispatch(
        client, admin_headers, env, quantity=override.get("quantity", "4"), to_location=to_location
    )
    assert_error(response, status, code)
    assert movements(client, admin_headers, movement_type="TRANSFER_OUT") == []
    assert ok(client.get(f"{API}/inventory/transfers", headers=admin_headers))["total"] == 0


def test_dispatch_requires_single_origin_warehouse_and_customer(
    client, admin_headers, env, demo_data
):
    third = setup_warehouse(client, admin_headers, "DEP3")
    stocked(client, admin_headers, env["andina"], third["warehouse"], third["P01"], env["pid"], 2)
    body = {
        "to_location_id": env["dst"]["P01"],
        "lines": [
            {"product_id": env["pid"], "from_location_id": env["src"]["P01"], "quantity": "1"},
            {"product_id": env["pid"], "from_location_id": third["P01"], "quantity": "1"},
        ],
    }
    assert_error(client.post(f"{API}/inventory/transfers", json=body, headers=admin_headers), 422)
    plata = create_product(client, admin_headers, demo_data["plata"], sku="PLATA-1")
    stocked(
        client,
        admin_headers,
        demo_data["plata"],
        env["src"]["warehouse"],
        env["src"]["P02"],
        plata["id"],
        2,
    )
    body["lines"][1] = {
        "product_id": plata["id"],
        "from_location_id": env["src"]["P02"],
        "quantity": "1",
    }
    assert_error(client.post(f"{API}/inventory/transfers", json=body, headers=admin_headers), 422)


def test_reserved_stock_is_not_transferable(client, admin_headers, env):
    ok(
        client.post(
            f"{API}/inventory/reservations",
            json={
                "product_id": env["pid"],
                "warehouse_id": env["src"]["warehouse"],
                "quantity": "8",
                "reference_type": "order",
                "reference_id": "PED-1",
            },
            headers=admin_headers,
        ),
        201,
    )
    error = assert_error(
        _dispatch(client, admin_headers, env, quantity="3"), 409, "insufficient_stock"
    )
    assert error["details"]["available"] == "2.000"
    ok(_dispatch(client, admin_headers, env, quantity="2"), 201)


def test_transfer_list_and_detail(client, admin_headers, env):
    transfer = ok(_dispatch(client, admin_headers, env), 201)
    page = ok(
        client.get(
            f"{API}/inventory/transfers",
            query_string={"warehouse_id": env["dst"]["warehouse"], "status": "IN_TRANSIT"},
            headers=admin_headers,
        )
    )
    assert [t["id"] for t in page["items"]] == [transfer["id"]]
    detail = ok(client.get(f"{API}/inventory/transfers/{transfer['id']}", headers=admin_headers))
    assert detail["lines"][0]["quantity"] == "4.000"
