"""Etapa 7 — delivery flow: total delivery with signature, partial -> reschedule -> second
delivery, failed attempts and the maximum, return of what is pending only, quantities, shipment /
order-line / order-history / tracking effects, the ``delivery_state`` filter and inventory
consistency after a partial return."""

from __future__ import annotations

from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.deliveries_helpers import (
    API,
    attempt,
    attempt_data,
    delivery,
    dispatched_shipment,
    fail_attempt,
    items_of,
    out_for_delivery,
    reschedule,
    return_shipment,
    returns_location,
)
from tests.helpers import ANDINA_USER, SUPERVISOR, assert_error
from tests.inventory_helpers import balances, check_consistency, movements
from tests.orders_helpers import history, scalar
from tests.shipments_helpers import get_order, get_shipment, ok, ship_env, tracking

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data, quantity=40)
    env["admin"] = admin_headers
    env["wid"] = env["wh"]["warehouse"]
    return env


def _attempts(client, headers, shipment_id):
    return ok(client.get(f"{API}/shipments/{shipment_id}/delivery-attempts", headers=headers))[
        "items"
    ]


def _line_quantity(app, line_id, column="delivered_quantity"):
    assert column in ("delivered_quantity", "returned_quantity")
    return scalar(app, f"SELECT {column} FROM order_lines WHERE id = :id", id=line_id)  # noqa: S608


# --------------------------------------------------------------------------- total delivery
def test_total_delivery_with_signature(app, client, env):
    admin = env["admin"]
    shipment = out_for_delivery(client, env, 10)
    sid = shipment["id"]
    order_status = get_order(client, admin, env["order"]["id"])["status"]
    assert order_status in ("SHIPPED", "PARTIALLY_SHIPPED")
    view = delivery(client, admin, sid)
    assert view["can_record"] is True and view["can_reschedule"] is False
    assert view["max_attempts"] == 3 and view["attempts_used"] == 0 and view["attempts"] == []
    [item] = view["items"]
    assert (item["quantity"], item["delivered_quantity"], item["pending_quantity"]) == (
        "10.000",
        "0.000",
        "10.000",
    )

    data = attempt_data(
        "DELIVERED",
        receiver_document="30111222",
        receiver_relationship="Titular",
        notes="Nota interna",
        declared_latitude=-34.6037,
        declared_longitude=-58.3816,
        declared_location_text="Puerta principal",
    )
    response = attempt(client, admin, sid, data)
    body = ok(response, 201)
    assert body["result"] == "DELIVERED" and body["attempt_number"] == 1
    assert body["number"].startswith("INT-") and body["receiver_name"] == "Juan Pérez"
    assert body["failure_reason"] is None
    assert body["recorded_by_carrier_user"] is False and body["recorded_by"]["id"]
    assert body["items"][0]["delivered_quantity"] == "10.000"
    assert body["delivery_address"]["city"] == "Rosario"  # copy of the shipment destination
    # The location is always the one declared by the user; never "verified".
    assert body["declared_location"] == {
        "latitude": "-34.603700",
        "longitude": "-58.381600",
        "text": "Puerta principal",
        "source": "DECLARED",
    }
    [evidence] = body["evidences"]
    assert evidence["evidence_type"] == "SIGNATURE" and evidence["voided"] is False
    assert evidence["content_type"] == "image/png" and len(evidence["sha256"]) == 64
    assert evidence["declared_location"]["source"] == "DECLARED"

    done = get_shipment(client, admin, sid)
    assert done["status"] == "DELIVERED"
    assert done["delivered_quantity"] == "10.000" and done["pending_quantity"] == "0.000"
    assert done["delivery_attempts_count"] == 1 and done["scheduled_for"] is None
    # Quantities: shipment item and order line; the order itself stays SHIPPED.
    assert items_of(client, admin, sid)[0]["delivered_quantity"] == "10.000"
    assert _line_quantity(app, env["line_id"], "delivered_quantity") == Decimal("10")
    # The order status does not change with the delivery (it follows the dispatches).
    assert get_order(client, admin, env["order"]["id"])["status"] == order_status
    # Order history and tracking.
    events = [
        e for e in history(client, admin, env["order"]["id"]) if "delivered" in e["event_type"]
    ]
    assert [e["event_type"] for e in events] == ["shipment_delivered"]
    last = tracking(client, admin, sid)[-1]
    assert last["status"] == "DELIVERED" and last["source"] == "MANUAL"
    assert last["event_type"] == "STATUS_CHANGE"
    # A finished shipment admits nothing else.
    assert_error(attempt(client, admin, sid, data), 409, "shipment_not_deliverable")
    assert_error(reschedule(client, admin, sid), 409, "shipment_not_deliverable")
    assert return_shipment(client, admin, sid, returns_location(client, env)).status_code == 409
    assert len(_attempts(client, admin, sid)) == 1


