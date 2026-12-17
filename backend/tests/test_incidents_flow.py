"""Etapa 8 — incident lifecycle: full cycle, every valid and invalid transition, assignment,
priority, available actions and the history (timeline) from creation to closure."""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from app.extensions import db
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
)

pytestmark = pytest.mark.usefixtures("demo_data")

STATUSES = ("OPEN", "IN_ANALYSIS", "ASSIGNED", "IN_RESOLUTION", "RESOLVED", "CLOSED", "REOPENED")
# POST /transition: the only (from, to) pairs that succeed (the rest: 409).
MANUAL = {
    ("OPEN", "IN_ANALYSIS"),
    ("ASSIGNED", "IN_ANALYSIS"),
    ("REOPENED", "IN_ANALYSIS"),
    ("IN_ANALYSIS", "IN_RESOLUTION"),
    ("ASSIGNED", "IN_RESOLUTION"),
    ("REOPENED", "IN_RESOLUTION"),
    ("IN_RESOLUTION", "IN_ANALYSIS"),
}
# Every (from, to) pair of the status graph (all means: manual, /assign, /resolve, /close, /reopen).
GRAPH = MANUAL | {
    ("OPEN", "ASSIGNED"),
    ("IN_ANALYSIS", "ASSIGNED"),
    ("REOPENED", "ASSIGNED"),
    ("IN_RESOLUTION", "RESOLVED"),
    ("RESOLVED", "CLOSED"),
    ("RESOLVED", "REOPENED"),
    ("CLOSED", "REOPENED"),
}


def _make(client, inc, itypes, state, *, type_code="SHORTAGE"):
    """A fresh incident of Andina in ``state`` (reached through the API; always with an
    assignee except OPEN / the analysis of an unassigned incident)."""
    created = new_incident(client, inc["admin"], itypes[type_code]["id"], inc["andina"])
    if state == "IN_ANALYSIS":  # reached from OPEN: no assignee
        return advance(client, inc["admin"], created["id"], "IN_ANALYSIS")
    return advance(client, inc["admin"], created["id"], state, assignee_id=inc["sup_id"])


