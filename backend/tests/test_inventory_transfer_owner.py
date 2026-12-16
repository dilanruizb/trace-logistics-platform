"""Decisión 1 (2026-12-16) — a product with any historical operation (receipt order line,
receipt, discrepancy, balance even at zero, movement, transfer, reservation even released) cannot
change owner: 409 ``product_has_operations``. Without operations the controlled procedure works."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.helpers import ADMIN, DEMO_PASSWORD, assert_error, mongo_events
from tests.inventory_helpers import (
    API,
    balances,
    create_order,
    create_product,
    ok,
    receive,
    setup_warehouse,
    stocked,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

REASON = "Cambio de titularidad"


@pytest.fixture
def env(client, admin_headers, demo_data):
    return {
        "wh": setup_warehouse(client, admin_headers, "DEP1"),
        "andina": demo_data["andina"],
        "plata": demo_data["plata"],
    }


def _transfer_owner(client, headers, product_id, target):
    return client.post(
        f"{API}/products/{product_id}/transfer-owner",
        json={"target_customer_id": str(target), "reason": REASON},
        headers=headers,
    )


def _issue_all(client, headers, product_id, location_id, quantity):
    return ok(
        client.post(
            f"{API}/inventory/issues",
            json={
                "product_id": product_id,
                "location_id": location_id,
                "quantity": str(quantity),
                "reason": "Egreso total",
            },
            headers=headers,
        ),
        201,
    )


# Each builder leaves a product whose only traces are the named historical operations.
def _cancelled_order(client, headers, env, product):
    order = create_order(
        client, headers, env["andina"], env["wh"]["warehouse"], [(product["id"], 2)]
    )
    ok(client.post(f"{API}/receipt-orders/{order['id']}/cancel", headers=headers))


def _receipt_then_zero(client, headers, env, product):
    stocked(
        client, headers, env["andina"], env["wh"]["warehouse"], env["wh"]["P01"], product["id"], 3
    )
    _issue_all(client, headers, product["id"], env["wh"]["P01"], 3)
    zero = balances(client, headers, product_id=product["id"], include_zero="true")
    assert [row["quantity"] for row in zero] == ["0.000"]


def _adjusted_to_zero(client, headers, env, product):
    """Positive adjustment then negative adjustment: movements and a zero balance only."""
    for delta in ("4", "-4"):
        ok(
            client.post(
                f"{API}/inventory/adjustments",
                json={
                    "customer_id": str(env["andina"]),
                    "product_id": product["id"],
                    "location_id": env["wh"]["P02"],
                    "quantity_delta": delta,
                    "reason": "Conteo cíclico",
                },
                headers=headers,
            ),
            201,
        )


def _released_reservation(client, headers, env, product):
    stocked(
        client, headers, env["andina"], env["wh"]["warehouse"], env["wh"]["P01"], product["id"], 2
    )
    reservation = ok(
        client.post(
            f"{API}/inventory/reservations",
            json={
                "product_id": product["id"],
                "warehouse_id": env["wh"]["warehouse"],
                "quantity": "2",
                "reference_type": "order",
                "reference_id": "PED-OWNER",
            },
            headers=headers,
        ),
        201,
    )
    ok(
        client.post(
            f"{API}/inventory/reservations/{reservation['id']}/release",
            json={"reason": "Anulado"},
            headers=headers,
        )
    )
    _issue_all(client, headers, product["id"], env["wh"]["P01"], 2)


def _unexpected_in_other_order(client, headers, env, product):
    """The product was never in an order line: only an UNEXPECTED_PRODUCT receipt line, its
    discrepancy (written off) and the movements."""
    other = create_product(client, headers, env["andina"], sku="OTRO-OWNER")
    order = create_order(client, headers, env["andina"], env["wh"]["warehouse"], [(other["id"], 1)])
    receipt = ok(
        receive(
            client,
            headers,
            order["id"],
            env["wh"]["P03"],
            [
                {"order_line_id": order["lines"][0]["id"], "quantity": "1"},
                {"product_id": product["id"], "quantity": "2"},
            ],
        ),
        201,
    )
    [disc] = receipt["discrepancies"]
    ok(
        client.post(
            f"{API}/discrepancies/{disc['id']}/resolve",
            json={"resolution": "WRITE_OFF", "notes": "Devuelto y destruido"},
            headers=headers,
        )
    )


def _received_transfer(client, headers, env, product):
    dst = setup_warehouse(client, headers, "DEP9")
    stocked(
        client, headers, env["andina"], env["wh"]["warehouse"], env["wh"]["P01"], product["id"], 1
    )
    transfer = ok(
        client.post(
            f"{API}/inventory/transfers",
            json={
                "to_location_id": dst["P01"],
                "lines": [
                    {
                        "product_id": product["id"],
                        "from_location_id": env["wh"]["P01"],
                        "quantity": "1",
                    }
                ],
            },
            headers=headers,
        ),
        201,
    )
    ok(client.post(f"{API}/inventory/transfers/{transfer['id']}/receive", json={}, headers=headers))
    _issue_all(client, headers, product["id"], dst["P01"], 1)


@pytest.mark.parametrize(
    "history",
    [
        _cancelled_order,
        _receipt_then_zero,
        _adjusted_to_zero,
        _released_reservation,
        _unexpected_in_other_order,
        _received_transfer,
    ],
    ids=lambda fn: fn.__name__.strip("_"),
)
def test_transfer_owner_with_history_is_409(client, admin_headers, env, history):
    product = create_product(client, admin_headers, env["andina"], sku="HIST-1")
    history(client, admin_headers, env, product)
    assert all(
        row["quantity"] == "0.000"
        for row in balances(client, admin_headers, product_id=product["id"])
    )
    error = assert_error(
        _transfer_owner(client, admin_headers, product["id"], env["plata"]),
        409,
        "product_has_operations",
    )
    assert error["message"]
    current = ok(client.get(f"{API}/products/{product['id']}", headers=admin_headers))
    assert current["customer_id"] == str(env["andina"])
    assert mongo_events("product.owner_transferred") == []


def test_transfer_owner_without_operations_is_200(client, admin_headers, env):
    product = create_product(
        client, admin_headers, env["andina"], sku="LIBRE-1", tracking_type="LOT"
    )
    # Catalogue data (a lot) is not an operation.
    ok(
        client.post(
            f"{API}/lots",
            json={"product_id": product["id"], "lot_code": "L-1"},
            headers=admin_headers,
        ),
        201,
    )
    # Neither are operations of other products of the same customer.
    other = create_product(client, admin_headers, env["andina"], sku="OCUPADO-1")
    stocked(
        client,
        admin_headers,
        env["andina"],
        env["wh"]["warehouse"],
        env["wh"]["P01"],
        other["id"],
        1,
    )

    moved = ok(_transfer_owner(client, admin_headers, product["id"], env["plata"]))
    assert moved["customer_id"] == str(env["plata"])
    # One event per customer involved (previous and new owner).
    events = mongo_events("product.owner_transferred")
    assert {e["customer_id"] for e in events} == {str(env["andina"]), str(env["plata"])}
    assert all(e["payload"]["reason"] == REASON for e in events)


def test_transfer_owner_races_with_a_new_order(app, client, admin_headers, env):
    """Transfer and order creation at the same time: exactly one wins, never both (the
    product would end up with an order of its previous owner) and never a 500."""
    for attempt in range(3):
        product = create_product(client, admin_headers, env["andina"], sku=f"CARRERA-{attempt}")
        headers = _token(app)
        barrier = threading.Barrier(2)

        def _order(product_id=product["id"], headers=headers, barrier=barrier):
            barrier.wait()
            return app.test_client().post(
                f"{API}/receipt-orders",
                json={
                    "customer_id": str(env["andina"]),
                    "warehouse_id": env["wh"]["warehouse"],
                    "supplier_name": "Proveedor",
                    "lines": [{"product_id": product_id, "expected_quantity": "1"}],
                },
                headers=headers,
            )

        def _transfer(product_id=product["id"], headers=headers, barrier=barrier):
            barrier.wait()
            return _transfer_owner(app.test_client(), headers, product_id, env["plata"])

        with ThreadPoolExecutor(max_workers=2) as pool:
            order_future, transfer_future = pool.submit(_order), pool.submit(_transfer)
            order_response, transfer_response = order_future.result(), transfer_future.result()
        statuses = (order_response.status_code, transfer_response.status_code)
        assert 500 not in statuses, (order_response.get_json(), transfer_response.get_json())
        assert statuses.count(201) + statuses.count(200) == 1, (
            order_response.get_json(),
            transfer_response.get_json(),
        )
        if transfer_response.status_code == 409:
            assert transfer_response.get_json()["error"]["code"] == "product_has_operations"
        current = ok(client.get(f"{API}/products/{product['id']}", headers=admin_headers))
        orders = ok(
            client.get(
                f"{API}/receipt-orders", query_string={"page_size": 100}, headers=admin_headers
            )
        )["items"]
        for order in orders:
            for line in order["lines"]:
                if line["product_id"] == product["id"]:
                    assert order["customer_id"] == current["customer_id"]


def _token(app) -> dict[str, str]:
    response = app.test_client().post(
        f"{API}/auth/login", json={"email": ADMIN, "password": DEMO_PASSWORD}
    )
    return {"Authorization": f"Bearer {response.get_json()['access_token']}"}