@pytest.mark.parametrize(
    ("override", "files", "status", "code"),
    [
        ({"receiver_name": None}, None, 422, "validation_error"),
        ({"failure_reason": "ABSENT"}, None, 422, "validation_error"),
        ({"declared_latitude": 95, "declared_longitude": 10}, None, 422, "validation_error"),
        ({"declared_latitude": 10}, None, 422, "validation_error"),
        ({"attempted_at": "2099-01-01T00:00:00Z"}, None, 422, "future_date_not_allowed"),
        ({"attempted_at": "2001-01-01T00:00:00Z"}, None, 422, "attempt_before_dispatch"),
        ({"evidences": []}, {}, 422, "evidence_required"),
        ({"result": "LOST"}, None, 422, "validation_error"),
    ],
)
def test_invalid_attempts_are_rejected_and_not_persisted(
    app, client, env, override, files, status, code
):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    data = {**attempt_data("DELIVERED"), **override}
    response = attempt(client, admin, sid, data, files=files)
    assert_error(response, status, code)
    assert _attempts(client, admin, sid) == []
    assert get_shipment(client, admin, sid)["status"] == "OUT_FOR_DELIVERY"
    assert scalar(app, "SELECT count(*) FROM delivery_evidences") == 0


def test_delivered_items_must_add_up_to_the_pending(client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    [item] = items_of(client, admin, sid)
    short = attempt_data(
        "DELIVERED", items=[{"shipment_item_id": item["id"], "delivered_quantity": "5"}]
    )
    assert_error(attempt(client, admin, sid, short), 422, "validation_error")
    # Declaring exactly the pending quantity is the same as omitting ``items``.
    full = attempt_data(
        "DELIVERED", items=[{"shipment_item_id": item["id"], "delivered_quantity": "10"}]
    )
    assert ok(attempt(client, admin, sid, full), 201)["items"][0]["delivered_quantity"] == "10.000"


# --------------------------------------------------------------------------- partial
def test_partial_then_reschedule_then_second_delivery(app, client, env, auth_headers):
    admin = env["admin"]
    shipment = out_for_delivery(client, env, 10, packages=2)
    sid = shipment["id"]
    first, second = items_of(client, admin, sid)
    assert first["quantity"] == second["quantity"] == "5.000"

    # Invalid partial attempts: without items / delivering everything / foreign item.
    base = attempt_data("PARTIAL")
    assert_error(attempt(client, admin, sid, base), 422, "validation_error")
    everything = [
        {"shipment_item_id": first["id"], "delivered_quantity": "5"},
        {"shipment_item_id": second["id"], "delivered_quantity": "5"},
    ]
    assert_error(attempt(client, admin, sid, {**base, "items": everything}), 422)
    ghost = [
        {"shipment_item_id": "00000000-0000-4000-8000-000000000000", "delivered_quantity": "1"}
    ]
    assert_error(attempt(client, admin, sid, {**base, "items": ghost}), 422)
    no_reason = attempt_data(
        "PARTIAL",
        failure_reason=None,
        items=[{"shipment_item_id": first["id"], "delivered_quantity": "5"}],
    )
    assert_error(attempt(client, admin, sid, no_reason), 422)

    partial = ok(
        attempt(
            client,
            admin,
            sid,
            {**base, "items": [{"shipment_item_id": first["id"], "delivered_quantity": "5"}]},
        ),
        201,
    )
    assert partial["result"] == "PARTIAL" and partial["failure_reason"] == "ABSENT"
    after = get_shipment(client, admin, sid)
    # No new status: a partial delivery leaves the shipment in FAILED_DELIVERY with a pending.
    assert after["status"] == "FAILED_DELIVERY"
    assert after["delivered_quantity"] == "5.000" and after["pending_quantity"] == "5.000"
    assert _line_quantity(app, env["line_id"], "delivered_quantity") == Decimal("5")
    view = delivery(client, admin, sid)
    assert view["can_reschedule"] is True and view["can_record"] is False
    assert view["attempts_used"] == 1
    assert [i["pending_quantity"] for i in view["items"]] == ["0.000", "5.000"]
    assert tracking(client, admin, sid)[-1]["status"] == "FAILED_DELIVERY"
    [event] = [
        e
        for e in history(client, admin, env["order"]["id"])
        if e["event_type"] == "shipment_delivered"
    ]
    assert event

    # Cannot record while in FAILED_DELIVERY; reschedule rules.
    assert_error(
        attempt(client, admin, sid, attempt_data("DELIVERED")), 409, "shipment_not_deliverable"
    )
    assert_error(reschedule(client, admin, sid, "2001-01-01"), 422, "past_date_not_allowed")
    rescheduled = ok(reschedule(client, admin, sid, "2099-03-04", reason="Cliente pidió otro día"))
    assert rescheduled["shipment"]["status"] == "OUT_FOR_DELIVERY"
    assert rescheduled["scheduled_for"] == "2099-03-04"
    assert get_shipment(client, admin, sid)["scheduled_for"] == "2099-03-04"
    assert tracking(client, admin, sid)[-1]["status"] == "OUT_FOR_DELIVERY"
    assert_error(reschedule(client, admin, sid), 409, "shipment_not_deliverable")

    # Second delivery covers only what is pending.
    last = ok(attempt(client, admin, sid, attempt_data("DELIVERED")), 201)
    assert last["attempt_number"] == 2
    assert [(i["shipment_item_id"], i["delivered_quantity"]) for i in last["items"]] == [
        (second["id"], "5.000")
    ]
    final = get_shipment(client, admin, sid)
    assert final["status"] == "DELIVERED" and final["pending_quantity"] == "0.000"
    assert final["delivery_attempts_count"] == 2 and final["scheduled_for"] is None
    assert _line_quantity(app, env["line_id"], "delivered_quantity") == Decimal("10")
    assert [a["attempt_number"] for a in _attempts(client, admin, sid)] == [1, 2]
    assert [e["event_type"] for e in history(client, admin, env["order"]["id"])].count(
        "shipment_delivered"
    ) == 2


# --------------------------------------------------------------------------- failed
def test_failed_attempts_and_maximum(client, env, auth_headers):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 8)["id"]
    for number in (1, 2, 3):
        body = ok(fail_attempt(client, admin, sid), 201)
        assert body["attempt_number"] == number and body["result"] == "FAILED"
        assert body["receiver_name"] is None and body["items"] == [] and body["evidences"] == []
        assert get_shipment(client, admin, sid)["status"] == "FAILED_DELIVERY"
        assert get_shipment(client, admin, sid)["pending_quantity"] == "8.000"
        if number < 3:
            ok(reschedule(client, admin, sid))
    view = delivery(client, admin, sid)
    assert view["attempts_used"] == 3 and view["can_reschedule"] is False
    assert_error(reschedule(client, admin, sid), 409, "max_delivery_attempts_reached")
    # Only the return is left.
    returned = ok(
        return_shipment(client, auth_headers(SUPERVISOR), sid, returns_location(client, env))
    )
    assert returned["status"] == "RETURNED"
    assert tracking(client, admin, sid)[-1]["status"] == "RETURNED"


