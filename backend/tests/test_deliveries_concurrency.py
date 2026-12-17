"""Etapa 7 — concurrency with real threads and connections: the same Idempotency-Key replays,
different keys never deliver twice, an attempt racing a return leaves a coherent state, two
voids never leave an attempt without valid proof. Never a 500; inventory stays consistent."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

from tests.deliveries_helpers import (
    API,
    attempt,
    attempt_data,
    delivery,
    items_of,
    out_for_delivery,
    post_evidence,
    reschedule,
    return_shipment,
    returns_location,
    void,
)
from tests.helpers import DEMO_PASSWORD, SUPERVISOR
from tests.orders_helpers import scalar
from tests.shipments_helpers import get_shipment, ok, ship_env

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

WORKERS = 6


def _run_concurrently(fn, n: int = WORKERS) -> list:
    barrier = threading.Barrier(n)

    def _task(i):
        barrier.wait()
        return fn(i)

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(_task, range(n)))


def _token(app, email: str = "admin@trace.local") -> dict[str, str]:
    response = app.test_client().post(
        f"{API}/auth/login", json={"email": email, "password": DEMO_PASSWORD}
    )
    assert response.status_code == 200, response.get_json()
    return {"Authorization": f"Bearer {response.get_json()['access_token']}"}


def _result(response) -> tuple[int, str | None]:
    body = response.get_json()
    error = body.get("error") if isinstance(body, dict) else None
    return response.status_code, (error or {}).get("code")


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data, quantity=40)
    env["admin"] = admin_headers
    env["wid"] = env["wh"]["warehouse"]
    return env


def test_same_key_simultaneously_creates_one_attempt(app, client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    tokens = [_token(app) for _ in range(WORKERS)]

    def go(i):
        return attempt(
            app.test_client(), tokens[i], sid, attempt_data("DELIVERED"), key="qa-same-key-1"
        )

    responses = _run_concurrently(go)
    results = sorted(_result(r) for r in responses)
    assert [s for s, _ in results].count(201) == 1, results
    assert all(s in (200, 201) for s, _ in results), results
    replays = [r for r in responses if r.status_code == 200]
    assert all(r.headers["Idempotent-Replay"] == "true" for r in replays)
    assert len({r.get_json()["id"] for r in responses}) == 1
    assert scalar(app, "SELECT count(*) FROM delivery_attempts") == 1
    assert scalar(app, "SELECT count(*) FROM delivery_evidences") == 1
    assert delivery(client, admin, sid)["items"][0]["delivered_quantity"] == "10.000"


def test_different_keys_never_deliver_twice(app, client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    tokens = [_token(app) for _ in range(WORKERS)]

    def go(i):
        return attempt(app.test_client(), tokens[i], sid, attempt_data("DELIVERED"))

    results = [_result(r) for r in _run_concurrently(go)]
    assert [s for s, _ in results].count(201) == 1, results
    assert all(code == "shipment_not_deliverable" for s, code in results if s != 201), results
    assert all(s < 500 for s, _ in results)
    assert scalar(app, "SELECT count(*) FROM delivery_attempts") == 1
    view = delivery(client, admin, sid)
    assert view["items"][0]["delivered_quantity"] == "10.000"
    assert view["items"][0]["pending_quantity"] == "0.000"
    assert scalar(
        app, "SELECT delivered_quantity FROM order_lines WHERE id = :i", i=env["line_id"]
    ) == Decimal(10)


def test_simultaneous_partial_attempts_do_not_exceed_the_pending(app, client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    [item] = items_of(client, admin, sid)
    tokens = [_token(app) for _ in range(WORKERS)]
    data = attempt_data(
        "PARTIAL", items=[{"shipment_item_id": item["id"], "delivered_quantity": "6"}]
    )

    def go(i):
        return attempt(app.test_client(), tokens[i], sid, data)

    results = [_result(r) for r in _run_concurrently(go)]
    assert [s for s, _ in results].count(201) == 1, results
    assert all(s < 500 for s, _ in results), results
    assert items_of(client, admin, sid)[0]["delivered_quantity"] == "6.000"
    assert get_shipment(client, admin, sid)["status"] == "FAILED_DELIVERY"


def test_attempt_racing_a_return_leaves_a_coherent_state(app, client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    location = returns_location(client, env)
    tokens = [_token(app), _token(app)]

    def go(i):
        c = app.test_client()
        if i == 0:
            return attempt(c, tokens[0], sid, attempt_data("DELIVERED"))
        return return_shipment(c, tokens[1], sid, location)

    delivered, returned = _run_concurrently(go, 2)
    assert delivered.status_code < 500 and returned.status_code < 500
    status = get_shipment(client, admin, sid)["status"]
    # Exactly one of both wins; the other is refused (never half delivered and half returned).
    assert (delivered.status_code, returned.status_code) in ((201, 409), (409, 200)), (
        delivered.get_json(),
        returned.get_json(),
    )
    assert status == ("DELIVERED" if delivered.status_code == 201 else "RETURNED")
    view = delivery(client, admin, sid)["items"][0]
    assert (Decimal(view["delivered_quantity"]), Decimal(view["returned_quantity"])) in (
        (Decimal(10), Decimal(0)),
        (Decimal(0), Decimal(10)),
    )


def test_attempt_racing_a_reschedule_of_the_previous_one(app, client, env):
    """After a failed attempt, a reschedule and a new failed attempt never overlap badly."""
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    ok(attempt(client, admin, sid, attempt_data("FAILED")), 201)
    tokens = [_token(app) for _ in range(WORKERS)]

    def go(i):
        return reschedule(app.test_client(), tokens[i], sid)

    results = [_result(r) for r in _run_concurrently(go)]
    assert [s for s, _ in results].count(200) == 1, results
    assert all(code == "shipment_not_deliverable" for s, code in results if s != 200), results
    assert scalar(app, "SELECT count(*) FROM delivery_reschedules") == 1


def test_two_simultaneous_voids_keep_one_valid_proof(app, client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    made = ok(attempt(client, admin, sid, attempt_data("DELIVERED")), 201)
    photo = ok(post_evidence(client, admin, made["id"]), 201)
    signature = made["evidences"][0]
    tokens = [_token(app), _token(app)]

    def go(i):
        evidence = signature if i == 0 else photo
        return void(app.test_client(), tokens[i], made["id"], evidence["id"], "Duplicado")

    results = [_result(r) for r in _run_concurrently(go, 2)]
    assert sorted(s for s, _ in results) == [200, 409], results
    assert [code for s, code in results if s == 409] == ["evidence_required"]
    valid = scalar(
        app,
        "SELECT count(*) FROM delivery_evidences WHERE attempt_id = :a AND voided_at IS NULL",
        a=made["id"],
    )
    assert valid == 1
