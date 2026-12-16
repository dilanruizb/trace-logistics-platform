"""Decisión 6 (2026-12-16) — receipts require an ``Idempotency-Key``: validation of the header,
replay of the same request, conflicts, per-customer scope and concurrency."""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal

import pytest

from app.core.errors import AppError
from app.modules.receipts.services import receipt_request_hash, validate_idempotency_key
from tests.helpers import ADMIN, DEMO_PASSWORD, assert_error, mongo_events
from tests.inventory_helpers import (
    API,
    balances,
    create_order,
    create_product,
    discrepancies,
    idempotency_key,
    movements,
    ok,
    receive,
    setup_warehouse,
    table_counts,
)

WORKERS = 6


# =========================================================================== unit (pure logic)
@pytest.mark.parametrize("raw", [None, "", "   "])
def test_unit_missing_key_is_428(raw):
    with pytest.raises(AppError) as info:
        validate_idempotency_key(raw)
    assert info.value.status_code == 428
    assert info.value.code == "idempotency_key_required"
    assert info.value.details == {"header": "Idempotency-Key"}


@pytest.mark.parametrize(
    "raw",
    [
        "short7c",  # 7 characters
        "a" * 65,
        "con espacio-123",
        "punto.no.vale",
        "acentuadó-123",
        "barra/1234567",
        " qa-12345678",  # surrounding whitespace is not trimmed
        "qa-12345678\n",
    ],
)
def test_unit_malformed_key_is_422(raw):
    with pytest.raises(AppError) as info:
        validate_idempotency_key(raw)
    assert info.value.status_code == 422
    assert info.value.code == "invalid_idempotency_key"


@pytest.mark.parametrize("raw", ["abcdefgh", "A" * 64, "qa_KEY-0123", str(uuid.uuid4())])
def test_unit_valid_keys_are_returned_unchanged(raw):
    assert validate_idempotency_key(raw) == raw


def test_unit_request_hash_is_stable_and_normalized():
    order_id = uuid.uuid4()
    location = uuid.uuid4()
    body = {
        "location_id": location,
        "lines": [{"order_line_id": uuid.uuid4(), "quantity": Decimal("5.000")}],
        "notes": "Remito 1",
    }
    reordered = {"notes": "Remito 1", "lines": body["lines"], "location_id": location}
    digest = receipt_request_hash(order_id, body)
    assert len(digest) == 64 and int(digest, 16) >= 0  # SHA-256 hex
    assert receipt_request_hash(order_id, body) == digest
    assert receipt_request_hash(order_id, reordered) == digest  # key order does not matter
    # Another order, another body or another line order -> another hash.
    assert receipt_request_hash(uuid.uuid4(), body) != digest
    assert receipt_request_hash(order_id, {**body, "notes": "Remito 2"}) != digest
    other_qty = {**body, "lines": [{**body["lines"][0], "quantity": Decimal("4.000")}]}
    assert receipt_request_hash(order_id, other_qty) != digest
    two_lines = [{"product_id": "a", "quantity": "1"}, {"product_id": "b", "quantity": "1"}]
    assert receipt_request_hash(order_id, {"lines": two_lines}) != receipt_request_hash(
        order_id, {"lines": list(reversed(two_lines))}
    )


def test_unit_request_hash_serializes_dates_uuids_and_decimals():
    order_id = uuid.uuid4()
    body = {"lines": [{"expires_on": date(2027, 1, 31), "quantity": Decimal("1.500")}]}
    assert receipt_request_hash(order_id, body) == receipt_request_hash(
        order_id, {"lines": [{"expires_on": date(2027, 1, 31), "quantity": Decimal("1.500")}]}
    )


# =========================================================================== API
@pytest.fixture
def env(client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, demo_data["andina"], sku="IDEM-A")
    order = create_order(
        client, admin_headers, demo_data["andina"], wh["warehouse"], [(product["id"], 10)]
    )
    return {
        "wh": wh,
        "product": product,
        "order": order,
        "andina": demo_data["andina"],
        "plata": demo_data["plata"],
    }


