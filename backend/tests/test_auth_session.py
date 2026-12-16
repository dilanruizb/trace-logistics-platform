"""Access tokens, refresh rotation, reuse detection, logout and logout-all."""

from __future__ import annotations

import uuid
from datetime import timedelta

import jwt as pyjwt
import pytest
import sqlalchemy as sa
from flask_jwt_extended import create_access_token

from app.extensions import db
from tests.helpers import (
    ADMIN,
    ANDINA_USER,
    AUDITOR,
    SUPERVISOR,
    assert_error,
    bearer,
    csrf_header,
    mongo_events,
    refresh_cookie,
)

pytestmark = pytest.mark.usefixtures("demo_data")

ME = "/api/v1/auth/me"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
LOGOUT_ALL = "/api/v1/auth/logout-all"


def _claims(app, token: str) -> dict:
    with app.app_context():
        from flask_jwt_extended import decode_token

        return decode_token(token)


# ----------------------------------------------------------------------------- access token
def test_me_requires_bearer(client):
    assert_error(client.get(ME), 401, "authorization_required")


@pytest.mark.parametrize(
    "header",
    [
        pytest.param("Bearer not-a-jwt", id="garbage"),
        pytest.param("Basic YWRtaW46eA==", id="wrong_scheme"),
        pytest.param("Bearer ", id="empty"),
    ],
)
def test_me_rejects_malformed_authorization(client, header):
    response = client.get(ME, headers={"Authorization": header})
    assert response.status_code == 401
    assert "error" in response.get_json()


def test_me_returns_current_user(client, login):
    token = login(ANDINA_USER).get_json()["access_token"]

    response = client.get(ME, headers=bearer(token))

    assert response.status_code == 200
    me = response.get_json()
    assert me["email"] == ANDINA_USER
    assert me["customer"]["business_name"] == "Distribuidora Andina S.A."


def test_access_token_carries_sub_and_sid(app, login):
    body = login(ADMIN).get_json()
    claims = _claims(app, body["access_token"])

    assert claims["sub"] == body["user"]["id"]
    uuid.UUID(claims["sid"])
    assert claims["type"] == "access"


def test_expired_access_token_returns_token_expired(app, client, login):
    body = login(ADMIN).get_json()
    claims = _claims(app, body["access_token"])
    with app.app_context():
        expired = create_access_token(
            identity=claims["sub"],
            additional_claims={"sid": claims["sid"]},
            expires_delta=timedelta(seconds=-10),
        )

    error = assert_error(client.get(ME, headers=bearer(expired)), 401, "token_expired")
    assert error["details"] == {}


def test_access_token_signed_with_other_key_is_rejected(app, client, login):
    body = login(ADMIN).get_json()
    claims = _claims(app, body["access_token"])
    forged = pyjwt.encode(claims, "otra-clave-que-no-es-la-del-servidor-1234567890", "HS256")

    response = client.get(ME, headers=bearer(forged))

    assert response.status_code == 401
    assert response.get_json()["error"]["code"] in {"invalid_token", "token_invalid"}


def test_access_token_without_session_claim_is_revoked(app, client, login):
    user_id = login(ADMIN).get_json()["user"]["id"]
    with app.app_context():
        no_sid = create_access_token(identity=user_id)
        unknown_sid = create_access_token(
            identity=user_id, additional_claims={"sid": str(uuid.uuid4())}
        )

    assert_error(client.get(ME, headers=bearer(no_sid)), 401, "token_revoked")
    assert_error(client.get(ME, headers=bearer(unknown_sid)), 401, "token_revoked")


def test_access_token_of_other_user_session_is_revoked(app, client, login, demo_data):
    """A token whose ``sub`` does not match the session owner is rejected."""
    admin_claims = _claims(app, login(ADMIN).get_json()["access_token"])
    with app.app_context():
        mixed = create_access_token(
            identity=str(demo_data["users"][SUPERVISOR]),
            additional_claims={"sid": admin_claims["sid"]},
        )

    assert_error(client.get(ME, headers=bearer(mixed)), 401, "token_revoked")


def test_refresh_token_is_not_accepted_as_access_token(client, login):
    login(ADMIN)
    refresh = refresh_cookie(client)

    response = client.get(ME, headers=bearer(refresh))

    assert response.status_code in (401, 422)
    assert "error" in response.get_json()
    assert response.status_code != 200


def test_access_token_in_cookie_is_ignored(client, login):
    token = login(ADMIN).get_json()["access_token"]
    client.set_cookie("trace_access_token_unused", token)
    client.set_cookie("access_token_cookie", token)

    assert client.get(ME).status_code == 401


