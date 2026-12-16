"""Etapa 5 — concurrency with real threads and connections (one test client and DB session per
thread): a request is converted once, orders never over-allocate stock, a picking line is
confirmed once, concurrent allocations / picking creations never duplicate. Never a 500."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

from tests.helpers import DEMO_PASSWORD, SUPERVISOR, TEST_PASSWORD
from tests.orders_helpers import (
    API,
    approved_order,
    create_policy,
    create_product,
    create_request,
    ok,
    order_env,
    scalar,
    start_picking,
    stocked,
    submit,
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


def _token(app, email: str, password: str = DEMO_PASSWORD) -> dict[str, str]:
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
    env = order_env(client, admin_headers, demo_data)
    env["pid"] = create_product(client, admin_headers, env["andina"], sku="CC-1")["id"]
    env["supervisor"] = auth_headers(SUPERVISOR)
    return env


@pytest.fixture
def approvers(app, make_user):
    """WORKERS internal approvers (SUPERVISOR role), each with its own token."""
    tokens = []
    for i in range(WORKERS):
        make_user(f"aprobador{i}@trace.local", role="SUPERVISOR")
        tokens.append(_token(app, f"aprobador{i}@trace.local", TEST_PASSWORD))
    return tokens


@pytest.mark.parametrize("required", [1, 2])
def test_simultaneous_final_approvals_convert_once(
    app, client, admin_headers, env, approvers, required
):
    wh = env["wh"]
    stocked(client, admin_headers, env["andina"], wh["warehouse"], wh["P01"], env["pid"], 10)
    if required > 1:
        ok(
            create_policy(client, admin_headers, customer_id=env["andina"], required_approvals=2),
            201,
        )
    request = create_request(
        client, admin_headers, wh["warehouse"], [(env["pid"], 4)], customer_id=env["andina"]
    )
    ok(submit(client, admin_headers, request["id"]))
    if required > 1:
        ok(
            client.post(
                f"{API}/requests/{request['id']}/approve", json={}, headers=env["supervisor"]
            )
        )

    def _approve(i):
        return _result(
            app.test_client().post(
                f"{API}/requests/{request['id']}/approve", json={}, headers=approvers[i]
            )
        )

    results = _run_concurrently(_approve)
    assert [s for s, _ in results].count(200) == 1, results
    assert {code for s, code in results if s != 200} == {"request_not_pending"}, results
    assert scalar(app, "SELECT count(*) FROM orders") == 1
    assert scalar(app, "SELECT count(*) FROM inventory_reservations") == 1
    assert scalar(app, "SELECT sum(reserved_quantity) FROM inventory_balances") == 4
    assert (
        scalar(app, "SELECT count(*) FROM request_approvals WHERE decision = 'APPROVED'")
        == required
    )
    assert scalar(app, "SELECT status FROM operation_requests") == "CONVERTED"


def test_competing_orders_never_over_allocate(app, client, admin_headers, env):
    wh = env["wh"]
    stocked(client, admin_headers, env["andina"], wh["warehouse"], wh["P01"], env["pid"], 6)
    stocked(client, admin_headers, env["andina"], wh["warehouse"], wh["P02"], env["pid"], 4)
    request_ids = []
    for _ in range(WORKERS):
        request = create_request(
            client, admin_headers, wh["warehouse"], [(env["pid"], 3)], customer_id=env["andina"]
        )
        ok(submit(client, admin_headers, request["id"]))
        request_ids.append(request["id"])
    headers = _token(app, SUPERVISOR)

    def _approve(i):
        return _result(
            app.test_client().post(
                f"{API}/requests/{request_ids[i]}/approve", json={}, headers=headers
            )
        )

    results = _run_concurrently(_approve)
    assert results == [(200, None)] * WORKERS, results  # partial reservations are allowed
    assert scalar(app, "SELECT count(*) FROM orders") == WORKERS
    reserved = Decimal(scalar(app, "SELECT coalesce(sum(quantity), 0) FROM inventory_reservations"))
    assert reserved == 10  # 6 orders x 3 > 10: everything reserved, never more
    assert (
        scalar(app, "SELECT count(*) FROM inventory_balances WHERE reserved_quantity > quantity")
        == 0
    )
    statuses = scalar(
        app,
        "SELECT string_agg(status, ',' ORDER BY status) FROM orders",
    ).split(",")
    assert statuses.count("RESERVED") == 3  # 3 x 3 = 9; one more PARTIALLY (1), the rest none
    assert statuses.count("PARTIALLY_RESERVED") == 1
    assert statuses.count("BACKORDERED") == 2


def test_simultaneous_allocations_extend_once(app, client, admin_headers, env):
    wh = env["wh"]
    _, order = approved_order(
        client,
        admin_headers,
        env["supervisor"],
        wh["warehouse"],
        [(env["pid"], 5)],
        customer_id=env["andina"],
    )
    _, other = approved_order(
        client,
        admin_headers,
        env["supervisor"],
        wh["warehouse"],
        [(env["pid"], 5)],
        customer_id=env["andina"],
    )
    assert order["status"] == other["status"] == "BACKORDERED"
    stocked(client, admin_headers, env["andina"], wh["warehouse"], wh["P01"], env["pid"], 7)
    headers = _token(app, SUPERVISOR)
    targets = [order["id"], other["id"]]

    def _allocate(i):
        return _result(
            app.test_client().post(f"{API}/orders/{targets[i % 2]}/allocate", headers=headers)
        )

    results = _run_concurrently(_allocate)
    assert {s for s, _ in results} <= {200, 409}, results
    assert {code for s, code in results if s != 200} <= {"concurrency_conflict"}, results
    # One reservation per order line; 7 units shared, never more.
    assert scalar(app, "SELECT count(*) FROM inventory_reservations") == 2
    assert scalar(app, "SELECT sum(quantity) FROM inventory_reservations") == 7
    assert scalar(app, "SELECT sum(reserved_quantity) FROM inventory_balances") == 7


def test_simultaneous_confirmations_of_a_line(app, client, admin_headers, env):
    wh = env["wh"]
    stocked(client, admin_headers, env["andina"], wh["warehouse"], wh["P01"], env["pid"], 5)
    _, order = approved_order(
        client,
        admin_headers,
        env["supervisor"],
        wh["warehouse"],
        [(env["pid"], 5)],
        customer_id=env["andina"],
    )
    picking = ok(
        client.post(
            f"{API}/orders/{order['id']}/picking-orders",
            json={"staging_location_id": wh["dispatch"]},
            headers=admin_headers,
        ),
        201,
    )
    ok(start_picking(client, admin_headers, picking["id"]))
    line_id = picking["lines"][0]["id"]
    headers = _token(app, "admin@trace.local")

    def _confirm(i):
        body = (
            {"picked_quantity": "5"}
            if i % 2
            else {"picked_quantity": "3", "difference_reason": "NOT_FOUND"}
        )
        return _result(
            app.test_client().post(
                f"{API}/picking-orders/{picking['id']}/lines/{line_id}/confirm",
                json=body,
                headers=headers,
            )
        )

    results = _run_concurrently(_confirm)
    assert [s for s, _ in results].count(200) == 1, results
    assert {code for s, code in results if s != 200} == {"picking_line_already_confirmed"}, results
    assert (
        scalar(
            app,
            "SELECT count(*) FROM inventory_movements "
            "WHERE reference_type = 'picking_order' AND movement_type = 'RELOCATION'",
        )
        == 1
    )
    picked = Decimal(scalar(app, "SELECT picked_quantity FROM order_lines"))
    assert picked in (3, 5)
    assert scalar(app, "SELECT count(*) FROM picking_differences") == (1 if picked == 3 else 0)


def test_simultaneous_picking_creation(app, client, admin_headers, env):
    wh = env["wh"]
    stocked(client, admin_headers, env["andina"], wh["warehouse"], wh["P01"], env["pid"], 5)
    _, order = approved_order(
        client,
        admin_headers,
        env["supervisor"],
        wh["warehouse"],
        [(env["pid"], 5)],
        customer_id=env["andina"],
    )
    headers = _token(app, "admin@trace.local")

    def _create(i):
        return _result(
            app.test_client().post(
                f"{API}/orders/{order['id']}/picking-orders",
                json={"staging_location_id": wh["dispatch"]},
                headers=headers,
            )
        )

    results = _run_concurrently(_create)
    assert [s for s, _ in results].count(201) == 1, results
    assert {code for s, code in results if s != 201} <= {
        "nothing_to_pick",
        "picking_line_already_open",
    }, results
    assert scalar(app, "SELECT count(*) FROM picking_orders") == 1
    assert scalar(app, "SELECT count(*) FROM picking_lines") == 1


def test_withdraw_and_approval_race(app, client, admin_headers, env, approvers):
    wh = env["wh"]
    stocked(client, admin_headers, env["andina"], wh["warehouse"], wh["P01"], env["pid"], 5)
    request = create_request(
        client, admin_headers, wh["warehouse"], [(env["pid"], 2)], customer_id=env["andina"]
    )
    ok(submit(client, admin_headers, request["id"]))
    requester = _token(app, "admin@trace.local")

    def _act(i):
        url = f"{API}/requests/{request['id']}"
        if i == 0:
            return "withdraw", _result(
                app.test_client().post(
                    f"{url}/withdraw", json={"reason": "Carrera"}, headers=requester
                )
            )
        return "approve", _result(
            app.test_client().post(f"{url}/approve", json={}, headers=approvers[i])
        )

    results = _run_concurrently(_act)
    winners = [action for action, (status, _) in results if status == 200]
    assert len(winners) == 1, results
    assert {code for _, (status, code) in results if status != 200} == {"request_not_pending"}
    status = scalar(app, "SELECT status FROM operation_requests")
    if winners == ["withdraw"]:
        assert status == "DRAFT" and scalar(app, "SELECT count(*) FROM orders") == 0
    else:
        assert status == "CONVERTED" and scalar(app, "SELECT count(*) FROM orders") == 1


def test_parallel_confirmation_of_different_lines(app, client, admin_headers, env):
    wh = env["wh"]
    products = [env["pid"]] + [
        create_product(client, admin_headers, env["andina"], sku=f"CC-L{i}")["id"]
        for i in range(1, WORKERS)
    ]
    for i, pid in enumerate(products):
        location = ("P01", "P02", "P03")[i % 3]
        stocked(client, admin_headers, env["andina"], wh["warehouse"], wh[location], pid, 4)
    _, order = approved_order(
        client,
        admin_headers,
        env["supervisor"],
        wh["warehouse"],
        [(pid, 4) for pid in products],
        customer_id=env["andina"],
    )
    picking = ok(
        client.post(
            f"{API}/orders/{order['id']}/picking-orders",
            json={"staging_location_id": wh["dispatch"]},
            headers=admin_headers,
        ),
        201,
    )
    ok(start_picking(client, admin_headers, picking["id"]))
    headers = _token(app, "admin@trace.local")
    lines = picking["lines"]
    assert len(lines) == WORKERS

    def _confirm(i):
        body = (
            {"picked_quantity": "4"}
            if i % 2
            else {"picked_quantity": "1", "difference_reason": "DAMAGED"}
        )
        return _result(
            app.test_client().post(
                f"{API}/picking-orders/{picking['id']}/lines/{lines[i]['id']}/confirm",
                json=body,
                headers=headers,
            )
        )

    results = _run_concurrently(_confirm)
    assert results == [(200, None)] * WORKERS, results
    assert scalar(app, "SELECT count(*) FROM picking_lines WHERE status = 'PENDING'") == 0
    assert scalar(app, "SELECT count(*) FROM picking_differences") == WORKERS // 2
    assert scalar(app, "SELECT sum(picked_quantity) FROM order_lines") == 4 * 3 + 1 * 3
