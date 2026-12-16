"""Etapa 4 — concurrency with real threads and connections: no negative stock, no
over-allocation, no duplicate reservations / serials / reversals (never a 500)."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import ADMIN, DEMO_PASSWORD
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

WORKERS = 8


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


def _result(response) -> tuple[int, str | None]:
    body = response.get_json()
    error = body.get("error") if isinstance(body, dict) else None
    return response.status_code, (error or {}).get("code")


def _scalar(app, sql: str, **params):
    with app.app_context():
        value = db.session.scalar(sa.text(sql), params)
        db.session.remove()
    return value


@pytest.fixture
def stock(client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, demo_data["andina"])
    stocked(
        client, admin_headers, demo_data["andina"], wh["warehouse"], wh["P01"], product["id"], 10
    )
    return {"wh": wh, "pid": product["id"]}


def test_same_reference_reserved_once(app, stock):
    headers = _token(app)

    def _reserve(_):
        return _result(
            app.test_client().post(
                f"{API}/inventory/reservations",
                json={
                    "product_id": stock["pid"],
                    "warehouse_id": stock["wh"]["warehouse"],
                    "quantity": "1",
                    "reference_type": "order",
                    "reference_id": "PED-CARRERA",
                },
                headers=headers,
            )
        )

    results = _run_concurrently(_reserve)
    assert [s for s, _ in results].count(201) == 1, results
    assert {code for s, code in results if s != 201} == {"reservation_already_exists"}, results
    assert _scalar(app, "SELECT count(*) FROM inventory_reservations") == 1
    assert _scalar(app, "SELECT sum(reserved_quantity) FROM inventory_balances") == 1


def test_concurrent_reservations_never_over_allocate(app, stock):
    headers = _token(app)

    def _reserve(i):
        return _result(
            app.test_client().post(
                f"{API}/inventory/reservations",
                json={
                    "product_id": stock["pid"],
                    "warehouse_id": stock["wh"]["warehouse"],
                    "quantity": "3",
                    "reference_type": "order",
                    "reference_id": f"PED-{i}",
                },
                headers=headers,
            )
        )

    results = _run_concurrently(_reserve)
    assert [s for s, _ in results].count(201) == 3, results  # 3 x 3 <= 10 < 4 x 3
    assert {code for s, code in results if s != 201} == {"insufficient_stock"}, results
    assert _scalar(app, "SELECT sum(reserved_quantity) FROM inventory_balances") == 9


def test_concurrent_issues_never_go_negative(app, stock):
    headers = _token(app)

    def _issue(_):
        return _result(
            app.test_client().post(
                f"{API}/inventory/issues",
                json={
                    "product_id": stock["pid"],
                    "location_id": stock["wh"]["P01"],
                    "quantity": "3",
                    "reason": "Egreso concurrente",
                },
                headers=headers,
            )
        )

    results = _run_concurrently(_issue)
    assert [s for s, _ in results].count(201) == 3, results
    assert {code for s, code in results if s != 201} == {"insufficient_stock"}, results
    assert _scalar(app, "SELECT min(quantity) FROM inventory_balances") == Decimal("1.000")
    assert (
        _scalar(app, "SELECT count(*) FROM inventory_movements WHERE movement_type = 'ISSUE'") == 3
    )


def test_reservations_and_issues_compete_for_the_same_balance(app, stock):
    headers = _token(app)

    def _op(i):
        client = app.test_client()
        if i % 2:
            response = client.post(
                f"{API}/inventory/reservations",
                json={
                    "product_id": stock["pid"],
                    "warehouse_id": stock["wh"]["warehouse"],
                    "quantity": "3",
                    "reference_type": "order",
                    "reference_id": f"PED-{i}",
                },
                headers=headers,
            )
        else:
            response = client.post(
                f"{API}/inventory/issues",
                json={
                    "product_id": stock["pid"],
                    "location_id": stock["wh"]["P01"],
                    "quantity": "3",
                    "reason": "Egreso concurrente",
                },
                headers=headers,
            )
        return _result(response)

    results = _run_concurrently(_op)
    assert [s for s, _ in results].count(201) == 3, results
    assert {code for s, code in results if s not in (201,)} == {"insufficient_stock"}, results
    with app.app_context():
        row = db.session.execute(
            sa.text("SELECT quantity, reserved_quantity FROM inventory_balances")
        ).one()
        db.session.remove()
    assert row.quantity >= 0 and row.reserved_quantity <= row.quantity


def test_concurrent_issue_and_relocation_of_last_units(app, client, admin_headers, stock):
    """Relocations and issues of the whole balance: only one of them wins."""
    headers = _token(app)

    def _op(i):
        body = {
            "product_id": stock["pid"],
            "location_id": stock["wh"]["P01"],
            "quantity": "10",
            "reason": "Carrera",
        }
        if i % 2:
            return _result(
                app.test_client().post(
                    f"{API}/inventory/relocations",
                    json={**body, "to_location_id": stock["wh"]["P02"]},
                    headers=headers,
                )
            )
        return _result(
            app.test_client().post(f"{API}/inventory/issues", json=body, headers=headers)
        )

    results = _run_concurrently(_op, n=6)
    assert [s for s, _ in results].count(201) == 1, results
    assert {code for s, code in results if s != 201} == {"insufficient_stock"}, results
    total = sum(Decimal(r["quantity"]) for r in balances(client, admin_headers))
    assert total in (Decimal(0), Decimal(10))


def test_same_serial_in_simultaneous_receipts(app, client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, demo_data["andina"], tracking_type="SERIAL")
    orders = [
        create_order(
            client, admin_headers, demo_data["andina"], wh["warehouse"], [(product["id"], 1)]
        )
        for _ in range(WORKERS)
    ]
    headers = _token(app)
    positions = [wh["P01"], wh["P02"], wh["P03"], wh["receiving"]]

    def _receive(i):
        return _result(
            receive(
                app.test_client(),
                headers,
                orders[i]["id"],
                positions[i % len(positions)],
                [
                    {
                        "order_line_id": orders[i]["lines"][0]["id"],
                        "quantity": "1",
                        "serial_numbers": ["SN-CARRERA" if i % 2 else "sn-carrera"],
                    }
                ],
            )
        )

    results = _run_concurrently(_receive)
    assert [s for s, _ in results].count(201) == 1, results
    assert {code for s, code in results if s != 201} <= {"serial_in_stock"}, results
    assert _scalar(app, "SELECT count(*) FROM product_serials") == 1
    assert _scalar(app, "SELECT count(*) FROM inventory_balances WHERE quantity > 0") == 1
    assert _scalar(app, "SELECT count(*) FROM receipts") == 1


def test_movement_reversed_only_once_under_concurrency(app, client, admin_headers, stock):
    [issue] = ok(
        client.post(
            f"{API}/inventory/issues",
            json={
                "product_id": stock["pid"],
                "location_id": stock["wh"]["P01"],
                "quantity": "2",
                "reason": "Egreso a revertir",
            },
            headers=admin_headers,
        ),
        201,
    )
    headers = _token(app)

    def _reverse(_):
        return _result(
            app.test_client().post(
                f"{API}/inventory/movements/{issue['id']}/reverse",
                json={"reason": "Corrección"},
                headers=headers,
            )
        )

    results = _run_concurrently(_reverse, n=6)
    assert [s for s, _ in results].count(201) == 1, results
    assert {code for s, code in results if s != 201} == {"movement_already_reversed"}, results
    assert _scalar(app, "SELECT quantity FROM inventory_balances") == Decimal("10.000")


def test_transfer_received_only_once_under_concurrency(app, client, admin_headers, stock):
    other = setup_warehouse(client, admin_headers, "DEP2")
    transfer = ok(
        client.post(
            f"{API}/inventory/transfers",
            json={
                "to_location_id": other["P01"],
                "lines": [
                    {
                        "product_id": stock["pid"],
                        "from_location_id": stock["wh"]["P01"],
                        "quantity": "4",
                    }
                ],
            },
            headers=admin_headers,
        ),
        201,
    )
    headers = _token(app)

    def _op(i):
        action = "receive" if i % 2 else "cancel"
        return _result(
            app.test_client().post(
                f"{API}/inventory/transfers/{transfer['id']}/{action}",
                json={} if action == "receive" else {"reason": "Carrera"},
                headers=headers,
            )
        )

    results = _run_concurrently(_op, n=6)
    assert [s for s, _ in results].count(200) == 1, results
    assert {code for s, code in results if s != 200} == {"transfer_not_in_transit"}, results
    assert _scalar(app, "SELECT sum(quantity) FROM inventory_balances") == Decimal("10.000")


def test_discrepancy_resolved_only_once_under_concurrency(app, client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, demo_data["andina"])
    order = create_order(
        client, admin_headers, demo_data["andina"], wh["warehouse"], [(product["id"], 1)]
    )
    receipt = ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"product_id": product["id"], "quantity": "1", "damaged_quantity": "2"}],
        ),
        201,
    )
    [disc] = receipt["discrepancies"]
    headers = _token(app)
    resolutions = ["WRITE_OFF", "RELEASE_TO_AVAILABLE", "KEEP_BLOCKED"]

    def _resolve(i):
        return _result(
            app.test_client().post(
                f"{API}/discrepancies/{disc['id']}/resolve",
                json={"resolution": resolutions[i % 3], "notes": "Resolución concurrente"},
                headers=headers,
            )
        )

    results = _run_concurrently(_resolve, n=6)
    assert [s for s, _ in results].count(200) == 1, results
    assert {code for s, code in results if s != 200} == {"discrepancy_already_resolved"}, results
    assert (
        _scalar(
            app, "SELECT count(*) FROM inventory_movements WHERE reference_type = 'discrepancy'"
        )
        <= 1
    )


# ------------------------------------------------------------- decisión 7 (2026-12-16)
def test_concurrent_reservations_over_several_balances_never_over_allocate(
    app, client, admin_headers, demo_data
):
    """Different quantities over three balances (two lots, three locations): the sum of the
    successful reservations equals the reserved stock and never exceeds what exists."""
    andina = demo_data["andina"]
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, andina, tracking_type="LOT")
    for location, lot, qty in ((wh["P01"], "L-A", 4), (wh["P02"], "L-B", 3), (wh["P03"], "L-A", 2)):
        stocked(
            client,
            admin_headers,
            andina,
            wh["warehouse"],
            location,
            product["id"],
            qty,
            lot_code=lot,
        )
    headers = _token(app)
    quantities = [1, 2, 3, 4, 2, 3, 1, 4]

    def _reserve(i):
        return _result(
            app.test_client().post(
                f"{API}/inventory/reservations",
                json={
                    "product_id": product["id"],
                    "warehouse_id": wh["warehouse"],
                    "quantity": str(quantities[i]),
                    "reference_type": "order",
                    "reference_id": f"MULTI-{i}",
                },
                headers=headers,
            )
        )

    results = _run_concurrently(_reserve)
    assert {code for s, code in results if s != 201} <= {"insufficient_stock"}, results
    granted = sum(q for q, (s, _) in zip(quantities, results, strict=True) if s == 201)
    assert 0 < granted <= 9
    assert _scalar(app, "SELECT sum(reserved_quantity) FROM inventory_balances") == granted
    assert (
        _scalar(app, "SELECT count(*) FROM inventory_balances WHERE reserved_quantity > quantity")
        == 0
    )
    assert _scalar(app, "SELECT sum(quantity) FROM inventory_reservation_allocations") == granted
    # Whatever is left is less than the smallest refused request.
    refused = [q for q, (s, _) in zip(quantities, results, strict=True) if s != 201]
    if refused:
        assert 9 - granted < min(refused)


def _run_in_thread(fn):
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(fn)
    pool.shutdown(wait=False)
    return future


def test_reservation_waits_for_an_outbound_block_and_sees_it(app, stock):
    """A block being written (row locked, not committed) makes a concurrent reservation wait;
    once committed, the reservation sees it: nothing is allocated in the blocked location."""
    headers = _token(app)
    location = stock["wh"]["P01"]
    with app.app_context():
        conn = db.engine.connect()
        tx = conn.begin()
        try:
            conn.execute(
                sa.text("UPDATE locations SET outbound_blocked = true WHERE id = :id"),
                {"id": location},
            )
            future = _run_in_thread(
                lambda: app.test_client().post(
                    f"{API}/inventory/reservations",
                    json={
                        "product_id": stock["pid"],
                        "warehouse_id": stock["wh"]["warehouse"],
                        "quantity": "2",
                        "reference_type": "order",
                        "reference_id": "PED-BLOQUEO",
                    },
                    headers=headers,
                )
            )
            time.sleep(1.0)
            assert not future.done(), "the reservation did not wait for the location lock"
            tx.commit()
        finally:
            if tx.is_active:
                tx.rollback()
            conn.close()
    response = future.result(timeout=30)
    assert response.status_code == 409, response.get_json()
    error = response.get_json()["error"]
    assert error["code"] == "insufficient_stock"
    assert error["details"]["outbound_blocked"] == "10.000"
    assert _scalar(app, "SELECT count(*) FROM inventory_reservation_allocations") == 0
    assert _scalar(app, "SELECT coalesce(sum(reserved_quantity), 0) FROM inventory_balances") == 0


def test_outbound_block_waits_for_an_in_flight_reservation(app, client, admin_headers, stock):
    """A reservation in progress (location share-locked, waiting for its balance) finishes before
    a concurrent block of its location: the block waits, then applies."""
    headers = _token(app)
    location = stock["wh"]["P01"]
    with app.app_context():
        conn = db.engine.connect()
        tx = conn.begin()
        try:
            # Simulates another writer on the balance: the reservation will wait on it after
            # share-locking the location.
            conn.execute(
                sa.text("SELECT id FROM inventory_balances WHERE location_id = :id FOR UPDATE"),
                {"id": location},
            )
            reservation = _run_in_thread(
                lambda: app.test_client().post(
                    f"{API}/inventory/reservations",
                    json={
                        "product_id": stock["pid"],
                        "warehouse_id": stock["wh"]["warehouse"],
                        "quantity": "2",
                        "reference_type": "order",
                        "reference_id": "PED-EN-CURSO",
                    },
                    headers=headers,
                )
            )
            time.sleep(1.0)
            block = _run_in_thread(
                lambda: app.test_client().patch(
                    f"{API}/locations/{location}", json={"outbound_blocked": True}, headers=headers
                )
            )
            time.sleep(1.0)
            assert not reservation.done(), "the reservation should wait for the balance lock"
            assert not block.done(), "the block must wait for the in-flight reservation"
            tx.rollback()
        finally:
            if tx.is_active:
                tx.rollback()
            conn.close()
    reserved = reservation.result(timeout=30)
    blocked = block.result(timeout=30)
    assert reserved.status_code == 201, reserved.get_json()
    assert [a["location_id"] for a in reserved.get_json()["allocations"]] == [location]
    assert blocked.status_code == 200, blocked.get_json()
    assert blocked.get_json()["outbound_blocked"] is True
    # From now on, nothing more is reserved there.
    response = client.post(
        f"{API}/inventory/reservations",
        json={
            "product_id": stock["pid"],
            "warehouse_id": stock["wh"]["warehouse"],
            "quantity": "1",
            "reference_type": "order",
            "reference_id": "PED-DESPUES",
        },
        headers=admin_headers,
    )
    assert response.status_code == 409 and response.get_json()["error"]["code"] == (
        "insufficient_stock"
    )


def test_reservations_racing_an_outbound_block(app, client, admin_headers, stock):
    """Random interleaving: never a 500 and the stock stays consistent (checked by
    ``inventory_consistent``); reservations made after the block never use the location."""
    headers = _token(app)
    location = stock["wh"]["P01"]

    def _op(i):
        c = app.test_client()
        if i == 0:
            return _result(
                c.patch(
                    f"{API}/locations/{location}", json={"outbound_blocked": True}, headers=headers
                )
            )
        return _result(
            c.post(
                f"{API}/inventory/reservations",
                json={
                    "product_id": stock["pid"],
                    "warehouse_id": stock["wh"]["warehouse"],
                    "quantity": "1",
                    "reference_type": "order",
                    "reference_id": f"RACE-{i}",
                },
                headers=headers,
            )
        )

    results = _run_concurrently(_op)
    assert results[0] == (200, None), results
    assert all(s in (201, 409) for s, _ in results[1:]), results
    assert {code for s, code in results[1:] if s == 409} <= {"insufficient_stock"}, results
    reserved = _scalar(app, "SELECT coalesce(sum(reserved_quantity), 0) FROM inventory_balances")
    assert reserved == [s for s, _ in results[1:]].count(201)
