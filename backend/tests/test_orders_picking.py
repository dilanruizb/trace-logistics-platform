"""Etapa 5 — picking orders: creation (staging validation, nothing to pick, no repeats), assignment,
start / confirm / complete / cancel, mismatches, partial and zero confirmations (difference, BLOCKED
at origin, reservation released, line back to pending), difference review, and consistent balances
and movements (RELOCATION with reference picking_order, reservation moved to DESPACHO)."""

from __future__ import annotations

import pytest

from tests.helpers import ADMIN, ANDINA_USER, AUDITOR, OPERATOR, SUPERVISOR, assert_error
from tests.inventory_helpers import balances, create_location, movements, summary_row
from tests.orders_helpers import (
    API,
    allocate,
    approved_order,
    close_short,
    complete_picking,
    confirm,
    create_picking,
    create_product,
    dispatch_location,
    get_order,
    get_picking,
    has_field_error,
    history,
    ok,
    order_env,
    start_picking,
    stocked,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, auth_headers, make_user, demo_data):
    env = order_env(client, admin_headers, demo_data)
    wh = env["wh"]
    env["pid"] = create_product(client, admin_headers, env["andina"], sku="PK-1")["id"]
    env["pid2"] = create_product(client, admin_headers, env["andina"], sku="PK-2")["id"]
    # Without lots FEFO follows the balance creation: P01 (4) first, then P02 (6).
    stocked(client, admin_headers, env["andina"], wh["warehouse"], wh["P01"], env["pid"], 4)
    stocked(client, admin_headers, env["andina"], wh["warehouse"], wh["P02"], env["pid"], 6)
    stocked(client, admin_headers, env["andina"], wh["warehouse"], wh["P01"], env["pid2"], 3)
    env["supervisor"] = auth_headers(SUPERVISOR)
    env["picker_id"], env["picker"] = make_user("picker@trace.local", role="PICKER")
    env["picker2_id"], env["picker2"] = make_user("picker2@trace.local", role="PICKER")
    env["users"] = demo_data["users"]
    return env


def _order(client, headers, env, lines=None):
    _, order = approved_order(
        client,
        headers,
        env["supervisor"],
        env["wh"]["warehouse"],
        lines or [(env["pid"], 8), (env["pid2"], 3)],
        customer_id=env["andina"],
    )
    return order


def _picking(client, headers, env, order, **extra):
    return ok(create_picking(client, headers, order["id"], env["wh"]["dispatch"], **extra), 201)


def _started(client, headers, env, order=None, **extra):
    order = order or _order(client, headers, env)
    picking = _picking(client, headers, env, order, **extra)
    return order, ok(start_picking(client, headers, picking["id"]))


def _line(picking, sku, location_code=None):
    return next(
        line
        for line in picking["lines"]
        if line["product_sku"] == sku
        and (location_code is None or line["from_location_code"].endswith(location_code))
    )


# =========================================================================== create
def test_create_picking_lines_follow_the_walk(client, admin_headers, env):
    order = _order(client, admin_headers, env)
    picking = _picking(client, admin_headers, env, order)
    assert picking["number"] == "PICK-000001" and picking["status"] == "PENDING"
    assert picking["order_number"] == order["number"]
    assert picking["staging_location_code"].endswith("DESPACHO")
    assert picking["assigned_to"] is None and picking["started_at"] is None
    # One line per reservation allocation, ordered by location code (P01 before P02), then SKU.
    assert [
        (
            line["sequence"],
            line["product_sku"],
            line["from_location_code"][-3:],
            line["quantity_to_pick"],
        )
        for line in picking["lines"]
    ] == [
        (1, "PK-1", "P01", "4.000"),
        (2, "PK-2", "P01", "3.000"),
        (3, "PK-1", "P02", "4.000"),
    ]
    first = picking["lines"][0]
    assert first["status"] == "PENDING" and first["picked_quantity"] == "0.000"
    assert first["unit_of_measure"] == "UNIT" and first["lot_id"] is None
    assert get_order(client, admin_headers, order["id"])["status"] == "IN_PICKING"
    assert get_order(client, admin_headers, order["id"])["picking_orders"] == [
        {"id": picking["id"], "number": "PICK-000001", "status": "PENDING"}
    ]
    # Everything reserved is already in an open picking.
    assert_error(
        create_picking(client, admin_headers, order["id"], env["wh"]["dispatch"]),
        409,
        "nothing_to_pick",
    )


