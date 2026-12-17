"""Etapa 8 — resolution, closure (segregation of duties for LOSS), repeated reopening with several
resolutions, and the DB guarantees of resolutions."""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import assert_error, mongo_events
from tests.incidents_helpers import (
    API,
    advance,
    assign,
    close,
    detail,
    new_incident,
    ok,
    reopen,
    resolve,
    timeline,
    transition,
)

pytestmark = pytest.mark.usefixtures("demo_data")


def _in_resolution(client, inc, itypes, code="SHORTAGE", headers=None, assignee=None):
    headers = headers or inc["admin"]
    created = new_incident(client, headers, itypes[code]["id"], inc["andina"])
    return advance(
        client, headers, created["id"], "IN_RESOLUTION", assignee_id=assignee or inc["sup_id"]
    )


# --------------------------------------------------------------------------- resolve: fields
@pytest.mark.parametrize(
    "body",
    [
        {"corrective_action": "a", "result": "CORRECTED"},
        {"cause": "c", "result": "CORRECTED"},
        {"cause": "c", "corrective_action": "a"},
        {"cause": "", "corrective_action": "a", "result": "CORRECTED"},
        {"cause": "   ", "corrective_action": "a", "result": "CORRECTED"},
        {"cause": "c", "corrective_action": " ", "result": "CORRECTED"},
        {"cause": "c", "corrective_action": "a", "result": "FIXED"},
        {"cause": "c" * 2001, "corrective_action": "a", "result": "OTHER"},
        {"cause": "c", "corrective_action": "a", "result": "OTHER", "notes": "n" * 2001},
        {"cause": "c", "corrective_action": "a", "result": "OTHER", "resolved_by_id": "x"},
        {
            "cause": "c",
            "corrective_action": "a",
            "result": "COMPENSATED",
            "compensation_reference": {"type": "INVENTORY_MOVEMENT"},
        },
        {
            "cause": "c",
            "corrective_action": "a",
            "result": "COMPENSATED",
            "compensation_reference": {
                "type": "BOGUS",
                "id": "00000000-0000-4000-8000-000000000001",
            },
        },
    ],
)
def test_resolve_validation(client, inc, itypes, body):
    incident = _in_resolution(client, inc, itypes)

    r = client.post(f"{API}/incidents/{incident['id']}/resolve", json=body, headers=inc["admin"])

    assert_error(r, 422, "validation_error")
    after = detail(client, inc["admin"], incident["id"])
    assert after["status"] == "IN_RESOLUTION" and after["resolutions"] == []


@pytest.mark.parametrize(
    "result",
    ["CORRECTED", "COMPENSATED", "NO_ACTION_REQUIRED", "CLIENT_NOTIFIED", "CLAIM_FILED", "OTHER"],
)
def test_every_result_is_accepted(client, inc, itypes, result):
    incident = _in_resolution(client, inc, itypes)

    resolved = ok(resolve(client, inc["admin"], incident["id"], result=result, notes="Nota"))

    assert resolved["resolutions"][0]["result"] == result
    assert resolved["resolutions"][0]["notes"] == "Nota"
    assert resolved["resolutions"][0]["compensation_reference_type"] is None


def test_resolve_records_who_and_when(client, inc, itypes):
    incident = _in_resolution(client, inc, itypes, assignee=inc["sup_id"])

    resolved = ok(resolve(client, inc["sup"], incident["id"]))

    res = resolved["resolutions"][0]
    assert res["resolved_by"]["id"] == inc["sup_id"]
    assert res["resolved_at"] == resolved["resolved_at"]
    assert res["closure"] is None
    event = [
        e for e in timeline(client, inc["admin"], incident["id"]) if e["event_type"] == "RESOLVED"
    ]
    assert len(event) == 1 and event[0]["actor"]["id"] == inc["sup_id"]
    assert event[0]["data"]["resolution_id"] == res["id"]