def test_inactive_user_with_live_session_gets_token_revoked(app, client, login):
    token = login(AUDITOR).get_json()["access_token"]
    with app.app_context():
        db.session.execute(
            sa.text("UPDATE users SET is_active = false WHERE email = :e"), {"e": AUDITOR}
        )
        db.session.commit()
        db.session.remove()

    assert_error(client.get(ME, headers=bearer(token)), 401, "token_revoked")


def test_expired_session_invalidates_access_token(app, client, login):
    token = login(ADMIN).get_json()["access_token"]
    with app.app_context():
        db.session.execute(
            sa.text(
                "UPDATE auth_sessions SET created_at = now() - interval '9 days', "
                "expires_at = now() - interval '1 day'"
            )
        )
        db.session.commit()
        db.session.remove()

    assert_error(client.get(ME, headers=bearer(token)), 401, "token_revoked")


# ----------------------------------------------------------------------------- refresh
def test_refresh_rotates_cookie_and_issues_new_access_token(app, client, login):
    first = login(ADMIN).get_json()
    old_refresh = refresh_cookie(client)
    old_csrf = csrf_header(client)

    response = client.post(REFRESH, headers=old_csrf)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.get_json()
    assert body["token_type"] == "Bearer" and body["user"]["email"] == ADMIN
    new_refresh = refresh_cookie(client)
    assert new_refresh and new_refresh != old_refresh
    assert csrf_header(client) != old_csrf
    # Same session (sid), new usable access token; the previous one still works too.
    assert _claims(app, body["access_token"])["sid"] == _claims(app, first["access_token"])["sid"]
    assert client.get(ME, headers=bearer(body["access_token"])).status_code == 200
    assert client.get(ME, headers=bearer(first["access_token"])).status_code == 200

    with app.app_context():
        rows = db.session.execute(
            sa.text("SELECT used_at FROM auth_refresh_tokens ORDER BY issued_at")
        ).all()
        db.session.remove()
    assert len(rows) == 2
    assert rows[0].used_at is not None and rows[1].used_at is None


def test_refresh_chain_can_rotate_repeatedly(client, login):
    login(ADMIN)
    seen = {refresh_cookie(client)}
    for _ in range(3):
        assert client.post(REFRESH, headers=csrf_header(client)).status_code == 200
        seen.add(refresh_cookie(client))
    assert len(seen) == 4


def test_refresh_without_cookie(client):
    error = assert_error(
        client.post(REFRESH, headers={"X-CSRF-TOKEN": "x"}), 401, "invalid_refresh_token"
    )
    assert error["details"]["reason"] == "missing_token"


def test_refresh_without_csrf_header(client, login):
    login(ADMIN)

    error = assert_error(client.post(REFRESH), 401, "invalid_refresh_token")
    assert error["details"]["reason"] == "missing_csrf"


def test_refresh_with_wrong_csrf(client, login):
    login(ADMIN)

    response = client.post(REFRESH, headers={"X-CSRF-TOKEN": "not-the-token"})

    error = assert_error(response, 401, "invalid_refresh_token")
    assert error["details"]["reason"] == "csrf_mismatch"


def test_refresh_with_garbage_cookie(client):
    client.set_cookie("trace_refresh_token", "garbage", path="/api/v1/auth")

    response = client.post(REFRESH, headers={"X-CSRF-TOKEN": "x"})

    error = assert_error(response, 401, "invalid_refresh_token")
    assert error["details"]["reason"] == "invalid_token"


def test_refresh_with_access_token_in_cookie_is_rejected(client, login):
    access = login(ADMIN).get_json()["access_token"]
    client.set_cookie("trace_refresh_token", access, path="/api/v1/auth")

    response = client.post(REFRESH, headers=csrf_header(client))

    assert_error(response, 401, "invalid_refresh_token")


def test_failed_refresh_clears_cookies(client, login):
    login(ADMIN)
    client.set_cookie("trace_refresh_token", "garbage", path="/api/v1/auth")

    response = client.post(REFRESH, headers={"X-CSRF-TOKEN": "x"})

    assert response.status_code == 401
    assert refresh_cookie(client) is None


def test_refresh_reuse_revokes_whole_session(client, login):
    login(ADMIN)
    old_refresh = refresh_cookie(client)
    old_csrf = csrf_header(client)
    response = client.post(REFRESH, headers=old_csrf)
    assert response.status_code == 200
    new_access = response.get_json()["access_token"]
    new_refresh = refresh_cookie(client)
    new_csrf = csrf_header(client)

    # The rotated (already used) token is presented again -> family revoked.
    client.set_cookie("trace_refresh_token", old_refresh, path="/api/v1/auth")
    assert_error(client.post(REFRESH, headers=old_csrf), 401, "refresh_token_reused")

    # The newest refresh token and the session's access token are dead as well.
    client.set_cookie("trace_refresh_token", new_refresh, path="/api/v1/auth")
    error = assert_error(client.post(REFRESH, headers=new_csrf), 401, "invalid_refresh_token")
    assert error["details"]["reason"] == "session_revoked"
    assert_error(client.get(ME, headers=bearer(new_access)), 401, "token_revoked")

    reused = mongo_events("auth.refresh_token_reused")
    assert len(reused) == 1
    assert reused[0]["actor_user_id"]