def test_failed_requires_reason_and_rejects_items(client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 4)["id"]
    [item] = items_of(client, admin, sid)
    assert_error(attempt(client, admin, sid, {"result": "FAILED"}, files={}), 422)
    with_items = attempt_data(
        "FAILED", items=[{"shipment_item_id": item["id"], "delivered_quantity": "1"}]
    )
    assert_error(attempt(client, admin, sid, with_items), 422)
    # Evidence is optional for FAILED (photo of the closed door).
    data = attempt_data(
        "FAILED", evidences=[{"field": "file0", "evidence_type": "PHOTO", "description": "Cerrado"}]
    )
    assert len(ok(attempt(client, admin, sid, data), 201)["evidences"]) == 1


def test_max_attempts_counts_partial_attempts(client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 12, packages=3)["id"]
    items = items_of(client, admin, sid)
    for index in range(3):
        data = attempt_data(
            "PARTIAL",
            items=[{"shipment_item_id": items[index]["id"], "delivered_quantity": "1"}],
        )
        ok(attempt(client, admin, sid, data), 201)
        if index < 2:
            ok(reschedule(client, admin, sid))
    assert_error(reschedule(client, admin, sid), 409, "max_delivery_attempts_reached")


# --------------------------------------------------------------------------- return of the pending
def test_return_only_returns_the_pending(app, client, env, auth_headers):
    admin = env["admin"]
    supervisor = auth_headers(SUPERVISOR)
    sid = out_for_delivery(client, env, 10, packages=2)["id"]
    first, _ = items_of(client, admin, sid)
    partial = attempt_data(
        "PARTIAL",
        failure_reason="REFUSED",
        items=[{"shipment_item_id": first["id"], "delivered_quantity": "3"}],
    )
    ok(attempt(client, admin, sid, partial), 201)
    location = returns_location(client, env)
    number = get_shipment(client, admin, sid)["number"]

    returned = ok(return_shipment(client, supervisor, sid, location, "Rechazado"))
    assert returned["status"] == "RETURNED" and returned["pending_quantity"] == "0.000"
    view = delivery(client, admin, sid)
    assert sum(Decimal(i["delivered_quantity"]) for i in view["items"]) == 3
    assert sum(Decimal(i["returned_quantity"]) for i in view["items"]) == 7
    assert all(i["pending_quantity"] == "0.000" for i in view["items"])
    # Order line and movements: 7 come back (RETURN_IN), not the 10 dispatched.
    assert (
        Decimal(get_order(client, admin, env["order"]["id"])["lines"][0]["returned_quantity"]) == 7
    )
    assert _line_quantity(app, env["line_id"], "delivered_quantity") == Decimal("3")
    returns = [
        m
        for m in movements(client, admin, movement_type="RETURN_IN")
        if m["reference_number"] == number
    ]
    assert sum(Decimal(m["quantity"]) for m in returns) == 7
    types = {e["event_type"] for e in history(client, admin, env["order"]["id"])}
    assert {"shipment_delivered", "shipment_returned"} <= types
    # A returned shipment cannot be returned again nor reprogrammed.
    assert return_shipment(client, supervisor, sid, location).status_code == 409
    assert_error(reschedule(client, admin, sid), 409, "shipment_not_deliverable")


