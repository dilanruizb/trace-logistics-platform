"""Etapa 5 — orders: reservations on approval (total, partial, none, lot, FEFO), allocate,
close-short, cancel, immutable history, statuses, dispatch readiness and order-owned reservations.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests.catalog_helpers import create_lot
from tests.helpers import ANDINA_USER, PLATA_USER, SUPERVISOR, assert_error
from tests.inventory_helpers import balances, summary_row
from tests.orders_helpers import (
    API,
    allocate,
    approved_order,
    cancel_order,
    close_short,
    confirm,
    create_picking,
    create_product,
    get_order,
    history,
    line_body,
    ok,
    order_env,
    picked_order,
    readiness,
    scalar,
    start_picking,
    stocked,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = order_env(client, admin_headers, demo_data)
    env["pid"] = create_product(client, admin_headers, env["andina"], sku="ORD-1")["id"]
    env["supervisor"] = auth_headers(SUPERVISOR)
    return env


def _stock(client, headers, env, quantity, location="P01", pid=None, **line):
    wh = env["wh"]
    stocked(
        client,
        headers,
        env["andina"],
        wh["warehouse"],
        wh[location],
        pid or env["pid"],
        quantity,
        **line,
    )


def _order(client, headers, env, lines):
    _, order = approved_order(
        client, headers, env["supervisor"], env["wh"]["warehouse"], lines, customer_id=env["andina"]
    )
    return order


def _reservation(client, headers, reservation_id):
    return ok(client.get(f"{API}/inventory/reservations/{reservation_id}", headers=headers))


# =========================================================================== reservations
def test_order_fully_reserved(client, admin_headers, env):
    _stock(client, admin_headers, env, 10)
    order = _order(client, admin_headers, env, [(env["pid"], 6)])
    assert order["number"] == "PED-000001" and order["status"] == "RESERVED"
    assert order["order_type"] == "DISPATCH" and order["request_number"] == "SOL-000001"
    assert order["destination"]["address"] and order["ready_for_dispatch"] is False
    [line] = order["lines"]
    assert (line["approved_quantity"], line["reserved_quantity"], line["pending_quantity"]) == (
        "6.000",
        "6.000",
        "6.000",
    )
    assert line["picked_quantity"] == "0.000" and line["short_quantity"] == "0.000"
    reservation = _reservation(client, admin_headers, line["reservation_id"])
    assert reservation["status"] == "ACTIVE" and reservation["quantity"] == "6.000"
    assert reservation["reference_type"] == "order_line"
    assert reservation["reference_id"] == line["id"]
    row = summary_row(client, admin_headers, env["pid"], env["wh"]["warehouse"])
    assert row["reserved_quantity"] == "6.000" and row["available_quantity"] == "4.000"


def test_order_partially_reserved(client, admin_headers, env):
    _stock(client, admin_headers, env, 4)
    order = _order(client, admin_headers, env, [(env["pid"], 10)])
    assert order["status"] == "PARTIALLY_RESERVED"
    [line] = order["lines"]
    assert line["reserved_quantity"] == "4.000" and line["pending_quantity"] == "10.000"


def test_order_without_stock_is_backordered(client, admin_headers, env):
    order = _order(client, admin_headers, env, [(env["pid"], 3)])
    assert order["status"] == "BACKORDERED"
    assert order["lines"][0]["reservation_id"] is None
    assert order["lines"][0]["reserved_quantity"] == "0.000"
    assert scalar(client.application, "SELECT count(*) FROM inventory_reservations") == 0


def test_order_reserves_requested_lot_and_fefo(client, admin_headers, env):
    lot_pid = create_product(
        client, admin_headers, env["andina"], sku="ORD-LOT", tracking_type="LOT"
    )["id"]
    today = date.today()
    for code, days, location in (("LATE", 300, "P01"), ("SOON", 10, "P02"), ("MID", 100, "P03")):
        _stock(
            client,
            admin_headers,
            env,
            5,
            location,
            lot_pid,
            lot_code=code,
            expires_on=(today + timedelta(days=days)).isoformat(),
        )
    lots = {r["lot_code"]: r["lot_id"] for r in balances(client, admin_headers, product_id=lot_pid)}

    order = _order(
        client,
        admin_headers,
        env,
        [line_body(lot_pid, 3, lot_id=lots["LATE"]), line_body(lot_pid, 7)],
    )
    assert order["status"] == "RESERVED"
    pinned, fefo = order["lines"]
    assert pinned["lot_code"] == "LATE" and fefo["lot_code"] is None
    pinned_reservation = _reservation(client, admin_headers, pinned["reservation_id"])
    assert [(a["lot_code"], a["quantity"]) for a in pinned_reservation["allocations"]] == [
        ("LATE", "3.000")
    ]
    fefo_reservation = _reservation(client, admin_headers, fefo["reservation_id"])
    assert [(a["lot_code"], a["quantity"]) for a in fefo_reservation["allocations"]] == [
        ("SOON", "5.000"),
        ("MID", "2.000"),
    ]


def test_order_does_not_reserve_lot_mismatch_or_unavailable_lot(client, admin_headers, env):
    lot_pid = create_product(
        client, admin_headers, env["andina"], sku="ORD-LOT2", tracking_type="LOT"
    )["id"]
    empty_lot = create_lot(client, admin_headers, lot_pid, "SIN-STOCK")
    _stock(client, admin_headers, env, 5, "P01", lot_pid, lot_code="CON-STOCK")
    order = _order(client, admin_headers, env, [line_body(lot_pid, 2, lot_id=empty_lot["id"])])
    # The requested lot has no stock: other lots are never used.
    assert order["status"] == "BACKORDERED"


def test_allocate_after_receipt_extends_the_same_reservation(client, admin_headers, env):
    _stock(client, admin_headers, env, 4)
    order = _order(client, admin_headers, env, [(env["pid"], 10)])
    reservation_id = order["lines"][0]["reservation_id"]

    unchanged = ok(allocate(client, admin_headers, order["id"]))
    assert unchanged["status"] == "PARTIALLY_RESERVED" and unchanged["skipped"] == []

    _stock(client, admin_headers, env, 10, "P02")
    allocated = ok(allocate(client, admin_headers, order["id"]))
    assert allocated["status"] == "RESERVED" and allocated["skipped"] == []
    [line] = allocated["lines"]
    assert line["reservation_id"] == reservation_id and line["reserved_quantity"] == "10.000"
    reservation = _reservation(client, admin_headers, reservation_id)
    assert reservation["quantity"] == "10.000"
    assert sorted(a["quantity"] for a in reservation["allocations"]) == ["4.000", "6.000"]
    assert scalar(client.application, "SELECT count(*) FROM inventory_reservations") == 1
    events = [e["event_type"] for e in history(client, admin_headers, order["id"])]
    assert events == ["created", "allocated", "allocated"]
    last = history(client, admin_headers, order["id"])[-1]
    assert (last["from_status"], last["to_status"]) == ("PARTIALLY_RESERVED", "RESERVED")


def test_allocate_backordered_creates_the_reservation(client, admin_headers, env):
    order = _order(client, admin_headers, env, [(env["pid"], 3)])
    _stock(client, admin_headers, env, 5)
    allocated = ok(allocate(client, admin_headers, order["id"]))
    assert allocated["status"] == "RESERVED"
    assert allocated["lines"][0]["reservation_id"] is not None


def test_allocate_skips_inactive_products(client, admin_headers, env):
    other = create_product(client, admin_headers, env["andina"], sku="ORD-INACT")["id"]
    _stock(client, admin_headers, env, 2)
    order = _order(client, admin_headers, env, [(env["pid"], 5), (other, 3)])
    assert order["status"] == "PARTIALLY_RESERVED"
    ok(client.post(f"{API}/products/{other}/disable", headers=admin_headers))
    _stock(client, admin_headers, env, 3, "P02")

    allocated = ok(allocate(client, admin_headers, order["id"]))
    first, second = allocated["lines"]
    assert first["reserved_quantity"] == "5.000"
    assert allocated["skipped"] == [
        {
            "line_id": second["id"],
            "code": "product_inactive",
            "message": allocated["skipped"][0]["message"],
        }
    ]
    assert "ORD-INACT" in allocated["skipped"][0]["message"]
    assert allocated["status"] == "PARTIALLY_RESERVED"


def test_order_never_reserves_from_dispatch_staging(client, admin_headers, env):
    first = picked_order(client, admin_headers, env["supervisor"], env, env["pid"], 3)
    ok(cancel_order(client, admin_headers, first["id"]))
    # 3 units sit at DESPACHO, AVAILABLE and free: a new order does not take them.
    order = _order(client, admin_headers, env, [(env["pid"], 2)])
    assert order["status"] == "BACKORDERED"


# =========================================================================== close short
def test_close_short_by_line(client, admin_headers, env):
    _stock(client, admin_headers, env, 4)
    order = _order(client, admin_headers, env, [(env["pid"], 10)])
    line_id = order["lines"][0]["id"]

    error = assert_error(
        close_short(client, admin_headers, order["id"], lines=[(line_id, 7)]),
        422,
        "quantity_exceeds_pending",
    )
    assert error["details"]["unreserved"] == "6.000"
    assert_error(close_short(client, admin_headers, order["id"], lines=[(line_id, 0)]), 422)
    assert_error(
        close_short(
            client,
            admin_headers,
            order["id"],
            lines=[("00000000-0000-4000-8000-000000000000", 1)],
        ),
        422,
    )
    assert_error(
        client.post(
            f"{API}/orders/{order['id']}/close-short",
            json={"lines": []},
            headers=admin_headers,
        ),
        422,
    )

    closed = ok(
        close_short(client, admin_headers, order["id"], "Proveedor sin stock", [(line_id, 2)])
    )
    [line] = closed["lines"]
    assert line["short_quantity"] == "2.000" and line["pending_quantity"] == "8.000"
    assert closed["status"] == "PARTIALLY_RESERVED"
    closed = ok(close_short(client, admin_headers, order["id"]))  # the rest (4 unreserved)
    assert closed["lines"][0]["short_quantity"] == "6.000"
    assert closed["status"] == "RESERVED"
    # Nothing left without reservation.
    assert_error(close_short(client, admin_headers, order["id"]), 409, "nothing_to_close")
    event = history(client, admin_headers, order["id"])[-1]
    assert event["event_type"] == "short_closed" and event["notes"] == "Sin stock"


def test_close_short_everything_without_picking_cancels(client, admin_headers, env):
    order = _order(client, admin_headers, env, [(env["pid"], 3)])
    closed = ok(close_short(client, admin_headers, order["id"], "Producto discontinuado"))
    assert closed["status"] == "CANCELLED"
    assert closed["cancelled_reason"] == "Producto discontinuado"
    assert closed["lines"][0]["short_quantity"] == "3.000"
    assert_error(close_short(client, admin_headers, order["id"]), 409, "order_cancelled")
    assert_error(allocate(client, admin_headers, order["id"]), 409, "order_cancelled")


def test_close_short_requires_reason(client, admin_headers, env):
    order = _order(client, admin_headers, env, [(env["pid"], 3)])
    assert_error(
        client.post(f"{API}/orders/{order['id']}/close-short", json={}, headers=admin_headers), 422
    )


# =========================================================================== cancel
def test_cancel_releases_reservations(client, admin_headers, env):
    _stock(client, admin_headers, env, 10)
    order = _order(client, admin_headers, env, [(env["pid"], 6)])
    reservation_id = order["lines"][0]["reservation_id"]
    assert_error(
        client.post(f"{API}/orders/{order['id']}/cancel", json={}, headers=admin_headers), 422
    )

    cancelled = ok(cancel_order(client, admin_headers, order["id"], "El cliente desistió"))
    assert (
        cancelled["status"] == "CANCELLED"
        and cancelled["cancelled_reason"] == "El cliente desistió"
    )
    assert cancelled["lines"][0]["reservation_id"] is None
    assert cancelled["lines"][0]["reserved_quantity"] == "0.000"
    assert _reservation(client, admin_headers, reservation_id)["status"] == "RELEASED"
    row = summary_row(client, admin_headers, env["pid"], env["wh"]["warehouse"])
    assert row["reserved_quantity"] == "0.000" and row["available_quantity"] == "10.000"

    assert_error(cancel_order(client, admin_headers, order["id"]), 409, "order_cancelled")
    assert_error(allocate(client, admin_headers, order["id"]), 409, "order_cancelled")
    assert_error(
        create_picking(client, admin_headers, order["id"], env["wh"]["dispatch"]),
        409,
        "order_cancelled",
    )
    event = history(client, admin_headers, order["id"])[-1]
    assert (event["event_type"], event["from_status"], event["to_status"]) == (
        "cancelled",
        "RESERVED",
        "CANCELLED",
    )
    assert event["data"]["released_reservations"][0]["reservation_id"] == reservation_id


def test_cancel_with_open_picking_conflicts(client, admin_headers, env):
    _stock(client, admin_headers, env, 5)
    order = _order(client, admin_headers, env, [(env["pid"], 5)])
    ok(create_picking(client, admin_headers, order["id"], env["wh"]["dispatch"]), 201)
    assert_error(cancel_order(client, admin_headers, order["id"]), 409, "order_has_open_picking")
    assert get_order(client, admin_headers, order["id"])["status"] == "IN_PICKING"


def test_cancel_after_picked_leaves_goods_free_at_dispatch(client, admin_headers, env):
    order = picked_order(client, admin_headers, env["supervisor"], env, env["pid"], 4)
    assert order["status"] == "PICKED" and order["ready_for_dispatch"] is True
    cancelled = ok(cancel_order(client, admin_headers, order["id"], "Anulado antes de despachar"))
    assert cancelled["status"] == "CANCELLED" and cancelled["ready_for_dispatch"] is False
    assert cancelled["lines"][0]["picked_quantity"] == "4.000"
    [row] = balances(
        client, admin_headers, product_id=env["pid"], location_id=env["wh"]["dispatch"]
    )
    assert (row["quantity"], row["reserved_quantity"], row["stock_status"]) == (
        "4.000",
        "0.000",
        "AVAILABLE",
    )
    event = history(client, admin_headers, order["id"])[-1]
    assert event["data"]["picked_left_at_dispatch"] == [
        {"line_id": order["lines"][0]["id"], "picked_quantity": "4.000"}
    ]
    check = {c["code"]: c["ok"] for c in readiness(client, admin_headers, order["id"])["checks"]}
    assert check["not_cancelled"] is False


# =========================================================================== history
def test_history_is_append_only(app, client, admin_headers, env):
    _stock(client, admin_headers, env, 3)
    order = _order(client, admin_headers, env, [(env["pid"], 3)])
    [event] = history(client, admin_headers, order["id"])
    assert event["event_type"] == "created" and event["to_status"] == "RESERVED"
    assert event["actor"]["full_name"] == "Sofía Supervisora"
    assert event["data"]["request_number"] == "SOL-000001"

    for sql in (
        "UPDATE order_events SET notes = 'x'",
        "DELETE FROM order_events",
        "UPDATE request_approvals SET notes = 'x'",
        "DELETE FROM request_approvals",
    ):
        with app.app_context():
            try:
                with pytest.raises(IntegrityError) as excinfo:
                    db.session.execute(sa.text(sql))
                    db.session.flush()
            finally:
                db.session.rollback()
                db.session.remove()
        assert excinfo.value.orig.diag.constraint_name in (
            "trg_order_events_immutable",
            "trg_request_approvals_immutable",
        ), sql
    assert scalar(app, "SELECT count(*) FROM order_events") == 1
    assert scalar(app, "SELECT count(*) FROM request_approvals") == 1


# =========================================================================== readiness
def test_dispatch_readiness_checks(client, admin_headers, auth_headers, env):
    _stock(client, admin_headers, env, 3)
    order = _order(client, admin_headers, env, [(env["pid"], 3)])
    result = readiness(client, admin_headers, order["id"])
    assert result["ready"] is False
    assert [(c["code"], c["ok"]) for c in result["checks"]] == [
        ("not_cancelled", True),
        ("picked", False),
        ("no_open_picking", True),
        ("differences_reviewed", True),
        ("picked_reserved_at_dispatch", True),
    ]
    picking = ok(create_picking(client, admin_headers, order["id"], env["wh"]["dispatch"]), 201)
    checks = {c["code"]: c["ok"] for c in readiness(client, admin_headers, order["id"])["checks"]}
    assert checks["no_open_picking"] is False
    ok(start_picking(client, admin_headers, picking["id"]))
    line = picking["lines"][0]
    ok(confirm(client, admin_headers, picking["id"], line["id"], 2, difference_reason="NOT_FOUND"))
    ok(client.post(f"{API}/picking-orders/{picking['id']}/complete", headers=admin_headers))
    ok(close_short(client, admin_headers, order["id"]))
    detail = get_order(client, admin_headers, order["id"])
    assert detail["status"] == "PICKED" and detail["ready_for_dispatch"] is False
    checks = {c["code"]: c["ok"] for c in readiness(client, admin_headers, order["id"])["checks"]}
    assert checks == {
        "not_cancelled": True,
        "picked": True,
        "no_open_picking": True,
        "differences_reviewed": False,
        "picked_reserved_at_dispatch": True,
    }
    [difference] = ok(client.get(f"{API}/picking-differences", headers=admin_headers))["items"]
    ok(
        client.post(
            f"{API}/picking-differences/{difference['id']}/review",
            json={"notes": "Faltante confirmado"},
            headers=admin_headers,
        )
    )
    assert readiness(client, admin_headers, order["id"])["ready"] is True
    assert get_order(client, admin_headers, order["id"])["ready_for_dispatch"] is True
    # Customer users: internal only.
    assert_error(
        client.get(
            f"{API}/orders/{order['id']}/dispatch-readiness", headers=auth_headers(ANDINA_USER)
        ),
        403,
        "internal_user_required",
    )


# =========================================================================== reservations owned
def test_manual_operations_on_order_reservations_are_rejected(client, admin_headers, env):
    _stock(client, admin_headers, env, 5)
    order = _order(client, admin_headers, env, [(env["pid"], 2)])
    reservation_id = order["lines"][0]["reservation_id"]
    for action in ("release", "consume"):
        assert_error(
            client.post(
                f"{API}/inventory/reservations/{reservation_id}/{action}",
                json={},
                headers=admin_headers,
            ),
            409,
            "reservation_managed_by_order",
        )
    assert_error(
        client.post(
            f"{API}/inventory/reservations",
            json={
                "product_id": env["pid"],
                "warehouse_id": env["wh"]["warehouse"],
                "quantity": "1",
                "reference_type": "order_line",
                "reference_id": order["lines"][0]["id"],
            },
            headers=admin_headers,
        ),
        422,
        "validation_error",
    )
    assert _reservation(client, admin_headers, reservation_id)["status"] == "ACTIVE"


# =========================================================================== reads
def test_list_orders_filters(client, admin_headers, auth_headers, env):
    _stock(client, admin_headers, env, 2)
    reserved = _order(client, admin_headers, env, [(env["pid"], 2)])
    backordered = _order(client, admin_headers, env, [(env["pid"], 5)])

    def numbers(headers, **params):
        page = ok(client.get(f"{API}/orders", query_string=params, headers=headers))
        return [item["number"] for item in page["items"]]

    assert numbers(admin_headers) == [backordered["number"], reserved["number"]]
    assert numbers(admin_headers, status="RESERVED") == [reserved["number"]]
    assert numbers(admin_headers, q=backordered["request_number"]) == [backordered["number"]]
    assert numbers(admin_headers, order_type="PICKUP") == []
    assert numbers(auth_headers(ANDINA_USER)) == [backordered["number"], reserved["number"]]
    assert numbers(auth_headers(PLATA_USER)) == []
    assert_error(
        client.get(f"{API}/orders", query_string={"status": "X"}, headers=admin_headers), 422
    )


def test_pickup_order_type(client, admin_headers, env):
    _stock(client, admin_headers, env, 2)
    _, order = approved_order(
        client,
        admin_headers,
        env["supervisor"],
        env["wh"]["warehouse"],
        [(env["pid"], 2)],
        customer_id=env["andina"],
        request_type="PICKUP",
    )
    assert order["order_type"] == "PICKUP" and order["destination"] is None
    assert order["status"] == "RESERVED"


def test_order_not_found(client, admin_headers, env):
    missing = "00000000-0000-4000-8000-000000000000"
    for path in ("", "/history", "/dispatch-readiness"):
        assert_error(client.get(f"{API}/orders/{missing}{path}", headers=admin_headers), 404)
    assert_error(allocate(client, admin_headers, missing), 404, "not_found")
