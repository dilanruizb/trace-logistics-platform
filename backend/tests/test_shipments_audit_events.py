"""Etapa 6 — audit events in MongoDB (after the commit): ``carrier.*``, ``shipment.*`` and
``dispatch.*`` with actor, customer and payload; rejected operations leave no event."""

from __future__ import annotations

import io

import pytest

from tests.helpers import SUPERVISOR, assert_error, mongo_events
from tests.inventory_helpers import create_location
from tests.shipments_helpers import (
    API,
    PDF,
    add_package,
    confirm_dispatch,
    create_dispatch,
    create_shipment,
    make_carrier,
    mark_ready,
    ok,
    ready_shipment,
    ship_env,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


def _events(event_type, customer_id=None, count=1):
    events = mongo_events(event_type)
    assert len(events) == count, (event_type, events)
    for event in events:
        if customer_id is not None:
            assert event["customer_id"] == str(customer_id), event
        assert event["occurred_at"] and event["event_id"]
    return events


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data)
    env["admin"] = admin_headers
    env["admin_id"] = str(demo_data["users"]["admin@trace.local"])
    env["wid"] = env["wh"]["warehouse"]
    return env


def test_carrier_events(client, admin_headers, demo_data):
    admin_id = str(demo_data["users"]["admin@trace.local"])
    carrier = ok(
        client.post(
            f"{API}/carriers", json={"code": "AUD", "name": "Auditado"}, headers=admin_headers
        ),
        201,
    )
    [created] = _events("carrier.created")
    assert created["actor_user_id"] == admin_id and created["payload"]["code"] == "AUD"
    ok(
        client.patch(
            f"{API}/carriers/{carrier['id']}", json={"name": "Nuevo"}, headers=admin_headers
        )
    )
    [updated] = _events("carrier.updated")
    assert updated["actor_user_id"] == admin_id
    ok(client.post(f"{API}/carriers/{carrier['id']}/disable", headers=admin_headers))
    ok(client.post(f"{API}/carriers/{carrier['id']}/enable", headers=admin_headers))
    _events("carrier.disabled")
    _events("carrier.enabled")
    # Rejected operations leave no event.
    assert_error(
        client.post(
            f"{API}/carriers", json={"code": "AUD", "name": "Duplicado"}, headers=admin_headers
        ),
        409,
        "carrier_code_already_exists",
    )
    assert_error(client.post(f"{API}/carriers", json={"code": "x"}, headers=admin_headers), 422)
    _events("carrier.created")


def test_shipment_lifecycle_events(client, env):
    admin, admin_id, andina = env["admin"], env["admin_id"], env["andina"]
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    [created] = _events("shipment.created", andina)
    assert created["actor_user_id"] == admin_id
    assert created["payload"]["number"] == shipment["number"]
    assert created["payload"]["tracking_code"] == shipment["tracking_code"]
    assert created["payload"]["order_number"] == env["order"]["number"]

    package = ok(add_package(client, admin, shipment["id"], [(env["line_id"], 4)]), 201)
    [added] = _events("shipment.package_added", andina)
    assert added["payload"]["package_number"] == package["number"]
    assert added["payload"]["items"][0]["quantity"] == "4.000"
    ok(
        client.patch(
            f"{API}/shipments/{shipment['id']}/packages/{package['id']}",
            json={"label": "L"},
            headers=admin,
        )
    )
    _events("shipment.package_updated", andina)
    ok(client.patch(f"{API}/shipments/{shipment['id']}", json={"notes": "Nota"}, headers=admin))
    [updated] = _events("shipment.updated", andina)
    assert updated["payload"]["changes"] == {"notes": "Nota"}

    ok(mark_ready(client, admin, shipment["id"]))
    [ready] = _events("shipment.ready", andina)
    assert ready["payload"]["packages"] == 1 and ready["payload"]["weight_kg"] == "2.500"
    ok(client.post(f"{API}/shipments/{shipment['id']}/reopen", headers=admin))
    _events("shipment.reopened", andina)
    ok(
        client.post(
            f"{API}/shipments/{shipment['id']}/packages/{package['id']}/remove", headers=admin
        )
    )
    _events("shipment.package_removed", andina)
    ok(
        client.post(
            f"{API}/shipments/{shipment['id']}/cancel", json={"reason": "Prueba"}, headers=admin
        )
    )
    [cancelled] = _events("shipment.cancelled", andina)
    assert (
        cancelled["payload"]["reason"] == "Prueba"
        and cancelled["payload"]["previous_status"] == "PENDING"
    )


