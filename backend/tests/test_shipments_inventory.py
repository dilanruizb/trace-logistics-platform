"""Etapa 6 — inventory consistency of dispatches and returns: SHIPMENT_OUT consumes the order
reservation (balance and movement in the same transaction), goods are never duplicated (physical
stock drops, ``outbound_in_transit_quantity`` carries them), RETURN_IN goes to a RETURNS location
as INSPECTION, those movements are not reversible and ``check_consistency`` detects tampering."""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import SUPERVISOR, assert_error
from tests.inventory_helpers import (
    balances,
    check_consistency,
    create_location,
    movements,
    summary_row,
)
from tests.orders_helpers import cancel_order, get_order
from tests.shipments_helpers import (
    API,
    D,
    confirm_dispatch,
    create_dispatch,
    get_shipment,
    make_carrier,
    ok,
    ready_shipment,
    ship_env,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data)
    env["admin"] = admin_headers
    env["wid"] = env["wh"]["warehouse"]
    return env


def _dispatch(client, env, quantity, **kwargs):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], quantity, **kwargs)
    dispatch = ok(
        create_dispatch(client, admin, env["wid"], env["carrier"]["id"], [shipment["id"]]), 201
    )
    ok(confirm_dispatch(client, admin, dispatch["id"]))
    return get_shipment(client, admin, shipment["id"]), dispatch


def _staging(client, env):
    """Balance rows of the dispatch staging location (DESPACHO)."""
    return [b for b in balances(client, env["admin"]) if b["location_code"].endswith("DESPACHO")]


def _reservations(client, env):
    return ok(
        client.get(
            f"{API}/inventory/reservations", query_string={"page_size": 100}, headers=env["admin"]
        )
    )["items"]


def _returns(client, env):
    return create_location(
        client, env["admin"], env["wid"], "DEVOL", "SPECIAL", special_purpose="RETURNS"
    )["id"]


def _return(client, env, shipment_id, location_id, reason="Rechazado"):
    return client.post(
        f"{API}/shipments/{shipment_id}/return",
        json={"location_id": location_id, "reason": reason},
        headers=env["admin"],
    )


def _count(app, sql):
    with app.app_context():
        try:
            return db.session.scalar(sa.text(sql))
        finally:
            db.session.remove()


# ----------------------------------------------------------------------------- SHIPMENT_OUT
def test_partial_dispatch_consumes_reservation_and_stock(client, env):
    admin = env["admin"]
    [before] = _staging(client, env)
    assert before["quantity"] == "10.000" and before["reserved_quantity"] == "10.000"
    [reservation] = _reservations(client, env)
    assert reservation["quantity"] == "10.000" and reservation["status"] == "ACTIVE"

    shipment, _ = _dispatch(client, env, 4)

    [after] = _staging(client, env)
    assert after["quantity"] == "6.000" and after["reserved_quantity"] == "6.000"
    assert after["available_quantity"] == "0.000"
    [reservation] = _reservations(client, env)
    assert reservation["quantity"] == "6.000" and reservation["status"] == "ACTIVE"
    assert [a["quantity"] for a in reservation["allocations"]] == ["6.000"]
    [out] = movements(client, admin, movement_type="SHIPMENT_OUT")
    assert out["quantity"] == "4.000" and out["from_status"] == "AVAILABLE"
    assert out["from_location_code"].endswith("DESPACHO")
    assert out["to_location_id"] is None and out["to_status"] is None
    assert out["reference_type"] == "shipment" and out["reference_id"] == shipment["id"]
    assert out["reference_number"] == shipment["number"]
    assert out["product_sku"] == "SH-1" and out["customer_id"] == str(env["andina"])
    line = get_order(client, admin, env["order"]["id"])["lines"][0]
    assert line["shipped_quantity"] == "4.000" and line["returned_quantity"] == "0.000"
    assert get_order(client, admin, env["order"]["id"])["status"] == "PARTIALLY_SHIPPED"


def test_full_dispatch_consumes_the_reservation(client, env):
    admin = env["admin"]
    _dispatch(client, env, 10)
    assert _staging(client, env) == [] or all(D(b["quantity"]) == 0 for b in _staging(client, env))
    reservations = _reservations(client, env)
    assert [r["status"] for r in reservations] == ["CONSUMED"]
    assert reservations[0]["consumed_at"] is not None
    order = get_order(client, admin, env["order"]["id"])
    assert order["status"] == "SHIPPED" and order["lines"][0]["shipped_quantity"] == "10.000"