def test_create_picking_for_selected_lines(client, admin_headers, env):
    order = _order(client, admin_headers, env)
    second_line = order["lines"][1]["id"]
    first = _picking(client, admin_headers, env, order, line_ids=[second_line])
    assert [line["product_sku"] for line in first["lines"]] == ["PK-2"]
    second = _picking(client, admin_headers, env, order)
    assert [line["product_sku"] for line in second["lines"]] == ["PK-1", "PK-1"]
    assert_error(
        create_picking(
            client,
            admin_headers,
            order["id"],
            env["wh"]["dispatch"],
            line_ids=["00000000-0000-4000-8000-000000000000"],
        ),
        422,
    )


def test_nothing_to_pick_without_reservations(client, admin_headers, env):
    other = create_product(client, admin_headers, env["andina"], sku="PK-NONE")["id"]
    order = _order(client, admin_headers, env, [(other, 2)])
    assert order["status"] == "BACKORDERED"
    assert_error(
        create_picking(client, admin_headers, order["id"], env["wh"]["dispatch"]),
        409,
        "nothing_to_pick",
    )


def test_invalid_staging_locations(client, admin_headers, env):
    order = _order(client, admin_headers, env)
    wh = env["wh"]
    other = order_env(client, admin_headers, {"andina": env["andina"], "plata": env["plata"]}, "B2")
    blocked = dispatch_location(client, admin_headers, wh["warehouse"], "DESP-BLQ")
    ok(
        client.patch(
            f"{API}/locations/{blocked}", json={"inbound_blocked": True}, headers=admin_headers
        )
    )
    inactive = dispatch_location(client, admin_headers, wh["warehouse"], "DESP-OFF")
    ok(client.post(f"{API}/locations/{inactive}/disable", headers=admin_headers))
    damaged = create_location(
        client, admin_headers, wh["warehouse"], "DANADOS", "SPECIAL", special_purpose="DAMAGED"
    )["id"]

    for staging, status, code in (
        (wh["P01"], 422, "invalid_staging_location"),
        (damaged, 422, "invalid_staging_location"),
        (other["wh"]["dispatch"], 422, "invalid_staging_location"),
        (blocked, 409, "location_inbound_blocked"),
        (inactive, 409, "location_inactive"),
        ("00000000-0000-4000-8000-000000000000", 422, None),
    ):
        error = assert_error(
            create_picking(client, admin_headers, order["id"], staging), status, code
        )
        assert has_field_error(error, "staging_location_id"), error
    assert_error(
        client.post(f"{API}/orders/{order['id']}/picking-orders", json={}, headers=admin_headers),
        422,
    )
    assert get_order(client, admin_headers, order["id"])["status"] == "RESERVED"


# =========================================================================== assignment / start
def test_assignable_users_and_assign(client, admin_headers, env):
    order = _order(client, admin_headers, env)
    picking = _picking(client, admin_headers, env, order)
    users = ok(
        client.get(f"{API}/picking-orders/{picking['id']}/assignable-users", headers=admin_headers)
    )
    ids = {u["id"] for u in users}
    expected = {
        str(env["users"][ADMIN]),
        str(env["users"][SUPERVISOR]),
        str(env["users"][OPERATOR]),  # WAREHOUSE_OPERATOR scoped to Andina
        str(env["picker_id"]),
        str(env["picker2_id"]),
    }
    assert ids == expected
    assert all(set(u) == {"id", "full_name"} for u in users)

    url = f"{API}/picking-orders/{picking['id']}/assign"
    assigned = ok(
        client.post(url, json={"assigned_to_id": env["picker_id"]}, headers=admin_headers)
    )
    assert assigned["assigned_to"]["id"] == str(env["picker_id"])
    for user_id in (
        env["users"][AUDITOR],
        env["users"][ANDINA_USER],
        "00000000-0000-4000-8000-000000000000",
    ):
        error = assert_error(
            client.post(url, json={"assigned_to_id": str(user_id)}, headers=admin_headers),
            422,
            "invalid_assignee",
        )
        assert has_field_error(error, "assigned_to_id")
    assert_error(client.post(url, json={}, headers=admin_headers), 422)
    # Picking users cannot (re)assign.
    assert_error(
        client.post(url, json={"assigned_to_id": str(env["picker2_id"])}, headers=env["picker"]),
        403,
        "forbidden",
    )


