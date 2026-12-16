"""Etapa 4 — multi-customer isolation of receipts and inventory, customer users are read-only,
and products with operations cannot change owner."""

from __future__ import annotations

import io

import pytest

from tests.helpers import ANDINA_USER, OPERATOR, PLATA_USER, assert_error
from tests.inventory_helpers import (
    API,
    create_order,
    create_product,
    idempotency_key,
    movements,
    ok,
    receive,
    setup_warehouse,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _with_key(headers: dict) -> dict:
    """Headers plus a valid Idempotency-Key (only the receipt registration reads it): the
    rejection must come from the user type, not from a missing header."""
    return {**headers, "Idempotency-Key": idempotency_key()}


def _customer_data(client, headers, customer_id, wh, dst, sku: str) -> dict:
    """Order + receipt (with OVERAGE discrepancy) + evidence + reservation + transfer."""
    product = create_product(client, headers, customer_id, sku=sku)
    order = create_order(client, headers, customer_id, wh["warehouse"], [(product["id"], 6)])
    receipt = ok(
        receive(
            client,
            headers,
            order["id"],
            wh["P01"] if sku.startswith("A") else wh["P02"],
            [{"product_id": product["id"], "quantity": "8"}],
        ),
        201,
    )
    evidence = ok(
        client.post(
            f"{API}/receipts/{receipt['id']}/evidences",
            data={"file": (io.BytesIO(PNG), "remito.png", "image/png")},
            headers=headers,
            content_type="multipart/form-data",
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
                "to_location_id": dst["receiving"],
                "lines": [
                    {
                        "product_id": product["id"],
                        "from_location_id": receipt["location_id"],
                        "quantity": "1",
                    }
                ],
            },
            headers=headers,
        ),
        201,
    )
    [movement] = movements(client, headers, product_id=product["id"], movement_type="TRANSFER_OUT")
    return {
        "product": product,
        "order": order,
        "receipt": receipt,
        "evidence": evidence,
        "discrepancy": receipt["discrepancies"][0],
        "reservation": reservation,
        "transfer": transfer,
        "movement": movement,
        "location": receipt["location_id"],
    }


@pytest.fixture
def world(client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers)
    dst = setup_warehouse(client, admin_headers, "DEP2")
    return {
        "wh": wh,
        "dst": dst,
        "andina_id": str(demo_data["andina"]),
        "plata_id": str(demo_data["plata"]),
        "andina": _customer_data(client, admin_headers, demo_data["andina"], wh, dst, "A-1"),
        "plata": _customer_data(client, admin_headers, demo_data["plata"], wh, dst, "B-1"),
    }


LISTS = (
    "/inventory/balances",
    "/inventory/summary",
    "/inventory/movements",
    "/inventory/transfers",
    "/inventory/reservations",
    "/receipt-orders",
    "/receipts",
    "/discrepancies",
)


def _details(data: dict) -> list[str]:
    return [
        f"/receipt-orders/{data['order']['id']}",
        f"/receipts/{data['receipt']['id']}",
        f"/receipts/{data['receipt']['id']}/evidences/{data['evidence']['id']}/download",
        f"/inventory/movements/{data['movement']['id']}",
        f"/inventory/transfers/{data['transfer']['id']}",
        f"/inventory/reservations/{data['reservation']['id']}",
    ]


@pytest.mark.parametrize(
    ("email", "own", "other"), [(ANDINA_USER, "andina", "plata"), (PLATA_USER, "plata", "andina")]
)
def test_customer_user_sees_only_its_data(client, auth_headers, world, email, own, other):
    headers = auth_headers(email)
    own_id, other_id = world[f"{own}_id"], world[f"{other}_id"]
    for path in LISTS:
        page = ok(client.get(f"{API}{path}", query_string={"page_size": 100}, headers=headers))
        assert page["total"] > 0, path
        assert {item["customer_id"] for item in page["items"]} == {own_id}, path
        # Filtering by the other customer is a scope violation; by its own customer is fine.
        assert_error(
            client.get(f"{API}{path}", query_string={"customer_id": other_id}, headers=headers),
            403,
            "customer_scope_violation",
        )
        ok(client.get(f"{API}{path}", query_string={"customer_id": own_id}, headers=headers))
    for path in _details(world[other]):
        assert_error(client.get(f"{API}{path}", headers=headers), 404, "not_found")
    for path in _details(world[own]):
        assert client.get(f"{API}{path}", headers=headers).status_code == 200, path


