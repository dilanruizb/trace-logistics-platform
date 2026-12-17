"""Etapa 8 — permissions per role, customer view (no internal data), tenant isolation A/B on every
endpoint, list filters and summary."""

from __future__ import annotations

import json
import uuid

import pytest

from tests.helpers import assert_error
from tests.incidents_helpers import (
    API,
    PDF,
    PNG,
    add_comment,
    advance,
    assign,
    close,
    comments,
    create,
    detail,
    download,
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

SECRET_INTERNAL = "SECRETO-INTERNO"


def _get(client, headers, path, **query):
    return client.get(f"{API}{path}", query_string=query, headers=headers)


def _listing(client, headers, **query) -> dict:
    query.setdefault("page_size", 100)
    return ok(_get(client, headers, "/incidents", **query))


# --------------------------------------------------------------------------- permission matrix
def test_roles_without_incident_permissions_are_rejected(client, inc, itypes):
    incident = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])
    iid = incident["id"]
    ev = ok(upload(client, inc["admin"], iid), 201)
    requests = [
        ("get", "/incidents", None),
        ("get", "/incidents/summary", None),
        ("get", "/incidents/assignees", None),
        ("get", f"/incidents/{iid}", None),
        ("get", f"/incidents/{iid}/timeline", None),
        ("get", f"/incidents/{iid}/comments", None),
        ("post", f"/incidents/{iid}/comments", {"body": "x"}),
        (
            "post",
            "/incidents",
            {
                "type_id": itypes["DELAY"]["id"],
                "customer_id": inc["andina"],
                "title": "x",
                "description": "y",
            },
        ),
        ("post", f"/incidents/{iid}/assign", {"assignee_id": inc["sup_id"]}),
        ("post", f"/incidents/{iid}/transition", {"status": "IN_ANALYSIS"}),
        ("post", f"/incidents/{iid}/priority", {"priority": "LOW", "reason": "x"}),
        (
            "post",
            f"/incidents/{iid}/resolve",
            {"cause": "c", "corrective_action": "a", "result": "OTHER"},
        ),
        ("post", f"/incidents/{iid}/close", {}),
        ("post", f"/incidents/{iid}/reopen", {"reason": "x"}),
        ("get", f"/incidents/{iid}/evidences/{ev['id']}/download", None),
        ("post", f"/incidents/{iid}/evidences/{ev['id']}/void", {"reason": "x"}),
    ]
    # Carrier users and internal users without any incident permission: 403 on everything.
    for key in ("carrier", "oper"):
        for method, path, body in requests:
            r = getattr(client, method)(
                f"{API}{path}", **({"json": body} if body is not None else {}), headers=inc[key]
            )
            # ``/close`` has no fixed permission (it depends on the type): a user without any
            # incident permission does not even see the incident (404); everything else is 403.
            allowed = (403, 404) if path.endswith("/close") and key == "oper" else (403,)
            assert r.status_code in allowed, (key, method, path, r.status_code, r.get_json())
            assert r.get_json()["error"]["code"] in (
                "forbidden",
                "internal_user_required",
                "not_found",
            )
    for method, path, body in requests:  # no token
        r = getattr(client, method)(f"{API}{path}", **({"json": body} if body is not None else {}))
        assert r.status_code == 401, (method, path)
    assert detail(client, inc["admin"], iid)["status"] == "OPEN"