def test_no_duplicated_stock_physical_vs_outbound_in_transit(client, env):
    admin = env["admin"]
    wid, pid = env["wid"], env["product"]["id"]
    row = summary_row(client, admin, pid, wid)
    assert row["physical_quantity"] == "10.000" and row["outbound_in_transit_quantity"] == "0.000"
    _dispatch(client, env, 4)
    row = summary_row(client, admin, pid, wid)
    assert row["physical_quantity"] == "6.000"  # what left is not physical stock anywhere
    assert row["outbound_in_transit_quantity"] == "4.000"
    assert row["reserved_quantity"] == "6.000" and row["available_quantity"] == "0.000"
    assert row["in_transit_quantity"] == "0.000"  # transfers between warehouses: untouched
    # Sum of balances == physical.
    assert sum(D(b["quantity"]) for b in balances(client, admin, product_id=pid)) == D("6")
    _dispatch(client, env, 6)
    row = summary_row(client, admin, pid, wid)
    assert row["physical_quantity"] == "0.000" and row["outbound_in_transit_quantity"] == "10.000"


def test_outbound_in_transit_ends_with_return(client, env):
    admin = env["admin"]
    shipment, _ = _dispatch(client, env, 4)
    pid, wid = env["product"]["id"], env["wid"]
    assert summary_row(client, admin, pid, wid)["outbound_in_transit_quantity"] == "4.000"
    ok(_return(client, env, shipment["id"], _returns(client, env)))
    row = summary_row(client, admin, pid, wid)
    assert row["outbound_in_transit_quantity"] == "0.000"
    assert row["physical_quantity"] == "10.000" and row["inspection_quantity"] == "4.000"