def test_refresh_reuse_does_not_affect_other_sessions(client, login):
    other_access = login(ADMIN).get_json()["access_token"]  # session 1
    login(ADMIN)  # session 2 (cookies now belong to it)
    old_refresh, old_csrf = refresh_cookie(client), csrf_header(client)
    client.post(REFRESH, headers=old_csrf)
    client.set_cookie("trace_refresh_token", old_refresh, path="/api/v1/auth")
    assert client.post(REFRESH, headers=old_csrf).status_code == 401

    assert client.get(ME, headers=bearer(other_access)).status_code == 200


def test_refresh_rejects_inactive_user(app, client, login):
    login(AUDITOR)
    with app.app_context():
        db.session.execute(
            sa.text("UPDATE users SET is_active = false WHERE email = :e"), {"e": AUDITOR}
        )
        db.session.commit()
        db.session.remove()

    error = assert_error(
        client.post(REFRESH, headers=csrf_header(client)), 401, "invalid_refresh_token"
    )
    assert error["details"]["reason"] == "user_inactive"


def test_refresh_rejects_expired_session(app, client, login):
    login(ADMIN)
    with app.app_context():
        db.session.execute(
            sa.text(
                "UPDATE auth_sessions SET created_at = now() - interval '9 days', "
                "expires_at = now() - interval '1 day'"
            )
        )
        db.session.commit()
        db.session.remove()

    error = assert_error(
        client.post(REFRESH, headers=csrf_header(client)), 401, "invalid_refresh_token"
    )
    assert error["details"]["reason"] == "expired"


# ----------------------------------------------------------------------------- logout
def test_logout_revokes_session_and_clears_cookies(app, client, login):
    token = login(ADMIN).get_json()["access_token"]
    csrf = csrf_header(client)
    stale_refresh = refresh_cookie(client)

    response = client.post(LOGOUT, headers=csrf)

    assert response.status_code == 204
    assert refresh_cookie(client) is None
    assert client.get_cookie("trace_csrf_refresh") is None
    # The access token of that session is revoked immediately.
    assert_error(client.get(ME, headers=bearer(token)), 401, "token_revoked")
    # The refresh token cannot be used anymore.
    client.set_cookie("trace_refresh_token", stale_refresh, path="/api/v1/auth")
    error = assert_error(client.post(REFRESH, headers=csrf), 401, "invalid_refresh_token")
    assert error["details"]["reason"] == "session_revoked"
    assert [e["event_type"] for e in mongo_events("auth.logout")] == ["auth.logout"]

    with app.app_context():
        reason = db.session.scalar(sa.text("SELECT revoke_reason FROM auth_sessions"))
        db.session.remove()
    assert reason == "logout"


def test_logout_only_revokes_current_session(client, login):
    other = login(ADMIN).get_json()["access_token"]
    login(ADMIN)

    assert client.post(LOGOUT, headers=csrf_header(client)).status_code == 204

    assert client.get(ME, headers=bearer(other)).status_code == 200


def test_logout_without_cookie_is_204(client):
    assert client.post(LOGOUT).status_code == 204


def test_logout_with_cookie_but_without_csrf_is_rejected(client, login):
    token = login(ADMIN).get_json()["access_token"]

    response = client.post(LOGOUT)

    error = assert_error(response, 401, "invalid_refresh_token")
    assert error["details"]["reason"] == "missing_csrf"
    assert client.get(ME, headers=bearer(token)).status_code == 200


def test_logout_all_revokes_every_session(client, login):
    first = login(ADMIN).get_json()["access_token"]
    second = login(ADMIN).get_json()["access_token"]
    other_user = login(SUPERVISOR).get_json()["access_token"]

    response = client.post(LOGOUT_ALL, headers=bearer(second))

    assert response.status_code == 204
    for token in (first, second):
        assert_error(client.get(ME, headers=bearer(token)), 401, "token_revoked")
    assert client.get(ME, headers=bearer(other_user)).status_code == 200
    events = mongo_events("auth.logout_all")
    assert events[0]["payload"]["revoked_sessions"] == 2


def test_logout_all_requires_bearer(client):
    assert_error(client.post(LOGOUT_ALL), 401)
