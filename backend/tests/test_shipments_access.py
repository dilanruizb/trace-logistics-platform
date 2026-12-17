"""Etapa 6 — permissions and isolation: customer users (own shipments, read only), carrier users
(only their carrier's dispatched shipments, tracking only), customer A / customer B isolation and
scoped internal users; unauthenticated access."""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import ANDINA_USER, AUDITOR, OPERATOR, PLATA_USER, SUPERVISOR, assert_error
from tests.shipments_helpers import (
    API,
    add_package,
    carrier_user,
    confirm_dispatch,
    create_dispatch,
    create_product,
    create_shipment,
    get_shipment,
    make_carrier,
    mark_ready,
    ok,
    picked_order,
    ready_shipment,
    ship_env,
    tracking,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

GHOST = "00000000-0000-4000-8000-000000000000"


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data)
    env["admin"] = admin_headers
    env["wid"] = env["wh"]["warehouse"]
    return env


def _dispatch(client, env, shipment):
    admin = env["admin"]
    dispatch = ok(
        create_dispatch(client, admin, env["wid"], shipment["carrier_id"], [shipment["id"]]), 201
    )
    ok(confirm_dispatch(client, admin, dispatch["id"]))
    return dispatch


def _track(client, headers, shipment_id, status=None, **body):
    return client.post(
        f"{API}/shipments/{shipment_id}/tracking-events",
        json={"status": status, **body},
        headers=headers,
    )


@pytest.fixture
def world(client, env, auth_headers):
    """Andina: a PENDING, a READY and a DISPATCHED shipment; Plata: a DISPATCHED shipment of
    the same carrier; plus a second carrier with a DISPATCHED shipment of Andina."""
    admin = env["admin"]
    plata_env = {"wh": env["wh"], "andina": env["plata"]}
    pid = create_product(client, admin, env["plata"], sku="SH-PLATA")["id"]
    plata_order = picked_order(client, admin, auth_headers(SUPERVISOR), plata_env, pid, 5)
    other = make_carrier(client, admin, "OTRO")

    dispatched = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    _dispatch(client, env, dispatched)
    ready = ready_shipment(client, admin, env["order"], env["carrier"], 3)
    pending = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    ok(add_package(client, admin, pending["id"], [(env["line_id"], 1)]), 201)
    other_carrier = ready_shipment(client, admin, env["order"], other, 2)
    _dispatch(client, env, other_carrier)
    plata = ready_shipment(client, admin, plata_order, env["carrier"])
    _dispatch(client, env, plata)
    return {
        "dispatched": dispatched["id"],
        "ready": ready["id"],
        "pending": pending["id"],
        "other_carrier": other_carrier["id"],
        "plata": plata["id"],
        "plata_order": plata_order,
        "other": other,
    }


# ----------------------------------------------------------------------------- customer isolation
def test_customer_sees_only_its_own_shipments(client, env, world, auth_headers):
    andina, plata = auth_headers(ANDINA_USER), auth_headers(PLATA_USER)
    mine = ok(client.get(f"{API}/shipments", query_string={"page_size": 100}, headers=andina))
    assert {s["id"] for s in mine["items"]} == {
        world["dispatched"],
        world["ready"],
        world["pending"],
        world["other_carrier"],
    }
    assert {s["customer_name"] for s in mine["items"]} == {"Distribuidora Andina S.A."}
    theirs = ok(client.get(f"{API}/shipments", query_string={"page_size": 100}, headers=plata))
    assert {s["id"] for s in theirs["items"]} == {world["plata"]}


def test_customer_cannot_read_other_customers_shipment(client, env, world, auth_headers):
    plata = auth_headers(PLATA_USER)
    shipment = get_shipment(client, env["admin"], world["dispatched"])
    # Read outside the scope: 404 (never reveals the existence).
    assert_error(client.get(f"{API}/shipments/{world['dispatched']}", headers=plata), 404)
    assert_error(client.get(f"{API}/shipments/{world['dispatched']}/tracking", headers=plata), 404)
    assert_error(
        client.get(f"{API}/shipments/by-tracking/{shipment['tracking_code']}", headers=plata), 404
    )
    # Explicitly asking for another customer's data: 403 customer_scope_violation (contract).
    assert_error(
        client.get(
            f"{API}/shipments", query_string={"customer_id": str(env["andina"])}, headers=plata
        ),
        403,
        "customer_scope_violation",
    )
    page = ok(
        client.get(f"{API}/shipments", query_string={"order_id": env["order"]["id"]}, headers=plata)
    )
    assert page["items"] == []
    # Own data is reachable by its tracking code.
    own = get_shipment(client, env["admin"], world["plata"])
    assert (
        ok(client.get(f"{API}/shipments/by-tracking/{own['tracking_code']}", headers=plata))["id"]
        == own["id"]
    )


