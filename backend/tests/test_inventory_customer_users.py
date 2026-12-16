"""Decisión 2 y 10 (2026-12-16) — customer users only consult, create, edit and cancel receipt
orders of their own customer. Every operational action (receipts, closing, evidences, inventory
operations, reservations, transfers, discrepancy resolution, warehouses / locations, lot
reactivation) answers 403 ``internal_user_required`` even with every permission, and leaves no
trace. Strict A/B isolation."""

from __future__ import annotations

import io

import pytest

from tests.catalog_helpers import create_lot
from tests.helpers import assert_error
from tests.inventory_helpers import (
    API,
    create_order,
    create_product,
    idempotency_key,
    movements,
    ok,
    receive,
    setup_warehouse,
    table_counts,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + bytes(range(64))

ALL_PERMISSIONS = [
    "products.read",
    "inventory.read",
    "inventory.move",
    "inventory.adjust",
    "inventory.reserve",
    "receipts.read",
    "receipts.create",
    "discrepancies.resolve",
    "warehouses.read",
    "warehouses.manage",
    "lots.manage",
    "lots.release",
]


def _customer_data(client, headers, customer_id, wh, dst, sku):
    """A received order (OVERAGE discrepancy), a reservation, a transfer in transit and an open
    order, all of one customer."""
    product = create_product(client, headers, customer_id, sku=sku)
    lot_product = create_product(client, headers, customer_id, sku=f"{sku}-L", tracking_type="LOT")
    lot = create_lot(client, headers, lot_product["id"], f"L-{sku}")
    ok(client.patch(f"{API}/lots/{lot['id']}", json={"status": "BLOCKED"}, headers=headers))
    order = create_order(client, headers, customer_id, wh["warehouse"], [(product["id"], 6)])
    receipt = ok(
        receive(
            client,
            headers,
            order["id"],
            wh["P01"],
            [{"order_line_id": order["lines"][0]["id"], "quantity": "8"}],
        ),
        201,
    )
    reservation = ok(
        client.post(
            f"{API}/inventory/reservations",
            json={
                "customer_id": str(customer_id),
                "product_id": product["id"],
                "warehouse_id": wh["warehouse"],
                "quantity": "2",
                "reference_type": "order",
                "reference_id": f"PED-{sku}",
            },
            headers=headers,
        ),
        201,
    )
    transfer = ok(
        client.post(
            f"{API}/inventory/transfers",
            json={
                "customer_id": str(customer_id),
                "to_location_id": dst["P01"],
                "lines": [
                    {"product_id": product["id"], "from_location_id": wh["P01"], "quantity": "1"}
                ],
            },
            headers=headers,
        ),
        201,
    )
    [movement] = movements(client, headers, product_id=product["id"], movement_type="TRANSFER_OUT")
    open_order = create_order(client, headers, customer_id, wh["warehouse"], [(product["id"], 3)])
    return {
        "product": product,
        "lot": lot,
        "order": order,
        "open_order": open_order,
        "receipt": receipt,
        "discrepancy": receipt["discrepancies"][0],
        "reservation": reservation,
        "transfer": transfer,
        "movement": movement,
    }


@pytest.fixture
def world(client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers, "DEP1")
    dst = setup_warehouse(client, admin_headers, "DEP2")
    return {
        "wh": wh,
        "dst": dst,
        "andina_id": demo_data["andina"],
        "plata_id": demo_data["plata"],
        "andina": _customer_data(client, admin_headers, demo_data["andina"], wh, dst, "A1"),
        "plata": _customer_data(client, admin_headers, demo_data["plata"], wh, dst, "B1"),
    }


@pytest.fixture
def andina_external(make_user, demo_data):
    """Customer user of Andina holding every permission (clipped to Andina)."""
    _, headers = make_user(
        "todo@andina.test",
        ALL_PERMISSIONS,
        customer_id=demo_data["andina"],
        role_scope=demo_data["andina"],
    )
    return headers


@pytest.fixture
def andina_orders_user(make_user, demo_data):
    """Customer user of Andina with the receipt order permissions only."""
    _, headers = make_user(
        "compras@andina.test",
        ["receipts.create", "receipts.read", "products.read"],
        customer_id=demo_data["andina"],
        role_scope=demo_data["andina"],
    )
    return headers


# --------------------------------------------------------------------------- orders (positive)
def test_customer_user_creates_edits_and_cancels_its_orders(client, andina_orders_user, world):
    headers = andina_orders_user
    product = world["andina"]["product"]
    order = create_order(client, headers, None, world["wh"]["warehouse"], [(product["id"], 4)])
    assert order["customer_id"] == str(world["andina_id"]) and order["status"] == "OPEN"
    # Passing its own customer explicitly is fine too.
    explicit = create_order(
        client, headers, world["andina_id"], world["wh"]["warehouse"], [(product["id"], 1)]
    )
    assert explicit["customer_id"] == str(world["andina_id"])

    url = f"{API}/receipt-orders/{order['id']}"
    edited = ok(
        client.patch(
            url,
            json={"supplier_name": "Proveedor Nuevo", "supplier_reference": "OC-77", "notes": "x"},
            headers=headers,
        )
    )
    assert (edited["supplier_name"], edited["supplier_reference"]) == ("Proveedor Nuevo", "OC-77")
    assert ok(client.get(url, headers=headers))["supplier_name"] == "Proveedor Nuevo"
    cancelled = ok(client.post(f"{url}/cancel", headers=headers))
    assert cancelled["status"] == "CANCELLED"

    # Its orders with receipts are not editable / cancellable (same rule as internal users).
    received = world["andina"]["order"]["id"]
    assert_error(
        client.patch(
            f"{API}/receipt-orders/{received}", json={"supplier_name": "Z"}, headers=headers
        ),
        409,
        "receipt_order_not_editable",
    )
    assert_error(
        client.post(f"{API}/receipt-orders/{received}/cancel", headers=headers),
        409,
        "receipt_order_has_receipts",
    )


def test_customer_user_cannot_create_orders_for_another_customer(
    app, client, andina_orders_user, world
):
    headers = andina_orders_user
    before = ok(client.get(f"{API}/receipt-orders", headers=headers))
    body = {
        "customer_id": str(world["plata_id"]),
        "warehouse_id": world["wh"]["warehouse"],
        "supplier_name": "Proveedor",
        "lines": [{"product_id": world["plata"]["product"]["id"], "expected_quantity": "1"}],
    }
    assert_error(
        client.post(f"{API}/receipt-orders", json=body, headers=headers),
        403,
        "customer_scope_violation",
    )
    # Without customer_id (forced to Andina) a Plata product is not usable.
    body.pop("customer_id")
    response = client.post(f"{API}/receipt-orders", json=body, headers=headers)
    assert response.status_code in (404, 422), response.get_json()
    assert_error(response, response.status_code)
    after = ok(client.get(f"{API}/receipt-orders", headers=headers))
    assert after["total"] == before["total"]


def test_customer_user_cannot_touch_orders_of_another_customer(
    client, admin_headers, andina_orders_user, world
):
    headers = andina_orders_user
    plata_order = world["plata"]["open_order"]
    url = f"{API}/receipt-orders/{plata_order['id']}"
    assert_error(client.get(url, headers=headers), 404)
    for response in (
        client.patch(url, json={"supplier_name": "Hackeado"}, headers=headers),
        client.post(f"{url}/cancel", headers=headers),
    ):
        error = assert_error(response, response.status_code)
        assert response.status_code in (403, 404), error
        assert plata_order["number"] not in error["message"]
    current = ok(client.get(url, headers=admin_headers))
    assert current["status"] == "OPEN" and current["supplier_name"] == plata_order["supplier_name"]
    listed = ok(client.get(f"{API}/receipt-orders", headers=headers))["items"]
    assert {o["customer_id"] for o in listed} == {str(world["andina_id"])}


# --------------------------------------------------------------------------- operations (403)
def _operations(world, data):
    wh, dst = world["wh"], world["dst"]
    key = {"product_id": data["product"]["id"], "location_id": wh["P01"]}
    order_line = data["open_order"]["lines"][0]["id"]
    return [
        (
            "post",
            f"/receipt-orders/{data['open_order']['id']}/receipts",
            {"location_id": wh["P02"], "lines": [{"order_line_id": order_line, "quantity": "1"}]},
        ),
        ("post", f"/receipt-orders/{data['open_order']['id']}/close", {"reason": "Cierre"}),
        ("post", "/inventory/relocations", {**key, "to_location_id": wh["P03"], "quantity": "1"}),
        (
            "post",
            "/inventory/status-changes",
            {
                **key,
                "quantity": "1",
                "from_status": "AVAILABLE",
                "to_status": "BLOCKED",
                "reason": "Bloqueo externo",
            },
        ),
        ("post", "/inventory/issues", {**key, "quantity": "1", "reason": "Egreso externo"}),
        (
            "post",
            "/inventory/adjustments",
            {**key, "quantity_delta": "1", "reason": "Ajuste externo"},
        ),
        (
            "post",
            f"/inventory/movements/{data['movement']['id']}/reverse",
            {"reason": "Reversión externa"},
        ),
        (
            "post",
            "/inventory/reservations",
            {
                "product_id": data["product"]["id"],
                "warehouse_id": wh["warehouse"],
                "quantity": "1",
                "reference_type": "manual",
                "reference_id": "EXT-1",
            },
        ),
        ("post", f"/inventory/reservations/{data['reservation']['id']}/release", {}),
        ("post", f"/inventory/reservations/{data['reservation']['id']}/consume", {}),
        (
            "post",
            "/inventory/transfers",
            {
                "to_location_id": dst["P02"],
                "lines": [
                    {
                        "product_id": data["product"]["id"],
                        "from_location_id": wh["P01"],
                        "quantity": "1",
                    }
                ],
            },
        ),
        ("post", f"/inventory/transfers/{data['transfer']['id']}/receive", {}),
        ("post", f"/inventory/transfers/{data['transfer']['id']}/cancel", {"reason": "Cancelar"}),
        (
            "post",
            f"/discrepancies/{data['discrepancy']['id']}/resolve",
            {"resolution": "WRITE_OFF", "notes": "Intento externo"},
        ),
        ("get", "/warehouses", None),
        ("get", f"/warehouses/{wh['warehouse']}", None),
        ("get", f"/warehouses/{wh['warehouse']}/locations/tree", None),
        ("get", "/locations", None),
        ("get", f"/locations/{wh['P01']}", None),
        ("post", "/warehouses", {"code": "EXT1", "name": "Externo"}),
        ("patch", f"/warehouses/{wh['warehouse']}", {"name": "Externo"}),
        ("post", f"/warehouses/{wh['warehouse']}/disable", None),
        (
            "post",
            "/locations",
            {"warehouse_id": wh["warehouse"], "code": "ZX", "location_type": "ZONE"},
        ),
        ("patch", f"/locations/{wh['P01']}", {"outbound_blocked": True}),
        ("patch", f"/locations/{wh['P01']}", {"inbound_blocked": True}),
        ("post", f"/locations/{wh['P01']}/disable", None),
        (
            "patch",
            f"/lots/{data['lot']['id']}",
            {"status": "ACTIVE", "status_reason": "Reactivación externa"},
        ),
    ]


def _snapshot(app, client, admin_headers, world):
    return (
        table_counts(app),
        [
            ok(
                client.get(
                    f"{API}/inventory/reservations/{world[c]['reservation']['id']}",
                    headers=admin_headers,
                )
            )["status"]
            for c in ("andina", "plata")
        ],
        [
            ok(
                client.get(
                    f"{API}/inventory/transfers/{world[c]['transfer']['id']}", headers=admin_headers
                )
            )["status"]
            for c in ("andina", "plata")
        ],
        [
            ok(
                client.get(
                    f"{API}/receipt-orders/{world[c]['open_order']['id']}", headers=admin_headers
                )
            )["status"]
            for c in ("andina", "plata")
        ],
        [
            ok(client.get(f"{API}/lots/{world[c]['lot']['id']}", headers=admin_headers))["status"]
            for c in ("andina", "plata")
        ],
        ok(client.get(f"{API}/locations/{world['wh']['P01']}", headers=admin_headers)),
        ok(client.get(f"{API}/warehouses", headers=admin_headers))["total"],
    )


@pytest.mark.parametrize("target", ["andina", "plata"])
def test_customer_user_with_every_permission_cannot_operate(
    app, client, admin_headers, andina_external, world, target
):
    """Own customer (A) and foreign customer (B): always 403 internal_user_required, nothing
    written and nothing revealed."""
    before = _snapshot(app, client, admin_headers, world)
    headers = {**andina_external, "Idempotency-Key": idempotency_key()}
    for method, path, body in _operations(world, world[target]):
        response = getattr(client, method)(f"{API}{path}", json=body, headers=headers)
        if path.startswith("/lots/") and target == "plata":
            # Catalogue records of another customer are invisible (404) before any other rule.
            assert_error(response, 404, "not_found")
            continue
        error = assert_error(response, 403, "internal_user_required")
        assert error["details"] == {}, (path, error)
        assert world["plata"]["product"]["sku"] not in error["message"]
    assert _snapshot(app, client, admin_headers, world) == before


@pytest.mark.parametrize("target", ["andina", "plata"])
def test_customer_user_cannot_upload_evidences(
    app, client, admin_headers, andina_external, world, target
):
    before = table_counts(app)
    response = client.post(
        f"{API}/receipts/{world[target]['receipt']['id']}/evidences",
        data={"file": (io.BytesIO(PNG), "remito.png", "image/png"), "description": "Externa"},
        headers=andina_external,
        content_type="multipart/form-data",
    )
    assert_error(response, 403, "internal_user_required")
    assert table_counts(app) == before


def test_customer_user_still_reads_its_own_data(client, andina_external, world):
    """The internal-only rule does not affect reads: own data visible, foreign data 404."""
    own, other = world["andina"], world["plata"]
    assert ok(client.get(f"{API}/receipts/{own['receipt']['id']}", headers=andina_external))
    listed = ok(client.get(f"{API}/discrepancies", headers=andina_external))["items"]
    assert {d["id"] for d in listed} == {own["discrepancy"]["id"]}
    assert ok(
        client.get(
            f"{API}/inventory/reservations/{own['reservation']['id']}", headers=andina_external
        )
    )
    for path in (
        f"/receipts/{other['receipt']['id']}",
        f"/inventory/reservations/{other['reservation']['id']}",
        f"/inventory/transfers/{other['transfer']['id']}",
        f"/receipt-orders/{other['order']['id']}",
    ):
        assert_error(client.get(f"{API}{path}", headers=andina_external), 404)