# --------------------------------------------------------------------------- full cycle
def test_full_cycle_with_history(app, client, inc, itypes):
    admin, sup = inc["admin"], inc["sup"]
    created = new_incident(
        client,
        admin,
        itypes["SHORTAGE"]["id"],
        inc["andina"],
        title="Faltan unidades",
        description="Faltan 3 unidades",
    )
    iid = created["id"]
    assert created["status"] == "OPEN" and created["number"] == "INC-000001"
    assert created["priority"] == "HIGH" and created["assignee"] is None
    assert created["reopened_count"] == 0 and created["resolutions"] == []
    assert created["reporter"]["id"] == inc["admin_id"] and created["reporter_is_customer"] is False
    assert created["customer_id"] == inc["andina"] and created["related"] is None
    assert set(created["available_actions"]) == {"assign", "analyze", "change_priority"}

    analysis = ok(transition(client, admin, iid, "IN_ANALYSIS", comment="Revisando"))
    assert analysis["status"] == "IN_ANALYSIS"
    assert set(analysis["available_actions"]) == {"assign", "change_priority"}

    assigned = ok(assign(client, admin, iid, inc["sup_id"], comment="A resolver"))
    assert assigned["status"] == "ASSIGNED" and assigned["assignee"]["id"] == inc["sup_id"]
    assert set(assigned["available_actions"]) == {
        "reassign",
        "analyze",
        "start_resolution",
        "change_priority",
    }

    started = ok(transition(client, admin, iid, "IN_RESOLUTION"))
    assert started["status"] == "IN_RESOLUTION"
    assert set(started["available_actions"]) == {
        "reassign",
        "back_to_analysis",
        "resolve",
        "change_priority",
    }

    ok(add_comment(client, admin, iid, "Nota interna", is_internal=True), 201)
    resolved = ok(resolve(client, sup, iid, notes="Notas de la resolución"))
    assert resolved["status"] == "RESOLVED" and resolved["resolved_at"]
    assert resolved["closed_at"] is None and len(resolved["resolutions"]) == 1
    only = resolved["resolutions"][0]
    assert only["cause"] == "Error de conteo" and only["result"] == "CORRECTED"
    assert only["resolved_by"]["id"] == inc["sup_id"] and only["closure"] is None
    assert set(resolved["available_actions"]) == {"close", "reopen"}

    closed = ok(close(client, admin, iid, notes="Conforme"))
    assert closed["status"] == "CLOSED" and closed["closed_at"] and closed["resolved_at"]
    assert closed["resolutions"][0]["closure"]["approved_by"]["id"] == inc["admin_id"]
    assert closed["resolutions"][0]["closure"]["notes"] == "Conforme"
    assert closed["available_actions"] == ["reopen"]

    reopened = ok(reopen(client, admin, iid, "Reclamo posterior"))
    assert reopened["status"] == "REOPENED" and reopened["reopened_count"] == 1
    assert reopened["resolved_at"] is None and reopened["closed_at"] is None
    assert len(reopened["resolutions"]) == 1  # the history of the first cycle stays

    # Complete timeline: origin -> resolution.
    events = timeline(client, admin, iid)
    assert [e["event_type"] for e in events] == [
        "CREATED",
        "STATUS_CHANGED",
        "ASSIGNED",
        "STATUS_CHANGED",
        "COMMENT_ADDED",
        "RESOLVED",
        "CLOSED",
        "REOPENED",
    ]
    created_ts = [e["created_at"] for e in events]
    assert created_ts == sorted(created_ts)
    assert [(e["from_status"], e["to_status"]) for e in events if e["from_status"]] == [
        ("OPEN", "IN_ANALYSIS"),
        ("IN_ANALYSIS", "ASSIGNED"),
        ("ASSIGNED", "IN_RESOLUTION"),
        ("IN_RESOLUTION", "RESOLVED"),
        ("RESOLVED", "CLOSED"),
        ("CLOSED", "REOPENED"),
    ]
    assert all(e["actor"]["id"] for e in events)
    by_type = {e["event_type"]: e for e in events}
    assert by_type["CREATED"]["to_status"] == "OPEN"
    assert by_type["CREATED"]["data"]["type_code"] == "SHORTAGE"
    assert by_type["ASSIGNED"]["data"]["to_assignee_id"] == inc["sup_id"]
    assert by_type["ASSIGNED"]["data"]["comment"] == "A resolver"
    assert by_type["RESOLVED"]["data"]["result"] == "CORRECTED"
    assert by_type["CLOSED"]["data"]["notes"] == "Conforme"
    assert by_type["REOPENED"]["data"]["reason"] == "Reclamo posterior"

    # Audit events (Mongo, best effort post-commit).
    for event in (
        "incident_created",
        "incident_assigned",
        "incident_status_changed",
        "incident_resolved",
        "incident_closed",
        "incident_reopened",
        "incident_comment_added",
    ):
        assert mongo_events(event), event
    resolved_event = mongo_events("incident_resolved")[0]
    assert resolved_event["payload"]["number"] == "INC-000001"
    assert resolved_event["customer_id"] == inc["andina"]

    # History rows live in PostgreSQL.
    with app.app_context():
        count = db.session.scalar(sa.text("SELECT count(*) FROM incident_events"))
        db.session.remove()
    assert count == 8


def test_creation_with_assignee_starts_assigned(client, inc, itypes):
    created = new_incident(
        client, inc["admin"], itypes["DELAY"]["id"], inc["andina"], assignee_id=inc["sup_id"]
    )

    assert created["status"] == "ASSIGNED" and created["assignee"]["id"] == inc["sup_id"]
    assert [e["event_type"] for e in timeline(client, inc["admin"], created["id"])] == [
        "CREATED",
        "ASSIGNED",
    ]


def test_incident_numbers_are_sequential_and_unique(client, inc, itypes):
    numbers = [
        new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])["number"]
        for _ in range(3)
    ]

    assert numbers == ["INC-000001", "INC-000002", "INC-000003"]


