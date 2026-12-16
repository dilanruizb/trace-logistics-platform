import pytest

from app import create_app

ALLOWED = "http://localhost:5173"
DISALLOWED = "http://evil.example"


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", ALLOWED)
    return create_app("testing")


def test_allowed_origin_gets_cors_headers(client):
    response = client.get("/api/v1/health", headers={"Origin": ALLOWED})

    assert response.headers["Access-Control-Allow-Origin"] == ALLOWED
    assert response.headers["Access-Control-Allow-Credentials"] == "true"


def test_disallowed_origin_gets_no_cors_headers(client):
    response = client.get("/api/v1/health", headers={"Origin": DISALLOWED})

    assert "Access-Control-Allow-Origin" not in response.headers


def test_preflight_for_allowed_origin(client):
    response = client.options(
        "/api/v1/health",
        headers={"Origin": ALLOWED, "Access-Control-Request-Method": "GET"},
    )

    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == ALLOWED