def test_other_customer_ids_in_filters_do_not_leak(client, auth_headers, world):
    """Filtering by ids of the other customer (product, location, order) returns nothing."""
    headers = auth_headers(ANDINA_USER)
    plata = world["plata"]
    for path, params in (
        ("/inventory/balances", {"product_id": plata["product"]["id"]}),
        ("/inventory/movements", {"product_id": plata["product"]["id"]}),
        ("/inventory/movements", {"reference_id": plata["receipt"]["id"]}),
        ("/discrepancies", {"receipt_order_id": plata["order"]["id"]}),
        ("/receipts", {"receipt_order_id": plata["order"]["id"]}),
        ("/inventory/balances", {"location_id": plata["location"]}),
    ):
        page = ok(client.get(f"{API}{path}", query_string=params, headers=headers))
        assert page["items"] == [], (path, params)


def test_scoped_internal_operator_is_isolated(client, auth_headers, world):
    """operador@ (WAREHOUSE_OPERATOR scoped to Andina) cannot read or touch Plata's data."""
    headers = auth_headers(OPERATOR)
    for path in LISTS:
        page = ok(client.get(f"{API}{path}", query_string={"page_size": 100}, headers=headers))
        assert {item["customer_id"] for item in page["items"]} <= {world["andina_id"]}, path
    for path in _details(world["plata"]):
        assert_error(client.get(f"{API}{path}", headers=headers), 404)
    plata = world["plata"]
    assert_error(
        client.post(
            f"{API}/inventory/movements/{plata['movement']['id']}/reverse",
            json={"reason": "Intento"},
            headers=headers,
        ),
        404,
    )
    assert_error(
        client.post(
            f"{API}/inventory/transfers/{plata['transfer']['id']}/receive",
            json={},
            headers=headers,
        ),
        404,
    )


def _operations(world, data) -> list[tuple[str, dict]]:
    wh = world["wh"]
    key = {"product_id": data["product"]["id"], "location_id": data["location"]}
    return [
        ("/inventory/relocations", {**key, "to_location_id": wh["P03"], "quantity": "1"}),
        (
            "/inventory/status-changes",
            {
                **key,
                "quantity": "1",
                "from_status": "AVAILABLE",
                "to_status": "BLOCKED",
                "reason": "x",
            },
        ),
        ("/inventory/issues", {**key, "quantity": "1", "reason": "Egreso"}),
        ("/inventory/adjustments", {**key, "quantity_delta": "1", "reason": "Ajuste externo"}),
        (
            "/inventory/transfers",
            {
                "to_location_id": world["dst"]["P01"],
                "lines": [
                    {
                        "product_id": data["product"]["id"],
                        "from_location_id": data["location"],
                        "quantity": "1",
                    }
                ],
            },
        ),
        (f"/inventory/transfers/{data['transfer']['id']}/receive", {}),
        (f"/inventory/transfers/{data['transfer']['id']}/cancel", {"reason": "x"}),
        (
            "/inventory/reservations",
            {
                "product_id": data["product"]["id"],
                "warehouse_id": wh["warehouse"],
                "quantity": "1",
                "reference_type": "manual",
                "reference_id": "EXT-1",
            },
        ),
        (f"/inventory/reservations/{data['reservation']['id']}/release", {}),
        (f"/inventory/reservations/{data['reservation']['id']}/consume", {}),
        (f"/inventory/movements/{data['movement']['id']}/reverse", {"reason": "x"}),
        (
            f"/discrepancies/{data['discrepancy']['id']}/resolve",
            {"resolution": "WRITE_OFF", "notes": "Intento externo"},
        ),
        (
            f"/receipt-orders/{data['order']['id']}/receipts",
            {
                "location_id": data["location"],
                "lines": [{"product_id": data["product"]["id"], "quantity": "1"}],
            },
        ),
        (f"/receipt-orders/{data['order']['id']}/close", {"reason": "Cierre externo"}),
    ]