# --------------------------------------------------------------------------- transitions
@pytest.mark.parametrize("source", STATUSES)
@pytest.mark.parametrize("target", STATUSES)
def test_manual_transition_matrix(client, inc, itypes, source, target):
    """POST /transition: valid pairs succeed (and record an event); everything else is 409
    ``invalid_incident_transition`` and leaves the incident unchanged."""
    incident = _make(client, inc, itypes, source)
    if source == "IN_ANALYSIS":  # unassigned analysis cannot start the resolution: separate test
        ok(assign(client, inc["admin"], incident["id"], inc["sup_id"]))
        incident = ok(transition(client, inc["admin"], incident["id"], "IN_ANALYSIS"))
    before_events = len(timeline(client, inc["admin"], incident["id"]))
    comment = {"comment": "motivo"} if source == "IN_RESOLUTION" else {}

    response = transition(client, inc["admin"], incident["id"], target, **comment)

    if (source, target) in MANUAL:
        assert ok(response)["status"] == target
        events = timeline(client, inc["admin"], incident["id"])
        assert len(events) == before_events + 1
        assert (events[-1]["from_status"], events[-1]["to_status"]) == (source, target)
        assert events[-1]["event_type"] == "STATUS_CHANGED"
    else:
        error = assert_error(response, 409, "invalid_incident_transition")
        assert error["details"]["status"] == source
        after = detail(client, inc["admin"], incident["id"])
        assert after["status"] == source
        assert len(timeline(client, inc["admin"], incident["id"])) == before_events


def test_start_resolution_requires_assignee(client, inc, itypes):
    incident = _make(client, inc, itypes, "IN_ANALYSIS")  # no assignee
    assert incident["assignee"] is None

    r = transition(client, inc["admin"], incident["id"], "IN_RESOLUTION")

    assert_error(r, 409, "assignee_required")
    assert detail(client, inc["admin"], incident["id"])["status"] == "IN_ANALYSIS"


def test_back_to_analysis_requires_a_comment(client, inc, itypes):
    incident = _make(client, inc, itypes, "IN_RESOLUTION")

    assert_error(
        transition(client, inc["admin"], incident["id"], "IN_ANALYSIS"), 422, "validation_error"
    )
    assert_error(
        transition(client, inc["admin"], incident["id"], "IN_ANALYSIS", comment="   "),
        422,
        "validation_error",
    )
    back = ok(transition(client, inc["admin"], incident["id"], "IN_ANALYSIS", comment="Falta dato"))
    assert back["status"] == "IN_ANALYSIS"
    last = timeline(client, inc["admin"], incident["id"])[-1]
    assert last["data"]["comment"] == "Falta dato"


def test_transition_rejects_unknown_status_and_extra_fields(client, inc, itypes):
    incident = _make(client, inc, itypes, "OPEN")
    for body in ({"status": "DONE"}, {}, {"status": "IN_ANALYSIS", "foo": 1}):
        r = client.post(
            f"{API}/incidents/{incident['id']}/transition", json=body, headers=inc["admin"]
        )
        assert_error(r, 422, "validation_error")


@pytest.mark.parametrize("source", STATUSES)
def test_other_actions_per_state(client, inc, itypes, source):
    """assign / resolve / close / reopen / priority per state: only the valid ones work."""
    expect = {
        "assign": source in ("OPEN", "IN_ANALYSIS", "ASSIGNED", "IN_RESOLUTION", "REOPENED"),
        "resolve": source == "IN_RESOLUTION",
        "close": source == "RESOLVED",
        "reopen": source in ("RESOLVED", "CLOSED"),
        "priority": source in ("OPEN", "IN_ANALYSIS", "ASSIGNED", "IN_RESOLUTION", "REOPENED"),
    }
    actions = {
        "assign": lambda i: assign(client, inc["admin"], i, inc["admin_id"]),
        "resolve": lambda i: resolve(client, inc["admin"], i),
        "close": lambda i: close(client, inc["admin"], i),
        "reopen": lambda i: reopen(client, inc["admin"], i),
        "priority": lambda i: client.post(
            f"{API}/incidents/{i}/priority",
            json={"priority": "LOW", "reason": "motivo"},
            headers=inc["admin"],
        ),
    }
    for name, run in actions.items():
        incident = _make(client, inc, itypes, source)
        response = run(incident["id"])
        if expect[name]:
            assert response.status_code == 200, (source, name, response.get_json())
        elif name in ("assign", "priority"):
            assert_error(response, 409, "incident_not_editable")
        else:
            assert_error(response, 409, "invalid_incident_transition")
        if not expect[name]:
            assert detail(client, inc["admin"], incident["id"])["status"] == source


