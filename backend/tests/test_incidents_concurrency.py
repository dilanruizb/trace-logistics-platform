"""Etapa 8 — concurrency with real threads (one test client / DB session per thread): a double
transition, double resolution, double close and double reopen happen once; the rest are clean 409s
(never a 500); the history and the number of resolutions stay consistent."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import DEMO_PASSWORD
from tests.incidents_helpers import (
    API,
    add_comment,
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
    upload,
    void_evidence,
)

pytestmark = pytest.mark.usefixtures("demo_data")

WORKERS = 6


def _run_concurrently(fn, n: int = WORKERS) -> list:
    barrier = threading.Barrier(n)

    def _task(i):
        barrier.wait()
        return fn(i)

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(_task, range(n)))


def _clients(app, emails):
    """One logged-in test client per worker: ``[(client, headers), ...]``."""
    out = []
    for email in emails:
        c = app.test_client()
        response = c.post(f"{API}/auth/login", json={"email": email, "password": DEMO_PASSWORD})
        assert response.status_code == 200, response.get_json()
        out.append((c, {"Authorization": f"Bearer {response.get_json()['access_token']}"}))
    return out


def _result(response) -> tuple[int, str | None]:
    body = response.get_json()
    error = body.get("error") if isinstance(body, dict) else None
    return response.status_code, (error or {}).get("code")


def _no_server_errors(results):
    assert all(status < 500 for status, _ in results), results


def _count(app, sql: str, **params) -> int:
    with app.app_context():
        try:
            return db.session.scalar(sa.text(sql), params)
        finally:
            db.session.remove()


@pytest.fixture
def pool(app, inc):
    return _clients(app, ["admin@trace.local", "supervisor@trace.local"] * (WORKERS // 2))


def test_double_transition_applies_once(app, client, inc, itypes, pool):
    incident = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])

    results = _run_concurrently(
        lambda i: _result(transition(*pool[i], incident["id"], "IN_ANALYSIS"))
    )

    _no_server_errors(results)
    assert results.count((200, None)) == 1, results
    assert all(r == (409, "invalid_incident_transition") for r in results if r != (200, None))
    events = [
        e
        for e in timeline(client, inc["admin"], incident["id"])
        if e["event_type"] == "STATUS_CHANGED"
    ]
    assert (
        len(events) == 1 and detail(client, inc["admin"], incident["id"])["status"] == "IN_ANALYSIS"
    )


def test_double_resolution_creates_one_resolution(app, client, inc, itypes, pool):
    incident = new_incident(client, inc["admin"], itypes["SHORTAGE"]["id"], inc["andina"])
    advance(client, inc["admin"], incident["id"], "IN_RESOLUTION", assignee_id=inc["sup_id"])

    results = _run_concurrently(lambda i: _result(resolve(*pool[i], incident["id"], cause=f"c{i}")))

    _no_server_errors(results)
    assert results.count((200, None)) == 1, results
    assert all(r == (409, "invalid_incident_transition") for r in results if r != (200, None))
    final = detail(client, inc["admin"], incident["id"])
    assert final["status"] == "RESOLVED" and len(final["resolutions"]) == 1
    assert _count(app, "SELECT count(*) FROM incident_resolutions") == 1
    assert _count(app, "SELECT count(*) FROM incident_events WHERE event_type = 'RESOLVED'") == 1


def test_double_close_closes_once(app, client, inc, itypes, pool):
    incident = new_incident(client, inc["admin"], itypes["SHORTAGE"]["id"], inc["andina"])
    advance(client, inc["admin"], incident["id"], "RESOLVED", assignee_id=inc["sup_id"])

    results = _run_concurrently(lambda i: _result(close(*pool[i], incident["id"], notes=f"n{i}")))

    _no_server_errors(results)
    assert results.count((200, None)) == 1, results
    assert all(r == (409, "invalid_incident_transition") for r in results if r != (200, None))
    final = detail(client, inc["admin"], incident["id"])
    assert final["status"] == "CLOSED" and final["resolutions"][0]["closure"] is not None
    assert _count(app, "SELECT count(*) FROM incident_events WHERE event_type = 'CLOSED'") == 1


def test_double_reopen_increments_the_counter_once(app, client, inc, itypes, pool):
    incident = new_incident(client, inc["admin"], itypes["SHORTAGE"]["id"], inc["andina"])
    advance(client, inc["admin"], incident["id"], "CLOSED", assignee_id=inc["sup_id"])

    results = _run_concurrently(lambda i: _result(reopen(*pool[i], incident["id"], f"motivo {i}")))

    _no_server_errors(results)
    assert results.count((200, None)) == 1, results
    assert all(r == (409, "invalid_incident_transition") for r in results if r != (200, None))
    final = detail(client, inc["admin"], incident["id"])
    assert final["status"] == "REOPENED" and final["reopened_count"] == 1
    assert _count(app, "SELECT count(*) FROM incident_events WHERE event_type = 'REOPENED'") == 1


def test_loss_closed_concurrently_by_resolver_and_approver(app, client, inc, itypes):
    """The resolver and an approver close at the same time: the resolver always loses
    (409 ``closure_requires_different_user``), the approver wins."""
    incident = new_incident(client, inc["admin"], itypes["LOSS"]["id"], inc["andina"])
    advance(client, inc["admin"], incident["id"], "RESOLVED", assignee_id=inc["sup_id"])
    pool = _clients(app, ["admin@trace.local", "supervisor@trace.local"])

    results = _run_concurrently(lambda i: _result(close(*pool[i], incident["id"])), 2)

    # admin resolved (advance resolves with the caller's headers) -> admin never closes: depending
    # on who gets the row lock first it is told so (segregation) or that it is already closed.
    assert results[0] in (
        (409, "closure_requires_different_user"),
        (409, "invalid_incident_transition"),
    ), results
    assert results[1] == (200, None), results
    final = detail(client, inc["admin"], incident["id"])
    assert final["resolutions"][0]["closure"]["approved_by"]["id"] == inc["sup_id"]


def test_assign_race_keeps_a_single_consistent_assignee(app, client, inc, itypes, pool):
    incident = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])
    targets = [inc["sup_id"], inc["admin_id"], inc["disp_id"]]

    results = _run_concurrently(lambda i: _result(assign(*pool[i], incident["id"], targets[i % 3])))

    _no_server_errors(results)
    assert all(r == (200, None) for r in results), results
    final = detail(client, inc["admin"], incident["id"])
    assert final["status"] == "ASSIGNED" and final["assignee"]["id"] in targets
    kinds = [e["event_type"] for e in timeline(client, inc["admin"], incident["id"])]
    assert kinds.count("ASSIGNED") == 1 and set(kinds) <= {"CREATED", "ASSIGNED", "REASSIGNED"}
    # The last event points at the assignee that remained.
    assert (
        timeline(client, inc["admin"], incident["id"])[-1]["data"]["to_assignee_id"]
        == (final["assignee"]["id"])
    )


def test_resolve_and_reassign_race(app, client, inc, itypes):
    """A resolution and a reassignment at once: either order is valid, but the incident never
    ends up RESOLVED with a changed assignee after the resolution (409 incident_not_editable)."""
    incident = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])
    advance(client, inc["admin"], incident["id"], "IN_RESOLUTION", assignee_id=inc["sup_id"])
    pool = _clients(app, ["admin@trace.local", "supervisor@trace.local"])

    def run(i):
        if i == 0:
            return _result(resolve(*pool[0], incident["id"]))
        return _result(assign(*pool[1], incident["id"], inc["disp_id"]))

    results = _run_concurrently(run, 2)

    _no_server_errors(results)
    assert results[0] == (200, None), results
    assert results[1] in ((200, None), (409, "incident_not_editable")), results
    final = detail(client, inc["admin"], incident["id"])
    assert final["status"] == "RESOLVED" and len(final["resolutions"]) == 1
    expected = inc["disp_id"] if results[1] == (200, None) else inc["sup_id"]
    assert final["assignee"]["id"] == expected


def test_comments_and_uploads_in_parallel(app, client, inc, itypes, pool):
    incident = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])

    def run(i):
        if i % 2:
            return _result(upload(*pool[i], incident["id"]))
        return _result(add_comment(*pool[i], incident["id"], f"comentario {i}"))

    results = _run_concurrently(run)

    _no_server_errors(results)
    assert all(r[0] == 201 for r in results), results
    final = detail(client, inc["admin"], incident["id"])
    assert final["comments_count"] == 3 and len(final["evidences"]) == 3
    assert _count(app, "SELECT count(*) FROM incident_events") == 1 + 6


def test_double_void_of_an_evidence_happens_once(app, client, inc, itypes, pool):
    incident = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])
    evidence = ok(upload(client, inc["admin"], incident["id"]), 201)

    results = _run_concurrently(
        lambda i: _result(void_evidence(*pool[i], incident["id"], evidence["id"], f"razón {i}"))
    )

    _no_server_errors(results)
    assert results.count((200, None)) == 1, results
    assert all(r == (409, "evidence_already_voided") for r in results if r != (200, None))
    assert (
        _count(app, "SELECT count(*) FROM incident_events WHERE event_type = 'EVIDENCE_VOIDED'")
        == 1
    )


def test_concurrent_creation_gets_unique_numbers(app, client, inc, itypes, pool):
    def run(i):
        r = pool[i][0].post(
            f"{API}/incidents",
            json={
                "type_id": itypes["DELAY"]["id"],
                "customer_id": inc["andina"],
                "title": f"t{i}",
                "description": "d",
            },
            headers=pool[i][1],
        )
        return r.status_code, r.get_json().get("number")

    results = _run_concurrently(run)

    assert all(status == 201 for status, _ in results), results
    numbers = [number for _, number in results]
    assert len(set(numbers)) == WORKERS
    assert _count(app, "SELECT count(*) FROM incidents") == WORKERS