def test_auditor_reads_but_cannot_write(client, inc, itypes):
    audit, admin = inc["audit"], inc["admin"]
    incident = new_incident(client, admin, itypes["DELAY"]["id"], inc["andina"])
    iid = incident["id"]
    add = ok(add_comment(client, admin, iid, SECRET_INTERNAL, is_internal=True), 201)
    ev = ok(upload(client, admin, iid), 201)

    # Reads (including internal comments and events: the auditor is internal).
    assert [i["id"] for i in _listing(client, audit)["items"]] == [iid]
    assert detail(client, audit, iid)["available_actions"] == []
    assert any(c["id"] == add["id"] for c in comments(client, audit, iid))
    assert any(e["is_internal"] for e in timeline(client, audit, iid))
    assert _get(client, audit, "/incidents/summary").status_code == 200
    assert _get(client, audit, "/incident-types").status_code == 200
    assert download(client, audit, iid, ev["id"]).status_code == 200
    # Writes: all 403.
    writes = [
        create(client, audit, itypes["DELAY"]["id"], inc["andina"]),
        add_comment(client, audit, iid),
        upload(client, audit, iid),
        assign(client, audit, iid, inc["sup_id"]),
        transition(client, audit, iid, "IN_ANALYSIS"),
        resolve(client, audit, iid),
        close(client, audit, iid),
        reopen(client, audit, iid),
        void_evidence(client, audit, iid, ev["id"]),
        client.post(
            f"{API}/incidents/{iid}/priority",
            json={"priority": "LOW", "reason": "x"},
            headers=audit,
        ),
        client.get(f"{API}/incidents/assignees", headers=audit),
    ]
    assert [r.status_code for r in writes] == [403] * len(writes)
    assert detail(client, admin, iid)["status"] == "OPEN"


def test_close_reopen_and_configure_permissions(client, inc, itypes):
    """SUPERVISOR: everything but ``configure``; DISPATCH_OPERATOR: read/create/manage only."""
    created = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])
    advance(client, inc["admin"], created["id"], "RESOLVED", assignee_id=inc["sup_id"])
    iid = created["id"]

    assert_error(reopen(client, inc["disp"], iid), 403)
    assert ok(reopen(client, inc["sup"], iid))["status"] == "REOPENED"
    assert (
        client.post(
            f"{API}/incident-types", json={"code": "ABC", "name": "x"}, headers=inc["sup"]
        ).status_code
        == 403
    )


# --------------------------------------------------------------------------- customer users
def test_customer_reports_only_its_own(client, inc, itypes):
    ca = inc["ca"]
    created = new_incident(client, ca, itypes["DAMAGED_GOODS"]["id"], title="Llegó roto")

    assert created["customer_id"] == inc["andina"] and created["status"] == "OPEN"
    assert created["reporter_is_customer"] is True and created["reporter"]["id"] == inc["ca_id"]
    assert created["available_actions"] == []
    # customer_id of another customer: 403 (never accepted); its own is fine.
    assert create(client, ca, itypes["DELAY"]["id"], inc["plata"]).status_code == 403
    assert create(client, ca, itypes["DELAY"]["id"], inc["andina"]).status_code == 201
    # Internal-only inputs.
    assert_error(
        create(client, ca, itypes["DELAY"]["id"], assignee_id=inc["sup_id"]),
        403,
        "internal_user_required",
    )
    # warehouse_id is ignored for customers (the warehouse comes from the operation).
    assert (
        create(client, ca, itypes["DELAY"]["id"], warehouse_id=str(uuid.uuid4())).status_code == 201
    )
    # Only its own incidents are listed.
    items = _listing(client, ca)["items"]
    assert len(items) == 3 and {i["customer_id"] for i in items} == {inc["andina"]}


def test_customer_cannot_run_internal_actions(client, inc, itypes):
    incident = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])
    iid = incident["id"]
    own = new_incident(client, inc["ca"], itypes["DELAY"]["id"])
    ev = ok(upload(client, inc["ca"], own["id"]), 201)
    actions = [
        assign(client, inc["ca"], iid, inc["sup_id"]),
        transition(client, inc["ca"], iid, "IN_ANALYSIS"),
        resolve(client, inc["ca"], iid),
        close(client, inc["ca"], iid),
        reopen(client, inc["ca"], iid),
        client.post(
            f"{API}/incidents/{iid}/priority",
            json={"priority": "LOW", "reason": "x"},
            headers=inc["ca"],
        ),
        void_evidence(client, inc["ca"], own["id"], ev["id"]),
        client.get(f"{API}/incidents/assignees", headers=inc["ca"]),
        client.post(f"{API}/incident-types", json={"code": "ABC", "name": "x"}, headers=inc["ca"]),
    ]
    for response in actions:
        assert response.status_code == 403, response.get_json()
    assert assign(client, inc["ca"], iid, inc["sup_id"]).get_json()["error"]["code"] == (
        "internal_user_required"
    )
    assert detail(client, inc["admin"], iid)["status"] == "OPEN"
    assert detail(client, inc["admin"], own["id"])["evidences"][0]["voided"] is False