def test_database_trigger_rejects_invalid_status_graph(app, client, inc, itypes):
    """The status graph is enforced in PostgreSQL too: any pair outside it fails with
    ``trg_incidents_transition`` even through direct SQL."""
    checked = 0
    for source in STATUSES:
        incident = _make(client, inc, itypes, source)
        for target in STATUSES:
            if target == source or (source, target) in GRAPH:
                continue
            with app.app_context():
                with pytest.raises(sa.exc.IntegrityError) as excinfo:
                    db.session.execute(
                        sa.text("UPDATE incidents SET status = :s WHERE id = :i"),
                        {"s": target, "i": incident["id"]},
                    )
                assert excinfo.value.orig.diag.constraint_name == "trg_incidents_transition", (
                    source,
                    target,
                )
                db.session.rollback()
                db.session.remove()
            checked += 1
        assert detail(client, inc["admin"], incident["id"])["status"] == source
    assert checked == 7 * 6 - len(GRAPH)


# --------------------------------------------------------------------------- assignment
def test_assign_reassign_and_events(client, inc, itypes):
    incident = _make(client, inc, itypes, "OPEN")
    iid = incident["id"]

    first = ok(assign(client, inc["admin"], iid, inc["sup_id"], comment="Tomalo vos"))
    assert first["status"] == "ASSIGNED" and first["assignee"]["id"] == inc["sup_id"]
    assert first["assignee"]["full_name"]

    second = ok(assign(client, inc["admin"], iid, inc["disp_id"]))
    assert second["status"] == "ASSIGNED" and second["assignee"]["id"] == inc["disp_id"]
    assert "reassign" in second["available_actions"]

    events = [e for e in timeline(client, inc["admin"], iid) if e["event_type"] != "CREATED"]
    assert [e["event_type"] for e in events] == ["ASSIGNED", "REASSIGNED"]
    assert events[1]["data"]["from_assignee_id"] == inc["sup_id"]
    assert events[1]["data"]["to_assignee_id"] == inc["disp_id"]
    # Same assignee again: nothing changes, no extra event.
    ok(assign(client, inc["admin"], iid, inc["disp_id"]))
    assert len(timeline(client, inc["admin"], iid)) == 3


def test_reassign_in_resolution_keeps_status(client, inc, itypes):
    incident = _make(client, inc, itypes, "IN_RESOLUTION")

    r = ok(assign(client, inc["admin"], incident["id"], inc["disp_id"]))

    assert r["status"] == "IN_RESOLUTION" and r["assignee"]["id"] == inc["disp_id"]
    last = timeline(client, inc["admin"], incident["id"])[-1]
    assert last["event_type"] == "REASSIGNED" and last["from_status"] is None


@pytest.mark.parametrize("source", ["OPEN", "IN_ANALYSIS", "REOPENED"])
def test_assign_moves_to_assigned(client, inc, itypes, source):
    incident = _make(client, inc, itypes, source)

    r = ok(assign(client, inc["admin"], incident["id"], inc["sup_id"]))

    assert r["status"] == "ASSIGNED"
    last = timeline(client, inc["admin"], incident["id"])[-1]
    assert (last["from_status"], last["to_status"]) == (source, "ASSIGNED")


