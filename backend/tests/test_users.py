"""/users: listing, detail, creation, update, disable/enable, role assignment lifecycle."""

from __future__ import annotations

import uuid

import pytest

from tests.helpers import (
    ADMIN,
    ANDINA_USER,
    AUDITOR,
    PLATA_USER,
    SUPERVISOR,
    TEST_PASSWORD,
    assert_error,
    mongo_events,
    role_ids,
)

pytestmark = pytest.mark.usefixtures("demo_data")

SUMMARY_KEYS = {
    "id",
    "email",
    "first_name",
    "last_name",
    "full_name",
    "is_active",
    "is_verified",
    "user_type",
    "customer_id",
    "customer_name",
    "carrier_id",
    "carrier_name",
    "last_login_at",
    "created_at",
}


# ----------------------------------------------------------------------------- list
def test_list_users_shape_and_pagination(client, admin_headers):
    page = client.get("/api/v1/users", headers=admin_headers).get_json()

    assert set(page) == {"items", "page", "page_size", "total", "pages"}
    assert page["total"] == 6 and page["page"] == 1 and page["page_size"] == 20
    assert all(set(u) == SUMMARY_KEYS for u in page["items"])
    assert [u["email"] for u in page["items"]] == sorted(u["email"] for u in page["items"])
    item = next(u for u in page["items"] if u["email"] == ANDINA_USER)
    assert item["customer_name"] == "Distribuidora Andina S.A."
    assert item["user_type"] == "external" and item["full_name"] == "Carla Andina"
    admin = next(u for u in page["items"] if u["email"] == ADMIN)
    assert admin["customer_id"] is None and admin["customer_name"] is None
    assert admin["last_login_at"] is not None

    second = client.get("/api/v1/users?page=2&page_size=4", headers=admin_headers).get_json()
    assert second["pages"] == 2 and len(second["items"]) == 2 and second["total"] == 6


@pytest.mark.parametrize(
    "query",
    ["page=0", "page_size=0", "page_size=101", "is_active=quizas", "customer_id=no-uuid", "foo=1"],
)
def test_list_users_invalid_query(client, admin_headers, query):
    assert_error(
        client.get(f"/api/v1/users?{query}", headers=admin_headers), 422, "validation_error"
    )


def test_list_users_filters(client, admin_headers, demo_data):
    page = client.get("/api/v1/users?q=andina", headers=admin_headers).get_json()
    assert [u["email"] for u in page["items"]] == [ANDINA_USER]
    page = client.get("/api/v1/users?q=Sofía Supervisora", headers=admin_headers).get_json()
    assert [u["email"] for u in page["items"]] == [SUPERVISOR]
    # LIKE wildcards are escaped.
    assert client.get("/api/v1/users?q=%25", headers=admin_headers).get_json()["total"] == 0

    client.post(f"/api/v1/users/{demo_data['users'][AUDITOR]}/disable", headers=admin_headers)
    inactive = client.get("/api/v1/users?is_active=false", headers=admin_headers).get_json()
    assert [u["email"] for u in inactive["items"]] == [AUDITOR]
    active = client.get("/api/v1/users?is_active=true", headers=admin_headers).get_json()
    assert active["total"] == 5


def test_get_user_detail(client, auth_headers, demo_data):
    headers = auth_headers(SUPERVISOR)
    uid = demo_data["users"][ANDINA_USER]

    detail = client.get(f"/api/v1/users/{uid}", headers=headers).get_json()

    assert set(detail) == SUMMARY_KEYS | {"roles"}
    assert detail["roles"] == [
        {
            "assignment_id": detail["roles"][0]["assignment_id"],
            "role_id": detail["roles"][0]["role_id"],
            "role_name": "CUSTOMER_USER",
            "customer_id": str(demo_data["andina"]),
        }
    ]
    assert_error(client.get(f"/api/v1/users/{uuid.uuid4()}", headers=headers), 404, "not_found")
    assert client.get("/api/v1/users/not-a-uuid", headers=headers).status_code == 404


# ----------------------------------------------------------------------------- create
def test_create_internal_user(client, admin_headers):
    body = {
        "email": "  Nuevo.Interno@Trace.Local ",
        "password": TEST_PASSWORD,
        "first_name": " Nuevo ",
        "last_name": "Interno",
    }

    r = client.post("/api/v1/users", json=body, headers=admin_headers)

    assert r.status_code == 201
    user = r.get_json()
    assert user["email"] == "nuevo.interno@trace.local"
    assert user["first_name"] == "Nuevo"
    assert user["user_type"] == "internal" and user["customer_id"] is None
    assert user["is_active"] is True and user["is_verified"] is False
    assert user["roles"] == []
    assert "password" not in user and "password_hash" not in user
    event = mongo_events("user.created")[0]
    assert event["payload"]["email"] == "nuevo.interno@trace.local"
    assert TEST_PASSWORD not in str(event)