def _line(env, quantity="6", **extra):
    return {"order_line_id": env["order"]["lines"][0]["id"], "quantity": quantity, **extra}


pytestmark_api = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytestmark_api
def test_missing_header_is_428_and_writes_nothing(app, client, admin_headers, env):
    before = table_counts(app)
    response = receive(
        client, admin_headers, env["order"]["id"], env["wh"]["P01"], [_line(env)], key=None
    )
    error = assert_error(response, 428, "idempotency_key_required")
    assert error["details"] == {"header": "Idempotency-Key"}
    assert table_counts(app) == before
    order = ok(client.get(f"{API}/receipt-orders/{env['order']['id']}", headers=admin_headers))
    assert order["status"] == "OPEN" and order["receipts_count"] == 0


@pytestmark_api
@pytest.mark.parametrize("key", ["corta", "x" * 65, "con espacios 123", "simbolo$$$$$"])
def test_malformed_header_is_422(app, client, admin_headers, env, key):
    before = table_counts(app)
    response = receive(
        client, admin_headers, env["order"]["id"], env["wh"]["P01"], [_line(env)], key=key
    )
    assert_error(response, 422, "invalid_idempotency_key")
    assert table_counts(app) == before


@pytestmark_api
@pytest.mark.parametrize("key", ["abcdefgh", "Z" * 64])
def test_boundary_keys_are_accepted(client, admin_headers, env, key):
    response = receive(
        client, admin_headers, env["order"]["id"], env["wh"]["P01"], [_line(env)], key=key
    )
    ok(response, 201)
    assert "Idempotent-Replayed" not in response.headers


@pytestmark_api
def test_replay_returns_original_without_new_effects(app, client, admin_headers, env):
    key = idempotency_key()
    # 12 good units on 10 expected: 10 AVAILABLE + 2 INSPECTION (OVERAGE discrepancy).
    lines = [_line(env, "12")]
    first = receive(
        client,
        admin_headers,
        env["order"]["id"],
        env["wh"]["P01"],
        lines,
        key=key,
        notes="Remito 77",
    )
    created = ok(first, 201)
    assert "Idempotent-Replayed" not in first.headers
    before = table_counts(app)
    movements_before = movements(client, admin_headers)
    discrepancies_before = discrepancies(client, admin_headers)
    balances_before = balances(client, admin_headers)

    # Same request again (the order is RECEIVED now: the replay still answers 200).
    again = receive(
        client,
        admin_headers,
        env["order"]["id"],
        env["wh"]["P01"],
        lines,
        key=key,
        notes="Remito 77",
    )
    replayed = ok(again, 200)
    assert again.headers.get("Idempotent-Replayed") == "true"
    assert replayed["id"] == created["id"] and replayed["number"] == created["number"]
    assert replayed["lines"] == created["lines"]
    assert table_counts(app) == before
    assert movements(client, admin_headers) == movements_before
    assert discrepancies(client, admin_headers) == discrepancies_before
    assert balances(client, admin_headers) == balances_before
    # Only the original registration is audited.
    assert len(mongo_events("receipt.registered")) == 1
    assert mongo_events("receipt.registered")[0]["payload"]["idempotency_key"] == key


@pytestmark_api
def test_replay_normalizes_equivalent_quantities(client, admin_headers, env):
    """The hash is over the validated body: "6" and "6.000" (and an explicit zero damaged
    quantity) are the same request."""
    key = idempotency_key()
    created = ok(
        receive(
            client, admin_headers, env["order"]["id"], env["wh"]["P01"], [_line(env, "6")], key=key
        ),
        201,
    )
    same = receive(
        client,
        admin_headers,
        env["order"]["id"],
        env["wh"]["P01"],
        [_line(env, "6.000", damaged_quantity="0")],
        key=key,
    )
    assert ok(same, 200)["id"] == created["id"]
    assert same.headers.get("Idempotent-Replayed") == "true"