def test_dispatch_and_return_events(client, env):
    admin, admin_id, andina = env["admin"], env["admin_id"], env["andina"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["carrier"]["id"]), 201)
    [created] = _events("dispatch.created")
    assert (
        created["actor_user_id"] == admin_id and created["payload"]["number"] == dispatch["number"]
    )
    ok(
        client.post(
            f"{API}/dispatches/{dispatch['id']}/shipments",
            json={"shipment_ids": [shipment["id"]]},
            headers=admin,
        )
    )
    [added] = _events("dispatch.shipments_added")
    assert added["payload"]["shipment_ids"] == [shipment["id"]]
    ok(
        client.post(
            f"{API}/dispatches/{dispatch['id']}/shipments/{shipment['id']}/remove", headers=admin
        )
    )
    _events("dispatch.shipment_removed", andina)
    ok(
        client.post(
            f"{API}/dispatches/{dispatch['id']}/shipments",
            json={"shipment_ids": [shipment["id"]]},
            headers=admin,
        )
    )
    ok(
        client.post(
            f"{API}/dispatches/{dispatch['id']}/documents",
            data={
                "file": (io.BytesIO(PDF), "remito.pdf", "application/pdf"),
                "document_type": "REMITO",
            },
            headers=admin,
            content_type="multipart/form-data",
        ),
        201,
    )
    [document] = _events("dispatch.document_uploaded")
    assert document["payload"]["document_type"] == "REMITO" and document["payload"]["sha256"]

    ok(confirm_dispatch(client, admin, dispatch["id"]))
    [confirmed] = _events("dispatch.confirmed")
    assert confirmed["actor_user_id"] == admin_id
    assert confirmed["payload"]["shipment_ids"] == [shipment["id"]]
    assert confirmed["payload"]["movements"][0]["movement_type"] == "SHIPMENT_OUT"
    [dispatched] = _events("shipment.dispatched", andina)
    assert dispatched["payload"]["dispatch_number"] == dispatch["number"]
    assert dispatched["payload"]["movements"][0]["quantity"] == "4.000"

    ok(
        client.post(
            f"{API}/shipments/{shipment['id']}/tracking-events",
            json={"status": "IN_TRANSIT"},
            headers=admin,
        ),
        201,
    )
    [tracked] = _events("shipment.tracking_recorded", andina)
    assert (
        tracked["payload"]["previous_status"] == "DISPATCHED"
        and tracked["payload"]["source"] == "MANUAL"
    )

    location = create_location(
        client, admin, env["wid"], "DEVOL", "SPECIAL", special_purpose="RETURNS"
    )["id"]
    ok(
        client.post(
            f"{API}/shipments/{shipment['id']}/return",
            json={"location_id": location, "reason": "Rechazo"},
            headers=admin,
        )
    )
    [returned] = _events("shipment.returned", andina)
    assert returned["payload"]["reason"] == "Rechazo"
    assert returned["payload"]["movements"][0]["movement_type"] == "RETURN_IN"


def test_dispatch_cancelled_event(client, env):
    admin = env["admin"]
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["carrier"]["id"]), 201)
    ok(
        client.post(
            f"{API}/dispatches/{dispatch['id']}/cancel",
            json={"reason": "Sin camión"},
            headers=admin,
        )
    )
    [event] = _events("dispatch.cancelled")
    assert (
        event["payload"]["reason"] == "Sin camión"
        and event["payload"]["number"] == dispatch["number"]
    )


def test_rejected_operations_leave_no_events(client, env, auth_headers):
    admin = env["admin"]
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    base = len(mongo_events())
    # 409 / 422 / 403 / 404 outcomes.
    assert_error(mark_ready(client, admin, shipment["id"]), 409, "shipment_not_ready")
    assert_error(add_package(client, admin, shipment["id"], [(env["line_id"], 99)]), 409)
    assert_error(add_package(client, admin, shipment["id"], [(env["line_id"], 0)]), 422)
    assert_error(
        client.post(f"{API}/shipments/{shipment['id']}/cancel", json={}, headers=admin), 422
    )
    other = make_carrier(client, admin, "OTRO")
    assert_error(
        create_dispatch(client, admin, env["wid"], other["id"], [shipment["id"]]),
        409,
        "shipment_not_dispatchable",
    )
    from tests.helpers import AUDITOR

    assert_error(mark_ready(client, auth_headers(AUDITOR), shipment["id"]), 403)
    assert_error(
        client.post(
            f"{API}/shipments/00000000-0000-4000-8000-000000000000/tracking-events",
            json={"status": "IN_TRANSIT"},
            headers=admin,
        ),
        404,
    )
    # Only the setup of the carrier ``OTRO`` left events since the baseline.
    new = [e["event_type"] for e in mongo_events()[base:]]
    assert new and not [t for t in new if t.startswith(("shipment.", "dispatch."))], new
