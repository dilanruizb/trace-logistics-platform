"""/customers: listing, detail, creation, update, disable/enable (no physical deletion)."""

from __future__ import annotations

import uuid

import pytest

from tests.helpers import (
    ADMIN,
    ANDINA_USER,
    SUPERVISOR,
    assert_error,
    assign_role,
    create_role,
    mongo_events,
)

pytestmark = pytest.mark.usefixtures("demo_data")

CUSTOMER_KEYS = {
    "id",
    "business_name",
    "tax_identifier",
    "email",
    "phone",
    "address",
    "is_active",
    "created_at",
    "updated_at",
    # Etapa 3
    "trade_name",
    "city",
    "province",
    "country_code",
    "notes",
    "created_by",
    "updated_by",
}


def test_list_customers_shape_search_and_pagination(client, admin_headers):
    page = client.get("/api/v1/customers", headers=admin_headers).get_json()
    assert (
        page["total"] == 2 and page["page"] == 1 and page["page_size"] == 20 and page["pages"] == 1
    )
    assert all(set(c) == CUSTOMER_KEYS for c in page["items"])
    assert [c["business_name"] for c in page["items"]] == [
        "Comercial del Plata S.R.L.",
        "Distribuidora Andina S.A.",
    ]

    page = client.get("/api/v1/customers?q=plata", headers=admin_headers).get_json()
    assert [c["business_name"] for c in page["items"]] == ["Comercial del Plata S.R.L."]
    page = client.get("/api/v1/customers?q=71000001", headers=admin_headers).get_json()
    assert [c["business_name"] for c in page["items"]] == ["Distribuidora Andina S.A."]
    page = client.get("/api/v1/customers?page_size=1&page=2", headers=admin_headers).get_json()
    assert page["pages"] == 2 and len(page["items"]) == 1


@pytest.mark.parametrize("query", ["page_size=101", "page=0", "foo=1", "customer_id=x"])
def test_list_customers_invalid_query(client, admin_headers, query):
    assert_error(
        client.get(f"/api/v1/customers?{query}", headers=admin_headers), 422, "validation_error"
    )


def test_create_customer_and_duplicate_tax(client, admin_headers):
    data = {"business_name": " Nuevo SA ", "tax_identifier": "30-1", "email": "", "phone": "  "}

    response = client.post("/api/v1/customers", json=data, headers=admin_headers)
    assert response.status_code == 201
    created = response.get_json()
    assert created["business_name"] == "Nuevo SA"
    assert created["email"] is None and created["phone"] is None
    assert created["is_active"] is True
    event = mongo_events("customer.created")[0]
    assert event["customer_id"] == created["id"]

    response = client.post("/api/v1/customers", json=data, headers=admin_headers)
    assert_error(response, 409, "tax_identifier_already_exists")


@pytest.mark.parametrize(
    "data",
    [
        {"business_name": "X"},
        {"tax_identifier": "1"},
        {"business_name": "", "tax_identifier": "1"},
        {"business_name": "X", "tax_identifier": "30;DROP"},
        {"business_name": "X", "tax_identifier": "1", "email": "no-email"},
        {"business_name": "X", "tax_identifier": "1", "is_active": False},
        {"business_name": "X" * 201, "tax_identifier": "1"},
    ],
)
def test_create_customer_validation(client, admin_headers, data):
    assert_error(
        client.post("/api/v1/customers", json=data, headers=admin_headers), 422, "validation_error"
    )


def test_create_customer_requires_global_scope(client, make_user, demo_data):
    _, headers = make_user(
        "altas.andina@trace.local",
        ["customers.create", "customers.read"],
        role_scope=demo_data["andina"],
    )
    r = client.post(
        "/api/v1/customers", json={"business_name": "X", "tax_identifier": "1"}, headers=headers
    )
    assert_error(r, 403, "forbidden")


def test_get_customer(client, admin_headers, demo_data):
    r = client.get(f"/api/v1/customers/{demo_data['andina']}", headers=admin_headers)
    assert r.status_code == 200 and r.get_json()["tax_identifier"] == "30-71000001-1"
    assert_error(
        client.get(f"/api/v1/customers/{uuid.uuid4()}", headers=admin_headers), 404, "not_found"
    )


def test_update_customer(client, admin_headers, demo_data):
    path = f"/api/v1/customers/{demo_data['andina']}"

    r = client.patch(
        path,
        json={"business_name": "Andina SA", "email": "info@andina.test"},
        headers=admin_headers,
    )
    assert r.status_code == 200
    assert (
        r.get_json()["business_name"] == "Andina SA" and r.get_json()["email"] == "info@andina.test"
    )
    assert mongo_events("customer.updated")
    # tax_identifier is the customer's identity: not editable.
    assert_error(
        client.patch(path, json={"tax_identifier": "9"}, headers=admin_headers),
        422,
        "validation_error",
    )
    assert_error(
        client.patch(path, json={"is_active": False}, headers=admin_headers),
        422,
        "validation_error",
    )


def test_disable_customer_blocks_its_users_and_enable_restores(
    client, auth_headers, admin_headers, login, demo_data
):
    andina_token = auth_headers(ANDINA_USER)
    path = f"/api/v1/customers/{demo_data['andina']}"

    r = client.post(f"{path}/disable", headers=admin_headers)
    assert r.status_code == 200 and r.get_json()["is_active"] is False
    assert_error(client.get("/api/v1/auth/me", headers=andina_token), 401, "token_revoked")
    assert login(ANDINA_USER).status_code == 401
    # Still listed (no physical deletion) and filterable.
    page = client.get("/api/v1/customers?is_active=false", headers=admin_headers).get_json()
    assert [c["id"] for c in page["items"]] == [str(demo_data["andina"])]
    assert mongo_events("customer.disabled")[0]["payload"]["revoked_sessions"] == 1

    r = client.post(f"{path}/enable", headers=admin_headers)
    assert r.status_code == 200 and r.get_json()["is_active"] is True
    assert login(ANDINA_USER).status_code == 200


def test_disable_customer_does_not_affect_internal_users(
    client, auth_headers, admin_headers, demo_data
):
    supervisor = auth_headers(SUPERVISOR)
    client.post(f"/api/v1/customers/{demo_data['andina']}/disable", headers=admin_headers)

    assert client.get("/api/v1/auth/me", headers=supervisor).status_code == 200
    assert client.get("/api/v1/auth/me", headers=auth_headers(ADMIN)).status_code == 200


def test_scoped_internal_update_outside_scope(client, admin_headers, make_user, demo_data):
    """customers.read global + customers.update only for Andina: Plata is visible but read-only."""
    user_id, headers = make_user("editor@trace.local", ["customers.read"])
    role_id = create_role(client, admin_headers, "CUSTOMER_EDITOR", ["customers.update"])
    assign_role(client, admin_headers, user_id, role_id, demo_data["andina"])

    r = client.patch(
        f"/api/v1/customers/{demo_data['andina']}", json={"phone": "1"}, headers=headers
    )
    assert r.status_code == 200
    r = client.patch(
        f"/api/v1/customers/{demo_data['plata']}", json={"phone": "1"}, headers=headers
    )
    assert_error(r, 403, "customer_scope_violation")
