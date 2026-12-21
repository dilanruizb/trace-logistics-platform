"""``/health/ready`` (200 / 503 without internal details) and ``Cache-Control: no-store`` on every
``/api/v1`` response (finding A-3)."""

from __future__ import annotations

import pytest

from tests.helpers import ANDINA_USER, assert_error

API = "/api/v1"


# --------------------------------------------------------------------------- readiness
def test_ready_is_200_when_the_database_is_up_and_migrated(client):
    response = client.get(f"{API}/health/ready")
    assert response.status_code == 200, response.get_json()
    assert response.get_json() == {
        "status": "ready",
        "checks": {"database": "up", "migrations": "up"},
    }


def test_ready_needs_no_authentication_and_is_not_cached(client):
    response = client.get(f"{API}/health/ready")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"


def test_ready_is_503_when_postgres_is_down(client, monkeypatch):
    from app.core import health

    monkeypatch.setattr(health, "check_postgres", lambda: False)
    response = client.get(f"{API}/health/ready")
    assert response.status_code == 503
    assert response.get_json() == {
        "status": "not_ready",
        "checks": {"database": "down", "migrations": "down"},
    }
    assert response.headers["Cache-Control"] == "no-store"


def test_ready_is_503_when_the_migrations_are_not_at_head(client, monkeypatch):
    from app.core import health

    monkeypatch.setattr(health, "_migration_heads", lambda directory: frozenset({"0000deadbeef"}))
    response = client.get(f"{API}/health/ready")
    assert response.status_code == 503
    assert response.get_json() == {
        "status": "not_ready",
        "checks": {"database": "up", "migrations": "down"},
    }


def test_ready_is_503_when_the_version_table_is_unreadable_without_leaking_details(
    client, monkeypatch
):
    from app.core import health

    def boom(directory):
        raise RuntimeError("secret internal detail postgres://user:pw@host/db")

    monkeypatch.setattr(health, "_migration_heads", boom)
    response = client.get(f"{API}/health/ready")
    assert response.status_code == 503
    text = response.get_data(as_text=True)
    assert "secret internal detail" not in text and "postgres://" not in text
    assert set(response.get_json()) == {"status", "checks"}


def test_ready_check_migrations_compares_with_the_alembic_head(app):
    from app.core import health

    with app.app_context():
        assert health.check_migrations() is True


# --------------------------------------------------------------------------- Cache-Control
@pytest.mark.usefixtures("demo_data")
def test_every_api_response_is_no_store(client, auth_headers, admin_headers):
    responses = [
        client.get(f"{API}/health"),
        client.get(f"{API}/auth/me"),  # 401
        client.get(f"{API}/this/route/does/not/exist"),  # 404
        client.post(f"{API}/auth/login", json={"email": "x", "password": "y"}),  # 422/401
        client.get(f"{API}/customers", headers=admin_headers),  # 200 with user data
        client.get(f"{API}/customers?page_size=99999", headers=admin_headers),  # 422
        client.get(f"{API}/integrations/endpoints", headers=auth_headers(ANDINA_USER)),  # 403
        client.get(f"{API}/notifications", headers=admin_headers),
        client.delete(f"{API}/customers", headers=admin_headers),  # 405
    ]
    assert {r.status_code for r in responses} >= {200, 401, 403, 404, 405, 422}
    for response in responses:
        assert response.headers.get("Cache-Control") is not None, response.request.path
        assert "no-store" in response.headers["Cache-Control"], response.request.path


@pytest.mark.usefixtures("demo_data")
def test_error_bodies_keep_the_unified_format_with_no_store(client):
    response = client.get(f"{API}/notifications")
    assert_error(response, 401)
    assert response.headers["Cache-Control"] == "no-store"


def test_openapi_documents_are_not_forced_to_no_store(client):
    # Only /api/v1 responses carry user data; the documentation stays cacheable.
    response = client.get("/api/docs/openapi.json")
    assert response.status_code == 200
    assert "no-store" not in (response.headers.get("Cache-Control") or "")
