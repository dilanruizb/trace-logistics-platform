"""Etapa 6 — concurrency with real threads and connections (one test client and DB session per
thread): a dispatch is confirmed once, concurrent packing never exceeds what was picked, a READY
shipment goes into one dispatch only, confirm vs cancel, two dispatches of the same order, the
webhook is idempotent under simultaneous deliveries. Never a 500, stock never negative."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from tests.helpers import DEMO_PASSWORD, SUPERVISOR
from tests.inventory_helpers import balances, movements
from tests.orders_helpers import scalar
from tests.shipments_helpers import (
    API,
    WEBHOOK_SECRET,
    add_package,
    confirm_dispatch,
    create_dispatch,
    create_shipment,
    get_order,
    get_shipment,
    make_carrier,
    mark_ready,
    ok,
    post_webhook,
    ready_shipment,
    ship_env,
    tracking,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

WORKERS = 6


def _run_concurrently(fn, n: int = WORKERS) -> list:
    barrier = threading.Barrier(n)

    def _task(i):
        barrier.wait()
        return fn(i)

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(_task, range(n)))


def _token(app, email: str = "admin@trace.local", password: str = DEMO_PASSWORD) -> dict[str, str]:
    response = app.test_client().post(
        f"{API}/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.get_json()
    return {"Authorization": f"Bearer {response.get_json()['access_token']}"}


def _result(response) -> tuple[int, str | None]:
    body = response.get_json()
    error = body.get("error") if isinstance(body, dict) else None
    return response.status_code, (error or {}).get("code")


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data)
    env["admin"] = admin_headers
    env["wid"] = env["wh"]["warehouse"]
    return env


def _no_server_errors(results):
    assert all(status < 500 for status, _ in results), results


def test_simultaneous_confirmations_dispatch_once(app, client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    dispatch = ok(
        create_dispatch(client, admin, env["wid"], env["carrier"]["id"], [shipment["id"]]), 201
    )
    tokens = [_token(app) for _ in range(WORKERS)]

    def confirm(i):
        return app.test_client().post(
            f"{API}/dispatches/{dispatch['id']}/confirm", json={}, headers=tokens[i]
        )

    results = [_result(r) for r in _run_concurrently(confirm)]
    _no_server_errors(results)
    assert sorted(results) == [(200, None)] + [(409, "dispatch_not_open")] * (WORKERS - 1)
    # Exactly one egress.
    assert len(movements(client, admin, movement_type="SHIPMENT_OUT")) == 1
    assert get_order(client, admin, env["order"]["id"])["lines"][0]["shipped_quantity"] == "4.000"
    [balance] = [b for b in balances(client, admin) if b["location_code"].endswith("DESPACHO")]
    assert balance["quantity"] == "6.000" and Decimal(balance["quantity"]) >= 0
    assert get_shipment(client, admin, shipment["id"])["status"] == "DISPATCHED"
    assert (
        scalar(app, "SELECT count(*) FROM shipment_tracking_events WHERE status = 'DISPATCHED'")
        == 1
    )


def test_simultaneous_overpacking_never_exceeds_the_picked_quantity(app, client, env):
    """6 shipments try to pack 4 of the 10 picked units at the same time: at most 2 succeed."""
    admin = env["admin"]
    shipments = [
        ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
        for _ in range(WORKERS)
    ]
    tokens = [_token(app) for _ in range(WORKERS)]

    def pack(i):
        return add_package(app.test_client(), tokens[i], shipments[i]["id"], [(env["line_id"], 4)])

    results = [_result(r) for r in _run_concurrently(pack)]
    _no_server_errors(results)
    assert sorted(results) == [(201, None)] * 2 + [(409, "quantity_exceeds_packable")] * (
        WORKERS - 2
    )
    packed = scalar(app, "SELECT COALESCE(sum(quantity), 0) FROM shipment_items")
    assert packed == Decimal("8")
    assert packed <= Decimal("10")


def test_simultaneous_packing_in_the_same_shipment(app, client, env):
    admin = env["admin"]
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    tokens = [_token(app) for _ in range(WORKERS)]

    def pack(i):
        return add_package(app.test_client(), tokens[i], shipment["id"], [(env["line_id"], 3)])

    results = [_result(r) for r in _run_concurrently(pack)]
    _no_server_errors(results)
    assert sorted(results) == [(201, None)] * 3 + [(409, "quantity_exceeds_packable")] * (
        WORKERS - 3
    )
    assert scalar(app, "SELECT sum(quantity) FROM shipment_items") == Decimal("9")
    assert get_shipment(client, admin, shipment["id"])["packages_count"] == 3


def test_simultaneous_mark_ready_changes_state_once(app, client, env):
    admin = env["admin"]
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    ok(add_package(client, admin, shipment["id"], [(env["line_id"], 4)]), 201)
    tokens = [_token(app) for _ in range(WORKERS)]

    def ready(i):
        return mark_ready(app.test_client(), tokens[i], shipment["id"])

    results = [_result(r) for r in _run_concurrently(ready)]
    _no_server_errors(results)
    assert sorted(results) == [(200, None)] + [(409, "invalid_shipment_transition")] * (WORKERS - 1)
    assert [e["status"] for e in tracking(client, admin, shipment["id"])] == ["PENDING", "READY"]


def test_a_ready_shipment_enters_only_one_dispatch(app, client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    tokens = [_token(app) for _ in range(WORKERS)]

    def attach(i):
        return create_dispatch(
            app.test_client(), tokens[i], env["wid"], env["carrier"]["id"], [shipment["id"]]
        )

    results = [_result(r) for r in _run_concurrently(attach)]
    _no_server_errors(results)
    assert sorted(results) == [(201, None)] + [(409, "shipment_not_dispatchable")] * (WORKERS - 1)
    assert scalar(app, "SELECT count(*) FROM shipments WHERE dispatch_id IS NOT NULL") == 1


def test_confirm_and_cancel_race_has_one_winner(app, client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    dispatch = ok(
        create_dispatch(client, admin, env["wid"], env["carrier"]["id"], [shipment["id"]]), 201
    )
    tokens = [_token(app) for _ in range(2)]

    def act(i):
        client_ = app.test_client()
        if i == 0:
            return client_.post(
                f"{API}/dispatches/{dispatch['id']}/confirm", json={}, headers=tokens[0]
            )
        return client_.post(
            f"{API}/dispatches/{dispatch['id']}/cancel",
            json={"reason": "Carrera"},
            headers=tokens[1],
        )

    results = [_result(r) for r in _run_concurrently(act, 2)]
    _no_server_errors(results)
    assert sorted(code for _, code in results if code) == ["dispatch_not_open"]
    status = ok(client.get(f"{API}/dispatches/{dispatch['id']}", headers=admin))["status"]
    moves = movements(client, admin, movement_type="SHIPMENT_OUT")
    if status == "CONFIRMED":
        assert (
            len(moves) == 1
            and get_shipment(client, admin, shipment["id"])["status"] == "DISPATCHED"
        )
    else:
        assert status == "CANCELLED" and moves == []
        assert get_shipment(client, admin, shipment["id"])["status"] == "READY"


def test_two_dispatches_of_the_same_order_confirmed_together(app, client, env):
    admin = env["admin"]
    a = ready_shipment(client, admin, env["order"], env["carrier"], 5)
    b = ready_shipment(client, admin, env["order"], env["carrier"], 5)
    dispatches = [
        ok(create_dispatch(client, admin, env["wid"], env["carrier"]["id"], [s["id"]]), 201)
        for s in (a, b)
    ]
    tokens = [_token(app) for _ in range(2)]

    def confirm(i):
        return app.test_client().post(
            f"{API}/dispatches/{dispatches[i]['id']}/confirm", json={}, headers=tokens[i]
        )

    results = [_result(r) for r in _run_concurrently(confirm, 2)]
    assert results == [(200, None), (200, None)]
    order = get_order(client, admin, env["order"]["id"])
    assert order["status"] == "SHIPPED" and order["lines"][0]["shipped_quantity"] == "10.000"
    assert len(movements(client, admin, movement_type="SHIPMENT_OUT")) == 2


def test_dispatching_while_packing_other_shipments(app, client, env):
    """Confirming a dispatch while another shipment of the order is being packed: no deadlock,
    the packed quantity of the open shipment stays within what is left."""
    admin = env["admin"]
    a = ready_shipment(client, admin, env["order"], env["carrier"], 5)
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["carrier"]["id"], [a["id"]]), 201)
    other = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    tokens = [_token(app) for _ in range(2)]

    def act(i):
        client_ = app.test_client()
        if i == 0:
            return client_.post(
                f"{API}/dispatches/{dispatch['id']}/confirm", json={}, headers=tokens[0]
            )
        return add_package(client_, tokens[1], other["id"], [(env["line_id"], 5)])

    results = [_result(r) for r in _run_concurrently(act, 2)]
    assert results == [(200, None), (201, None)]
    assert get_order(client, admin, env["order"]["id"])["lines"][0]["shipped_quantity"] == "5.000"


def test_concurrent_shipment_creation_numbers_are_unique(app, client, env):
    admin = env["admin"]
    tokens = [_token(app) for _ in range(WORKERS)]
    carrier = env["carrier"]

    def create(i):
        return create_shipment(app.test_client(), tokens[i], env["order"]["id"], carrier)

    responses = _run_concurrently(create)
    assert [r.status_code for r in responses] == [201] * WORKERS
    shipments = [r.get_json() for r in responses]
    assert len({s["number"] for s in shipments}) == WORKERS
    assert len({s["tracking_code"] for s in shipments}) == WORKERS
    assert (
        ok(client.get(f"{API}/shipments", query_string={"page_size": 100}, headers=admin))["total"]
        == WORKERS
    )


def test_simultaneous_identical_webhooks_apply_once(app, client, env, admin_headers):
    app.config["CARRIER_WEBHOOK_SECRETS"] = {"APICO": WEBHOOK_SECRET}
    carrier = make_carrier(client, admin_headers, "APICO", integration_type="API")
    shipment = ready_shipment(client, admin_headers, env["order"], carrier, 4)
    dispatch = ok(
        create_dispatch(client, admin_headers, env["wid"], carrier["id"], [shipment["id"]]), 201
    )
    ok(confirm_dispatch(client, admin_headers, dispatch["id"]))
    dispatched_at = datetime.fromisoformat(
        get_shipment(client, admin_headers, shipment["id"])["dispatched_at"]
    )

    payload = {
        "events": [
            {
                "event_id": "RACE-1",
                "tracking_code": shipment["tracking_code"],
                "status": "IN_TRANSIT",
                "occurred_at": (dispatched_at + timedelta(milliseconds=10)).isoformat(),
            }
        ]
    }

    def push(_):
        return post_webhook(app.test_client(), "APICO", payload)

    results = [_result(r) for r in _run_concurrently(push)]
    assert results == [(200, None)] * WORKERS
    external = [
        e for e in tracking(client, admin_headers, shipment["id"]) if e["source"] == "CARRIER_API"
    ]
    assert len(external) == 1
    assert get_shipment(client, admin_headers, shipment["id"])["status"] == "IN_TRANSIT"
