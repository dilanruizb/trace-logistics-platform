"""Etapa 7 — audit events in MongoDB (after the commit): ``delivery_attempt_recorded``,
``delivery_evidence_added``, ``delivery_evidence_voided`` and ``delivery_rescheduled`` with actor,
customer and payload; rejected operations and replays leave no event."""

from __future__ import annotations

import pytest

from tests.deliveries_helpers import (
    attempt,
    attempt_data,
    fail_attempt,
    items_of,
    out_for_delivery,
    post_evidence,
    reschedule,
    void,
)
from tests.helpers import SUPERVISOR, assert_error, mongo_events
from tests.shipments_helpers import ok, ship_env

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data, quantity=30)
    env["admin"] = admin_headers
    env["admin_id"] = str(demo_data["users"]["admin@trace.local"])
    env["wid"] = env["wh"]["warehouse"]
    env["andina_id"] = str(demo_data["andina"])
    return env


def _events(event_type, count=1):
    events = mongo_events(event_type)
    assert len(events) == count, (event_type, events)
    for event in events:
        assert event["occurred_at"] and event["event_id"]
    return events


def test_delivery_events(client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10, packages=2)["id"]
    [first, _] = items_of(client, admin, sid)

    # Rejected operations leave no event.
    assert_error(attempt(client, admin, sid, attempt_data("PARTIAL")), 422)
    assert_error(attempt(client, admin, sid, attempt_data("DELIVERED"), key=None), 428)
    assert mongo_events("delivery_attempt_recorded") == []

    partial = ok(
        attempt(
            client,
            admin,
            sid,
            attempt_data(
                "PARTIAL", items=[{"shipment_item_id": first["id"], "delivered_quantity": "5"}]
            ),
            key="qa-audit-key-1",
        ),
        201,
    )
    [recorded] = _events("delivery_attempt_recorded")
    assert recorded["actor_user_id"] == env["admin_id"]
    assert recorded["customer_id"] == env["andina_id"]
    payload = recorded["payload"]
    assert payload["attempt_id"] == partial["id"] and payload["result"] == "PARTIAL"
    assert payload["shipment_id"] == sid and payload["status"] == "FAILED_DELIVERY"
    assert payload["delivered_quantity"] == "5.000" and payload["pending_quantity"] == "5.000"
    assert payload["recorded_by_carrier_user"] is False
    assert len(payload["evidences"]) == 1 and payload["evidences"][0]["sha256"]
    # Replays leave no second event.
    assert (
        attempt(client, admin, sid, attempt_data("PARTIAL"), key="qa-audit-key-1").status_code
        == 200
    )
    _events("delivery_attempt_recorded")

    evidence = ok(post_evidence(client, admin, partial["id"], description="Foto"), 201)
    [added] = _events("delivery_evidence_added")
    assert added["actor_user_id"] == env["admin_id"] and added["customer_id"] == env["andina_id"]
    assert added["payload"]["attempt_id"] == partial["id"]
    assert added["payload"]["evidence_type"] == "PHOTO" and added["payload"]["sha256"]

    voided_target = partial["evidences"][0]
    assert_error(void(client, admin, partial["id"], voided_target["id"], ""), 422)
    assert mongo_events("delivery_evidence_voided") == []
    ok(void(client, admin, partial["id"], voided_target["id"], "Firma ilegible"))
    [voided] = _events("delivery_evidence_voided")
    assert voided["actor_user_id"] == env["admin_id"]
    assert voided["payload"]["reason"] == "Firma ilegible"
    assert voided["payload"]["attempt_id"] == partial["id"]
    # The last valid proof cannot be voided: no event.
    assert_error(
        void(client, admin, partial["id"], evidence["id"], "Otra"), 409, "evidence_required"
    )
    _events("delivery_evidence_voided")

    assert_error(reschedule(client, admin, sid, "2001-01-01"), 422)
    assert mongo_events("delivery_rescheduled") == []
    ok(reschedule(client, admin, sid, "2099-02-03", reason="Pidió otro día"))
    [rescheduled] = _events("delivery_rescheduled")
    assert rescheduled["actor_user_id"] == env["admin_id"]
    assert rescheduled["payload"]["scheduled_for"] == "2099-02-03"
    assert rescheduled["payload"]["reason"] == "Pidió otro día"
    assert rescheduled["payload"]["pending_quantity"] == "5.000"
    assert rescheduled["payload"]["shipment_id"] == sid


def test_failed_attempt_event_and_no_event_on_conflict(client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    ok(fail_attempt(client, admin, sid), 201)
    [event] = _events("delivery_attempt_recorded")
    assert event["payload"]["result"] == "FAILED" and event["payload"]["failure_reason"] == "ABSENT"
    assert event["payload"]["delivered_quantity"] == "0.000"
    # The shipment is in FAILED_DELIVERY: a new attempt is refused and leaves no event.
    assert_error(fail_attempt(client, admin, sid), 409, "shipment_not_deliverable")
    _events("delivery_attempt_recorded")
