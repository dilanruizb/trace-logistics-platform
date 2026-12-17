"""Etapa 8 — audit events in MongoDB (best effort, after the commit): ``incident_created``,
``incident_assigned``, ``incident_status_changed``, ``incident_priority_changed``,
``incident_resolved``, ``incident_closed``, ``incident_reopened``, ``incident_comment_added`` and
``incident_evidence_added|voided`` with actor, customer and payload; rejected operations leave no
event; a Mongo failure never breaks the operation (PostgreSQL is the source of truth)."""

from __future__ import annotations

import pytest

from tests.helpers import assert_error, mongo_events
from tests.incidents_helpers import (
    API,
    add_comment,
    advance,
    assign,
    close,
    create,
    detail,
    new_incident,
    ok,
    reopen,
    resolve,
    timeline,
    transition,
    upload,
    void_evidence,
)

pytestmark = pytest.mark.usefixtures("demo_data")

ALL_EVENTS = (
    "incident_created",
    "incident_assigned",
    "incident_status_changed",
    "incident_priority_changed",
    "incident_resolved",
    "incident_closed",
    "incident_reopened",
    "incident_comment_added",
    "incident_evidence_added",
    "incident_evidence_voided",
)


def _only(event_type: str) -> dict:
    events = mongo_events(event_type)
    assert len(events) == 1, (event_type, events)
    event = events[0]
    assert event["occurred_at"] and event["event_id"]
    return event


def test_every_action_records_its_event(client, inc, itypes):
    admin = inc["admin"]
    incident = new_incident(client, admin, itypes["LOSS"]["id"], inc["andina"], title="Pérdida")
    iid = incident["id"]
    created = _only("incident_created")
    assert created["actor_user_id"] == inc["admin_id"] and created["customer_id"] == inc["andina"]
    assert (
        created["payload"]["incident_id"] == iid
        and created["payload"]["number"] == incident["number"]
    )
    assert (
        created["payload"]["type_code"] == "LOSS" and created["payload"]["priority"] == "CRITICAL"
    )
    assert (
        created["payload"]["title"] == "Pérdida"
        and created["payload"]["reporter_is_customer"] is False
    )

    ok(assign(client, admin, iid, inc["sup_id"], comment="para vos"))
    assigned = _only("incident_assigned")
    assert assigned["payload"]["to_assignee_id"] == inc["sup_id"]
    assert (
        assigned["payload"]["from_assignee_id"] is None
        and assigned["payload"]["previous_status"] == "OPEN"
    )
    ok(transition(client, admin, iid, "IN_RESOLUTION"))
    changed = _only("incident_status_changed")
    assert (
        changed["payload"]["from_status"] == "ASSIGNED"
        and changed["payload"]["status"] == "IN_RESOLUTION"
    )
    ok(
        client.post(
            f"{API}/incidents/{iid}/priority",
            json={"priority": "HIGH", "reason": "bajó"},
            headers=admin,
        )
    )
    priority = _only("incident_priority_changed")
    assert (
        priority["payload"]["from_priority"] == "CRITICAL"
        and priority["payload"]["to_priority"] == "HIGH"
    )
    ok(add_comment(client, admin, iid, "interno", is_internal=True), 201)
    commented = _only("incident_comment_added")
    assert (
        commented["payload"]["is_internal"] is True and commented["payload"]["by_customer"] is False
    )
    evidence = ok(upload(client, admin, iid), 201)
    added = _only("incident_evidence_added")
    assert (
        added["payload"]["evidence_id"] == evidence["id"]
        and added["payload"]["sha256"] == evidence["sha256"]
    )
    ok(void_evidence(client, admin, iid, evidence["id"], "mal"))
    assert _only("incident_evidence_voided")["payload"]["reason"] == "mal"
    ok(resolve(client, admin, iid, result="CLAIM_FILED"))
    resolved = _only("incident_resolved")
    assert resolved["payload"]["result"] == "CLAIM_FILED"
    assert resolved["payload"]["requires_closure_approval"] is True
    ok(close(client, inc["sup"], iid, notes="ok"))
    closed = _only("incident_closed")
    assert (
        closed["actor_user_id"] == inc["sup_id"]
        and closed["payload"]["approved_with_segregation"] is True
    )
    assert closed["payload"]["resolved_by_id"] == inc["admin_id"]
    ok(reopen(client, admin, iid, "reclamo"))
    reopened = _only("incident_reopened")
    assert (
        reopened["payload"]["from_status"] == "CLOSED"
        and reopened["payload"]["reopened_count"] == 1
    )
    assert reopened["payload"]["reason"] == "reclamo"
    # Every event carries the incident identity and the customer.
    for event_type in ALL_EVENTS:
        event = mongo_events(event_type)[0]
        assert event["customer_id"] == inc["andina"] and event["payload"]["incident_id"] == iid


