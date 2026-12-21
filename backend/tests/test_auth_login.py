"""POST /auth/login: credentials, inactive users, validation, cookies, rate limiting, audit."""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import (
    ADMIN,
    ANDINA_USER,
    AUDITOR,
    DEMO_PASSWORD,
    SUPERVISOR,
    assert_error,
    mongo_events,
)

pytestmark = pytest.mark.usefixtures("demo_data")

INVALID_CREDENTIALS_MESSAGE = "Email o contraseña incorrectos."


# ----------------------------------------------------------------------------- success
def test_login_ok_returns_auth_response(client, login):
    response = login(ADMIN)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.get_json()
    assert set(body) == {"access_token", "token_type", "expires_in", "user"}
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 15 * 60
    me = body["user"]
    assert set(me) == {
        "id",
        "email",
        "first_name",
        "last_name",
        "full_name",
        "is_active",
        "is_verified",
        "user_type",
        "customer",
        "carrier",
        "roles",
        "permissions",
    }
    assert me["email"] == ADMIN
    assert me["full_name"] == "Admin TRACE"
    assert me["user_type"] == "internal"
    assert me["customer"] is None and me["carrier"] is None
    assert [(r["name"], r["customer_id"]) for r in me["roles"]] == [("SUPER_ADMIN", None)]
    assert len(me["permissions"]) == 57
    assert me["permissions"] == sorted(me["permissions"])

    # The access token works right away.
    r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert r.status_code == 200 and r.get_json()["email"] == ADMIN


def test_login_external_user_shape(login, demo_data):
    me = login(ANDINA_USER).get_json()["user"]

    assert me["user_type"] == "external"
    assert me["customer"] == {
        "id": str(demo_data["andina"]),
        "business_name": "Distribuidora Andina S.A.",
    }
    assert [(r["name"], r["customer_id"]) for r in me["roles"]] == [
        ("CUSTOMER_USER", str(demo_data["andina"]))
    ]
    assert "users.read" not in me["permissions"]


def test_login_normalizes_email(login):
    response = login("Admin@TRACE.local")
    assert response.status_code == 200
    assert response.get_json()["user"]["email"] == ADMIN


def test_login_updates_last_login_and_records_attempt(app, login):
    assert login(ADMIN).status_code == 200

    with app.app_context():
        last_login = db.session.scalar(
            sa.text("SELECT last_login_at FROM users WHERE email = :e"), {"e": ADMIN}
        )
        attempts = db.session.execute(
            sa.text("SELECT email, succeeded, ip_address FROM auth_login_attempts")
        ).all()
        sessions = db.session.scalar(sa.text("SELECT count(*) FROM auth_sessions"))
        db.session.remove()
    assert last_login is not None
    assert [(a.email, a.succeeded) for a in attempts] == [(ADMIN, True)]
    assert attempts[0].ip_address == "127.0.0.1"
    assert sessions == 1


# ----------------------------------------------------------------------------- cookies
def test_login_sets_secure_cookie_attributes(client, login):
    response = login(ADMIN)

    refresh = client.get_cookie("trace_refresh_token", path="/api/v1/auth")
    assert refresh is not None
    assert refresh.http_only
    assert refresh.same_site == "Strict"
    assert refresh.path == "/api/v1/auth"
    # Refresh cookie is not sent to other paths.
    assert client.get_cookie("trace_refresh_token", path="/") is None

    csrf = client.get_cookie("trace_csrf_refresh")
    assert csrf is not None
    assert not csrf.http_only  # must be readable by the SPA (double submit)
    assert csrf.path == "/"
    assert csrf.same_site == "Strict"

    raw = response.headers.getlist("Set-Cookie")
    assert len(raw) == 2
    assert all("Max-Age=604800" in c for c in raw)
    refresh_raw = next(c for c in raw if c.startswith("trace_refresh_token="))
    assert "HttpOnly" in refresh_raw and "SameSite=Strict" in refresh_raw
    assert "Path=/api/v1/auth" in refresh_raw
    # testing/dev: Secure disabled by default (JWT_COOKIE_SECURE), enabled in production.
    assert "Secure" not in refresh_raw


def test_access_token_never_in_cookie(login):
    response = login(ADMIN)
    token = response.get_json()["access_token"]

    for cookie in response.headers.getlist("Set-Cookie"):
        assert token not in cookie
        assert not cookie.startswith("trace_access")


def test_production_config_marks_cookies_secure(monkeypatch):
    from app.core.config import ProductionConfig

    monkeypatch.delenv("JWT_COOKIE_SECURE", raising=False)
    assert ProductionConfig().JWT_COOKIE_SECURE is True


# ----------------------------------------------------------------------------- failures
@pytest.mark.parametrize(
    ("email", "password"),
    [
        pytest.param("nadie@trace.local", DEMO_PASSWORD, id="unknown_user"),
        pytest.param(ADMIN, "Wrong-password-123", id="bad_password"),
    ],
)
def test_login_invalid_credentials(client, login, email, password):
    response = login(email, password)

    error = assert_error(response, 401, "invalid_credentials")
    assert error["message"] == INVALID_CREDENTIALS_MESSAGE
    assert error["details"] == {}
    assert client.get_cookie("trace_refresh_token", path="/api/v1/auth") is None


def test_unknown_user_and_bad_password_are_indistinguishable(login):
    unknown = login("nadie@trace.local", DEMO_PASSWORD)
    bad = login(ADMIN, "Wrong-password-123")

    assert unknown.status_code == bad.status_code == 401
    assert unknown.get_json() == bad.get_json()