def test_failed_confirmation_changes_nothing(client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    dispatch = ok(
        create_dispatch(client, admin, env["wid"], env["carrier"]["id"], [shipment["id"]]), 201
    )
    ok(
        client.patch(
            f"{API}/locations/{env['wh']['dispatch']}",
            json={"outbound_blocked": True},
            headers=admin,
        )
    )
    assert_error(confirm_dispatch(client, admin, dispatch["id"]), 409, "location_outbound_blocked")
    [balance] = _staging(client, env)
    assert balance["quantity"] == "10.000" and balance["reserved_quantity"] == "10.000"
    assert movements(client, admin, movement_type="SHIPMENT_OUT") == []
    line = get_order(client, admin, env["order"]["id"])["lines"][0]
    assert line["shipped_quantity"] == "0.000"
    assert get_shipment(client, admin, shipment["id"])["status"] == "READY"
    assert ok(client.get(f"{API}/dispatches/{dispatch['id']}", headers=admin))["status"] == "OPEN"


def test_dispatch_of_several_shipments_creates_one_movement_per_shipment_item(client, env):
    admin = env["admin"]
    a = ready_shipment(client, admin, env["order"], env["carrier"], 3)
    b = ready_shipment(client, admin, env["order"], env["carrier"], 7)
    dispatch = ok(
        create_dispatch(client, admin, env["wid"], env["carrier"]["id"], [a["id"], b["id"]]), 201
    )
    ok(confirm_dispatch(client, admin, dispatch["id"]))
    moves = movements(client, admin, movement_type="SHIPMENT_OUT")
    assert {(m["reference_number"], m["quantity"]) for m in moves} == {
        (a["number"], "3.000"),
        (b["number"], "7.000"),
    }
    assert get_order(client, admin, env["order"]["id"])["status"] == "SHIPPED"


# ----------------------------------------------------------------------------- not reversible
def test_shipment_movements_are_not_reversible(client, env):
    admin = env["admin"]
    shipment, _ = _dispatch(client, env, 4)
    [out] = movements(client, admin, movement_type="SHIPMENT_OUT")
    assert_error(
        client.post(
            f"{API}/inventory/movements/{out['id']}/reverse", json={"reason": "x"}, headers=admin
        ),
        409,
        "movement_not_reversible",
    )
    ok(_return(client, env, shipment["id"], _returns(client, env)))
    [back] = movements(client, admin, movement_type="RETURN_IN")
    assert_error(
        client.post(
            f"{API}/inventory/movements/{back['id']}/reverse", json={"reason": "x"}, headers=admin
        ),
        409,
        "movement_not_reversible",
    )
    assert movements(client, admin, movement_type="REVERSAL") == []


def test_shipment_out_movements_are_immutable_in_the_database(app, client, env):
    _dispatch(client, env, 4)
    with app.app_context():
        for sql in (
            "UPDATE inventory_movements SET quantity = 1 WHERE movement_type = 'SHIPMENT_OUT'",
            "DELETE FROM inventory_movements WHERE movement_type = 'SHIPMENT_OUT'",
        ):
            with pytest.raises(sa.exc.DBAPIError):
                db.session.execute(sa.text(sql))
            db.session.rollback()
        db.session.remove()


def test_database_checks_shipment_movement_sides(app, client, env):
    """SHIPMENT_OUT has only a from-side, RETURN_IN only a to-side (CHECK constraint)."""
    shipment, _ = _dispatch(client, env, 4)
    ok(_return(client, env, shipment["id"], _returns(client, env)))
    with app.app_context():
        sql = (
            "INSERT INTO inventory_movements (id, movement_type, customer_id, product_id, "
            "quantity, from_location_id, from_status, to_location_id, to_status) "
            "SELECT gen_random_uuid(), :t, customer_id, product_id, 1, "
            "from_location_id, 'AVAILABLE', to_location_id, 'AVAILABLE' "
            "FROM inventory_movements WHERE movement_type = 'SHIPMENT_OUT'"
        )
        with pytest.raises(sa.exc.IntegrityError) as excinfo:
            db.session.execute(sa.text(sql), {"t": "SHIPMENT_OUT"})
        assert "ck_inventory_movements" in str(excinfo.value)
        db.session.rollback()
        db.session.remove()


# ----------------------------------------------------------------------------- returns
def test_return_goes_to_returns_location_in_inspection(client, env):
    admin = env["admin"]
    shipment, _ = _dispatch(client, env, 4)
    location = _returns(client, env)
    ok(_return(client, env, shipment["id"], location, "Destinatario ausente"))

    [back] = movements(client, admin, movement_type="RETURN_IN")
    assert back["quantity"] == "4.000" and back["to_status"] == "INSPECTION"
    assert back["to_location_id"] == location and back["from_location_id"] is None
    assert back["reference_type"] == "shipment" and back["reference_number"] == shipment["number"]
    assert back["reason"] == "Destinatario ausente"
    returned = [b for b in balances(client, admin) if b["location_id"] == location]
    assert [(b["stock_status"], b["quantity"], b["reserved_quantity"]) for b in returned] == [
        ("INSPECTION", "4.000", "0.000")
    ]
    # Never directly available, and not back in the order's reservation.
    assert all(b["stock_status"] != "AVAILABLE" for b in returned)
    [reservation] = _reservations(client, env)
    assert reservation["quantity"] == "6.000"
    order = get_order(client, admin, env["order"]["id"])
    assert order["lines"][0]["returned_quantity"] == "4.000"
    assert order["lines"][0]["shipped_quantity"] == "4.000"
    # The shipment's own items stay as a record.
    assert get_shipment(client, admin, shipment["id"])["items_summary"][0]["quantity"] == "4.000"


def test_return_location_validation(client, env):
    admin = env["admin"]
    shipment, _ = _dispatch(client, env, 4)
    # Wrong kind of location.
    assert_error(
        _return(client, env, shipment["id"], env["wh"]["P01"]), 422, "invalid_return_location"
    )
    # Inactive / blocked-for-entry RETURNS location.
    location = _returns(client, env)
    ok(client.patch(f"{API}/locations/{location}", json={"inbound_blocked": True}, headers=admin))
    assert _return(client, env, shipment["id"], location).status_code in (409, 422)
    assert get_shipment(client, admin, shipment["id"])["status"] == "DISPATCHED"
    assert movements(client, admin, movement_type="RETURN_IN") == []
    # A RETURNS location of another warehouse.
    other = ok(
        client.post(f"{API}/warehouses", json={"code": "DEP9", "name": "Otro"}, headers=admin), 201
    )
    foreign = create_location(
        client, admin, other["id"], "DEVOL", "SPECIAL", special_purpose="RETURNS"
    )["id"]
    assert _return(client, env, shipment["id"], foreign).status_code in (404, 409, 422)
    assert get_shipment(client, admin, shipment["id"])["status"] == "DISPATCHED"


def test_returned_goods_are_released_with_inventory_operations(client, env):
    """Etapa 4 operations take them out of INSPECTION (status change to AVAILABLE)."""
    admin = env["admin"]
    shipment, _ = _dispatch(client, env, 4)
    location = _returns(client, env)
    ok(_return(client, env, shipment["id"], location))
    moves = ok(
        client.post(
            f"{API}/inventory/status-changes",
            json={
                "product_id": env["product"]["id"],
                "location_id": location,
                "quantity": 4,
                "from_status": "INSPECTION",
                "to_status": "AVAILABLE",
                "reason": "Inspección OK",
            },
            headers=admin,
        ),
        201,
    )
    assert moves[0]["movement_type"] == "STATUS_CHANGE"
    rows = {
        b["stock_status"]: b["quantity"]
        for b in balances(client, admin)
        if b["location_id"] == location
    }
    assert rows.get("AVAILABLE") == "4.000" and rows.get("INSPECTION", "0.000") == "0.000"


def test_second_shipment_after_return_of_first(client, env):
    """A returned shipment does not make its quantity packable again (the goods left the order's
    reserved stock): the order has nothing more to ship."""
    admin = env["admin"]
    shipment, _ = _dispatch(client, env, 10)
    ok(_return(client, env, shipment["id"], _returns(client, env)))
    order = get_order(client, admin, env["order"]["id"])
    assert order["status"] in ("SHIPPED", "PARTIALLY_SHIPPED", "PICKED")
    from tests.shipments_helpers import create_shipment

    assert_error(
        create_shipment(client, admin, order["id"], env["carrier"]),
        409,
        "order_not_ready_for_dispatch",
    )


# ----------------------------------------------------------------------------- consistency checker
def test_check_consistency_is_clean_after_the_whole_flow(app, client, env):
    shipment, _ = _dispatch(client, env, 4)
    _dispatch(client, env, 6)
    ok(_return(client, env, shipment["id"], _returns(client, env)))
    assert check_consistency(app) == []


def test_check_consistency_detects_a_missing_shipment_movement(app, client, env):
    """Tampering with a dispatched shipment's items makes the checker report the difference."""
    _dispatch(client, env, 4)
    assert check_consistency(app) == []
    with app.app_context():
        try:
            db.session.execute(sa.text("UPDATE shipment_items SET quantity = quantity - 1"))
            db.session.commit()
        except sa.exc.DBAPIError:
            db.session.rollback()
            pytest.skip("the database already forbids changing the items of a dispatched shipment")
        finally:
            db.session.remove()
    differences = check_consistency(app)
    try:
        assert differences, "check_consistency did not detect SHIPMENT_OUT != shipment items"
        assert any("shipment" in str(d).lower() for d in differences), differences
    finally:
        with app.app_context():
            db.session.execute(sa.text("UPDATE shipment_items SET quantity = quantity + 1"))
            db.session.commit()
            db.session.remove()


def test_check_consistency_detects_return_without_movement(app, client, env):
    """A RETURNED shipment without its RETURN_IN movement (or the other way around) is reported."""
    shipment, _ = _dispatch(client, env, 4)
    with app.app_context():
        try:
            db.session.execute(
                sa.text("UPDATE shipments SET status = 'RETURNED' WHERE id = :id"),
                {"id": shipment["id"]},
            )
            db.session.commit()
        except sa.exc.DBAPIError:
            db.session.rollback()
            pytest.skip("the database forbids this state change (guard trigger)")
        finally:
            db.session.remove()
    differences = check_consistency(app)
    try:
        assert differences
    finally:
        with app.app_context():
            db.session.execute(
                sa.text("UPDATE shipments SET status = 'DISPATCHED' WHERE id = :id"),
                {"id": shipment["id"]},
            )
            db.session.commit()
            db.session.remove()


def test_cancelled_orders_with_shipments_keep_stock(client, env):
    """Cancelling is refused (open or dispatched shipments): stock and reservation untouched."""
    admin = env["admin"]
    _dispatch(client, env, 4)
    assert_error(cancel_order(client, admin, env["order"]["id"]), 409, "order_has_shipments")
    [balance] = _staging(client, env)
    assert balance["quantity"] == "6.000" and balance["reserved_quantity"] == "6.000"


def test_other_warehouse_carriers_do_not_affect_stock(client, env):
    admin = env["admin"]
    other = make_carrier(client, admin, "OTRO")
    ready_shipment(client, admin, env["order"], other, 4)  # READY only: no stock movement
    [balance] = _staging(client, env)
    assert balance["quantity"] == "10.000"
    assert movements(client, admin, movement_type="SHIPMENT_OUT") == []