def test_customer_view_is_masked_and_read_only(client, env, world, auth_headers):
    admin = env["admin"]
    ok(
        client.patch(
            f"{API}/shipments/{world['pending']}", json={"notes": "Nota interna"}, headers=admin
        )
    )
    andina = auth_headers(ANDINA_USER)
    shipment = ok(client.get(f"{API}/shipments/{world['pending']}", headers=andina))
    assert shipment["created_by"] is None and shipment["updated_by"] is None
    assert shipment["notes"] is None  # internal notes are not shown to the customer
    events = ok(client.get(f"{API}/shipments/{world['dispatched']}/tracking", headers=andina))[
        "items"
    ]
    assert events and all(e["recorded_by"] is None for e in events)
    # Own PENDING / READY shipments are visible to the customer (read only).
    assert ok(client.get(f"{API}/shipments/{world['ready']}", headers=andina))["status"] == "READY"

    for status, response in (
        (403, create_shipment(client, andina, env["order"]["id"], env["carrier"])),
        (403, mark_ready(client, andina, world["pending"])),
        (403, client.post(f"{API}/shipments/{world['ready']}/reopen", headers=andina)),
        (
            403,
            client.post(
                f"{API}/shipments/{world['ready']}/cancel", json={"reason": "x"}, headers=andina
            ),
        ),
        (403, add_package(client, andina, world["pending"], [(env["line_id"], 1)])),
        (
            403,
            client.patch(
                f"{API}/shipments/{world['pending']}", json={"notes": "x"}, headers=andina
            ),
        ),
        (
            403,
            client.post(
                f"{API}/shipments/{world['dispatched']}/return",
                json={"location_id": env["wh"]["P01"], "reason": "x"},
                headers=andina,
            ),
        ),
        (403, _track(client, andina, world["dispatched"], "IN_TRANSIT")),
    ):
        assert response.status_code == status, response.get_json()
        assert response.get_json()["error"]["code"] in ("internal_user_required", "forbidden")
    assert get_shipment(client, admin, world["pending"])["notes"] == "Nota interna"
    assert get_shipment(client, admin, world["dispatched"])["status"] == "DISPATCHED"


def test_customer_cannot_create_shipments_for_other_customers(client, env, world, auth_headers):
    plata = auth_headers(PLATA_USER)
    assert_error(
        create_shipment(client, plata, env["order"]["id"], env["carrier"]),
        403,
        "internal_user_required",
    )
    assert_error(
        create_shipment(client, plata, GHOST, env["carrier"]), 403, "internal_user_required"
    )


def test_customer_users_cannot_touch_carriers_or_dispatches(client, env, world, auth_headers):
    andina = auth_headers(ANDINA_USER)
    assert_error(client.get(f"{API}/carriers", headers=andina), 403)
    assert_error(client.get(f"{API}/dispatches", headers=andina), 403, "internal_user_required")
    assert_error(create_dispatch(client, andina, env["wid"], env["carrier"]["id"]), 403)


# ----------------------------------------------------------------------------- internal users
def test_internal_role_permissions(client, env, world, auth_headers, make_user):
    admin = env["admin"]
    auditor = auth_headers(AUDITOR)
    assert (
        ok(client.get(f"{API}/shipments/{world['pending']}", headers=auditor))["status"]
        == "PENDING"
    )
    assert (
        client.get(f"{API}/shipments/{world['pending']}/tracking", headers=auditor).status_code
        == 200
    )
    error = assert_error(mark_ready(client, auditor, world["pending"]), 403, "forbidden")
    assert error["details"]["required_permissions"] == ["shipments.manage"]
    assert_error(
        create_shipment(client, auditor, env["order"]["id"], env["carrier"]), 403, "forbidden"
    )
    error = assert_error(
        _track(client, auditor, world["dispatched"], "IN_TRANSIT"), 403, "forbidden"
    )
    assert error["details"]["required_permissions"] == ["shipments.track"]
    # WAREHOUSE_OPERATOR has no shipments permissions at all.
    operator = auth_headers(OPERATOR)
    assert_error(client.get(f"{API}/shipments", headers=operator), 403, "forbidden")
    # DISPATCH_OPERATOR manages and tracks.
    _, dispatcher = make_user("despacho@trace.local", role="DISPATCH_OPERATOR")
    assert ok(mark_ready(client, dispatcher, world["pending"]))["status"] == "READY"
    assert _track(client, dispatcher, world["dispatched"], "IN_TRANSIT").status_code == 201
    assert get_shipment(client, admin, world["pending"])["status"] == "READY"