def test_create_external_user(client, admin_headers, demo_data):
    body = {
        "email": "ext@plata.test",
        "password": TEST_PASSWORD,
        "first_name": "E",
        "last_name": "X",
        "customer_id": str(demo_data["plata"]),
    }
    r = client.post("/api/v1/users", json=body, headers=admin_headers)
    assert r.status_code == 201
    assert r.get_json()["customer_id"] == str(demo_data["plata"])
    assert r.get_json()["customer_name"] == "Comercial del Plata S.R.L."


def test_create_user_errors(client, admin_headers, demo_data):
    base = {"password": TEST_PASSWORD, "first_name": "A", "last_name": "B"}

    r = client.post("/api/v1/users", json={**base, "email": ADMIN.upper()}, headers=admin_headers)
    assert_error(r, 409, "email_already_exists")

    for password in ("corta1", "sinnumerosaqui", "1234567890123", "a1" * 65):
        r = client.post(
            "/api/v1/users",
            json={**base, "email": "n@t.local", "password": password},
            headers=admin_headers,
        )
        error = assert_error(r, 422, "validation_error")
        assert "password" in error["details"]["errors"]["json"]

    r = client.post(
        "/api/v1/users",
        json={**base, "email": "n@t.local", "customer_id": str(uuid.uuid4())},
        headers=admin_headers,
    )
    assert_error(r, 422, "validation_error")
    for bad in (
        {"email": "no-email"},
        {"email": "n@t.local", "first_name": ""},
        {"email": "n@t.local", "is_active": False},
    ):
        assert_error(client.post("/api/v1/users", json={**base, **bad}, headers=admin_headers), 422)


def test_create_user_for_inactive_customer(client, admin_headers, demo_data):
    client.post(f"/api/v1/customers/{demo_data['plata']}/disable", headers=admin_headers)
    body = {
        "email": "ext@plata.test",
        "password": TEST_PASSWORD,
        "first_name": "E",
        "last_name": "X",
        "customer_id": str(demo_data["plata"]),
    }
    assert_error(
        client.post("/api/v1/users", json=body, headers=admin_headers), 409, "customer_inactive"
    )


def test_created_user_can_log_in(client, admin_headers, login):
    body = {
        "email": "login@trace.local",
        "password": TEST_PASSWORD,
        "first_name": "L",
        "last_name": "I",
    }
    assert client.post("/api/v1/users", json=body, headers=admin_headers).status_code == 201

    assert login("login@trace.local", TEST_PASSWORD).status_code == 200


# ----------------------------------------------------------------------------- update
def test_patch_user(client, admin_headers, demo_data):
    uid = demo_data["users"][AUDITOR]

    r = client.patch(
        f"/api/v1/users/{uid}",
        json={"first_name": " Anita ", "is_verified": False},
        headers=admin_headers,
    )

    assert r.status_code == 200
    assert r.get_json()["first_name"] == "Anita" and r.get_json()["is_verified"] is False
    assert mongo_events("user.updated")[0]["payload"]["changes"]["first_name"] == "Anita"


@pytest.mark.parametrize(
    "body",
    [
        {"customer_id": "00000000-0000-4000-8000-000000000001"},
        {"email": "a@b.cd"},
        {"password": "Otra-clave-123"},
        {"is_active": False},
        {"first_name": ""},
    ],
)
def test_patch_rejects_immutable_or_invalid_fields(client, admin_headers, demo_data, body):
    uid = demo_data["users"][AUDITOR]
    assert_error(
        client.patch(f"/api/v1/users/{uid}", json=body, headers=admin_headers),
        422,
        "validation_error",
    )


def test_user_cannot_verify_itself(client, make_user):
    user_id, headers = make_user("autoverif@trace.local", ["users.update", "users.read"])

    r = client.patch(f"/api/v1/users/{user_id}", json={"is_verified": True}, headers=headers)
    assert_error(r, 403, "forbidden")
    r = client.patch(f"/api/v1/users/{user_id}", json={"first_name": "Yo"}, headers=headers)
    assert r.status_code == 200


# ----------------------------------------------------------------------------- disable / enable
def test_cannot_disable_self(client, admin_headers, demo_data):
    r = client.post(f"/api/v1/users/{demo_data['users'][ADMIN]}/disable", headers=admin_headers)
    assert_error(r, 409, "cannot_disable_self")


