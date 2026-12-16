"""Plain helpers shared by the test modules (fixtures live in ``conftest.py``)."""

from __future__ import annotations

from typing import Any

from app.extensions import mongo

DEMO_PASSWORD = "Trace-Demo-2026!"

ADMIN = "admin@trace.local"
SUPERVISOR = "supervisor@trace.local"
OPERATOR = "operador@trace.local"
AUDITOR = "auditor@trace.local"
ANDINA_USER = "cliente.andina@trace.local"
PLATA_USER = "cliente.plata@trace.local"

TEST_PASSWORD = "Clave-de-prueba-1"

API = "/api/v1"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def refresh_cookie(client) -> str | None:
    cookie = client.get_cookie("trace_refresh_token", path="/api/v1/auth")
    return cookie.value if cookie is not None else None


def csrf_header(client) -> dict[str, str]:
    cookie = client.get_cookie("trace_csrf_refresh")
    assert cookie is not None, "no CSRF cookie: log in first"
    return {"X-CSRF-TOKEN": cookie.value}


def assert_error(response, status: int, code: str | None = None) -> dict[str, Any]:
    """Assert the unified error shape and return the ``error`` object."""
    assert response.status_code == status, (response.status_code, response.get_json())
    body = response.get_json()
    assert set(body) == {"error"}, body
    error = body["error"]
    assert set(error) == {"code", "message", "details"}, error
    assert isinstance(error["message"], str) and error["message"]
    assert isinstance(error["details"], dict)
    if code is not None:
        assert error["code"] == code, error
    return error


def role_ids(client, headers) -> dict[str, int]:
    response = client.get(f"{API}/roles", headers=headers)
    assert response.status_code == 200, response.get_json()
    return {r["name"]: r["id"] for r in response.get_json()}


def create_role(client, headers, name: str, permission_codes: list[str]) -> int:
    response = client.post(
        f"{API}/roles",
        json={
            "name": name,
            "description": f"Rol de prueba {name}",
            "permission_codes": permission_codes,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.get_json()
    return response.get_json()["id"]


def create_user(
    client, headers, email: str, *, customer_id=None, password: str = TEST_PASSWORD
) -> str:
    body: dict[str, Any] = {
        "email": email,
        "password": password,
        "first_name": "Usuario",
        "last_name": "Prueba",
    }
    if customer_id is not None:
        body["customer_id"] = str(customer_id)
    response = client.post(f"{API}/users", json=body, headers=headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["id"]


def assign_role(client, headers, user_id, role_id: int, customer_id=None) -> dict[str, Any]:
    body: dict[str, Any] = {"role_id": role_id}
    if customer_id is not None:
        body["customer_id"] = str(customer_id)
    response = client.post(f"{API}/users/{user_id}/roles", json=body, headers=headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def mongo_events(event_type: str | None = None) -> list[dict[str, Any]]:
    query = {"event_type": event_type} if event_type else {}
    return list(mongo.db["events"].find(query, {"_id": 0}))
