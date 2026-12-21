"""/roles and /permissions catalog endpoints."""

from __future__ import annotations

import pytest

from tests.helpers import ANDINA_USER, AUDITOR, assert_error, mongo_events

pytestmark = pytest.mark.usefixtures("demo_data")


def test_list_permissions(client, auth_headers):
    perms = client.get("/api/v1/permissions", headers=auth_headers(AUDITOR)).get_json()

    assert len(perms) == 59
    assert all(set(p) == {"id", "code", "description"} for p in perms)
    assert [p["code"] for p in perms] == sorted(p["code"] for p in perms)


def test_list_roles(client, admin_headers):
    roles = {r["name"]: r for r in client.get("/api/v1/roles", headers=admin_headers).get_json()}

    assert len(roles) == 10
    picker = roles["PICKER"]
    assert set(picker) == {
        "id",
        "name",
        "description",
        "is_system_role",
        "is_active",
        "permissions",
    }
    assert picker["permissions"] == [
        "inventory.read",
        "notifications.read",
        "orders.read",
        "picking.execute",
        "picking.read",
        "products.read",
        "traceability.read",
        "warehouses.read",
    ]
    assert all(r["is_system_role"] for r in roles.values())
    assert len(roles["SUPER_ADMIN"]["permissions"]) == 59


def test_create_role(client, admin_headers):
    r = client.post(
        "/api/v1/roles",
        json={
            "name": "QA_LECTOR",
            "description": "Lectura",
            "permission_codes": ["users.read", "users.read"],
        },
        headers=admin_headers,
    )

    assert r.status_code == 201
    role = r.get_json()
    assert role["name"] == "QA_LECTOR" and role["permissions"] == ["users.read"]
    assert role["is_system_role"] is False and role["is_active"] is True
    assert mongo_events("role.created")[0]["payload"]["permissions"] == ["users.read"]


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"name": "bad name", "permission_codes": []}, 422, "validation_error"),
        ({"name": "lower", "permission_codes": []}, 422, "validation_error"),
        ({"name": "OK_NAME"}, 422, "validation_error"),
        ({"name": "OK_NAME", "permission_codes": ["nope.nope"]}, 422, "validation_error"),
        (
            {"name": "OK_NAME", "permission_codes": [], "is_system_role": True},
            422,
            "validation_error",
        ),
        ({"name": "PICKER", "permission_codes": []}, 409, "role_name_exists"),
    ],
)
def test_create_role_errors(client, admin_headers, body, status, code):
    assert_error(client.post("/api/v1/roles", json=body, headers=admin_headers), status, code)


def test_update_role_permissions(client, admin_headers):
    roles = {r["name"]: r for r in client.get("/api/v1/roles", headers=admin_headers).get_json()}
    path = f"/api/v1/roles/{roles['PICKER']['id']}/permissions"

    r = client.put(
        path, json={"permission_codes": ["products.read", "nope.nope"]}, headers=admin_headers
    )
    error = assert_error(r, 422, "validation_error")
    assert error["details"]["unknown_permissions"] == ["nope.nope"]

    r = client.put(path, json={"permission_codes": ["products.read"]}, headers=admin_headers)
    assert r.status_code == 200 and r.get_json()["permissions"] == ["products.read"]
    event = mongo_events("role.permissions_updated")[0]
    assert event["payload"]["removed"] == [
        "inventory.read",
        "notifications.read",
        "orders.read",
        "picking.execute",
        "picking.read",
        "traceability.read",
        "warehouses.read",
    ]

    assert_error(
        client.put(
            "/api/v1/roles/99999/permissions", json={"permission_codes": []}, headers=admin_headers
        ),
        404,
        "not_found",
    )


def test_super_admin_role_is_locked(client, admin_headers):
    roles = {r["name"]: r for r in client.get("/api/v1/roles", headers=admin_headers).get_json()}

    r = client.put(
        f"/api/v1/roles/{roles['SUPER_ADMIN']['id']}/permissions",
        json={"permission_codes": []},
        headers=admin_headers,
    )
    assert_error(r, 409, "system_role_locked")


def test_roles_require_roles_read(client, auth_headers):
    headers = auth_headers(ANDINA_USER)
    assert_error(client.get("/api/v1/roles", headers=headers), 403, "forbidden")
    assert_error(client.get("/api/v1/permissions", headers=headers), 403, "forbidden")
