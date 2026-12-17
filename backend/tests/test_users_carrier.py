"""Etapa 6 — users of a carrier (``users.carrier_id``): creation rules, mutual exclusion with
``customer_id``, immutability, role restrictions (only CARRIER), effective permissions, login
and deactivation with the carrier."""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import TEST_PASSWORD, assert_error, assign_role, role_ids
from tests.shipments_helpers import API, carrier_user, make_carrier, ok

pytestmark = pytest.mark.usefixtures("demo_data")

USER_BODY = {
    "email": "chofer@trace.local",
    "password": TEST_PASSWORD,
    "first_name": "Chofer",
    "last_name": "Uno",
}


def _create(client, headers, **extra):
    return client.post(f"{API}/users", json={**USER_BODY, **extra}, headers=headers)


def test_create_carrier_user(client, admin_headers):
    carrier = make_carrier(client, admin_headers, "OCA")
    user = ok(_create(client, admin_headers, carrier_id=carrier["id"]), 201)

    assert user["carrier_id"] == carrier["id"] and user["carrier_name"] == carrier["name"]
    assert user["customer_id"] is None and user["customer_name"] is None
    assert user["user_type"] == "external"  # carrier users are not internal
    assert user["roles"] == []
    detail = ok(client.get(f"{API}/carriers/{carrier['id']}", headers=admin_headers))
    assert detail["users_count"] == 1
    listed = ok(client.get(f"{API}/users", query_string={"page_size": 100}, headers=admin_headers))[
        "items"
    ]
    row = next(u for u in listed if u["email"] == "chofer@trace.local")
    assert row["carrier_id"] == carrier["id"] and row["carrier_name"] == carrier["name"]
    # Regular users keep carrier fields empty.
    assert all(u["carrier_id"] is None for u in listed if u["email"] != "chofer@trace.local")


def test_customer_and_carrier_are_mutually_exclusive(client, admin_headers, demo_data):
    carrier = make_carrier(client, admin_headers, "OCA")
    assert_error(
        _create(
            client, admin_headers, carrier_id=carrier["id"], customer_id=str(demo_data["andina"])
        ),
        422,
        "validation_error",
    )
    assert (
        ok(client.get(f"{API}/users", query_string={"q": "chofer"}, headers=admin_headers))["total"]
        == 0
    )


def test_carrier_must_exist_and_be_active(client, admin_headers):
    assert_error(
        _create(client, admin_headers, carrier_id="00000000-0000-4000-8000-000000000000"),
        422,
        "validation_error",
    )
    assert_error(_create(client, admin_headers, carrier_id="no-uuid"), 422, "validation_error")
    carrier = make_carrier(client, admin_headers, "OCA")
    ok(client.post(f"{API}/carriers/{carrier['id']}/disable", headers=admin_headers))
    assert_error(_create(client, admin_headers, carrier_id=carrier["id"]), 409, "carrier_inactive")


def test_only_global_admins_create_carrier_users(client, admin_headers, make_user, demo_data):
    """A user administrator scoped to one customer cannot create carrier (or internal) users."""
    carrier = make_carrier(client, admin_headers, "OCA")
    andina = demo_data["andina"]
    _, customer_admin = make_user(
        "admin.cliente@trace.local",
        permissions=["users.create", "users.read"],
        customer_id=andina,
        role_scope=andina,
    )
    # Observed: 422 (the service fills the admin's own customer and the database CHECK
    # ``ck_users_scope_exclusive`` rejects it) instead of an explicit 403; nothing is created.
    response = _create(client, customer_admin, carrier_id=carrier["id"])
    assert response.status_code in (403, 422), response.get_json()
    listed = ok(client.get(f"{API}/users", query_string={"q": "chofer"}, headers=admin_headers))
    assert listed["total"] == 0


def test_carrier_id_is_immutable(app, client, admin_headers):
    carrier = make_carrier(client, admin_headers, "OCA")
    other = make_carrier(client, admin_headers, "OTRO")
    user = ok(_create(client, admin_headers, carrier_id=carrier["id"]), 201)
    assert_error(
        client.patch(
            f"{API}/users/{user['id']}", json={"carrier_id": other["id"]}, headers=admin_headers
        ),
        422,
        "validation_error",
    )
    assert_error(
        client.patch(f"{API}/users/{user['id']}", json={"carrier_id": None}, headers=admin_headers),
        422,
        "validation_error",
    )
    # And the database enforces it.
    with app.app_context():
        for sql, params in (
            ("UPDATE users SET carrier_id = :c WHERE id = :u", {"c": other["id"], "u": user["id"]}),
            ("UPDATE users SET carrier_id = NULL WHERE id = :u", {"u": user["id"]}),
        ):
            with pytest.raises(sa.exc.IntegrityError) as excinfo:
                db.session.execute(sa.text(sql), params)
            assert excinfo.value.orig.diag.constraint_name == "trg_users_carrier_immutable"
            db.session.rollback()
        db.session.remove()
    assert (
        ok(client.get(f"{API}/users/{user['id']}", headers=admin_headers))["carrier_id"]
        == carrier["id"]
    )