def test_assignable_users_respect_customer_scope(client, admin_headers, env):
    plata_pid = create_product(client, admin_headers, env["plata"], sku="PK-PLATA")["id"]
    wh = env["wh"]
    stocked(client, admin_headers, env["plata"], wh["warehouse"], wh["P03"], plata_pid, 2)
    _, order = approved_order(
        client,
        admin_headers,
        env["supervisor"],
        wh["warehouse"],
        [(plata_pid, 2)],
        customer_id=env["plata"],
    )
    picking = _picking(client, admin_headers, env, order)
    users = ok(
        client.get(f"{API}/picking-orders/{picking['id']}/assignable-users", headers=admin_headers)
    )
    assert str(env["users"][OPERATOR]) not in {u["id"] for u in users}  # Andina-only operator
    assert_error(
        create_picking(
            client,
            admin_headers,
            order["id"],
            wh["dispatch"],
            assigned_to_id=env["users"][OPERATOR],
        ),
        422,
        "invalid_assignee",
    )


def test_start_assigned_to_other(client, admin_headers, env):
    order = _order(client, admin_headers, env)
    picking = _picking(client, admin_headers, env, order, assigned_to_id=env["picker_id"])
    assert picking["assigned_to"]["id"] == str(env["picker_id"])
    assert_error(
        start_picking(client, env["picker2"], picking["id"]), 403, "picking_assigned_to_other"
    )
    started = ok(start_picking(client, env["picker"], picking["id"]))
    assert started["status"] == "IN_PROGRESS" and started["started_at"]
    assert_error(start_picking(client, env["picker"], picking["id"]), 409, "picking_not_pending")
    line = started["lines"][0]
    assert_error(
        confirm(client, env["picker2"], picking["id"], line["id"], line["quantity_to_pick"]),
        403,
        "picking_assigned_to_other",
    )
    # Reassigning an open picking order is allowed; supervisors (picking.manage) may operate it.
    ok(confirm(client, admin_headers, picking["id"], line["id"], line["quantity_to_pick"]))


def test_unassigned_picking_is_taken_by_who_starts(client, admin_headers, env):
    order = _order(client, admin_headers, env)
    picking = _picking(client, admin_headers, env, order)
    started = ok(start_picking(client, env["picker"], picking["id"]))
    assert started["assigned_to"]["id"] == str(env["picker_id"])
    # PICKER cannot create picking orders (picking.manage).
    assert_error(
        create_picking(client, env["picker"], order["id"], env["wh"]["dispatch"]), 403, "forbidden"
    )


def test_confirm_requires_in_progress(client, admin_headers, env):
    order = _order(client, admin_headers, env)
    picking = _picking(client, admin_headers, env, order)
    line = picking["lines"][0]
    assert_error(
        confirm(client, admin_headers, picking["id"], line["id"], 1, difference_reason="OTHER"),
        409,
        "picking_not_in_progress",
    )
    assert_error(
        complete_picking(client, admin_headers, picking["id"]), 409, "picking_not_in_progress"
    )