def test_resolve_needs_manage_and_in_resolution_state(client, inc, itypes):
    incident = _in_resolution(client, inc, itypes)
    for key in ("audit", "oper", "ca", "carrier"):
        assert resolve(client, inc[key], incident["id"]).status_code == 403, key
    assert detail(client, inc["admin"], incident["id"])["status"] == "IN_RESOLUTION"

    # The scoped dispatcher can resolve incidents of its customer.
    assert ok(resolve(client, inc["disp"], incident["id"]))["status"] == "RESOLVED"


def test_resolve_twice_second_is_rejected(client, inc, itypes):
    incident = _in_resolution(client, inc, itypes)
    ok(resolve(client, inc["admin"], incident["id"]))

    assert_error(resolve(client, inc["admin"], incident["id"]), 409, "invalid_incident_transition")
    assert len(detail(client, inc["admin"], incident["id"])["resolutions"]) == 1


# --------------------------------------------------------------------------- closure
def test_close_standard_type_by_the_resolver_is_allowed(client, inc, itypes):
    incident = _in_resolution(client, inc, itypes)
    ok(resolve(client, inc["admin"], incident["id"]))

    closed = ok(close(client, inc["admin"], incident["id"], notes="Cerrada"))

    assert closed["status"] == "CLOSED"
    assert closed["resolutions"][0]["closure"]["approved_by"]["id"] == inc["admin_id"]


def test_close_requires_manage_permission(client, inc, itypes):
    incident = _in_resolution(client, inc, itypes)
    ok(resolve(client, inc["admin"], incident["id"]))

    for key in ("audit", "oper", "ca", "cp", "carrier"):
        assert close(client, inc[key], incident["id"]).status_code in (403, 404), key
    assert detail(client, inc["admin"], incident["id"])["status"] == "RESOLVED"
    assert ok(close(client, inc["disp"], incident["id"]))["status"] == "CLOSED"


def test_loss_closure_requires_a_different_user(client, inc, itypes):
    """LOSS requires closure approval: the resolver cannot close it (409), a user without
    ``incidents.approve_closure`` cannot (403), another approver can."""
    incident = _in_resolution(client, inc, itypes, code="LOSS")
    assert incident["priority"] == "CRITICAL"
    iid = incident["id"]
    ok(resolve(client, inc["admin"], iid, result="CLAIM_FILED"))

    assert_error(close(client, inc["admin"], iid), 409, "closure_requires_different_user")
    assert_error(close(client, inc["disp"], iid), 403)  # manage, but not approve_closure
    assert close(client, inc["audit"], iid).status_code == 403
    after = detail(client, inc["admin"], iid)
    assert after["status"] == "RESOLVED" and after["closed_at"] is None
    # available_actions follow the same rule.
    assert "close" not in after["available_actions"]
    assert "close" in detail(client, inc["sup"], iid)["available_actions"]
    assert "close" not in detail(client, inc["disp"], iid)["available_actions"]

    closed = ok(close(client, inc["sup"], iid, notes="Aprobado por supervisión"))
    assert closed["status"] == "CLOSED"
    closure = closed["resolutions"][0]["closure"]
    assert closure["approved_by"]["id"] == inc["sup_id"] and closure["notes"]
    assert mongo_events("incident_closed")[0]["payload"]["approved_with_segregation"] is True


def test_loss_resolved_by_supervisor_is_closed_by_admin(client, inc, itypes):
    incident = _in_resolution(client, inc, itypes, code="LOSS", assignee=inc["sup_id"])
    ok(resolve(client, inc["sup"], incident["id"]))

    assert_error(close(client, inc["sup"], incident["id"]), 409, "closure_requires_different_user")
    assert ok(close(client, inc["admin"], incident["id"]))["status"] == "CLOSED"


def test_configured_type_with_approval_applies_the_same_rule(client, inc):
    created = ok(
        client.post(
            f"{API}/incident-types",
            json={
                "code": "CON_APROBACION",
                "name": "Con aprobación",
                "requires_closure_approval": True,
            },
            headers=inc["admin"],
        ),
        201,
    )
    incident = new_incident(client, inc["admin"], created["id"], inc["andina"])
    advance(client, inc["admin"], incident["id"], "RESOLVED", assignee_id=inc["sup_id"])

    assert_error(
        close(client, inc["admin"], incident["id"]), 409, "closure_requires_different_user"
    )
    assert ok(close(client, inc["sup"], incident["id"]))["status"] == "CLOSED"