def test_database_rejects_customer_and_carrier_together(app, client, admin_headers, demo_data):
    carrier = make_carrier(client, admin_headers, "OCA")
    with app.app_context():
        with pytest.raises(sa.exc.IntegrityError) as excinfo:
            db.session.execute(
                sa.text(
                    "INSERT INTO users (id, email, password_hash, first_name, last_name, "
                    "customer_id, carrier_id) "
                    "VALUES (gen_random_uuid(), 'x@trace.local', 'x', 'F', 'L', :c, :k)"
                ),
                {"c": str(demo_data["andina"]), "k": carrier["id"]},
            )
        assert "ck_users_scope_exclusive" in str(excinfo.value)
        db.session.rollback()
        db.session.remove()


# ----------------------------------------------------------------------------- roles
def test_carrier_user_accepts_only_the_carrier_role(client, admin_headers, demo_data):
    carrier = make_carrier(client, admin_headers, "OCA")
    user = ok(_create(client, admin_headers, carrier_id=carrier["id"]), 201)
    roles = role_ids(client, admin_headers)
    for name in ("SUPERVISOR", "DISPATCH_OPERATOR", "CUSTOMER_USER", "AUDITOR", "SUPER_ADMIN"):
        error = assert_error(
            client.post(
                f"{API}/users/{user['id']}/roles",
                json={"role_id": roles[name]},
                headers=admin_headers,
            ),
            422,
            "role_not_allowed_for_carrier_user",
        )
        assert error["details"]
    # A custom role with shipment permissions is not allowed either.
    custom = ok(
        client.post(
            f"{API}/roles",
            json={
                "name": "QA_DESPACHO",
                "description": "x",
                "permission_codes": ["shipments.manage"],
            },
            headers=admin_headers,
        ),
        201,
    )
    assert_error(
        client.post(
            f"{API}/users/{user['id']}/roles", json={"role_id": custom["id"]}, headers=admin_headers
        ),
        422,
        "role_not_allowed_for_carrier_user",
    )
    # CARRIER is global: a customer scope is rejected.
    assert_error(
        client.post(
            f"{API}/users/{user['id']}/roles",
            json={"role_id": roles["CARRIER"], "customer_id": str(demo_data["andina"])},
            headers=admin_headers,
        ),
        422,
        "validation_error",
    )
    assignment = assign_role(client, admin_headers, user["id"], roles["CARRIER"])
    assert assignment["role_name"] == "CARRIER" and assignment["customer_id"] is None
    assert_error(
        client.post(
            f"{API}/users/{user['id']}/roles",
            json={"role_id": roles["CARRIER"]},
            headers=admin_headers,
        ),
        409,
        "role_already_assigned",
    )
    detail = ok(client.get(f"{API}/users/{user['id']}", headers=admin_headers))
    assert [r["role_name"] for r in detail["roles"]] == ["CARRIER"]


# ----------------------------------------------------------------------------- login / state
def test_carrier_user_logs_in_with_carrier_in_the_profile(
    client, admin_headers, auth_headers, login
):
    carrier = make_carrier(client, admin_headers, "OCA")
    carrier_user(client, admin_headers, auth_headers, carrier["id"])
    response = login("transportista@trace.local", TEST_PASSWORD)
    assert response.status_code == 200
    me = response.get_json()["user"]
    assert me["carrier"] == {"id": carrier["id"], "name": carrier["name"]}
    assert me["user_type"] == "external" and me["customer"] is None
    assert sorted(me["permissions"]) == [
        "deliveries.read",
        "deliveries.record",
        "shipments.read",
        "shipments.track",
    ]


def test_disabled_carrier_blocks_its_users(client, admin_headers, auth_headers, login):
    carrier = make_carrier(client, admin_headers, "OCA")
    _, headers = carrier_user(client, admin_headers, auth_headers, carrier["id"])
    assert client.get(f"{API}/shipments", headers=headers).status_code == 200
    ok(client.post(f"{API}/carriers/{carrier['id']}/disable", headers=admin_headers))
    # Existing tokens stop working and a new login is refused (same as an inactive customer).
    assert client.get(f"{API}/shipments", headers=headers).status_code in (401, 403)
    assert login("transportista@trace.local", TEST_PASSWORD).status_code in (401, 403)
    ok(client.post(f"{API}/carriers/{carrier['id']}/enable", headers=admin_headers))
    assert login("transportista@trace.local", TEST_PASSWORD).status_code == 200


def test_carrier_user_cannot_manage_users_or_roles(client, admin_headers, auth_headers):
    carrier = make_carrier(client, admin_headers, "OCA")
    _, headers = carrier_user(client, admin_headers, auth_headers, carrier["id"])
    assert_error(client.get(f"{API}/users", headers=headers), 403)
    assert_error(_create(client, headers, email="otro@trace.local"), 403)
    assert_error(client.get(f"{API}/roles", headers=headers), 403)
    assert_error(client.get(f"{API}/customers", headers=headers), 403)