def test_nothing_to_return_when_everything_was_accounted_for(app, client, env):
    """Defensive branch: a shipment still open whose items are all delivered (set directly in the
    database; the application never produces it) has nothing to return -> 409 and no movement."""
    admin = env["admin"]
    sid = out_for_delivery(client, env, 6)["id"]
    with app.app_context():
        db.session.execute(
            sa.text(
                "UPDATE shipment_items SET delivered_quantity = quantity WHERE shipment_id = :s"
            ),
            {"s": sid},
        )
        db.session.commit()
        db.session.remove()
    before = len(movements(client, admin, movement_type="RETURN_IN"))
    response = return_shipment(client, admin, sid, returns_location(client, env))
    assert_error(response, 409, "nothing_to_return")
    assert len(movements(client, admin, movement_type="RETURN_IN")) == before
    assert get_shipment(client, admin, sid)["status"] == "OUT_FOR_DELIVERY"


def test_partial_return_keeps_inventory_consistent(app, client, env, auth_headers):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10, packages=2)["id"]
    first, _ = items_of(client, admin, sid)
    ok(
        attempt(
            client,
            admin,
            sid,
            attempt_data(
                "PARTIAL", items=[{"shipment_item_id": first["id"], "delivered_quantity": "4"}]
            ),
        ),
        201,
    )
    ok(return_shipment(client, auth_headers(SUPERVISOR), sid, returns_location(client, env)))
    assert check_consistency(app) == []
    # The returned units are in inspection (not available) in the RETURNS location.
    rows = [b for b in balances(client, admin) if b["location_code"].endswith("DEVOL")]
    assert sum(Decimal(r["quantity"]) for r in rows) == 6


