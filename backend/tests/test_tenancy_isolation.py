"""Multi-tenant isolation: no customer can see or touch another customer's data.

Customer A = Distribuidora Andina, customer B = Comercial del Plata. Each has a customer user
(CUSTOMER_USER, demo seed) and, here, an external "client admin" with a test role that includes
user management, so isolation of /users is exercised from the external side too.
"""

from __future__ import annotations

import uuid

import pytest

from tests.helpers import (
    ADMIN,
    ANDINA_USER,
    AUDITOR,
    OPERATOR,
    PLATA_USER,
    SUPERVISOR,
    TEST_PASSWORD,
    assert_error,
    assign_role,
    create_role,
    create_user,
)

pytestmark = pytest.mark.usefixtures("demo_data")

CLIENT_ADMIN_PERMISSIONS = [
    "users.read",
    "users.create",
    "users.update",
    "users.disable",
    "customers.read",
    "customers.update",
]
JEFE_A = "jefe@andina.test"
JEFE_B = "jefe@plata.test"


@pytest.fixture
def tenants(client, admin_headers, auth_headers, demo_data):
    """External client admins for both customers. Returns a dict with ids and headers."""
    role_id = create_role(client, admin_headers, "CLIENT_ADMIN", CLIENT_ADMIN_PERMISSIONS)
    jefe_a = create_user(client, admin_headers, JEFE_A, customer_id=demo_data["andina"])
    jefe_b = create_user(client, admin_headers, JEFE_B, customer_id=demo_data["plata"])
    assign_role(client, admin_headers, jefe_a, role_id)
    assign_role(client, admin_headers, jefe_b, role_id)
    return {
        "A": {
            "customer": str(demo_data["andina"]),
            "other": str(demo_data["plata"]),
            "admin_id": jefe_a,
            "user_id": str(demo_data["users"][ANDINA_USER]),
            "headers": auth_headers(JEFE_A, TEST_PASSWORD),
            "customer_user_headers": auth_headers(ANDINA_USER),
            "emails": {ANDINA_USER, JEFE_A},
        },
        "B": {
            "customer": str(demo_data["plata"]),
            "other": str(demo_data["andina"]),
            "admin_id": jefe_b,
            "user_id": str(demo_data["users"][PLATA_USER]),
            "headers": auth_headers(JEFE_B, TEST_PASSWORD),
            "customer_user_headers": auth_headers(PLATA_USER),
            "emails": {PLATA_USER, JEFE_B},
        },
    }


BOTH = pytest.mark.parametrize(("me", "them"), [("A", "B"), ("B", "A")], ids=["A->B", "B->A"])


# ----------------------------------------------------------------------------- customers
@BOTH
def test_customer_sees_only_its_own_customer(client, tenants, me, them):
    for headers in (tenants[me]["headers"], tenants[me]["customer_user_headers"]):
        page = client.get("/api/v1/customers", headers=headers).get_json()
        assert page["total"] == 1 and page["pages"] == 1
        assert [c["id"] for c in page["items"]] == [tenants[me]["customer"]]

        own = client.get(f"/api/v1/customers/{tenants[me]['customer']}", headers=headers)
        assert own.status_code == 200 and own.get_json()["id"] == tenants[me]["customer"]


@BOTH
def test_customer_cannot_read_other_customer_by_id(client, tenants, me, them):
    other = tenants[them]["customer"]
    for headers in (tenants[me]["headers"], tenants[me]["customer_user_headers"]):
        response = client.get(f"/api/v1/customers/{other}", headers=headers)
        error = assert_error(response, 404, "not_found")
        # Same answer as a customer that does not exist at all (existence is not revealed).
        missing = client.get(f"/api/v1/customers/{uuid.uuid4()}", headers=headers)
        assert missing.get_json()["error"] == error


@BOTH
def test_customer_search_does_not_leak_other_customer(client, tenants, me, them):
    other_name = "Plata" if me == "A" else "Andina"
    page = client.get(
        f"/api/v1/customers?q={other_name}", headers=tenants[me]["customer_user_headers"]
    ).get_json()
    assert page["total"] == 0 and page["items"] == []