def test_requests_without_token_are_401(client, env, world):
    for method, path in (
        ("get", "/shipments"),
        ("get", f"/shipments/{world['pending']}"),
        ("get", "/shipments/by-tracking/TRC000000000"),
        ("get", f"/shipments/{world['pending']}/tracking"),
        ("post", f"/shipments/{world['pending']}/mark-ready"),
        ("post", f"/shipments/{world['pending']}/tracking-events"),
        ("post", f"/orders/{env['order']['id']}/shipments"),
        ("get", "/dispatches"),
        ("post", "/dispatches"),
        ("get", "/carriers"),
    ):
        assert_error(getattr(client, method)(f"{API}{path}"), 401)


def test_scoped_internal_user_only_sees_and_manages_its_customer(client, env, world):
    """DISPATCH_OPERATOR assigned only to Plata: Andina's shipments are out of scope."""
    from tests.helpers import TEST_PASSWORD, assign_role, create_user, role_ids

    admin = env["admin"]
    user_id = create_user(client, admin, "despacho.plata@trace.local")
    role_id = role_ids(client, admin)["DISPATCH_OPERATOR"]
    assign_role(client, admin, user_id, role_id, env["plata"])
    token = client.post(
        f"{API}/auth/login", json={"email": "despacho.plata@trace.local", "password": TEST_PASSWORD}
    ).get_json()["access_token"]
    scoped = {"Authorization": f"Bearer {token}"}

    page = ok(client.get(f"{API}/shipments", query_string={"page_size": 100}, headers=scoped))
    assert {s["id"] for s in page["items"]} == {world["plata"]}
    assert_error(client.get(f"{API}/shipments/{world['pending']}", headers=scoped), 404)
    # Management of another customer's shipment: not visible -> 404; visible -> 403 scope.
    assert_error(mark_ready(client, scoped, world["pending"]), 404)
    assert_error(
        client.post(
            f"{API}/shipments/{world['ready']}/cancel", json={"reason": "x"}, headers=scoped
        ),
        404,
    )
    assert_error(_track(client, scoped, world["dispatched"], "IN_TRANSIT"), 404)
    # Creating a shipment on an order of another customer.
    error = assert_error(create_shipment(client, scoped, env["order"]["id"], env["carrier"]), 404)
    assert error["code"] in ("not_found", "order_not_found")
    assert get_shipment(client, admin, world["pending"])["status"] == "PENDING"
    # Dispatches: the scoped user cannot attach Andina's READY shipment.
    own_dispatch = ok(create_dispatch(client, scoped, env["wid"], env["carrier"]["id"]), 201)
    response = client.post(
        f"{API}/dispatches/{own_dispatch['id']}/shipments",
        json={"shipment_ids": [world["ready"]]},
        headers=scoped,
    )
    assert response.status_code in (403, 422), response.get_json()
    assert get_shipment(client, admin, world["ready"])["dispatch_id"] is None


# ----------------------------------------------------------------------------- carrier users
@pytest.fixture
def carrier_headers(client, env, world, auth_headers):
    _, headers = carrier_user(client, env["admin"], auth_headers, env["carrier"]["id"])
    return headers


def test_carrier_user_profile(client, env, carrier_headers):
    me = ok(client.get(f"{API}/auth/me", headers=carrier_headers))
    assert me["user_type"] == "external"
    assert me["carrier"] == {"id": env["carrier"]["id"], "name": env["carrier"]["name"]}
    assert me["customer"] is None
    # Etapa 7: the carrier user also reads and records deliveries (never deliveries.manage).
    assert sorted(me["permissions"]) == [
        "deliveries.read",
        "deliveries.record",
        "shipments.read",
        "shipments.track",
    ]
    assert [r["name"] for r in me["roles"]] == ["CARRIER"]