def test_login_inactive_user_same_error(app, client, login, admin_headers, demo_data):
    uid = demo_data["users"][AUDITOR]
    assert client.post(f"/api/v1/users/{uid}/disable", headers=admin_headers).status_code == 200

    response = login(AUDITOR)

    error = assert_error(response, 401, "invalid_credentials")
    assert error["message"] == INVALID_CREDENTIALS_MESSAGE
    failed = mongo_events("auth.login_failed")
    assert failed[-1]["payload"]["reason"] == "inactive"


def test_login_user_of_inactive_customer_same_error(client, login, admin_headers, demo_data):
    r = client.post(f"/api/v1/customers/{demo_data['andina']}/disable", headers=admin_headers)
    assert r.status_code == 200

    error = assert_error(login(ANDINA_USER), 401, "invalid_credentials")
    assert error["message"] == INVALID_CREDENTIALS_MESSAGE


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"email": "no-es-email", "password": "x"}, id="bad_email"),
        pytest.param({"email": ADMIN}, id="missing_password"),
        pytest.param({"password": DEMO_PASSWORD}, id="missing_email"),
        pytest.param({"email": ADMIN, "password": "x", "extra": 1}, id="unknown_field"),
        pytest.param({"email": ADMIN, "password": ""}, id="empty_password"),
    ],
)
def test_login_validation_422(client, payload):
    response = client.post("/api/v1/auth/login", json=payload)
    assert_error(response, 422, "validation_error")


def test_login_rejects_non_json(client):
    response = client.post("/api/v1/auth/login", data="email=a", content_type="text/plain")
    assert response.status_code in (400, 415, 422)
    assert "error" in response.get_json()


# ----------------------------------------------------------------------------- rate limit
def test_rate_limit_by_email_returns_429_with_retry_after(login):
    for _ in range(5):
        assert login(ADMIN, "Bad-password-1").status_code == 401

    response = login(ADMIN)  # even the right password is blocked now

    error = assert_error(response, 429, "too_many_attempts")
    retry_after = int(response.headers["Retry-After"])
    assert 0 < retry_after <= 15 * 60
    assert error["details"]["retry_after_seconds"] == retry_after
    assert mongo_events("auth.login_rate_limited")
    # Another account from the same IP is not blocked by the per-email limit.
    assert login(SUPERVISOR).status_code == 200


def test_rate_limit_email_counter_resets_after_successful_login(login):
    for _ in range(4):
        assert login(ADMIN, "Bad-password-1").status_code == 401
    assert login(ADMIN).status_code == 200
    for _ in range(4):
        assert login(ADMIN, "Bad-password-1").status_code == 401

    assert login(ADMIN).status_code == 200


def test_rate_limit_by_ip(login):
    for i in range(20):
        assert login(f"x{i}@trace.local", "Bad-password-1").status_code == 401

    response = login(SUPERVISOR)

    assert_error(response, 429, "too_many_attempts")
    assert int(response.headers["Retry-After"]) > 0


def test_rate_limit_is_per_ip(login):
    for i in range(20):
        assert login(f"x{i}@trace.local", "Bad-password-1").status_code == 401

    response = login(SUPERVISOR, environ_base={"REMOTE_ADDR": "10.1.2.3"})

    assert response.status_code == 200


def test_rate_limit_window_expires(app, login):
    for _ in range(5):
        login(ADMIN, "Bad-password-1")
    assert login(ADMIN).status_code == 429
    with app.app_context():
        db.session.execute(
            sa.text("UPDATE auth_login_attempts SET created_at = now() - interval '16 minutes'")
        )
        db.session.commit()
        db.session.remove()

    assert login(ADMIN).status_code == 200


# ----------------------------------------------------------------------------- audit
def test_login_events_recorded_without_secrets(login):
    ok = login(ADMIN)
    login(ADMIN, "Bad-password-1")
    login("nadie@trace.local", "Bad-password-2")

    events = mongo_events()
    succeeded = next(e for e in events if e["event_type"] == "auth.login_succeeded")
    assert succeeded["actor_user_id"] == ok.get_json()["user"]["id"]
    assert succeeded["payload"]["session_id"]
    assert succeeded["ip_address"] == "127.0.0.1"
    assert succeeded["request_id"]
    reasons = sorted(
        e["payload"]["reason"] for e in events if e["event_type"] == "auth.login_failed"
    )
    assert reasons == ["bad_password", "unknown_user"]
    dump = str(events)
    assert "Bad-password-1" not in dump and "Bad-password-2" not in dump
    assert DEMO_PASSWORD not in dump
    assert ok.get_json()["access_token"] not in dump
    assert "argon2" not in dump


def test_rate_limit_ignores_spoofed_forwarded_for(login):
    """Without trusted proxies, X-Forwarded-For cannot be used to dodge the per-IP limit."""
    for i in range(20):
        response = login(
            f"x{i}@trace.local", "Bad-password-1", headers={"X-Forwarded-For": f"10.0.0.{i}"}
        )
        assert response.status_code == 401

    response = login(SUPERVISOR, headers={"X-Forwarded-For": "10.9.9.9"})
    assert_error(response, 429, "too_many_attempts")


def test_login_trims_surrounding_whitespace_in_email(client):
    response = client.post(
        "/api/v1/auth/login", json={"email": f"  {ADMIN.upper()}  ", "password": DEMO_PASSWORD}
    )
    assert response.status_code == 200
    assert response.get_json()["user"]["email"] == ADMIN