def test_closure_segregation_is_enforced_by_the_database(app, client, inc, itypes):
    incident = _in_resolution(client, inc, itypes, code="LOSS")
    ok(resolve(client, inc["admin"], incident["id"]))
    with app.app_context():
        with pytest.raises(sa.exc.IntegrityError) as excinfo:
            db.session.execute(
                sa.text(
                    "UPDATE incidents SET status = 'CLOSED', closed_at = now(), "
                    "closed_by_id = :u WHERE id = :i"
                ),
                {"u": inc["admin_id"], "i": incident["id"]},
            )
        assert excinfo.value.orig.diag.constraint_name == "trg_incidents_closure_segregation"
        db.session.rollback()
        db.session.remove()
    assert detail(client, inc["admin"], incident["id"])["status"] == "RESOLVED"


def test_closed_incident_cannot_be_changed(client, inc, itypes):
    incident = _in_resolution(client, inc, itypes)
    ok(resolve(client, inc["admin"], incident["id"]))
    ok(close(client, inc["admin"], incident["id"]))

    assert_error(
        assign(client, inc["admin"], incident["id"], inc["sup_id"]), 409, "incident_not_editable"
    )
    assert_error(close(client, inc["admin"], incident["id"]), 409, "invalid_incident_transition")
    assert_error(resolve(client, inc["admin"], incident["id"]), 409, "invalid_incident_transition")
    assert_error(
        transition(client, inc["admin"], incident["id"], "IN_ANALYSIS"),
        409,
        "invalid_incident_transition",
    )


# --------------------------------------------------------------------------- reopening
def test_reopen_requires_reason_and_permission(client, inc, itypes):
    incident = _in_resolution(client, inc, itypes)
    ok(resolve(client, inc["admin"], incident["id"]))
    iid = incident["id"]

    assert_error(
        client.post(f"{API}/incidents/{iid}/reopen", json={}, headers=inc["admin"]),
        422,
        "validation_error",
    )
    assert_error(
        client.post(f"{API}/incidents/{iid}/reopen", json={"reason": "  "}, headers=inc["admin"]),
        422,
        "validation_error",
    )
    for key in ("disp", "audit", "oper", "ca", "carrier"):  # no incidents.reopen
        assert reopen(client, inc[key], iid).status_code in (403, 404), key
    assert detail(client, inc["admin"], iid)["status"] == "RESOLVED"


def test_reopen_from_resolved_and_from_closed(client, inc, itypes):
    resolved = _in_resolution(client, inc, itypes)
    ok(resolve(client, inc["admin"], resolved["id"]))
    closed = _in_resolution(client, inc, itypes)
    ok(resolve(client, inc["admin"], closed["id"]))
    ok(close(client, inc["admin"], closed["id"]))

    for incident in (resolved, closed):
        again = ok(reopen(client, inc["sup"], incident["id"], "Motivo"))
        assert again["status"] == "REOPENED" and again["reopened_count"] == 1
        assert again["resolved_at"] is None and again["closed_at"] is None
        assert again["assignee"]["id"] == inc["sup_id"]  # the responsible stays
        assert len(again["resolutions"]) == 1
    assert mongo_events("incident_reopened")