# =========================================================================== confirm
def test_confirm_full_line_moves_with_reservation(client, admin_headers, env):
    order, picking = _started(client, admin_headers, env)
    wh = env["wh"]
    line = _line(picking, "PK-1", "P02")
    confirmed = ok(
        confirm(client, admin_headers, picking["id"], line["id"], "4", from_location_id=wh["P02"])
    )
    line = _line(confirmed, "PK-1", "P02")
    assert (line["status"], line["picked_quantity"], line["short_quantity"]) == (
        "PICKED",
        "4.000",
        "0.000",
    )
    assert line["picked_by"]["full_name"] == "Admin TRACE" and line["picked_at"]

    [moved] = movements(client, admin_headers, reference_type="picking_order")
    assert moved["movement_type"] == "RELOCATION" and moved["quantity"] == "4.000"
    assert moved["reference_id"] == picking["id"] and moved["reference_number"] == picking["number"]
    assert moved["from_location_id"] == wh["P02"] and moved["to_location_id"] == wh["dispatch"]
    rows = {
        r["location_id"]: (r["quantity"], r["reserved_quantity"])
        for r in balances(client, admin_headers, product_id=env["pid"])
    }
    assert rows == {
        wh["P01"]: ("4.000", "4.000"),
        wh["P02"]: ("2.000", "0.000"),
        wh["dispatch"]: ("4.000", "4.000"),
    }
    detail = get_order(client, admin_headers, order["id"])
    order_line = detail["lines"][0]
    assert order_line["picked_quantity"] == "4.000"
    assert order_line["reserved_quantity"] == "4.000"  # reserved and not yet picked
    assert order_line["pending_quantity"] == "4.000"
    reservation = ok(
        client.get(
            f"{API}/inventory/reservations/{order_line['reservation_id']}", headers=admin_headers
        )
    )
    assert reservation["quantity"] == "8.000"
    assert sorted((a["location_id"], a["quantity"]) for a in reservation["allocations"]) == sorted(
        [(wh["P01"], "4.000"), (wh["dispatch"], "4.000")]
    )
    assert_error(
        confirm(client, admin_headers, picking["id"], line["id"], "4"),
        409,
        "picking_line_already_confirmed",
    )


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"picked": "5"}, 422, "validation_error"),  # more than to pick
        ({"picked": "-1"}, 422, "validation_error"),
        ({"picked": "1.5", "difference_reason": "OTHER"}, 422, "validation_error"),
        ({"picked": "2"}, 422, "validation_error"),  # short without reason
        ({"picked": "2", "difference_reason": "LOST"}, 422, "validation_error"),
        ({"picked": "4", "foo": "x"}, 422, "validation_error"),
    ],
)
def test_confirm_validation(client, admin_headers, env, body, status, code):
    _, picking = _started(client, admin_headers, env)
    line = _line(picking, "PK-1", "P01")
    body = dict(body)
    picked = body.pop("picked")
    error = assert_error(
        confirm(client, admin_headers, picking["id"], line["id"], picked, **body), status, code
    )
    if "difference_reason" not in body and picked == "2":
        assert has_field_error(error, "difference_reason")
    assert movements(client, admin_headers, reference_type="picking_order") == []


def test_picking_mismatch(client, admin_headers, env):
    _, picking = _started(client, admin_headers, env)
    wh = env["wh"]
    line = _line(picking, "PK-1", "P01")
    for extra, field in (
        ({"from_location_id": wh["P02"]}, "from_location_id"),
        ({"lot_id": "00000000-0000-4000-8000-000000000000"}, "lot_id"),
        ({"serial_id": "00000000-0000-4000-8000-000000000000"}, "serial_id"),
    ):
        error = assert_error(
            confirm(client, admin_headers, picking["id"], line["id"], "4", **extra),
            409,
            "picking_mismatch",
        )
        assert has_field_error(error, field)
    assert ok(
        confirm(client, admin_headers, picking["id"], line["id"], "4", from_location_id=wh["P01"])
    )


def test_picking_mismatch_lot_and_serial(client, admin_headers, env):
    wh = env["wh"]
    lot_pid = create_product(
        client, admin_headers, env["andina"], sku="PK-LOT", tracking_type="LOT"
    )["id"]
    serial_pid = create_product(
        client, admin_headers, env["andina"], sku="PK-SER", tracking_type="SERIAL"
    )["id"]
    stocked(
        client, admin_headers, env["andina"], wh["warehouse"], wh["P03"], lot_pid, 3, lot_code="L-A"
    )
    stocked(
        client, admin_headers, env["andina"], wh["warehouse"], wh["P03"], lot_pid, 3, lot_code="L-B"
    )
    stocked(
        client,
        admin_headers,
        env["andina"],
        wh["warehouse"],
        wh["P03"],
        serial_pid,
        2,
        serial_numbers=["S-1", "S-2"],
    )
    order = _order(client, admin_headers, env, [(lot_pid, 2), (serial_pid, 1)])
    _, picking = _started(client, admin_headers, env, order)
    lot_line = _line(picking, "PK-LOT")
    serial_line = _line(picking, "PK-SER")
    lots = {r["lot_code"]: r["lot_id"] for r in balances(client, admin_headers, product_id=lot_pid)}
    serials = {
        r["serial_number"]: r["serial_id"]
        for r in balances(client, admin_headers, product_id=serial_pid)
    }
    other_lot = lots["L-B"] if lot_line["lot_code"] == "L-A" else lots["L-A"]
    other_serial = serials["S-2"] if serial_line["serial_number"] == "S-1" else serials["S-1"]
    assert_error(
        confirm(client, admin_headers, picking["id"], lot_line["id"], "2", lot_id=other_lot),
        409,
        "picking_mismatch",
    )
    assert_error(
        confirm(
            client, admin_headers, picking["id"], serial_line["id"], "1", serial_id=other_serial
        ),
        409,
        "picking_mismatch",
    )
    ok(
        confirm(
            client, admin_headers, picking["id"], lot_line["id"], "2", lot_id=lot_line["lot_id"]
        )
    )
    ok(
        confirm(
            client,
            admin_headers,
            picking["id"],
            serial_line["id"],
            "1",
            serial_id=serial_line["serial_id"],
        )
    )
    assert ok(complete_picking(client, admin_headers, picking["id"]))["status"] == "COMPLETED"
    assert get_order(client, admin_headers, order["id"])["status"] == "PICKED"