@BOTH
def test_customer_cannot_update_or_disable_other_customer(client, tenants, me, them):
    other = tenants[them]["customer"]
    headers = tenants[me]["headers"]

    r = client.patch(f"/api/v1/customers/{other}", json={"phone": "123"}, headers=headers)
    assert_error(r, 404, "not_found")
    # Own customer can be updated with a scoped customers.update.
    r = client.patch(
        f"/api/v1/customers/{tenants[me]['customer']}", json={"phone": "555-0101"}, headers=headers
    )
    assert r.status_code == 200 and r.get_json()["phone"] == "555-0101"


# ----------------------------------------------------------------------------- users
@BOTH
def test_user_list_is_filtered_by_customer(client, tenants, me, them):
    page = client.get("/api/v1/users", headers=tenants[me]["headers"]).get_json()

    assert {u["email"] for u in page["items"]} == tenants[me]["emails"]
    assert page["total"] == 2
    assert {u["customer_id"] for u in page["items"]} == {tenants[me]["customer"]}
    # Internal users are never visible to an external user.
    assert all(u["user_type"] == "external" for u in page["items"])


@BOTH
def test_user_search_does_not_leak_other_customer(client, tenants, me, them):
    page = client.get("/api/v1/users?q=trace.local", headers=tenants[me]["headers"]).get_json()
    assert {u["email"] for u in page["items"]} <= tenants[me]["emails"]
    page = client.get("/api/v1/users?q=admin", headers=tenants[me]["headers"]).get_json()
    assert page["total"] == 0


@BOTH
def test_user_detail_of_other_customer_is_404(client, tenants, me, them, demo_data):
    headers = tenants[me]["headers"]
    for target in (tenants[them]["user_id"], tenants[them]["admin_id"], demo_data["users"][ADMIN]):
        assert_error(client.get(f"/api/v1/users/{target}", headers=headers), 404, "not_found")
    assert client.get(f"/api/v1/users/{tenants[me]['user_id']}", headers=headers).status_code == 200


@BOTH
def test_user_commands_on_other_customer_are_404(client, tenants, me, them):
    headers = tenants[me]["headers"]
    target = tenants[them]["user_id"]

    for response in (
        client.patch(f"/api/v1/users/{target}", json={"first_name": "X"}, headers=headers),
        client.post(f"/api/v1/users/{target}/disable", headers=headers),
        client.post(f"/api/v1/users/{target}/enable", headers=headers),
    ):
        assert_error(response, 404, "not_found")


@BOTH
def test_foreign_customer_id_in_query_is_403(client, tenants, me, them):
    headers = tenants[me]["headers"]

    r = client.get(f"/api/v1/users?customer_id={tenants[them]['customer']}", headers=headers)
    assert_error(r, 403, "customer_scope_violation")
    r = client.get(f"/api/v1/users?customer_id={tenants[me]['customer']}", headers=headers)
    assert r.status_code == 200 and r.get_json()["total"] == 2


@BOTH
def test_foreign_customer_id_in_body_is_403(client, tenants, me, them):
    headers = tenants[me]["headers"]
    body = {
        "email": f"nuevo.{me.lower()}@cliente.test",
        "password": TEST_PASSWORD,
        "first_name": "Nuevo",
        "last_name": "Usuario",
    }

    r = client.post(
        "/api/v1/users", json={**body, "customer_id": tenants[them]["customer"]}, headers=headers
    )
    assert_error(r, 403, "customer_scope_violation")

    # Omitting customer_id: forced to the caller's own customer (never internal).
    r = client.post("/api/v1/users", json=body, headers=headers)
    assert r.status_code == 201
    assert r.get_json()["customer_id"] == tenants[me]["customer"]
    assert r.get_json()["user_type"] == "external"


@BOTH
def test_external_user_cannot_change_its_customer_id(client, tenants, me, them):
    headers = tenants[me]["headers"]
    own_id = tenants[me]["admin_id"]

    for target in (own_id, tenants[me]["user_id"]):
        r = client.patch(
            f"/api/v1/users/{target}",
            json={"customer_id": tenants[them]["customer"]},
            headers=headers,
        )
        assert_error(r, 422, "validation_error")
        r = client.patch(f"/api/v1/users/{target}", json={"customer_id": None}, headers=headers)
        assert_error(r, 422, "validation_error")

    detail = client.get(f"/api/v1/users/{own_id}", headers=headers).get_json()
    assert detail["customer_id"] == tenants[me]["customer"]