def test_disable_revokes_sessions_and_enable_restores_login(
    client, auth_headers, admin_headers, login, demo_data
):
    target = auth_headers(SUPERVISOR)
    uid = demo_data["users"][SUPERVISOR]

    r = client.post(f"/api/v1/users/{uid}/disable", headers=admin_headers)
    assert r.status_code == 200 and r.get_json()["is_active"] is False
    assert_error(client.get("/api/v1/auth/me", headers=target), 401, "token_revoked")
    assert login(SUPERVISOR).status_code == 401
    assert mongo_events("user.disabled")[0]["payload"]["revoked_sessions"] == 1

    # Idempotent.
    assert client.post(f"/api/v1/users/{uid}/disable", headers=admin_headers).status_code == 200

    r = client.post(f"/api/v1/users/{uid}/enable", headers=admin_headers)
    assert r.status_code == 200 and r.get_json()["is_active"] is True
    assert login(SUPERVISOR).status_code == 200
    # The old session stays revoked after re-enabling.
    assert client.get("/api/v1/auth/me", headers=target).status_code == 401


def test_disabled_user_is_kept_not_deleted(client, admin_headers, demo_data):
    uid = demo_data["users"][PLATA_USER]
    client.post(f"/api/v1/users/{uid}/disable", headers=admin_headers)

    r = client.get(f"/api/v1/users/{uid}", headers=admin_headers)
    assert r.status_code == 200 and r.get_json()["is_active"] is False


# ----------------------------------------------------------------------------- role lifecycle
def test_assign_and_remove_role(client, admin_headers, auth_headers, demo_data):
    uid = demo_data["users"][SUPERVISOR]
    auditor_role = role_ids(client, admin_headers)["AUDITOR"]

    r = client.post(
        f"/api/v1/users/{uid}/roles", json={"role_id": auditor_role}, headers=admin_headers
    )
    assert r.status_code == 201
    assignment = r.get_json()
    assert set(assignment) == {"assignment_id", "role_id", "role_name", "customer_id"}
    detail = client.get(f"/api/v1/users/{uid}", headers=admin_headers).get_json()
    assert sorted(a["role_name"] for a in detail["roles"]) == ["AUDITOR", "SUPERVISOR"]
    me = client.get("/api/v1/auth/me", headers=auth_headers(SUPERVISOR)).get_json()
    assert "audit.read" in me["permissions"]

    path = f"/api/v1/users/{uid}/roles/{assignment['assignment_id']}"
    assert client.delete(path, headers=admin_headers).status_code == 204
    assert_error(client.delete(path, headers=admin_headers), 404, "not_found")
    assert mongo_events("user.role_unassigned")


def test_assignment_id_must_belong_to_user(client, admin_headers, demo_data):
    detail = client.get(
        f"/api/v1/users/{demo_data['users'][ANDINA_USER]}", headers=admin_headers
    ).get_json()
    foreign_assignment = detail["roles"][0]["assignment_id"]

    r = client.delete(
        f"/api/v1/users/{demo_data['users'][PLATA_USER]}/roles/{foreign_assignment}",
        headers=admin_headers,
    )
    assert_error(r, 404, "not_found")


def test_assign_role_scoped_to_inactive_customer(client, admin_headers, demo_data):
    client.post(f"/api/v1/customers/{demo_data['plata']}/disable", headers=admin_headers)
    picker = role_ids(client, admin_headers)["PICKER"]
    r = client.post(
        f"/api/v1/users/{demo_data['users'][SUPERVISOR]}/roles",
        json={"role_id": picker, "customer_id": str(demo_data["plata"])},
        headers=admin_headers,
    )
    assert_error(r, 409, "customer_inactive")


@pytest.mark.parametrize("path", ["/api/v1/users", "/api/v1/customers"])
def test_page_beyond_last_returns_empty(client, admin_headers, path):
    page = client.get(f"{path}?page=1000000", headers=admin_headers).get_json()
    assert page["items"] == [] and page["page"] == 1000000 and page["total"] > 0


@pytest.mark.parametrize("path", ["/api/v1/users", "/api/v1/customers"])
@pytest.mark.parametrize(
    "query", ["page=100000000000000000000", "page=999999999999999999&page_size=100"]
)
def test_huge_page_number_is_a_validation_error(client, admin_headers, path, query):
    response = client.get(f"{path}?{query}", headers=admin_headers)
    assert_error(response, 422, "validation_error")