def test_partial_confirmation_blocks_the_missing_quantity(client, admin_headers, env):
    order, picking = _started(client, admin_headers, env)
    wh = env["wh"]
    line = _line(picking, "PK-1", "P01")
    result = ok(
        confirm(
            client,
            admin_headers,
            picking["id"],
            line["id"],
            "1",
            difference_reason="DAMAGED",
            difference_notes="Cajas rotas",
        )
    )
    line = _line(result, "PK-1", "P01")
    assert (line["status"], line["picked_quantity"], line["short_quantity"]) == (
        "PARTIAL",
        "1.000",
        "3.000",
    )
    assert line["difference_reason"] == "DAMAGED" and line["difference_notes"] == "Cajas rotas"

    rows = {
        (r["location_id"], r["stock_status"]): (r["quantity"], r["reserved_quantity"])
        for r in balances(client, admin_headers, product_id=env["pid"])
    }
    assert rows[(wh["P01"], "BLOCKED")] == ("3.000", "0.000")
    assert rows[(wh["dispatch"], "AVAILABLE")] == ("1.000", "1.000")
    assert (wh["P01"], "AVAILABLE") not in rows
    status_change = movements(
        client, admin_headers, reference_type="picking_order", movement_type="STATUS_CHANGE"
    )
    assert [m["quantity"] for m in status_change] == ["3.000"]
    assert "DAMAGED" in status_change[0]["reason"]

    [difference] = ok(client.get(f"{API}/picking-differences", headers=admin_headers))["items"]
    assert difference["number"] == "DPK-000001"
    assert (
        difference["expected_quantity"],
        difference["picked_quantity"],
        difference["missing_quantity"],
    ) == (
        "4.000",
        "1.000",
        "3.000",
    )
    assert difference["reason"] == "DAMAGED" and difference["reviewed"] is False
    assert difference["product_sku"] == "PK-1" and difference["location_id"] == wh["P01"]
    assert difference["order_number"] == order["number"]

    # Order line: 8 approved, 1 picked, 4 reserved (P02) pending, 3 back to unreserved.
    order_line = get_order(client, admin_headers, order["id"])["lines"][0]
    assert order_line["picked_quantity"] == "1.000"
    assert order_line["reserved_quantity"] == "4.000"
    assert order_line["pending_quantity"] == "7.000"
    # The blocked units are not available for orders: allocate finds nothing more.
    for other in result["lines"]:
        if other["status"] == "PENDING":
            ok(
                confirm(
                    client, admin_headers, picking["id"], other["id"], other["quantity_to_pick"]
                )
            )
    ok(complete_picking(client, admin_headers, picking["id"]))
    assert get_order(client, admin_headers, order["id"])["status"] == "PARTIALLY_PICKED"
    # Re-allocation: the BLOCKED units are never taken; the 2 free units left at P02 are (the
    # same reservation is extended).
    allocated = ok(allocate(client, admin_headers, order["id"]))
    reallocated = allocated["lines"][0]
    assert reallocated["reserved_quantity"] == "2.000"
    assert reallocated["reservation_id"] == order_line["reservation_id"]
    closed = ok(close_short(client, admin_headers, order["id"], "Mercadería dañada"))
    assert (
        closed["status"] == "PARTIALLY_PICKED" and closed["lines"][0]["short_quantity"] == "1.000"
    )
    # A second picking order takes the new reservation and completes the order.
    again = _picking(client, admin_headers, env, order)
    assert [(line["from_location_id"], line["quantity_to_pick"]) for line in again["lines"]] == [
        (wh["P02"], "2.000")
    ]
    ok(start_picking(client, admin_headers, again["id"]))
    ok(confirm(client, admin_headers, again["id"], again["lines"][0]["id"], "2"))
    ok(complete_picking(client, admin_headers, again["id"]))
    final = get_order(client, admin_headers, order["id"])
    assert final["status"] == "PICKED"
    assert (final["lines"][0]["picked_quantity"], final["lines"][0]["short_quantity"]) == (
        "7.000",
        "1.000",
    )
    [staged] = balances(client, admin_headers, product_id=env["pid"], location_id=wh["dispatch"])
    assert (staged["quantity"], staged["reserved_quantity"]) == ("7.000", "7.000")