def test_assignee_not_eligible(client, inc, itypes, make_user, admin_headers):
    incident = _make(client, inc, itypes, "OPEN")
    iid = incident["id"]
    inactive_id, _ = make_user("inactivo@trace.local", role="SUPERVISOR")
    ok(client.post(f"{API}/users/{inactive_id}/disable", headers=admin_headers))
    other_scope_id, _ = make_user(
        "otro-alcance@trace.local", role="DISPATCH_OPERATOR", role_scope=inc["plata"]
    )
    candidates = {
        "customer user": inc["ca_id"],
        "auditor (read only)": inc["audit_id"],
        "operator without incidents.manage": inc["oper_id"],
        "carrier user": inc["carrier_id"],
        "inactive user": inactive_id,
        "dispatcher scoped to another customer": other_scope_id,
        "unknown user": "00000000-0000-4000-8000-0000000000aa",
    }

    for label, user_id in candidates.items():
        error = assert_error(
            assign(client, inc["admin"], iid, user_id), 422, "assignee_not_eligible"
        )
        assert error["details"], label
    after = detail(client, inc["admin"], iid)
    assert after["status"] == "OPEN" and after["assignee"] is None
    # The creation applies the same rule.
    assert_error(
        create(
            client, inc["admin"], itypes["DELAY"]["id"], inc["andina"], assignee_id=inc["ca_id"]
        ),
        422,
        "assignee_not_eligible",
    )


def test_dispatcher_scoped_to_customer_is_eligible_only_for_it(client, inc, itypes):
    andina = _make(client, inc, itypes, "OPEN")
    plata = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["plata"])

    assert ok(assign(client, inc["admin"], andina["id"], inc["disp_id"]))["status"] == "ASSIGNED"
    assert_error(
        assign(client, inc["admin"], plata["id"], inc["disp_id"]), 422, "assignee_not_eligible"
    )


def test_assign_validation(client, inc, itypes):
    incident = _make(client, inc, itypes, "OPEN")
    url = f"{API}/incidents/{incident['id']}/assign"

    for body in ({}, {"assignee_id": "no-uuid"}, {"assignee_id": inc["sup_id"], "x": 1}):
        assert_error(client.post(url, json=body, headers=inc["admin"]), 422, "validation_error")


def test_assignees_endpoint(client, inc, make_user, admin_headers):
    inactive_id, _ = make_user("inactivo@trace.local", role="SUPERVISOR")
    ok(client.post(f"{API}/users/{inactive_id}/disable", headers=admin_headers))
    scoped_plata, _ = make_user(
        "plata-only@trace.local", role="DISPATCH_OPERATOR", role_scope=inc["plata"]
    )

    everyone = ok(client.get(f"{API}/incidents/assignees", headers=inc["admin"]))["items"]
    ids = {u["id"] for u in everyone}
    assert {inc["admin_id"], inc["sup_id"], inc["disp_id"], scoped_plata} <= ids
    assert not ({inc["audit_id"], inc["oper_id"], inc["ca_id"], inc["cp_id"], inactive_id} & ids)
    assert inc["carrier_id"] not in ids

    andina = ok(
        client.get(
            f"{API}/incidents/assignees",
            query_string={"customer_id": inc["andina"]},
            headers=inc["admin"],
        )
    )["items"]
    andina_ids = {u["id"] for u in andina}
    assert inc["disp_id"] in andina_ids and scoped_plata not in andina_ids
    plata = ok(
        client.get(
            f"{API}/incidents/assignees",
            query_string={"customer_id": inc["plata"]},
            headers=inc["admin"],
        )
    )["items"]
    plata_ids = {u["id"] for u in plata}
    assert scoped_plata in plata_ids and inc["disp_id"] not in plata_ids

    # Who may ask: internal users with incidents.manage.
    assert client.get(f"{API}/incidents/assignees", headers=inc["disp"]).status_code == 200
    for key in ("ca", "audit", "oper", "carrier"):
        assert_error(client.get(f"{API}/incidents/assignees", headers=inc[key]), 403)
    assert_error(client.get(f"{API}/incidents/assignees"), 401)
    # A dispatcher scoped to Andina cannot list the candidates for Plata.
    assert_error(
        client.get(
            f"{API}/incidents/assignees",
            query_string={"customer_id": inc["plata"]},
            headers=inc["disp"],
        ),
        403,
    )


def test_assignees_items_have_full_name(client, inc):
    items = ok(client.get(f"{API}/incidents/assignees", headers=inc["admin"]))["items"]

    assert items and all(set(u) == {"id", "full_name"} and u["full_name"] for u in items)