# --------------------------------------------------------------------------- listing
def test_delivery_state_filter_and_summary_fields(client, env):
    admin = env["admin"]
    pending = out_for_delivery(client, env, 5)
    delivered = out_for_delivery(client, env, 5)
    dispatched = dispatched_shipment(client, env, 5)
    ok(attempt(client, admin, delivered["id"], attempt_data("DELIVERED")), 201)
    failed = out_for_delivery(client, env, 5)
    ok(fail_attempt(client, admin, failed["id"]), 201)
    ok(reschedule(client, admin, failed["id"], "2099-05-06"))
    ok(fail_attempt(client, admin, failed["id"]), 201)
    scheduled = out_for_delivery(client, env, 5)
    ok(fail_attempt(client, admin, scheduled["id"]), 201)
    ok(reschedule(client, admin, scheduled["id"], "2099-05-06"))

    page = ok(
        client.get(
            f"{API}/shipments",
            headers=admin,
            query_string={"delivery_state": "pending", "page_size": 100},
        )
    )
    by_id = {s["id"]: s for s in page["items"]}
    assert pending["id"] in by_id and failed["id"] in by_id
    assert delivered["id"] not in by_id and dispatched["id"] not in by_id
    assert by_id[failed["id"]]["delivery_attempts_count"] == 2
    assert by_id[failed["id"]]["pending_quantity"] == "5.000"
    assert by_id[pending["id"]]["pending_quantity"] == "5.000"
    assert by_id[pending["id"]]["delivered_quantity"] == "0.000"
    # scheduled_for is the date of the reschedule in effect.
    assert by_id[scheduled["id"]]["scheduled_for"] == "2099-05-06"
    assert by_id[scheduled["id"]]["status"] == "OUT_FOR_DELIVERY"
    assert by_id[pending["id"]]["scheduled_for"] is None
    assert_error(
        client.get(f"{API}/shipments", headers=admin, query_string={"delivery_state": "foo"}), 422
    )
    # Status filter combined.
    only = ok(
        client.get(
            f"{API}/shipments",
            headers=admin,
            query_string={"delivery_state": "pending", "status": "FAILED_DELIVERY"},
        )
    )
    assert [s["id"] for s in only["items"]] == [failed["id"]]


def test_customer_follows_delivery_by_tracking_code(client, env, auth_headers):
    admin = env["admin"]
    shipment = out_for_delivery(client, env, 5)
    ok(attempt(client, admin, shipment["id"], attempt_data("DELIVERED")), 201)
    customer = auth_headers(ANDINA_USER)
    found = ok(
        client.get(f"{API}/shipments/by-tracking/{shipment['tracking_code']}", headers=customer)
    )
    assert found["status"] == "DELIVERED"
    assert [e["status"] for e in tracking(client, customer, shipment["id"])][-1] == "DELIVERED"
    view = delivery(client, customer, shipment["id"])
    assert view["attempts"][0]["result"] == "DELIVERED" and view["can_record"] is False