@pytestmark_api
def test_same_key_other_body_is_409(app, client, admin_headers, env):
    key = idempotency_key()
    ok(
        receive(
            client, admin_headers, env["order"]["id"], env["wh"]["P01"], [_line(env, "4")], key=key
        ),
        201,
    )
    before = table_counts(app)
    for lines, location, extra in (
        ([_line(env, "5")], env["wh"]["P01"], {}),  # another quantity
        ([_line(env, "4")], env["wh"]["P02"], {}),  # another location
        ([_line(env, "4")], env["wh"]["P01"], {"notes": "Otra nota"}),
    ):
        response = receive(
            client, admin_headers, env["order"]["id"], location, lines, key=key, **extra
        )
        error = assert_error(response, 409, "idempotency_key_conflict")
        assert error["details"] == {"header": "Idempotency-Key"}
    assert table_counts(app) == before
    order = ok(client.get(f"{API}/receipt-orders/{env['order']['id']}", headers=admin_headers))
    assert order["receipts_count"] == 1 and order["lines"][0]["accepted_quantity"] == "4.000"


@pytestmark_api
def test_same_key_other_order_is_409(app, client, admin_headers, env):
    key = idempotency_key()
    other = create_order(
        client, admin_headers, env["andina"], env["wh"]["warehouse"], [(env["product"]["id"], 10)]
    )
    body = {"product_id": env["product"]["id"], "quantity": "3"}
    ok(receive(client, admin_headers, env["order"]["id"], env["wh"]["P01"], [body], key=key), 201)
    before = table_counts(app)
    response = receive(client, admin_headers, other["id"], env["wh"]["P01"], [body], key=key)
    assert_error(response, 409, "idempotency_key_conflict")
    assert table_counts(app) == before
    untouched = ok(client.get(f"{API}/receipt-orders/{other['id']}", headers=admin_headers))
    assert untouched["status"] == "OPEN" and untouched["receipts_count"] == 0


@pytestmark_api
def test_failed_request_does_not_consume_the_key(client, admin_headers, env):
    """A rejected receipt (422 location_not_storable) leaves nothing: the same key can be used
    with a corrected request."""
    key = idempotency_key()
    assert_error(
        receive(
            client, admin_headers, env["order"]["id"], env["wh"]["level"], [_line(env)], key=key
        ),
        422,
        "location_not_storable",
    )
    ok(
        receive(client, admin_headers, env["order"]["id"], env["wh"]["P01"], [_line(env)], key=key),
        201,
    )


@pytestmark_api
def test_key_is_scoped_per_customer(app, client, admin_headers, env):
    """The same key in another customer is a different receipt (201) and the answer never shows
    data of the first customer."""
    key = idempotency_key()
    andina_receipt = ok(
        receive(client, admin_headers, env["order"]["id"], env["wh"]["P01"], [_line(env)], key=key),
        201,
    )
    plata_product = create_product(client, admin_headers, env["plata"], sku="IDEM-P")
    plata_order = create_order(
        client, admin_headers, env["plata"], env["wh"]["warehouse"], [(plata_product["id"], 10)]
    )
    response = receive(
        client,
        admin_headers,
        plata_order["id"],
        env["wh"]["P01"],
        [{"order_line_id": plata_order["lines"][0]["id"], "quantity": "6"}],
        key=key,
    )
    plata_receipt = ok(response, 201)
    assert "Idempotent-Replayed" not in response.headers
    assert plata_receipt["id"] != andina_receipt["id"]
    assert plata_receipt["customer_id"] == str(env["plata"])
    assert plata_receipt["receipt_order_id"] == plata_order["id"]
    assert {line["product_id"] for line in plata_receipt["lines"]} == {plata_product["id"]}
    assert table_counts(app)["receipts"] == 2