def test_customer_sees_no_internal_data(client, inc, itypes):
    admin, ca = inc["admin"], inc["ca"]
    incident = new_incident(client, ca, itypes["DAMAGED_GOODS"]["id"], title="Dañado")
    iid = incident["id"]
    ok(assign(client, admin, iid, inc["sup_id"], comment=f"{SECRET_INTERNAL} asignación"))
    ok(add_comment(client, admin, iid, f"{SECRET_INTERNAL} comentario", is_internal=True), 201)
    ok(add_comment(client, admin, iid, "Comentario público"), 201)
    ok(
        client.post(
            f"{API}/incidents/{iid}/priority",
            json={"priority": "LOW", "reason": f"{SECRET_INTERNAL} prioridad"},
            headers=admin,
        )
    )
    ev = ok(upload(client, admin, iid, name="interna.png"), 201)
    ok(void_evidence(client, admin, iid, ev["id"], f"{SECRET_INTERNAL} anulación"))
    ok(transition(client, admin, iid, "IN_RESOLUTION"))
    ok(
        resolve(
            client,
            admin,
            iid,
            cause="Golpe en tránsito",
            notes=f"{SECRET_INTERNAL} nota",
            result="CORRECTED",
        )
    )
    ok(close(client, admin, iid, notes=f"{SECRET_INTERNAL} cierre"))
    ok(add_comment(client, ca, iid, "El cliente responde", is_internal=True), 201)

    own_comments = comments(client, ca, iid)
    assert [c["body"] for c in own_comments] == ["Comentario público", "El cliente responde"]
    assert all(not c["is_internal"] for c in own_comments)
    assert own_comments[1]["author_is_customer"] is True
    events = timeline(client, ca, iid)
    assert all(not e["is_internal"] for e in events)
    assert not {"PRIORITY_CHANGED", "EVIDENCE_VOIDED"} & {e["event_type"] for e in events}
    assert {"CREATED", "RESOLVED", "CLOSED", "COMMENT_ADDED"} <= {e["event_type"] for e in events}
    seen = detail(client, ca, iid)
    blob = json.dumps([seen, events, own_comments])
    assert SECRET_INTERNAL not in blob
    assert seen["comments_count"] == 2  # public comments only
    assert set(seen["assignee"]) == {"id", "full_name"}
    res = seen["resolutions"][0]
    assert res["cause"] == "Golpe en tránsito" and res["notes"] is None
    assert res["closure"]["notes"] is None
    assert res["compensation_reference_type"] is None and res["compensation_reference_id"] is None
    assert seen["evidences"][0]["voided"] is True and seen["evidences"][0]["void_reason"] is None
    # The staff sees all of it.
    staff = json.dumps(
        [detail(client, admin, iid), timeline(client, admin, iid), comments(client, admin, iid)]
    )
    assert SECRET_INTERNAL in staff
    assert detail(client, admin, iid)["comments_count"] == 3
    # The data of the events the customer does see is trimmed to its whitelist.
    by_type = {e["event_type"]: e for e in events}
    assert "cause" not in by_type["RESOLVED"]["data"] and "notes" not in by_type["CLOSED"]["data"]
    comment_events = [e for e in events if e["event_type"] == "COMMENT_ADDED"]
    assert [e["data"]["comment"] for e in comment_events] == [
        "Comentario público",
        "El cliente responde",
    ]