# ----------------------------------------------------------------------------- internal users
def test_internal_global_user_sees_everything(client, auth_headers, demo_data):
    for email in (ADMIN, SUPERVISOR, AUDITOR):
        headers = auth_headers(email)
        customers = client.get("/api/v1/customers", headers=headers).get_json()
        assert {c["id"] for c in customers["items"]} == {
            str(demo_data["andina"]),
            str(demo_data["plata"]),
        }
        users = client.get("/api/v1/users", headers=headers).get_json()
        assert users["total"] == 6
        for cid in (demo_data["andina"], demo_data["plata"]):
            assert client.get(f"/api/v1/customers/{cid}", headers=headers).status_code == 200


def test_internal_global_user_can_filter_any_customer(client, auth_headers, demo_data):
    headers = auth_headers(SUPERVISOR)

    page = client.get(f"/api/v1/users?customer_id={demo_data['plata']}", headers=headers).get_json()

    assert [u["email"] for u in page["items"]] == [PLATA_USER]
    assert page["items"][0]["customer_name"] == "Comercial del Plata S.R.L."


def test_internal_scoped_user_sees_only_its_customer(client, auth_headers, demo_data):
    headers = auth_headers(OPERATOR)  # WAREHOUSE_OPERATOR scoped to Andina

    page = client.get("/api/v1/customers", headers=headers).get_json()
    assert [c["id"] for c in page["items"]] == [str(demo_data["andina"])]
    assert_error(
        client.get(f"/api/v1/customers/{demo_data['plata']}", headers=headers), 404, "not_found"
    )


def test_internal_scoped_user_manager(client, make_user, demo_data):
    """Internal user with users.read/users.create only for Andina."""
    _, headers = make_user(
        "rrhh.andina@trace.local",
        ["users.read", "users.create", "customers.read"],
        role_scope=demo_data["andina"],
    )

    page = client.get("/api/v1/users", headers=headers).get_json()
    assert {u["email"] for u in page["items"]} == {ANDINA_USER}
    assert_error(
        client.get(f"/api/v1/users/{demo_data['users'][PLATA_USER]}", headers=headers),
        404,
        "not_found",
    )
    assert_error(
        client.get(f"/api/v1/users/{demo_data['users'][ADMIN]}", headers=headers), 404, "not_found"
    )
    assert_error(
        client.get(f"/api/v1/users?customer_id={demo_data['plata']}", headers=headers),
        403,
        "customer_scope_violation",
    )

    body = {"password": TEST_PASSWORD, "first_name": "A", "last_name": "B"}
    r = client.post(
        "/api/v1/users",
        json={**body, "email": "a1@andina.test", "customer_id": str(demo_data["plata"])},
        headers=headers,
    )
    assert_error(r, 403, "customer_scope_violation")
    # A scoped manager cannot create internal users.
    r = client.post("/api/v1/users", json={**body, "email": "a2@andina.test"}, headers=headers)
    assert_error(r, 403, "customer_scope_violation")
    r = client.post(
        "/api/v1/users",
        json={**body, "email": "a3@andina.test", "customer_id": str(demo_data["andina"])},
        headers=headers,
    )
    assert r.status_code == 201


def test_external_user_cannot_create_customers(client, tenants):
    for side in ("A", "B"):
        r = client.post(
            "/api/v1/customers",
            json={"business_name": "Otro", "tax_identifier": "30-99"},
            headers=tenants[side]["headers"],
        )
        assert_error(r, 403, "forbidden")


def test_external_user_cannot_disable_its_own_customer(client, make_user, demo_data):
    _, headers = make_user(
        "baja.andina@trace.local",
        ["customers.read", "customers.disable"],
        customer_id=demo_data["andina"],
    )
    r = client.post(f"/api/v1/customers/{demo_data['andina']}/disable", headers=headers)
    assert_error(r, 409, "cannot_disable_own_customer")
    r = client.post(f"/api/v1/customers/{demo_data['plata']}/disable", headers=headers)
    assert_error(r, 404, "not_found")