@pytestmark_api
def test_other_customer_scope_cannot_replay_a_foreign_receipt(
    client, admin_headers, make_user, env
):
    """An internal operator scoped to Plata reusing Andina's key on Andina's order gets 404 (the
    order is invisible), never the Andina receipt."""
    key = idempotency_key()
    ok(
        receive(client, admin_headers, env["order"]["id"], env["wh"]["P01"], [_line(env)], key=key),
        201,
    )
    _, plata_operator = make_user(
        "recepcion.plata@trace.test",
        ["receipts.create", "receipts.read", "products.read", "warehouses.read"],
        role_scope=env["plata"],
    )
    response = receive(
        client, plata_operator, env["order"]["id"], env["wh"]["P01"], [_line(env)], key=key
    )
    error = assert_error(response, 404)
    assert env["order"]["number"] not in str(error)
    assert "Idempotent-Replayed" not in response.headers


# =========================================================================== concurrency
def _run_concurrently(fn, n: int = WORKERS) -> list:
    barrier = threading.Barrier(n)

    def _task(i):
        barrier.wait()
        return fn(i)

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(_task, range(n)))


def _token(app) -> dict[str, str]:
    response = app.test_client().post(
        f"{API}/auth/login", json={"email": ADMIN, "password": DEMO_PASSWORD}
    )
    return {"Authorization": f"Bearer {response.get_json()['access_token']}"}


@pytestmark_api
def test_concurrent_same_key_same_order_creates_one_receipt(app, client, admin_headers, env):
    key = idempotency_key()
    headers = _token(app)

    def _post(_):
        response = receive(
            app.test_client(),
            headers,
            env["order"]["id"],
            env["wh"]["P01"],
            [_line(env, "12")],
            key=key,
        )
        body = response.get_json()
        return response.status_code, response.headers.get("Idempotent-Replayed"), body.get("id")

    results = _run_concurrently(_post)
    statuses = sorted(status for status, _, _ in results)
    assert statuses == [200] * (WORKERS - 1) + [201], results
    assert {replayed for status, replayed, _ in results if status == 200} == {"true"}
    assert len({receipt_id for _, _, receipt_id in results}) == 1, results
    counts = table_counts(app)
    assert counts["receipts"] == 1
    assert counts["receipt_discrepancies"] == 1  # the OVERAGE of the single receipt
    assert counts["inventory_movements"] == 2  # AVAILABLE + INSPECTION
    order = ok(client.get(f"{API}/receipt-orders/{env['order']['id']}", headers=admin_headers))
    assert order["lines"][0]["accepted_quantity"] == "10.000"
    assert order["lines"][0]["overage_quantity"] == "2.000"


@pytestmark_api
def test_concurrent_same_key_different_orders_creates_one(app, client, admin_headers, env):
    key = idempotency_key()
    orders = [
        create_order(
            client,
            admin_headers,
            env["andina"],
            env["wh"]["warehouse"],
            [(env["product"]["id"], 5)],
        )
        for _ in range(WORKERS)
    ]
    headers = _token(app)

    def _post(i):
        response = receive(
            app.test_client(),
            headers,
            orders[i]["id"],
            env["wh"]["P01"],
            [{"order_line_id": orders[i]["lines"][0]["id"], "quantity": "5"}],
            key=key,
        )
        body = response.get_json()
        error = body.get("error") if isinstance(body, dict) else None
        return response.status_code, (error or {}).get("code")

    results = _run_concurrently(_post)
    assert [status for status, _ in results].count(201) == 1, results
    assert {code for status, code in results if status != 201} == {"idempotency_key_conflict"}, (
        results
    )
    counts = table_counts(app)
    assert counts["receipts"] == 1 and counts["inventory_movements"] == 1
    statuses = [
        ok(client.get(f"{API}/receipt-orders/{order['id']}", headers=admin_headers))
        for order in orders
    ]
    assert sorted(o["status"] for o in statuses) == ["OPEN"] * (WORKERS - 1) + ["RECEIVED"]
    assert sum(o["receipts_count"] for o in statuses) == 1
    [row] = balances(client, admin_headers, product_id=env["product"]["id"])
    assert row["quantity"] == "5.000"