# --------------------------------------------------------------------------- priority
def test_priority_change_with_reason(client, inc, itypes):
    incident = _make(client, inc, itypes, "IN_RESOLUTION")
    url = f"{API}/incidents/{incident['id']}/priority"

    changed = ok(
        client.post(
            url, json={"priority": "CRITICAL", "reason": "Cliente VIP"}, headers=inc["admin"]
        )
    )

    assert changed["priority"] == "CRITICAL" and changed["status"] == "IN_RESOLUTION"
    event = timeline(client, inc["admin"], incident["id"])[-1]
    assert event["event_type"] == "PRIORITY_CHANGED" and event["is_internal"] is True
    assert event["data"] == {
        "from_priority": "HIGH",
        "to_priority": "CRITICAL",
        "reason": "Cliente VIP",
    }
    assert mongo_events("incident_priority_changed")[0]["payload"]["reason"] == "Cliente VIP"


@pytest.mark.parametrize(
    "body",
    [
        {"priority": "LOW"},
        {"priority": "LOW", "reason": ""},
        {"priority": "LOW", "reason": "   "},
        {"reason": "x"},
        {"priority": "URGENT", "reason": "x"},
        {"priority": "HIGH", "reason": "misma prioridad"},  # SHORTAGE is HIGH by default
        {"priority": "LOW", "reason": "x" * 501},
    ],
)
def test_priority_change_validation(client, inc, itypes, body):
    incident = _make(client, inc, itypes, "OPEN")

    r = client.post(f"{API}/incidents/{incident['id']}/priority", json=body, headers=inc["admin"])

    assert_error(r, 422, "validation_error")
    assert detail(client, inc["admin"], incident["id"])["priority"] == "HIGH"
    assert len(timeline(client, inc["admin"], incident["id"])) == 1


def test_priority_cannot_change_when_resolved_or_closed(client, inc, itypes):
    for state in ("RESOLVED", "CLOSED"):
        incident = _make(client, inc, itypes, state)
        r = client.post(
            f"{API}/incidents/{incident['id']}/priority",
            json={"priority": "LOW", "reason": "x"},
            headers=inc["admin"],
        )
        assert_error(r, 409, "incident_not_editable")
        assert detail(client, inc["admin"], incident["id"])["priority"] == "HIGH"


# --------------------------------------------------------------------------- available actions
def test_available_actions_by_state_for_admin(client, inc, itypes):
    expected = {
        "OPEN": {"assign", "analyze", "change_priority"},
        "IN_ANALYSIS": {"assign", "change_priority"},  # no assignee: no start_resolution
        "ASSIGNED": {"reassign", "analyze", "start_resolution", "change_priority"},
        "IN_RESOLUTION": {"reassign", "back_to_analysis", "resolve", "change_priority"},
        "RESOLVED": {"close", "reopen"},
        "CLOSED": {"reopen"},
        "REOPENED": {"reassign", "analyze", "start_resolution", "change_priority", "reopen"}
        - {"reopen"},
    }
    for state, actions in expected.items():
        incident = _make(client, inc, itypes, state)
        assert set(incident["available_actions"]) == actions, state
        assert set(detail(client, inc["admin"], incident["id"])["available_actions"]) == actions


def test_available_actions_by_role(client, inc, itypes):
    incident = _make(client, inc, itypes, "IN_RESOLUTION")
    iid = incident["id"]
    resolved = ok(resolve(client, inc["admin"], iid))
    assert set(resolved["available_actions"]) == {"close", "reopen"}

    # Dispatcher (manage, no reopen): can close this (non-LOSS) incident, cannot reopen it.
    assert set(detail(client, inc["disp"], iid)["available_actions"]) == {"close"}
    # Auditor, customers, operator: nothing (read only / no write rights).
    assert detail(client, inc["audit"], iid)["available_actions"] == []
    assert detail(client, inc["ca"], iid)["available_actions"] == []
    ok(close(client, inc["admin"], iid))
    assert set(detail(client, inc["sup"], iid)["available_actions"]) == {"reopen"}
    assert detail(client, inc["disp"], iid)["available_actions"] == []
