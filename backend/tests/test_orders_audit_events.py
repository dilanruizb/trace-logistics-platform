"""Etapa 5 — audit events in MongoDB (after the commit) for requests (``request.*``), approvals
(``approval.*``), orders (``order.*``) and picking (``picking.*``), with actor and customer;
rejected operations leave no event."""

from __future__ import annotations

import io

import pytest

from tests.helpers import SUPERVISOR, assert_error, mongo_events
from tests.orders_helpers import (
    API,
    allocate,
    approve,
    cancel_order,
    close_short,
    complete_picking,
    confirm,
    create_picking,
    create_policy,
    create_product,
    create_request,
    ok,
    order_env,
    reject,
    start_picking,
    stocked,
    submit,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

PDF = b"%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"


def _events(event_type, customer_id=None, count=1):
    events = mongo_events(event_type)
    assert len(events) == count, (event_type, events)
    for event in events:
        if customer_id is not None:
            assert event["customer_id"] == str(customer_id), event
        assert event["occurred_at"] and event["event_id"]
    return events


def test_request_and_approval_events(client, admin_headers, auth_headers, demo_data):
    env = order_env(client, admin_headers, demo_data)
    wh, andina = env["wh"], env["andina"]
    admin_id = str(demo_data["users"]["admin@trace.local"])
    supervisor_id = str(demo_data["users"][SUPERVISOR])
    supervisor = auth_headers(SUPERVISOR)
    pid = create_product(client, admin_headers, andina, sku="AUD-REQ")["id"]

    request = create_request(client, admin_headers, wh["warehouse"], [(pid, 2)], customer_id=andina)
    [created] = _events("request.created", andina)
    assert created["actor_user_id"] == admin_id
    assert created["payload"]["number"] == request["number"]
    ok(
        client.patch(
            f"{API}/requests/{request['id']}", json={"priority": "HIGH"}, headers=admin_headers
        )
    )
    [updated] = _events("request.updated", andina)
    assert updated["payload"]["changed_fields"] == ["priority"]
    assert updated["payload"]["version"] == 2
    ok(
        client.post(
            f"{API}/requests/{request['id']}/attachments",
            data={"file": (io.BytesIO(PDF), "oc.pdf", "application/pdf")},
            headers=admin_headers,
            content_type="multipart/form-data",
        ),
        201,
    )
    [uploaded] = _events("request.attachment_uploaded", andina)
    assert uploaded["payload"]["file_name"] == "oc.pdf"

    ok(submit(client, admin_headers, request["id"]))
    [submitted] = _events("request.submitted", andina)
    assert submitted["payload"]["required_approvals"] == 1
    ok(
        client.post(
            f"{API}/requests/{request['id']}/withdraw",
            json={"reason": "Ajustar"},
            headers=admin_headers,
        )
    )
    [withdrawn] = _events("request.withdrawn", andina)
    assert withdrawn["payload"]["reason"] == "Ajustar"
    ok(submit(client, admin_headers, request["id"]))

    # Rejected decisions leave no event.
    assert_error(approve(client, admin_headers, request["id"]), 403, "self_approval_not_allowed")
    assert mongo_events("approval.approved") == []

    ok(approve(client, supervisor, request["id"], notes="OK"))
    [approved] = _events("approval.approved", andina)
    assert approved["actor_user_id"] == supervisor_id
    assert approved["payload"]["approvals"] == 1 and approved["payload"]["version"] == 3
    _events("request.approved", andina)
    [converted] = _events("request.converted", andina)
    assert converted["payload"]["order_number"] == "PED-000001"
    [order_created] = _events("order.created", andina)
    assert order_created["actor_user_id"] == supervisor_id
    assert order_created["payload"]["status"] == "BACKORDERED"

    # Rejection and cancellation.
    second = create_request(client, admin_headers, wh["warehouse"], [(pid, 1)], customer_id=andina)
    ok(submit(client, admin_headers, second["id"]))
    ok(reject(client, supervisor, second["id"], reason="Fuera de presupuesto"))
    for event_type in ("approval.rejected", "request.rejected"):
        [event] = _events(event_type, andina)
        assert event["payload"]["rejection_reason"] == "Fuera de presupuesto"
    third = create_request(client, admin_headers, wh["warehouse"], [(pid, 1)], customer_id=andina)
    ok(
        client.post(
            f"{API}/requests/{third['id']}/cancel",
            json={"reason": "Duplicada"},
            headers=admin_headers,
        )
    )
    [cancelled] = _events("request.cancelled", andina)
    assert cancelled["payload"]["from_status"] == "DRAFT"


def test_policy_and_auto_approval_events(client, admin_headers, demo_data):
    env = order_env(client, admin_headers, demo_data)
    andina = env["andina"]
    pid = create_product(client, admin_headers, andina, sku="AUD-POL")["id"]
    policy = ok(
        create_policy(client, admin_headers, customer_id=andina, requires_approval=False), 201
    )
    [created] = _events("approval.policy_created", andina)
    assert created["payload"]["requires_approval"] is False
    request = create_request(
        client, admin_headers, env["wh"]["warehouse"], [(pid, 1)], customer_id=andina
    )
    ok(submit(client, admin_headers, request["id"]))
    [auto] = _events("approval.auto_approved", andina)
    assert auto["actor_user_id"] is None  # system approval
    _events("request.converted", andina)
    _events("order.created", andina)

    url = f"{API}/approval-policies/{policy['id']}"
    ok(client.patch(url, json={"allow_self_approval": True}, headers=admin_headers))
    _events("approval.policy_updated", andina)
    ok(client.post(f"{url}/disable", headers=admin_headers))
    _events("approval.policy_disabled", andina)
    ok(client.post(f"{url}/enable", headers=admin_headers))
    _events("approval.policy_enabled", andina)


def test_order_and_picking_events(client, admin_headers, auth_headers, make_user, demo_data):
    env = order_env(client, admin_headers, demo_data)
    wh, andina = env["wh"], env["andina"]
    supervisor = auth_headers(SUPERVISOR)
    picker_id, picker = make_user("picker@trace.local", role="PICKER")
    pid = create_product(client, admin_headers, andina, sku="AUD-ORD")["id"]
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P01"], pid, 3)
    request = create_request(client, admin_headers, wh["warehouse"], [(pid, 5)], customer_id=andina)
    ok(submit(client, admin_headers, request["id"]))
    order_id = ok(approve(client, supervisor, request["id"]))["order_id"]

    stocked(client, admin_headers, andina, wh["warehouse"], wh["P02"], pid, 1)
    ok(allocate(client, supervisor, order_id))
    [allocated] = _events("order.allocated", andina)
    assert allocated["payload"]["reserved"][0]["quantity"] == "1.000"
    ok(close_short(client, supervisor, order_id, "Sin reposición"))
    [short] = _events("order.short_closed", andina)
    assert short["payload"]["reason"] == "Sin reposición"

    picking = ok(create_picking(client, supervisor, order_id, wh["dispatch"]), 201)
    [created] = _events("picking.created", andina)
    assert created["payload"]["number"] == picking["number"]
    ok(
        client.post(
            f"{API}/picking-orders/{picking['id']}/assign",
            json={"assigned_to_id": str(picker_id)},
            headers=supervisor,
        )
    )
    [assigned] = _events("picking.assigned", andina)
    assert assigned["payload"]["assigned_to_id"] == str(picker_id)
    ok(start_picking(client, picker, picking["id"]))
    [started] = _events("picking.started", andina)
    assert started["actor_user_id"] == str(picker_id)
    first, second = picking["lines"]
    ok(confirm(client, picker, picking["id"], first["id"], first["quantity_to_pick"]))
    ok(confirm(client, picker, picking["id"], second["id"], "0", difference_reason="NOT_FOUND"))
    confirmed = _events("picking.line_confirmed", andina, count=2)
    assert {e["payload"]["short_quantity"] for e in confirmed} == {"0.000", "1.000"}
    [difference] = _events("picking.difference_reported", andina)
    assert difference["payload"]["reason"] == "NOT_FOUND"
    ok(complete_picking(client, picker, picking["id"]))
    [completed] = _events("picking.completed", andina)
    assert completed["payload"]["order_status"] == "PARTIALLY_PICKED"
    ok(
        client.post(
            f"{API}/picking-differences/{difference['payload']['difference_id']}/review",
            json={"notes": "Revisado"},
            headers=supervisor,
        )
    )
    _events("picking.difference_reviewed", andina)

    # Nothing more to allocate (the missing unit is BLOCKED); the order is cancelled.
    ok(allocate(client, supervisor, order_id))
    ok(cancel_order(client, supervisor, order_id, "Cliente anula"))
    [cancelled] = _events("order.cancelled", andina)
    assert cancelled["payload"]["reason"] == "Cliente anula"
    assert cancelled["payload"]["picked_left_at_dispatch"][0]["picked_quantity"] == "3.000"


def test_picking_cancel_event(client, admin_headers, auth_headers, demo_data):
    env = order_env(client, admin_headers, demo_data)
    wh, andina = env["wh"], env["andina"]
    pid = create_product(client, admin_headers, andina, sku="AUD-PCK")["id"]
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P01"], pid, 2)
    request = create_request(client, admin_headers, wh["warehouse"], [(pid, 2)], customer_id=andina)
    ok(submit(client, admin_headers, request["id"]))
    order_id = ok(approve(client, auth_headers(SUPERVISOR), request["id"]))["order_id"]
    picking = ok(create_picking(client, admin_headers, order_id, wh["dispatch"]), 201)
    ok(
        client.post(
            f"{API}/picking-orders/{picking['id']}/cancel",
            json={"reason": "Reprogramado"},
            headers=admin_headers,
        )
    )
    [cancelled] = _events("picking.cancelled", andina)
    assert cancelled["payload"]["reason"] == "Reprogramado"
    assert cancelled["payload"]["order_status"] == "RESERVED"