def test_zero_confirmation_releases_reservation(client, admin_headers, env):
    order = _order(client, admin_headers, env, [(env["pid2"], 3)])
    _, picking = _started(client, admin_headers, env, order)
    line = picking["lines"][0]
    result = ok(
        confirm(
            client, admin_headers, picking["id"], line["id"], "0", difference_reason="NOT_FOUND"
        )
    )
    assert result["lines"][0]["status"] == "SHORT"
    detail = get_order(client, admin_headers, order["id"])
    order_line = detail["lines"][0]
    assert order_line["reservation_id"] is None and order_line["reserved_quantity"] == "0.000"
    assert order_line["pending_quantity"] == "3.000"
    assert detail["status"] == "IN_PICKING"
    ok(complete_picking(client, admin_headers, picking["id"]))
    assert get_order(client, admin_headers, order["id"])["status"] == "BACKORDERED"
    row = summary_row(client, admin_headers, env["pid2"], env["wh"]["warehouse"])
    assert row["reserved_quantity"] == "0.000" and row["available_quantity"] == "0.000"
    events = [e["event_type"] for e in history(client, admin_headers, order["id"])]
    assert events[-2:] == ["picking_difference", "picking_completed"]
    # Closing everything as short with nothing picked cancels the order.
    assert ok(close_short(client, admin_headers, order["id"]))["status"] == "CANCELLED"


def test_outbound_blocked_origin_rejects_confirmation(client, admin_headers, env):
    _, picking = _started(client, admin_headers, env)
    wh = env["wh"]
    ok(
        client.patch(
            f"{API}/locations/{wh['P01']}", json={"outbound_blocked": True}, headers=admin_headers
        )
    )
    line = _line(picking, "PK-1", "P01")
    assert_error(
        confirm(client, admin_headers, picking["id"], line["id"], "4"),
        409,
        "location_outbound_blocked",
    )
    assert movements(client, admin_headers, reference_type="picking_order") == []


def test_complete_requires_all_lines(client, admin_headers, env):
    order, picking = _started(client, admin_headers, env)
    error = assert_error(
        complete_picking(client, admin_headers, picking["id"]), 409, "picking_lines_pending"
    )
    assert len(error["details"]["pending_line_ids"]) == 3
    for line in picking["lines"]:
        ok(confirm(client, admin_headers, picking["id"], line["id"], line["quantity_to_pick"]))
    completed = ok(complete_picking(client, admin_headers, picking["id"]))
    assert completed["status"] == "COMPLETED" and completed["completed_at"]
    assert_error(
        complete_picking(client, admin_headers, picking["id"]), 409, "picking_not_in_progress"
    )
    assert_error(
        client.post(
            f"{API}/picking-orders/{picking['id']}/assign",
            json={"assigned_to_id": str(env["picker_id"])},
            headers=admin_headers,
        ),
        409,
        "picking_not_open",
    )
    assert_error(start_picking(client, admin_headers, picking["id"]), 409, "picking_not_pending")
    assert_error(
        client.post(
            f"{API}/picking-orders/{picking['id']}/cancel",
            json={"reason": "x"},
            headers=admin_headers,
        ),
        409,
        "picking_not_cancellable",
    )
    detail = get_order(client, admin_headers, order["id"])
    assert detail["status"] == "PICKED" and detail["ready_for_dispatch"] is True
    assert all(line["pending_quantity"] == "0.000" for line in detail["lines"])