def test_carrier_user_sees_only_its_dispatched_shipments(client, env, world, carrier_headers):
    page = ok(
        client.get(f"{API}/shipments", query_string={"page_size": 100}, headers=carrier_headers)
    )
    # Both customers (it is the carrier's work), but only DISPATCHED+ and only its carrier.
    assert {s["id"] for s in page["items"]} == {world["dispatched"], world["plata"]}
    assert {s["carrier_id"] for s in page["items"]} == {env["carrier"]["id"]}
    for hidden in (world["ready"], world["pending"], world["other_carrier"]):
        assert_error(client.get(f"{API}/shipments/{hidden}", headers=carrier_headers), 404)
        assert_error(client.get(f"{API}/shipments/{hidden}/tracking", headers=carrier_headers), 404)
        assert_error(_track(client, carrier_headers, hidden, "IN_TRANSIT"), 404)
    other = get_shipment(client, env["admin"], world["other_carrier"])
    assert_error(
        client.get(
            f"{API}/shipments/by-tracking/{other['tracking_code']}", headers=carrier_headers
        ),
        404,
    )
    mine = ok(client.get(f"{API}/shipments/{world['dispatched']}", headers=carrier_headers))
    assert mine["status"] == "DISPATCHED"
    assert mine["created_by"] is None and mine["notes"] is None
    # The carrier user cannot widen the list with filters.
    page = ok(
        client.get(
            f"{API}/shipments",
            query_string={"carrier_id": world["other"]["id"]},
            headers=carrier_headers,
        )
    )
    assert page["items"] == []
    page = ok(
        client.get(f"{API}/shipments", query_string={"status": "READY"}, headers=carrier_headers)
    )
    assert page["items"] == []


def test_carrier_tracking_history_hides_pre_dispatch_events(client, env, world, carrier_headers):
    events = ok(
        client.get(f"{API}/shipments/{world['dispatched']}/tracking", headers=carrier_headers)
    )["items"]
    assert [e["status"] for e in events] == ["DISPATCHED"]
    assert all(e["recorded_by"] is None for e in events)
    assert [e["status"] for e in tracking(client, env["admin"], world["dispatched"])][:2] == [
        "PENDING",
        "READY",
    ]


def test_carrier_user_registers_tracking_events(client, env, world, carrier_headers):
    sid = world["dispatched"]
    event = ok(
        _track(
            client, carrier_headers, sid, "IN_TRANSIT", location_text="Hub Rosario", notes="Sale"
        ),
        201,
    )
    assert event["source"] == "CARRIER_USER" and event["status"] == "IN_TRANSIT"
    ok(_track(client, carrier_headers, sid, "OUT_FOR_DELIVERY"), 201)
    assert_error(
        _track(client, carrier_headers, sid, "OUT_FOR_DELIVERY"), 409, "invalid_shipment_transition"
    )
    note = ok(_track(client, carrier_headers, sid, None, notes="Cliente no atiende"), 201)
    assert note["event_type"] == "NOTE" and note["source"] == "CARRIER_USER"
    assert get_shipment(client, env["admin"], sid)["status"] == "OUT_FOR_DELIVERY"
    # Not DELIVERED: Etapa 7 (and only the two trackable statuses pass the schema).
    assert_error(_track(client, carrier_headers, sid, "DELIVERED"), 422, "validation_error")


def test_carrier_user_sets_only_the_external_reference(client, env, world, carrier_headers):
    sid = world["dispatched"]
    updated = ok(
        client.patch(
            f"{API}/shipments/{sid}",
            json={"external_reference": "GUIA-CARRIER"},
            headers=carrier_headers,
        )
    )
    assert updated["external_reference"] == "GUIA-CARRIER"
    assert_error(
        client.patch(f"{API}/shipments/{sid}", json={"notes": "x"}, headers=carrier_headers),
        403,
        "forbidden_fields",
    )
    assert_error(
        client.patch(
            f"{API}/shipments/{sid}",
            json={"external_reference": "X", "destination": {"recipient_name": "Hacker"}},
            headers=carrier_headers,
        ),
        403,
        "forbidden_fields",
    )
    assert_error(
        client.patch(
            f"{API}/shipments/{world['ready']}",
            json={"external_reference": "X"},
            headers=carrier_headers,
        ),
        404,
    )
    assert get_shipment(client, env["admin"], sid)["external_reference"] == "GUIA-CARRIER"
    assert get_shipment(client, env["admin"], sid)["destination"]["recipient_name"] == "Juan Pérez"