@pytest.mark.parametrize("email", [ANDINA_USER, PLATA_USER])
def test_customer_users_cannot_operate(client, auth_headers, world, email):
    headers = auth_headers(email)
    before = ok(client.get(f"{API}/inventory/movements", headers=auth_headers(ANDINA_USER)))[
        "total"
    ]
    for path, body in _operations(world, world["andina"]):
        response = client.post(f"{API}{path}", json=body, headers=_with_key(headers))
        error = assert_error(response, 403)
        assert error["code"] in {"forbidden", "internal_user_required"}, (path, error)
    after = ok(client.get(f"{API}/inventory/movements", headers=auth_headers(ANDINA_USER)))["total"]
    assert after == before


def test_customer_user_with_operation_permissions_still_cannot_operate(
    client, make_user, world, demo_data
):
    """Backend rule, not just a missing permission: an external user holding every inventory
    permission (scoped to its own customer) is rejected with 403 on every operation."""
    _, headers = make_user(
        "superexterno@andina.test",
        [
            "inventory.read",
            "inventory.move",
            "inventory.adjust",
            "inventory.reserve",
            "receipts.read",
            "receipts.create",
            "discrepancies.resolve",
        ],
        customer_id=demo_data["andina"],
        role_scope=demo_data["andina"],
    )
    # Includes registering receipts and closing orders: internal users only as well.
    for path, body in _operations(world, world["andina"]):
        response = client.post(f"{API}{path}", json=body, headers=_with_key(headers))
        assert_error(response, 403, "internal_user_required")
    # Its reads remain limited to Andina.
    page = ok(client.get(f"{API}/inventory/balances", headers=headers))
    assert {item["customer_id"] for item in page["items"]} == {world["andina_id"]}


def test_internal_user_cannot_mix_customers(client, admin_headers, world):
    """A product of Plata in an operation for Andina is rejected (422) and nothing moves."""
    plata = world["plata"]
    response = client.post(
        f"{API}/inventory/issues",
        json={
            "customer_id": world["andina_id"],
            "product_id": plata["product"]["id"],
            "location_id": plata["location"],
            "quantity": "1",
            "reason": "Mezcla de clientes",
        },
        headers=admin_headers,
    )
    assert_error(response, 422)
    order = create_order(
        client,
        admin_headers,
        world["andina_id"],
        world["wh"]["warehouse"],
        [(world["andina"]["product"]["id"], 1)],
    )
    response = receive(
        client,
        admin_headers,
        order["id"],
        world["wh"]["P03"],
        [{"product_id": plata["product"]["id"], "quantity": "1"}],
    )
    assert_error(response, 422)
    assert (
        ok(client.get(f"{API}/receipt-orders/{order['id']}", headers=admin_headers))[
            "receipts_count"
        ]
        == 0
    )


# --------------------------------------------------------------------------- product ownership
def test_transfer_owner_blocked_by_operations(client, admin_headers, world, demo_data):
    product = world["andina"]["product"]
    url = f"{API}/products/{product['id']}/transfer-owner"
    body = {"target_customer_id": world["plata_id"], "reason": "Cambio de titularidad"}
    assert_error(client.post(url, json=body, headers=admin_headers), 409, "product_has_operations")

    # Only an open receipt order line (no stock) is already an operation.
    fresh = create_product(client, admin_headers, demo_data["andina"], sku="SOLO-ORDEN")
    create_order(
        client, admin_headers, demo_data["andina"], world["wh"]["warehouse"], [(fresh["id"], 1)]
    )
    assert_error(
        client.post(
            f"{API}/products/{fresh['id']}/transfer-owner", json=body, headers=admin_headers
        ),
        409,
        "product_has_operations",
    )
    # Without operations the controlled procedure still works.
    free = create_product(client, admin_headers, demo_data["andina"], sku="LIBRE")
    moved = ok(
        client.post(f"{API}/products/{free['id']}/transfer-owner", json=body, headers=admin_headers)
    )
    assert moved["customer_id"] == world["plata_id"]


def test_tracking_type_locked_once_product_has_stock(client, admin_headers, world):
    product = world["andina"]["product"]
    response = client.patch(
        f"{API}/products/{product['id']}", json={"tracking_type": "LOT"}, headers=admin_headers
    )
    assert_error(response, 409)