# =========================================================================== cancel
def test_cancel_picking_keeps_pending_reserved(client, admin_headers, env):
    order, picking = _started(client, admin_headers, env)
    wh = env["wh"]
    picked_line = _line(picking, "PK-2")
    ok(confirm(client, admin_headers, picking["id"], picked_line["id"], "3"))
    url = f"{API}/picking-orders/{picking['id']}/cancel"
    assert_error(client.post(url, json={}, headers=admin_headers), 422)
    assert_error(client.post(url, json={"reason": "x"}, headers=env["picker"]), 403, "forbidden")
    cancelled = ok(client.post(url, json={"reason": "Turno terminado"}, headers=admin_headers))
    assert cancelled["status"] == "CANCELLED" and cancelled["cancelled_reason"] == "Turno terminado"
    assert sorted(line["status"] for line in cancelled["lines"]) == [
        "CANCELLED",
        "CANCELLED",
        "PICKED",
    ]
    assert_error(
        client.post(url, json={"reason": "x"}, headers=admin_headers),
        409,
        "picking_not_cancellable",
    )

    detail = get_order(client, admin_headers, order["id"])
    assert detail["status"] == "PARTIALLY_PICKED"
    assert detail["lines"][0]["reserved_quantity"] == "8.000"  # still reserved at P01/P02
    # The goods already picked stay at DESPACHO, reserved for the order.
    [staged] = balances(client, admin_headers, product_id=env["pid2"], location_id=wh["dispatch"])
    assert (staged["quantity"], staged["reserved_quantity"]) == ("3.000", "3.000")
    # The cancelled lines can be picked again.
    again = _picking(client, admin_headers, env, order)
    assert [(line["product_sku"], line["quantity_to_pick"]) for line in again["lines"]] == [
        ("PK-1", "4.000"),
        ("PK-1", "4.000"),
    ]


# =========================================================================== differences
def test_review_difference(client, admin_headers, auth_headers, env):
    order, picking = _started(client, admin_headers, env)
    line = _line(picking, "PK-2")
    ok(
        confirm(
            client,
            admin_headers,
            picking["id"],
            line["id"],
            "2",
            difference_reason="WRONG_QUANTITY",
        )
    )
    [difference] = ok(
        client.get(
            f"{API}/picking-differences", query_string={"reviewed": "false"}, headers=admin_headers
        )
    )["items"]
    url = f"{API}/picking-differences/{difference['id']}/review"
    assert_error(client.post(url, json={}, headers=admin_headers), 422)
    assert_error(client.post(url, json={"notes": "ok"}, headers=env["picker"]), 403, "forbidden")
    assert_error(
        client.post(url, json={"notes": "ok"}, headers=auth_headers(ANDINA_USER)),
        403,
        "internal_user_required",
    )
    reviewed = ok(client.post(url, json={"notes": "Conteo verificado"}, headers=env["supervisor"]))
    assert reviewed["reviewed"] is True and reviewed["review_notes"] == "Conteo verificado"
    assert reviewed["reviewed_by"]["full_name"] == "Sofía Supervisora" and reviewed["reviewed_at"]
    assert_error(
        client.post(url, json={"notes": "otra"}, headers=admin_headers),
        409,
        "difference_already_reviewed",
    )
    assert (
        ok(
            client.get(
                f"{API}/picking-differences",
                query_string={"reviewed": "false"},
                headers=admin_headers,
            )
        )["items"]
        == []
    )
    listed = ok(
        client.get(
            f"{API}/picking-differences",
            query_string={"order_id": order["id"]},
            headers=env["picker"],
        )
    )["items"]
    assert [d["id"] for d in listed] == [difference["id"]]
    assert (
        history(client, admin_headers, order["id"])[-1]["event_type"]
        == "picking_difference_reviewed"
    )


def test_picking_lists(client, admin_headers, env):
    order = _order(client, admin_headers, env)
    mine = _picking(
        client,
        admin_headers,
        env,
        order,
        line_ids=[order["lines"][0]["id"]],
        assigned_to_id=env["picker_id"],
    )
    other = _picking(client, admin_headers, env, order)

    def numbers(headers, **params):
        page = ok(client.get(f"{API}/picking-orders", query_string=params, headers=headers))
        return [item["number"] for item in page["items"]]

    assert numbers(admin_headers) == [other["number"], mine["number"]]
    assert numbers(env["picker"], assigned_to_me="true") == [mine["number"]]
    assert numbers(env["picker"], assigned_to_me="false") == [other["number"]]
    assert numbers(admin_headers, status="IN_PROGRESS") == []
    assert numbers(admin_headers, q=order["number"]) == [other["number"], mine["number"]]
    assert numbers(admin_headers, order_id=order["id"]) == [other["number"], mine["number"]]
    assert get_picking(client, env["picker"], mine["id"])["id"] == mine["id"]
    assert_error(
        client.get(
            f"{API}/picking-orders/00000000-0000-4000-8000-000000000000", headers=admin_headers
        ),
        404,
    )
