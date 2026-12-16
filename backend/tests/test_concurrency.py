"""Concurrency: refresh-token rotation and role assignment under simultaneous requests."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import ADMIN, SUPERVISOR, refresh_cookie, role_ids

pytestmark = pytest.mark.usefixtures("demo_data")

WORKERS = 6


def _run_concurrently(fn, n: int = WORKERS) -> list:
    barrier = threading.Barrier(n)

    def _task(i):
        barrier.wait()
        return fn(i)

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(_task, range(n)))


def test_concurrent_refresh_with_same_token_rotates_once(app, client, login):
    """The same refresh token used N times at once: exactly one rotation succeeds.

    The others are treated as reuse (the row lock serializes them), so the session is revoked.
    """
    login(ADMIN)
    token = refresh_cookie(client)
    csrf = client.get_cookie("trace_csrf_refresh").value

    def _refresh(_i):
        c = app.test_client()
        c.set_cookie("trace_refresh_token", token, path="/api/v1/auth")
        response = c.post("/api/v1/auth/refresh", headers={"X-CSRF-TOKEN": csrf})
        return response.status_code, (response.get_json() or {}).get("error", {}).get("code")

    results = _run_concurrently(_refresh)

    statuses = sorted(s for s, _ in results)
    assert statuses.count(200) == 1, results
    losers = [code for s, code in results if s != 200]
    assert set(losers) <= {"refresh_token_reused", "invalid_refresh_token"}, results
    # The first loser detects the reuse and revokes the family; the rest find it revoked.
    assert losers.count("refresh_token_reused") >= 1, results
    with app.app_context():
        issued = db.session.scalar(sa.text("SELECT count(*) FROM auth_refresh_tokens"))
        db.session.remove()
    assert issued == 2  # the original + exactly one rotated token


def test_concurrent_duplicate_role_assignment(app, client, admin_headers, demo_data):
    picker = role_ids(client, admin_headers)["PICKER"]
    target = demo_data["users"][SUPERVISOR]

    def _assign(_i):
        response = app.test_client().post(
            f"/api/v1/users/{target}/roles", json={"role_id": picker}, headers=admin_headers
        )
        return response.status_code, (response.get_json() or {}).get("error", {}).get("code")

    results = _run_concurrently(_assign)

    assert sorted(s for s, _ in results) == [201] + [409] * (WORKERS - 1), results
    assert {c for s, c in results if s == 409} == {"role_already_assigned"}
    with app.app_context():
        count = db.session.scalar(
            sa.text("SELECT count(*) FROM user_roles WHERE user_id = :u AND role_id = :r"),
            {"u": target, "r": picker},
        )
        db.session.remove()
    assert count == 1


def test_concurrent_user_creation_with_same_email(app, admin_headers):
    body = {
        "email": "carrera@trace.local",
        "password": "Clave-segura-1",
        "first_name": "C",
        "last_name": "R",
    }

    def _create(_i):
        response = app.test_client().post("/api/v1/users", json=body, headers=admin_headers)
        return response.status_code, (response.get_json() or {}).get("error", {}).get("code")

    results = _run_concurrently(_create)

    assert sorted(s for s, _ in results) == [201] + [409] * (WORKERS - 1), results
    assert {c for s, c in results if s == 409} == {"email_already_exists"}
