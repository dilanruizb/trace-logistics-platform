"""Etapa 5 — GET /availability: free AVAILABLE stock an order reservation would take, with the
excluded quantities (outbound-blocked locations, expired / non-active lots, reserved stock and
dispatch staging areas). Customer isolation."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tests.helpers import ANDINA_USER, AUDITOR, PLATA_USER, assert_error
from tests.inventory_helpers import balances
from tests.orders_helpers import (
    API,
    cancel_order,
    create_product,
    ok,
    order_env,
    picked_order,
    stocked,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, demo_data):
    env = order_env(client, admin_headers, demo_data)
    wh, andina = env["wh"], env["andina"]
    env["plain"] = create_product(client, admin_headers, andina, sku="AV-PLAIN")["id"]
    env["lot"] = create_product(client, admin_headers, andina, sku="AV-LOT", tracking_type="LOT")[
        "id"
    ]
    env["plata_pid"] = create_product(client, admin_headers, env["plata"], sku="AV-PLATA")["id"]
    today = date.today()
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P01"], env["plain"], 10)
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P02"], env["plain"], 5)
    for code, expires, location, quantity in (
        ("LATE", today + timedelta(days=300), wh["P01"], 4),
        ("SOON", today + timedelta(days=20), wh["P03"], 6),
        ("EXPIRED", today - timedelta(days=1), wh["P01"], 3),
        ("QUAR", today + timedelta(days=50), wh["P01"], 2),
    ):
        stocked(
            client,
            admin_headers,
            andina,
            wh["warehouse"],
            location,
            env["lot"],
            quantity,
            lot_code=code,
            expires_on=expires.isoformat(),
        )
    env["lots"] = {
        row["lot_code"]: row["lot_id"]
        for row in balances(client, admin_headers, product_id=env["lot"])
    }
    ok(
        client.patch(
            f"{API}/lots/{env['lots']['QUAR']}",
            json={"status": "QUARANTINE"},
            headers=admin_headers,
        )
    )
    ok(
        client.patch(
            f"{API}/locations/{wh['P02']}", json={"outbound_blocked": True}, headers=admin_headers
        )
    )
    stocked(client, admin_headers, env["plata"], wh["warehouse"], wh["P01"], env["plata_pid"], 7)
    return env


def _availability(client, headers, customer_id, warehouse_id, **params):
    query = {"customer_id": str(customer_id), "warehouse_id": str(warehouse_id), **params}
    return client.get(f"{API}/availability", query_string=query, headers=headers)


def _items(client, headers, env, customer="andina", **params):
    body = ok(_availability(client, headers, env[customer], env["wh"]["warehouse"], **params))
    return {item["product_sku"]: item for item in body["items"]}


def test_availability_with_exclusions(client, admin_headers, env):
    # A manual reservation takes 2 units of P01.
    ok(
        client.post(
            f"{API}/inventory/reservations",
            json={
                "product_id": env["plain"],
                "warehouse_id": env["wh"]["warehouse"],
                "quantity": "2",
                "reference_type": "manual",
                "reference_id": "R-1",
            },
            headers=admin_headers,
        ),
        201,
    )
    items = _items(client, admin_headers, env)
    assert set(items) == {"AV-PLAIN", "AV-LOT"}  # only Andina products
    plain = items["AV-PLAIN"]
    assert plain["available_quantity"] == "8.000"  # 10 - 2 reserved
    assert plain["excluded_outbound_blocked"] == "5.000"
    assert plain["excluded_expired"] == "0.000" and plain["excluded_not_active_lot"] == "0.000"
    assert plain["lots"] == [] and plain["unit_of_measure"] == "UNIT"

    lot = items["AV-LOT"]
    assert lot["available_quantity"] == "10.000"  # SOON 6 + LATE 4
    assert lot["excluded_expired"] == "3.000"
    assert lot["excluded_not_active_lot"] == "2.000"
    assert lot["excluded_outbound_blocked"] == "0.000"
    # Lots in FEFO order (earliest expiry first), only eligible ones.
    assert [(item["lot_code"], item["available_quantity"]) for item in lot["lots"]] == [
        ("SOON", "6.000"),
        ("LATE", "4.000"),
    ]


def test_availability_filters(client, admin_headers, env):
    items = _items(client, admin_headers, env, product_ids=env["lot"])
    assert list(items) == ["AV-LOT"]
    items = _items(client, admin_headers, env, product_ids=env["lot"], lot_id=env["lots"]["LATE"])
    assert items["AV-LOT"]["available_quantity"] == "4.000"
    # A product without stock is listed with zero.
    empty = create_product(client, admin_headers, env["andina"], sku="AV-EMPTY")["id"]
    items = _items(client, admin_headers, env, product_ids=f"{empty},{env['plain']}")
    assert items["AV-EMPTY"]["available_quantity"] == "0.000"
    assert items["AV-PLAIN"]["available_quantity"] == "10.000"


def test_dispatch_staging_stock_is_not_available(client, admin_headers, auth_headers, env):
    from tests.helpers import SUPERVISOR

    product = create_product(client, admin_headers, env["andina"], sku="AV-PICKED")["id"]
    order = picked_order(client, admin_headers, auth_headers(SUPERVISOR), env, product, 3)
    item = _items(client, admin_headers, env, product_ids=product)["AV-PICKED"]
    # Picked goods are at DESPACHO, reserved for their order: nothing available.
    assert item["available_quantity"] == "0.000"
    assert item["excluded_dispatch_staging"] == "0.000"
    # Cancelled after picking: the goods stay at DESPACHO, free but not reservable by orders.
    ok(cancel_order(client, admin_headers, order["id"]))
    item = _items(client, admin_headers, env, product_ids=product)["AV-PICKED"]
    assert item["available_quantity"] == "0.000"
    assert item["excluded_dispatch_staging"] == "3.000"


def test_availability_validation(client, admin_headers, env):
    wid = env["wh"]["warehouse"]
    assert_error(
        client.get(
            f"{API}/availability", query_string={"warehouse_id": wid}, headers=admin_headers
        ),
        422,
    )
    assert_error(
        client.get(
            f"{API}/availability",
            query_string={"customer_id": str(env["andina"])},
            headers=admin_headers,
        ),
        422,
    )
    assert_error(
        _availability(client, admin_headers, env["andina"], "00000000-0000-4000-8000-000000000000"),
        422,
    )
    # Products of another customer.
    assert_error(
        _availability(client, admin_headers, env["andina"], wid, product_ids=env["plata_pid"]),
        422,
        "validation_error",
    )
    assert_error(_availability(client, admin_headers, env["andina"], wid, foo="1"), 422)


def test_availability_isolation(client, admin_headers, auth_headers, make_user, env):
    wid = env["wh"]["warehouse"]
    andina = auth_headers(ANDINA_USER)
    assert set(_items(client, andina, env)) == {"AV-PLAIN", "AV-LOT"}
    assert_error(_availability(client, andina, env["plata"], wid), 403, "customer_scope_violation")
    assert_error(
        _availability(client, auth_headers(PLATA_USER), env["andina"], wid),
        403,
        "customer_scope_violation",
    )
    assert set(_items(client, auth_headers(PLATA_USER), env, "plata")) == {"AV-PLATA"}
    # Internal users with orders.read (auditor, picker) read it; without it, 403.
    assert "AV-PLATA" in _items(client, auth_headers(AUDITOR), env, "plata")
    _, picker = make_user("picker.av@trace.local", role="PICKER")
    assert "AV-PLAIN" in _items(client, picker, env)
    _, scoped = make_user("lector.andina@trace.local", ["orders.read"], role_scope=env["andina"])
    assert_error(_availability(client, scoped, env["plata"], wid), 403, "customer_scope_violation")
    _, nobody = make_user("sin.permiso@trace.local", ["products.read"])
    assert_error(_availability(client, nobody, env["andina"], wid), 403, "forbidden")