def test_carrier_user_cannot_manage_or_see_internal_data(client, env, world, carrier_headers):
    sid = world["dispatched"]
    for response in (
        mark_ready(client, carrier_headers, world["pending"]),
        client.post(f"{API}/shipments/{sid}/cancel", json={"reason": "x"}, headers=carrier_headers),
        client.post(f"{API}/shipments/{sid}/reopen", headers=carrier_headers),
        client.post(
            f"{API}/shipments/{sid}/return",
            json={"location_id": env["wh"]["P01"], "reason": "x"},
            headers=carrier_headers,
        ),
        create_shipment(client, carrier_headers, env["order"]["id"], env["carrier"]),
        add_package(client, carrier_headers, world["pending"], [(env["line_id"], 1)]),
    ):
        assert response.status_code in (403, 404), response.get_json()
        assert response.status_code == 403 or response.get_json()["error"]["code"]
    assert_error(
        client.get(f"{API}/dispatches", headers=carrier_headers), 403, "internal_user_required"
    )
    assert_error(create_dispatch(client, carrier_headers, env["wid"], env["carrier"]["id"]), 403)
    assert_error(client.get(f"{API}/carriers", headers=carrier_headers), 403)
    for path in (
        "/inventory/balances",
        "/inventory/movements",
        "/inventory/summary",
        "/orders",
        "/warehouses",
    ):
        assert client.get(f"{API}{path}", headers=carrier_headers).status_code == 403, path
    assert get_shipment(client, env["admin"], world["pending"])["status"] == "PENDING"


def test_carrier_permissions_are_clipped_even_with_another_role(
    app, client, env, world, carrier_headers
):
    """A carrier user holding SUPERVISOR through the database still only gets read / track and
    the delivery read / record permissions (never ``deliveries.manage``)."""
    with app.app_context():
        try:
            db.session.execute(
                sa.text(
                    "INSERT INTO user_roles (user_id, role_id) "
                    "SELECT u.id, r.id FROM users u, roles r "
                    "WHERE u.email = 'transportista@trace.local' AND r.name = 'SUPERVISOR'"
                )
            )
            db.session.commit()
        except sa.exc.DBAPIError:
            db.session.rollback()
            pytest.skip("the database already refuses roles other than CARRIER for carrier users")
        finally:
            db.session.remove()
    me = ok(client.get(f"{API}/auth/me", headers=carrier_headers))
    assert set(me["permissions"]) <= {
        "shipments.read",
        "shipments.track",
        "deliveries.read",
        "deliveries.record",
    }
    assert "deliveries.manage" not in me["permissions"]
    assert_error(mark_ready(client, carrier_headers, world["pending"]), 403)
    assert client.get(f"{API}/inventory/balances", headers=carrier_headers).status_code == 403
    assert client.get(f"{API}/dispatches", headers=carrier_headers).status_code == 403


def test_carrier_users_of_different_carriers_are_isolated(client, env, world, auth_headers):
    _, other_headers = carrier_user(
        client, env["admin"], auth_headers, world["other"]["id"], "otro.transportista@trace.local"
    )
    page = ok(
        client.get(f"{API}/shipments", query_string={"page_size": 100}, headers=other_headers)
    )
    assert {s["id"] for s in page["items"]} == {world["other_carrier"]}
    assert_error(client.get(f"{API}/shipments/{world['dispatched']}", headers=other_headers), 404)
    assert_error(_track(client, other_headers, world["dispatched"], "IN_TRANSIT"), 404)


def test_carrier_with_active_shipments_keeps_its_users_working(client, env, world, carrier_headers):
    # A carrier with active shipments cannot be disabled; the user stays operational.
    assert_error(
        client.post(f"{API}/carriers/{env['carrier']['id']}/disable", headers=env["admin"]),
        409,
        "carrier_has_active_shipments",
    )
    assert client.get(f"{API}/shipments", headers=carrier_headers).status_code == 200