def test_multiple_reopenings_keep_every_resolution(client, inc, itypes):
    incident = _in_resolution(client, inc, itypes)
    iid = incident["id"]
    causes = ["primera causa", "segunda causa", "tercera causa", "cuarta causa"]

    for cycle, cause in enumerate(causes):
        if cycle:
            ok(reopen(client, inc["admin"], iid, f"Reclamo {cycle}"))
            ok(transition(client, inc["admin"], iid, "IN_ANALYSIS"))
            ok(transition(client, inc["admin"], iid, "IN_RESOLUTION"))
        resolved = ok(resolve(client, inc["admin"], iid, cause=cause))
        assert len(resolved["resolutions"]) == cycle + 1
        if cycle % 2 == 0:  # alternate: close, or reopen straight from RESOLVED
            ok(close(client, inc["admin"], iid, notes=f"cierre {cycle}"))

    final = detail(client, inc["admin"], iid)
    assert final["status"] == "RESOLVED" and final["reopened_count"] == 3
    assert [r["cause"] for r in final["resolutions"]] == causes
    closures = [r["closure"] for r in final["resolutions"]]
    assert [c is not None for c in closures] == [True, False, True, False]
    assert closures[0]["notes"] == "cierre 0" and closures[2]["notes"] == "cierre 2"
    resolved_at = [r["resolved_at"] for r in final["resolutions"]]
    assert resolved_at == sorted(resolved_at)

    kinds = [e["event_type"] for e in timeline(client, inc["admin"], iid)]
    assert kinds.count("RESOLVED") == 4 and kinds.count("REOPENED") == 3
    assert kinds.count("CLOSED") == 2


def test_reopened_incident_follows_the_graph_again(client, inc, itypes):
    incident = _in_resolution(client, inc, itypes)
    iid = incident["id"]
    ok(resolve(client, inc["admin"], iid))
    ok(reopen(client, inc["admin"], iid))

    assert_error(reopen(client, inc["admin"], iid), 409, "invalid_incident_transition")
    assert_error(close(client, inc["admin"], iid), 409, "invalid_incident_transition")
    assert_error(resolve(client, inc["admin"], iid), 409, "invalid_incident_transition")
    # REOPENED -> IN_RESOLUTION directly (it keeps its assignee) and resolve again.
    assert ok(transition(client, inc["admin"], iid, "IN_RESOLUTION"))["status"] == "IN_RESOLUTION"
    assert ok(resolve(client, inc["admin"], iid, cause="otra"))["status"] == "RESOLVED"


def test_loss_cycles_apply_segregation_per_resolution(client, inc, itypes):
    incident = _in_resolution(client, inc, itypes, code="LOSS", assignee=inc["sup_id"])
    iid = incident["id"]
    ok(resolve(client, inc["admin"], iid))
    ok(close(client, inc["sup"], iid))
    ok(reopen(client, inc["admin"], iid))
    ok(transition(client, inc["admin"], iid, "IN_RESOLUTION"))
    ok(resolve(client, inc["sup"], iid, cause="segunda"))

    assert_error(close(client, inc["sup"], iid), 409, "closure_requires_different_user")
    closed = ok(close(client, inc["admin"], iid))
    assert [r["closure"]["approved_by"]["id"] for r in closed["resolutions"]] == [
        inc["sup_id"],
        inc["admin_id"],
    ]
    assert closed["reopened_count"] == 1


# --------------------------------------------------------------------------- DB guarantees
def _db_error(app, sql: str, **params) -> str | None:
    """Run ``sql`` in a fresh session; return the violated constraint (or ``None`` if it ran
    through; changes are rolled back anyway)."""
    with app.app_context():
        try:
            db.session.execute(sa.text(sql), params)
            return None
        except sa.exc.DBAPIError as error:
            return getattr(error.orig.diag, "constraint_name", None) or str(error.orig)
        finally:
            db.session.rollback()
            db.session.remove()


def test_resolutions_are_append_only_in_the_database(app, client, inc, itypes):
    incident = _in_resolution(client, inc, itypes)
    iid = incident["id"]
    ok(resolve(client, inc["admin"], iid))
    ok(close(client, inc["admin"], iid, notes="x"))

    assert (
        _db_error(app, "DELETE FROM incident_resolutions") == "trg_incident_resolutions_no_delete"
    )
    assert (
        _db_error(app, "UPDATE incident_resolutions SET cause = 'otra cosa'")
        == "trg_incident_resolutions_immutable"
    )
    assert (
        _db_error(app, "UPDATE incident_resolutions SET result = 'OTHER'")
        == "trg_incident_resolutions_immutable"
    )
    assert (
        _db_error(app, "UPDATE incident_resolutions SET closure_notes = 'cambiada'")
        == "trg_incident_resolutions_already_closed"
    )
    assert (
        _db_error(
            app,
            "UPDATE incident_resolutions SET resolved_by_id = :u",
            u=inc["sup_id"],
        )
        == "trg_incident_resolutions_immutable"
    )