# --------------------------------------------------------------------------- isolation A / B
def test_tenant_isolation_on_every_endpoint(client, inc, itypes):
    admin, ca, cp = inc["admin"], inc["ca"], inc["cp"]
    mine = new_incident(client, ca, itypes["DELAY"]["id"], title="De Andina")
    theirs = new_incident(client, cp, itypes["DELAY"]["id"], title="De Plata")
    ev = ok(upload(client, cp, theirs["id"]), 201)
    ok(add_comment(client, cp, theirs["id"], "Comentario de Plata"), 201)
    pid, mid = theirs["id"], mine["id"]

    # Each customer lists / counts only its own.
    assert [i["id"] for i in _listing(client, ca)["items"]] == [mid]
    assert [i["id"] for i in _listing(client, cp)["items"]] == [pid]
    assert _get(client, ca, "/incidents/summary").get_json()["total"] == 1
    assert _get(client, cp, "/incidents/summary").get_json()["total"] == 1
    assert [i["id"] for i in _listing(client, ca, q="Plata")["items"]] == []
    assert [i["id"] for i in _listing(client, ca, reporter_id=inc["cp_id"])["items"]] == []
    # Asking for the other customer explicitly is refused.
    assert _get(client, ca, "/incidents", customer_id=inc["plata"]).status_code == 403
    assert _get(client, ca, "/incidents/summary", customer_id=inc["plata"]).status_code == 403
    assert _get(client, cp, "/incidents", customer_id=inc["andina"]).status_code == 403

    # Direct access to the other customer's incident: 404 on every verb.
    bodies = [
        ("get", f"/incidents/{pid}", None),
        ("get", f"/incidents/{pid}/timeline", None),
        ("get", f"/incidents/{pid}/comments", None),
        ("post", f"/incidents/{pid}/comments", {"body": "intruso"}),
        ("get", f"/incidents/{pid}/evidences/{ev['id']}/download", None),
    ]
    for method, path, body in bodies:
        r = getattr(client, method)(f"{API}{path}", **({"json": body} if body else {}), headers=ca)
        assert_error(r, 404)
    assert_error(upload(client, ca, pid), 404)
    # The evidence of another incident of the SAME customer cannot be reached via a wrong path.
    assert_error(download(client, ca, mid, ev["id"]), 404)
    # The reverse direction too.
    assert_error(_get(client, cp, f"/incidents/{mid}"), 404)
    assert_error(add_comment(client, cp, mid), 404)
    # Nothing leaked into the other incident.
    assert [c["body"] for c in comments(client, admin, pid)] == ["Comentario de Plata"]
    assert len(detail(client, admin, pid)["evidences"]) == 1
    assert comments(client, admin, mid) == []


def test_scoped_internal_user_is_isolated_too(client, inc, itypes):
    """A dispatcher scoped to Andina: 404 / 403 on everything of Plata, in all endpoints."""
    admin, disp = inc["admin"], inc["disp"]
    andina = new_incident(client, admin, itypes["DELAY"]["id"], inc["andina"])
    plata = new_incident(client, admin, itypes["DELAY"]["id"], inc["plata"])
    ev = ok(upload(client, admin, plata["id"]), 201)
    pid = plata["id"]

    assert [i["id"] for i in _listing(client, disp)["items"]] == [andina["id"]]
    assert _get(client, disp, "/incidents/summary").get_json()["total"] == 1
    assert _get(client, disp, "/incidents", customer_id=inc["plata"]).status_code == 403
    assert _get(client, disp, "/incidents/summary", customer_id=inc["plata"]).status_code == 403
    assert _get(client, disp, "/incidents/assignees", customer_id=inc["plata"]).status_code == 403
    assert create(client, disp, itypes["DELAY"]["id"], inc["plata"]).status_code == 403
    for response in (
        _get(client, disp, f"/incidents/{pid}"),
        _get(client, disp, f"/incidents/{pid}/timeline"),
        _get(client, disp, f"/incidents/{pid}/comments"),
        add_comment(client, disp, pid),
        upload(client, disp, pid),
        download(client, disp, pid, ev["id"]),
        void_evidence(client, disp, pid, ev["id"]),
        assign(client, disp, pid, inc["sup_id"]),
        transition(client, disp, pid, "IN_ANALYSIS"),
        resolve(client, disp, pid),
        close(client, disp, pid),
        reopen(client, disp, pid),
        client.post(
            f"{API}/incidents/{pid}/priority", json={"priority": "LOW", "reason": "x"}, headers=disp
        ),
    ):
        assert response.status_code in (403, 404), response.get_json()
    assert detail(client, admin, pid)["status"] == "OPEN"
    # The staff with a global role sees both.
    assert {i["id"] for i in _listing(client, admin)["items"]} == {andina["id"], pid}