def test_customer_actions_are_marked_in_the_events(client, inc, itypes):
    incident = new_incident(client, inc["ca"], itypes["DELAY"]["id"])
    ok(add_comment(client, inc["ca"], incident["id"], "hola"), 201)

    created = _only("incident_created")
    assert (
        created["actor_user_id"] == inc["ca_id"]
        and created["payload"]["reporter_is_customer"] is True
    )
    commented = _only("incident_comment_added")
    assert (
        commented["payload"]["by_customer"] is True and commented["payload"]["is_internal"] is False
    )


def test_rejected_operations_leave_no_event(client, inc, itypes):
    admin = inc["admin"]
    incident = new_incident(client, admin, itypes["DELAY"]["id"], inc["andina"])
    iid = incident["id"]
    before = {name: len(mongo_events(name)) for name in ALL_EVENTS}

    assert_error(transition(client, admin, iid, "IN_RESOLUTION"), 409)
    assert_error(resolve(client, admin, iid), 409)
    assert_error(close(client, admin, iid), 409)
    assert_error(reopen(client, admin, iid), 409)
    assert_error(assign(client, admin, iid, inc["ca_id"]), 422, "assignee_not_eligible")
    assert_error(add_comment(client, admin, iid, ""), 422)
    assert_error(upload(client, admin, iid, content=b"nope", name="x.png"), 415)
    assert_error(create(client, inc["cp"], itypes["DELAY"]["id"], inc["andina"]), 403)
    assert_error(add_comment(client, inc["cp"], iid), 404)
    assert_error(transition(client, inc["audit"], iid, "IN_ANALYSIS"), 403)

    assert {name: len(mongo_events(name)) for name in ALL_EVENTS} == before


def test_a_mongo_failure_does_not_break_the_operation(client, inc, itypes, monkeypatch):
    """Audit is best effort: with the event store failing, the transactional state (and the
    history in PostgreSQL) is complete and the API answers normally."""
    from pymongo.errors import ServerSelectionTimeoutError

    from app.core import events as events_module

    class _BrokenCollection:
        def insert_one(self, *_args, **_kwargs):
            raise ServerSelectionTimeoutError("mongo down")

    class _BrokenDatabase:
        def __getitem__(self, _name):
            return _BrokenCollection()

    class _BrokenMongo:
        db = _BrokenDatabase()

    admin = inc["admin"]
    monkeypatch.setattr(events_module, "mongo", _BrokenMongo())

    incident = new_incident(client, admin, itypes["DELAY"]["id"], inc["andina"])
    advance(client, admin, incident["id"], "CLOSED", assignee_id=inc["sup_id"])

    final = detail(client, admin, incident["id"])
    assert final["status"] == "CLOSED"
    assert [e["event_type"] for e in timeline(client, admin, incident["id"])] == [
        "CREATED",
        "ASSIGNED",
        "STATUS_CHANGED",
        "RESOLVED",
        "CLOSED",
    ]
    assert mongo_events("incident_created") == []