def test_resolution_requires_in_resolution_and_one_per_cycle(app, client, inc, itypes):
    incident = _in_resolution(client, inc, itypes)
    iid = incident["id"]
    insert = (
        "INSERT INTO incident_resolutions (id, incident_id, customer_id, cause, corrective_action, "
        "result, resolved_by_id, resolved_at) VALUES (gen_random_uuid(), :i, :c, 'c', 'a', "
        "'OTHER', :u, now())"
    )
    params = {"i": iid, "c": inc["andina"], "u": inc["admin_id"]}

    ok(resolve(client, inc["admin"], iid))
    # Already RESOLVED: no resolution can be inserted (state) ...
    assert _db_error(app, insert, **params) == "trg_incident_resolutions_state"
    ok(reopen(client, inc["admin"], iid))
    ok(transition(client, inc["admin"], iid, "IN_RESOLUTION"))
    # ... and a second row for the same cycle is not possible either: insert one by hand, then
    # a second insert in the same cycle fails.
    with app.app_context():
        db.session.execute(sa.text(insert), params)
        with pytest.raises(sa.exc.IntegrityError) as excinfo:
            db.session.execute(sa.text(insert), params)
        assert excinfo.value.orig.diag.constraint_name == "trg_incident_resolutions_one_per_cycle"
        db.session.rollback()
        db.session.remove()


def test_incident_cannot_be_resolved_without_its_resolution(app, client, inc, itypes):
    incident = _in_resolution(client, inc, itypes)

    constraint = _db_error(
        app,
        "UPDATE incidents SET status = 'RESOLVED', resolved_at = now() WHERE id = :i",
        i=incident["id"],
    )

    assert constraint == "trg_incidents_resolution_required"


def test_incident_checks_in_the_database(app, client, inc, itypes):
    incident = _in_resolution(client, inc, itypes)
    iid = incident["id"]
    open_one = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])

    cases = [
        (  # ASSIGNED / IN_RESOLUTION need an assignee
            "UPDATE incidents SET assignee_id = NULL WHERE id = :i",
            iid,
            "ck_incidents_assignee_required_by_status",
        ),
        (
            "UPDATE incidents SET priority = 'URGENT' WHERE id = :i",
            iid,
            "ck_incidents_priority_valid",
        ),
        (
            "UPDATE incidents SET title = '  ' WHERE id = :i",
            iid,
            "ck_incidents_title_not_blank",
        ),
        (  # CLOSED needs closed_at / closed_by
            "UPDATE incidents SET status = 'CLOSED' WHERE id = :i",
            iid,
            "trg_incidents_transition",
        ),
        (  # identity columns are immutable
            "UPDATE incidents SET customer_id = :other WHERE id = :i",
            iid,
            "trg_incidents_identity_immutable",
        ),
        (
            "UPDATE incidents SET number = 'INC-999999' WHERE id = :i",
            iid,
            "trg_incidents_identity_immutable",
        ),
        (
            "UPDATE incidents SET reporter_id = :u WHERE id = :i",
            iid,
            "trg_incidents_identity_immutable",
        ),
        (
            "UPDATE incidents SET reopened_count = 5 WHERE id = :i",
            iid,
            "trg_incidents_reopened_count",
        ),
        ("DELETE FROM incidents WHERE id = :i", iid, "trg_incidents_no_delete"),
        (  # resolved_at only with RESOLVED / CLOSED
            "UPDATE incidents SET resolved_at = now() WHERE id = :i",
            open_one["id"],
            "ck_incidents_resolved_coherent",
        ),
    ]
    for sql, target, constraint in cases:
        got = _db_error(app, sql, i=target, other=inc["plata"], u=inc["sup_id"])
        assert got == constraint, (sql, got)