# --------------------------------------------------------------------------- filters
@pytest.fixture
def data(client, inc, itypes):
    """A mix of incidents (Andina and Plata, several states / priorities / assignees)."""
    admin = inc["admin"]
    t = lambda code: itypes[code]["id"]  # noqa: E731
    out = {}
    out["a_open"] = new_incident(client, admin, t("SHORTAGE"), inc["andina"], title="Faltan cajas")
    out["a_loss"] = new_incident(
        client,
        admin,
        t("LOSS"),
        inc["andina"],
        title="Pérdida de pallet",
        assignee_id=inc["sup_id"],
    )
    out["a_closed"] = new_incident(client, admin, t("DELAY"), inc["andina"], title="Demora cerrada")
    advance(client, admin, out["a_closed"]["id"], "CLOSED", assignee_id=inc["disp_id"])
    out["p_open"] = new_incident(
        client, admin, t("DELAY"), inc["plata"], title="Demora Plata", priority="LOW"
    )
    out["c_own"] = new_incident(client, inc["ca"], t("DAMAGED_GOODS"), title="Roto (cliente)")
    return out


def test_list_filters(client, inc, itypes, data):
    admin = inc["admin"]

    def ids(**query):
        return {i["id"] for i in _listing(client, admin, **query)["items"]}

    d = {k: v["id"] for k, v in data.items()}
    assert ids() == set(d.values())
    assert ids(q="pallet") == {d["a_loss"]}
    assert ids(q=data["a_open"]["number"]) == {d["a_open"]}
    assert ids(q="demora") == {d["a_closed"], d["p_open"]}
    assert ids(q="%") == set()  # LIKE wildcards are escaped
    assert ids(status="OPEN") == {d["a_open"], d["p_open"], d["c_own"]}
    assert ids(status="ASSIGNED") == {d["a_loss"]}
    assert ids(status="CLOSED") == {d["a_closed"]}
    assert ids(type_id=itypes["DELAY"]["id"]) == {d["a_closed"], d["p_open"]}
    assert ids(priority="CRITICAL") == {d["a_loss"]}
    assert ids(priority="LOW") == {d["p_open"]}
    assert ids(customer_id=inc["plata"]) == {d["p_open"]}
    assert ids(customer_id=inc["andina"]) == set(d.values()) - {d["p_open"]}
    assert ids(assignee_id=inc["sup_id"]) == {d["a_loss"]}
    assert ids(assignee_id=inc["disp_id"]) == {d["a_closed"]}
    assert ids(reporter_id=inc["ca_id"]) == {d["c_own"]}
    assert ids(reporter_id=inc["admin_id"]) == set(d.values()) - {d["c_own"]}
    assert ids(open_only="true") == set(d.values()) - {d["a_closed"]}
    assert ids(open_only="false") == set(d.values())
    assert ids(date_from="2000-01-01", date_to="2999-01-01") == set(d.values())
    assert ids(date_from="2999-01-01") == set()
    assert ids(date_to="2000-01-01") == set()
    assert ids(related_type="ORDER") == set()
    assert ids(product_id=str(uuid.uuid4())) == set()
    assert ids(warehouse_id=str(uuid.uuid4())) == set()
    assert ids(status="OPEN", priority="LOW") == {d["p_open"]}


