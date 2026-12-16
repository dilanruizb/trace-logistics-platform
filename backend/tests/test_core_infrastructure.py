"""Core infrastructure: request ids, JSON logging, passwords, scopes, constraint translation."""

from __future__ import annotations

import json
import uuid

import pytest
import sqlalchemy as sa

from app.core.permissions import ALL, build_scopes
from app.core.security.passwords import (
    hash_password,
    needs_rehash,
    password_policy_errors,
    verify_password,
)
from app.extensions import db


def test_request_id_echoed_or_generated(client):
    response = client.get("/api/v1/health", headers={"X-Request-ID": "abc-123"})
    assert response.headers["X-Request-ID"] == "abc-123"

    response = client.get("/api/v1/health", headers={"X-Request-ID": "bad id!*"})
    assert response.headers["X-Request-ID"] != "bad id!*"
    assert len(response.headers["X-Request-ID"]) == 32


def test_access_log_is_json(capsys):
    from app import create_app

    client = create_app("testing").test_client()  # handler bound to the captured stdout
    client.get("/api/v1/health", headers={"X-Request-ID": "req-1"})
    lines = [line for line in capsys.readouterr().out.splitlines() if "req-1" in line]
    entry = json.loads(lines[-1])
    assert entry["message"] == "request"
    assert entry["status"] == 200
    assert entry["path"] == "/api/v1/health"
    assert {"ts", "level", "logger", "duration_ms", "method", "user_id"} <= set(entry)


def test_passwords(app):
    with app.app_context():
        hashed = hash_password("Clave-segura-1")
        assert hashed.startswith("$argon2id$")
        assert verify_password(hashed, "Clave-segura-1")
        assert not verify_password(hashed, "otra")
        assert not verify_password("not-a-hash", "x")
        assert not needs_rehash(hashed)
    assert password_policy_errors("abcdefghij1") == []
    assert password_policy_errors("abcdefghijk")
    assert password_policy_errors("1234567890")
    assert password_policy_errors("a1")


def test_build_scopes_external_clipped_to_owner():
    owner, other = uuid.uuid4(), uuid.uuid4()
    scopes = build_scopes([(None, ["a.read"]), (other, ["b.read"])], owner)
    assert scopes == {"a.read": frozenset({owner})}

    scopes = build_scopes([(None, ["a.read"]), (other, ["a.read", "b.read"])], None)
    assert scopes["a.read"] is ALL and scopes["b.read"] == frozenset({other})


@pytest.mark.usefixtures("clean_db")
def test_integrity_error_is_translated(app, client):
    @app.post("/api/v1/_test/dup")
    def _dup():
        for _ in range(2):
            db.session.execute(
                sa.text(
                    "INSERT INTO customers (id, business_name, tax_identifier, is_active) "
                    "VALUES (:id, 'A', 'DUP-1', true)"
                ),
                {"id": uuid.uuid4()},
            )
        return {}

    @app.post("/api/v1/_test/check")
    def _check():
        db.session.execute(
            sa.text(
                "INSERT INTO customers (id, business_name, tax_identifier, is_active) "
                "VALUES (:id, '  ', 'X-1', true)"
            ),
            {"id": uuid.uuid4()},
        )
        return {}

    r = client.post("/api/v1/_test/dup")
    assert r.status_code == 409
    assert r.get_json()["error"]["code"] == "tax_identifier_already_exists"
    assert "DUP-1" not in r.get_data(as_text=True)

    r = client.post("/api/v1/_test/check")
    assert r.status_code == 422
    assert r.get_json()["error"]["details"]["constraint"] == "ck_customers_business_name_not_blank"


@pytest.mark.usefixtures("demo_data")
def test_trigger_scope_violation_translated(app, client, demo_data):
    @app.post("/api/v1/_test/trigger")
    def _trigger():
        db.session.execute(
            sa.text(
                "INSERT INTO user_roles (user_id, role_id, customer_id) "
                "SELECT :u, id, NULL FROM roles WHERE name = 'PICKER'"
            ),
            {"u": demo_data["users"]["cliente.andina@trace.local"]},
        )
        return {}

    r = client.post("/api/v1/_test/trigger")
    assert r.status_code == 422
    assert r.get_json()["error"]["details"]["constraint"] == "trg_user_roles_customer_scope"


def test_openapi_documents_new_endpoints(client):
    spec = client.get("/api/docs/openapi.json").get_json()
    for path in (
        "/api/v1/auth/login",
        "/api/v1/users",
        "/api/v1/roles",
        "/api/v1/permissions",
        "/api/v1/customers/{customer_id}",
    ):
        assert path in spec["paths"], path
    assert "bearerAuth" in spec["components"]["securitySchemes"]


@pytest.mark.usefixtures("demo_data")
def test_logs_never_contain_passwords_or_tokens(capsys):
    from app import create_app

    client = create_app("testing").test_client()
    ok = client.post(
        "/api/v1/auth/login", json={"email": "admin@trace.local", "password": "Trace-Demo-2026!"}
    )
    client.post(
        "/api/v1/auth/login", json={"email": "admin@trace.local", "password": "Secreto-Mal-99"}
    )
    token = ok.get_json()["access_token"]
    client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    refresh = client.get_cookie("trace_refresh_token", path="/api/v1/auth").value

    out = capsys.readouterr()
    logs = out.out + out.err
    assert "/api/v1/auth/login" in logs
    for secret in ("Trace-Demo-2026!", "Secreto-Mal-99", token, refresh):
        assert secret not in logs


@pytest.mark.usefixtures("clean_db")
def test_password_verification_for_unknown_user_uses_dummy_hash(app, monkeypatch):
    """Unknown emails still pay the cost of an argon2 verification (no timing oracle)."""
    from app.core.security import passwords

    calls = []
    original = passwords.verify_dummy_password

    def _spy(password):
        calls.append(password)
        return original(password)

    monkeypatch.setattr("app.modules.auth.services.verify_dummy_password", _spy)
    with app.test_request_context():
        from app.core.errors import UnauthorizedError
        from app.modules.auth.services import ClientInfo, login

        with pytest.raises(UnauthorizedError):
            login("nadie@trace.local", "Cualquier-1", ClientInfo(None, None))
    assert calls == ["Cualquier-1"]
