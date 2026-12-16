"""Etapa 4 — regressions of ingress defects found by QA (fixed: every ingress goes through
``warehouses.validate_ingress``).

Invariant: an inactive warehouse or location never holds stock (``set_warehouse_active`` /
``set_location_active`` reject deactivating them with stock: ``warehouse_has_stock`` /
``location_has_stock``), and goods only enter active locations of active warehouses
(contract: "Reglas al ingresar mercadería en una ubicación: activa, ...").

Each test below covers an ingress path that used to skip that check.
"""

from __future__ import annotations

import pytest

from tests.helpers import assert_error
from tests.inventory_helpers import API, balances, create_product, ok, setup_warehouse, stocked

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


def _assert_no_stock_in_inactive(client, headers) -> None:
    for row in balances(client, headers):
        location = ok(client.get(f"{API}/locations/{row['location_id']}", headers=headers))
        warehouse = ok(client.get(f"{API}/warehouses/{row['warehouse_id']}", headers=headers))
        assert location["is_active"] and warehouse["is_active"], (
            f"stock {row['quantity']} in {row['location_code']} "
            f"(location active={location['is_active']}, warehouse active={warehouse['is_active']})"
        )


def test_regression_cancel_transfer_returns_goods_to_inactive_origin(
    client, admin_headers, demo_data
):
    """DEFECTO 1 (corregido): cancel_transfer moved the goods back to the origin location
    without validating it: after dispatching everything, the origin location and warehouse can
    be deactivated (no stock left) and the cancellation still put the stock there (200)."""
    andina = demo_data["andina"]
    src = setup_warehouse(client, admin_headers, "DEP1")
    dst = setup_warehouse(client, admin_headers, "DEP2")
    product = create_product(client, admin_headers, andina)
    stocked(client, admin_headers, andina, src["warehouse"], src["P01"], product["id"], 5)
    transfer = ok(
        client.post(
            f"{API}/inventory/transfers",
            json={
                "to_location_id": dst["P01"],
                "lines": [
                    {"product_id": product["id"], "from_location_id": src["P01"], "quantity": "5"}
                ],
            },
            headers=admin_headers,
        ),
        201,
    )
    ok(client.post(f"{API}/locations/{src['P01']}/disable", headers=admin_headers))
    ok(client.post(f"{API}/warehouses/{src['warehouse']}/disable", headers=admin_headers))

    response = client.post(
        f"{API}/inventory/transfers/{transfer['id']}/cancel",
        json={"reason": "Error de carga"},
        headers=admin_headers,
    )
    # Expected: 409 (location_inactive / warehouse_inactive) and the goods stay in transit.
    error = assert_error(response, 409)
    assert error["code"] in {"location_inactive", "warehouse_inactive"}
    _assert_no_stock_in_inactive(client, admin_headers)


def test_regression_reversal_into_inactive_warehouse(client, admin_headers, demo_data):
    """DEFECTO 2 (corregido): reverse_movement only checked ``location.is_active``: reversing an
    ISSUE put the stock back into a location of a warehouse that was deactivated meanwhile
    (201). It also ignored the location blocking and the location capacity."""
    andina = demo_data["andina"]
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, andina)
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P01"], product["id"], 5)
    [issue] = ok(
        client.post(
            f"{API}/inventory/issues",
            json={
                "product_id": product["id"],
                "location_id": wh["P01"],
                "quantity": "5",
                "reason": "Egreso total",
            },
            headers=admin_headers,
        ),
        201,
    )
    ok(client.post(f"{API}/warehouses/{wh['warehouse']}/disable", headers=admin_headers))

    response = client.post(
        f"{API}/inventory/movements/{issue['id']}/reverse",
        json={"reason": "Corrección"},
        headers=admin_headers,
    )
    assert_error(response, 409, "warehouse_inactive")
    _assert_no_stock_in_inactive(client, admin_headers)


def test_regression_positive_adjustment_into_inactive_warehouse(client, admin_headers, demo_data):
    """DEFECTO 3 (corregido): adjust() validated the location (``_validate_ingress`` with
    ``warehouse_id=None``) but never the warehouse: a positive adjustment creates stock in an
    active location of an inactive warehouse (201)."""
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, demo_data["andina"])
    ok(client.post(f"{API}/warehouses/{wh['warehouse']}/disable", headers=admin_headers))

    response = client.post(
        f"{API}/inventory/adjustments",
        json={
            "product_id": product["id"],
            "location_id": wh["P01"],
            "quantity_delta": "5",
            "reason": "Conteo cíclico",
        },
        headers=admin_headers,
    )
    assert_error(response, 409, "warehouse_inactive")
    _assert_no_stock_in_inactive(client, admin_headers)


def _transfer_all(client, headers, src, dst, product_id, quantity="5"):
    return ok(
        client.post(
            f"{API}/inventory/transfers",
            json={
                "to_location_id": dst["P01"],
                "lines": [
                    {"product_id": product_id, "from_location_id": src["P01"], "quantity": quantity}
                ],
            },
            headers=headers,
        ),
        201,
    )


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"inbound_blocked": True}, "location_inbound_blocked"),
        ({"max_units": "3"}, "location_capacity_exceeded"),
    ],
)
def test_regression_cancel_transfer_origin_rules_keep_it_in_transit(
    client, admin_headers, demo_data, change, code
):
    """The cancellation applies the ingress rules to the origin; on 409 the transfer stays
    IN_TRANSIT and can still be received at the destination."""
    andina = demo_data["andina"]
    src = setup_warehouse(client, admin_headers, "DEP1")
    dst = setup_warehouse(client, admin_headers, "DEP2")
    product = create_product(client, admin_headers, andina)
    stocked(client, admin_headers, andina, src["warehouse"], src["P01"], product["id"], 5)
    transfer = _transfer_all(client, admin_headers, src, dst, product["id"])
    ok(client.patch(f"{API}/locations/{src['P01']}", json=change, headers=admin_headers))

    response = client.post(
        f"{API}/inventory/transfers/{transfer['id']}/cancel",
        json={"reason": "Error de carga"},
        headers=admin_headers,
    )
    assert_error(response, 409, code)
    current = ok(client.get(f"{API}/inventory/transfers/{transfer['id']}", headers=admin_headers))
    assert current["status"] == "IN_TRANSIT"
    received = ok(
        client.post(
            f"{API}/inventory/transfers/{transfer['id']}/receive", json={}, headers=admin_headers
        )
    )
    assert received["status"] == "RECEIVED"
    [row] = balances(client, admin_headers, product_id=product["id"])
    assert (row["location_id"], row["quantity"]) == (dst["P01"], "5.000")


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"inbound_blocked": True}, "location_inbound_blocked"),
        ({"max_units": "3"}, "location_capacity_exceeded"),
    ],
)
def test_regression_reversal_applies_blocking_and_capacity(
    client, admin_headers, demo_data, change, code
):
    andina = demo_data["andina"]
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, andina)
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P01"], product["id"], 5)
    [issue] = ok(
        client.post(
            f"{API}/inventory/issues",
            json={
                "product_id": product["id"],
                "location_id": wh["P01"],
                "quantity": "5",
                "reason": "Egreso total",
            },
            headers=admin_headers,
        ),
        201,
    )
    ok(client.patch(f"{API}/locations/{wh['P01']}", json=change, headers=admin_headers))
    response = client.post(
        f"{API}/inventory/movements/{issue['id']}/reverse",
        json={"reason": "Corrección"},
        headers=admin_headers,
    )
    assert_error(response, 409, code)
    assert balances(client, admin_headers, product_id=product["id"]) == []