def test_list_filter_mine(client, inc, data):
    d = {k: v["id"] for k, v in data.items()}

    def mine(headers):
        return {i["id"] for i in _listing(client, headers, mine="true")["items"]}

    # "mine" = assigned to me or reported by me.
    assert mine(inc["sup"]) == {d["a_loss"]}
    assert mine(inc["disp"]) == {d["a_closed"]}
    assert mine(inc["admin"]) == {v for k, v in d.items() if k != "c_own"}
    assert mine(inc["ca"]) == {d["c_own"]}
    assert mine(inc["audit"]) == set()


def test_list_validation_pagination_and_order(client, inc, itypes, data):
    admin = inc["admin"]
    for query in (
        {"status": "DONE"},
        {"priority": "URGENT"},
        {"type_id": "no-uuid"},
        {"related_type": "BOGUS"},
        {"related_id": str(uuid.uuid4())},  # related_id needs related_type
        {"date_from": "2026-12-31", "date_to": "2026-01-01"},
        {"date_from": "ayer"},
        {"page": 0},
        {"page_size": 1000},
        {"mine": "quizás"},
        {"unknown": "x"},
    ):
        assert_error(_get(client, admin, "/incidents", **query), 422, "validation_error")

    page = ok(_get(client, admin, "/incidents", page=1, page_size=2))
    assert page["total"] == 5 and len(page["items"]) == 2 and page["page"] == 1
    second = ok(_get(client, admin, "/incidents", page=2, page_size=2))
    third = ok(_get(client, admin, "/incidents", page=3, page_size=2))
    seen = [i["id"] for p in (page, second, third) for i in p["items"]]
    assert len(seen) == len(set(seen)) == 5
    created = [i["created_at"] for p in (page, second, third) for i in p["items"]]
    assert created == sorted(created, reverse=True)  # newest first
    numbers = [i["number"] for i in page["items"]]
    assert numbers == ["INC-000005", "INC-000004"]
    row = page["items"][0]
    assert set(row) >= {
        "id",
        "number",
        "title",
        "type",
        "customer_id",
        "customer_name",
        "priority",
        "status",
        "assignee",
        "reporter",
        "related",
        "reopened_count",
        "created_at",
    }


def test_summary_counts(client, inc, data):
    summary = ok(_get(client, inc["admin"], "/incidents/summary"))

    assert summary["total"] == 5
    assert summary["by_status"] == {
        "OPEN": 3,
        "IN_ANALYSIS": 0,
        "ASSIGNED": 1,
        "IN_RESOLUTION": 0,
        "RESOLVED": 0,
        "CLOSED": 1,
        "REOPENED": 0,
    }
    assert sum(summary["by_priority"].values()) == 5
    assert summary["by_priority"]["CRITICAL"] == 1 and summary["by_priority"]["LOW"] == 1

    andina = ok(_get(client, inc["admin"], "/incidents/summary", customer_id=inc["andina"]))
    assert andina["total"] == 4
    plata = ok(_get(client, inc["cp"], "/incidents/summary"))
    assert plata["total"] == 1 and plata["by_status"]["OPEN"] == 1
    assert_error(_get(client, inc["admin"], "/incidents/summary", other="x"), 422)
    assert_error(_get(client, inc["admin"], "/incidents/summary", customer_id="x"), 422)
    # The summary follows the state of the incidents.
    ok(transition(client, inc["admin"], data["a_open"]["id"], "IN_ANALYSIS"))
    after = ok(_get(client, inc["admin"], "/incidents/summary"))
    assert after["by_status"]["OPEN"] == 2 and after["by_status"]["IN_ANALYSIS"] == 1


def test_unknown_incident_is_404_for_everyone(client, inc):
    missing = uuid.uuid4()
    for key in ("admin", "sup", "disp", "audit", "ca"):
        assert_error(_get(client, inc[key], f"/incidents/{missing}"), 404)
        assert_error(_get(client, inc[key], f"/incidents/{missing}/timeline"), 404)
        assert_error(_get(client, inc[key], f"/incidents/{missing}/comments"), 404)
    assert_error(assign(client, inc["admin"], missing, inc["sup_id"]), 404)
    assert_error(upload(client, inc["admin"], missing), 404)
    assert PNG and PDF
