from app.extensions import mongo


def test_health_ok_when_all_services_up(client):
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.get_json() == {
        "status": "ok",
        "version": "0.1.0",
        "services": {"postgres": "up", "mongodb": "up"},
    }


def test_health_degraded_when_mongo_down(client, monkeypatch):
    def failing_ping():
        raise ConnectionError("mongo unreachable")

    monkeypatch.setattr(mongo, "ping", failing_ping)

    response = client.get("/api/v1/health")

    assert response.status_code == 503
    body = response.get_json()
    assert body["status"] == "degraded"
    assert body["services"] == {"postgres": "up", "mongodb": "down"}


def test_health_degraded_when_postgres_down(client, monkeypatch):
    from app.core import health

    monkeypatch.setattr(health, "check_postgres", lambda: False)

    response = client.get("/api/v1/health")

    assert response.status_code == 503
    assert response.get_json()["services"] == {"postgres": "down", "mongodb": "up"}


def test_health_is_documented_in_openapi(client):
    spec = client.get("/api/docs/openapi.json").get_json()

    assert spec["info"]["title"] == "TRACE API"
    assert "/api/v1/health" in spec["paths"]
    assert "Health" in spec["components"]["schemas"]
