"""Permission checks on every endpoint, role-scoped access, role assignment and escalation."""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import (
    ADMIN,
    ANDINA_USER,
    AUDITOR,
    OPERATOR,
    PLATA_USER,
    SUPERVISOR,
    assert_error,
    assign_role,
    create_role,
    role_ids,
)

pytestmark = pytest.mark.usefixtures("demo_data")

ANY_UUID = "00000000-0000-4000-8000-000000000001"

# (method, path, json) for every protected endpoint.
PROTECTED = [
    ("get", "/api/v1/auth/me", None),
    ("post", "/api/v1/auth/logout-all", None),
    ("get", "/api/v1/users", None),
    ("post", "/api/v1/users", {}),
    ("get", f"/api/v1/users/{ANY_UUID}", None),
    ("patch", f"/api/v1/users/{ANY_UUID}", {}),
    ("post", f"/api/v1/users/{ANY_UUID}/disable", None),
    ("post", f"/api/v1/users/{ANY_UUID}/enable", None),
    ("post", f"/api/v1/users/{ANY_UUID}/roles", {}),
    ("delete", f"/api/v1/users/{ANY_UUID}/roles/1", None),
    ("get", "/api/v1/roles", None),
    ("post", "/api/v1/roles", {}),
    ("put", "/api/v1/roles/1/permissions", {}),
    ("get", "/api/v1/permissions", None),
    ("get", "/api/v1/customers", None),
    ("post", "/api/v1/customers", {}),
    ("get", f"/api/v1/customers/{ANY_UUID}", None),
    ("patch", f"/api/v1/customers/{ANY_UUID}", {}),
    ("post", f"/api/v1/customers/{ANY_UUID}/disable", None),
    ("post", f"/api/v1/customers/{ANY_UUID}/enable", None),
]

# (method, path, json, permission) for permission-guarded endpoints.
GUARDED = [
    ("get", "/api/v1/users", None, "users.read"),
    ("post", "/api/v1/users", {}, "users.create"),
    ("get", f"/api/v1/users/{ANY_UUID}", None, "users.read"),
    ("patch", f"/api/v1/users/{ANY_UUID}", {}, "users.update"),
    ("post", f"/api/v1/users/{ANY_UUID}/disable", None, "users.disable"),
    ("post", f"/api/v1/users/{ANY_UUID}/enable", None, "users.disable"),
    ("post", f"/api/v1/users/{ANY_UUID}/roles", {}, "roles.assign"),
    ("delete", f"/api/v1/users/{ANY_UUID}/roles/1", None, "roles.assign"),
    ("get", "/api/v1/roles", None, "roles.read"),
    ("post", "/api/v1/roles", {}, "roles.manage"),
    ("put", "/api/v1/roles/1/permissions", {}, "roles.manage"),
    ("get", "/api/v1/permissions", None, "roles.read"),
    ("get", "/api/v1/customers", None, "customers.read"),
    ("post", "/api/v1/customers", {}, "customers.create"),
    ("get", f"/api/v1/customers/{ANY_UUID}", None, "customers.read"),
    ("patch", f"/api/v1/customers/{ANY_UUID}", {}, "customers.update"),
    ("post", f"/api/v1/customers/{ANY_UUID}/disable", None, "customers.disable"),
    ("post", f"/api/v1/customers/{ANY_UUID}/enable", None, "customers.disable"),
]


def _call(client, method, path, body, headers=None):
    kwargs = {"headers": headers or {}}
    if body is not None:
        kwargs["json"] = body
    return getattr(client, method)(path, **kwargs)


# ----------------------------------------------------------------------------- 401
@pytest.mark.parametrize(("method", "path", "body"), PROTECTED)
def test_protected_endpoints_require_authentication(client, method, path, body):
    response = _call(client, method, path, body)
    assert_error(response, 401, "authorization_required")


def test_authentication_is_checked_before_validation(client):
    """An anonymous caller learns nothing from input validation errors."""
    response = client.post("/api/v1/users", json={"email": "no"})
    assert response.status_code == 401


# ----------------------------------------------------------------------------- 403
@pytest.mark.parametrize(("method", "path", "body", "permission"), GUARDED)
def test_user_without_permission_gets_403(client, make_user, method, path, body, permission):
    """A user with an empty role (no permissions) is forbidden everywhere."""
    _, headers = make_user("sinpermisos@trace.local", [])

    response = _call(client, method, path, body, headers)

    error = assert_error(response, 403, "forbidden")
    assert error["details"]["required_permissions"] == [permission]


def test_user_without_any_role_can_still_read_me(client, make_user):
    _, headers = make_user("sinrol@trace.local")

    response = client.get("/api/v1/auth/me", headers=headers)

    assert response.status_code == 200
    assert response.get_json()["roles"] == []
    assert response.get_json()["permissions"] == []
    assert client.get("/api/v1/customers", headers=headers).status_code == 403


def test_user_with_permission_gets_200(client, auth_headers):
    headers = auth_headers(SUPERVISOR)  # SUPERVISOR has users.read and customers.read
    assert client.get("/api/v1/users", headers=headers).status_code == 200
    assert client.get("/api/v1/customers", headers=headers).status_code == 200
    # ... but not roles.read
    error = assert_error(client.get("/api/v1/roles", headers=headers), 403, "forbidden")
    assert error["details"]["required_permissions"] == ["roles.read"]


def test_picker_role_cannot_manage_users(client, make_user):
    """Wrong role: PICKER (catalogue/inventory reads, orders.read, picking) has no access to
    /users etc."""
    _, headers = make_user("picker@trace.local", role="PICKER")

    me = client.get("/api/v1/auth/me", headers=headers).get_json()
    assert me["permissions"] == [
        "inventory.read",
        "notifications.read",
        "orders.read",
        "picking.execute",
        "picking.read",
        "products.read",
        "traceability.read",
        "warehouses.read",
    ]
    for path in ("/api/v1/users", "/api/v1/customers", "/api/v1/roles"):
        assert_error(client.get(path, headers=headers), 403, "forbidden")
    body = {"email": "x@x.test", "password": "Clave-segura-1", "first_name": "a", "last_name": "b"}
    assert_error(client.post("/api/v1/users", json=body, headers=headers), 403, "forbidden")


def test_customer_user_cannot_read_users(client, auth_headers):
    error = assert_error(
        client.get("/api/v1/users", headers=auth_headers(PLATA_USER)), 403, "forbidden"
    )
    assert error["details"]["required_permissions"] == ["users.read"]


def test_auditor_is_read_only(client, auth_headers, demo_data):
    headers = auth_headers(AUDITOR)

    assert client.get("/api/v1/users", headers=headers).status_code == 200
    assert client.get("/api/v1/roles", headers=headers).status_code == 200
    assert client.get("/api/v1/permissions", headers=headers).status_code == 200
    uid = demo_data["users"][SUPERVISOR]
    assert_error(client.post(f"/api/v1/users/{uid}/disable", headers=headers), 403, "forbidden")
    assert_error(
        client.patch(f"/api/v1/users/{uid}", json={"first_name": "X"}, headers=headers),
        403,
        "forbidden",
    )
    assert_error(
        client.post(
            "/api/v1/customers", json={"business_name": "X", "tax_identifier": "1"}, headers=headers
        ),
        403,
        "forbidden",
    )


def test_inactive_user_is_rejected_with_401(client, auth_headers, admin_headers, demo_data):
    headers = auth_headers(SUPERVISOR)
    uid = demo_data["users"][SUPERVISOR]
    assert client.post(f"/api/v1/users/{uid}/disable", headers=admin_headers).status_code == 200

    for path in ("/api/v1/users", "/api/v1/customers", "/api/v1/auth/me"):
        assert_error(client.get(path, headers=headers), 401, "token_revoked")


# ----------------------------------------------------------------------------- scoped roles
def test_scoped_internal_role_only_covers_its_customer(client, auth_headers, demo_data):
    headers = auth_headers(OPERATOR)  # WAREHOUSE_OPERATOR only for Andina

    me = client.get("/api/v1/auth/me", headers=headers).get_json()
    assert [(r["name"], r["customer_id"]) for r in me["roles"]] == [
        ("WAREHOUSE_OPERATOR", str(demo_data["andina"]))
    ]
    page = client.get("/api/v1/customers", headers=headers).get_json()
    assert [c["id"] for c in page["items"]] == [str(demo_data["andina"])]
    assert page["total"] == 1
    assert (
        client.get(f"/api/v1/customers/{demo_data['andina']}", headers=headers).status_code == 200
    )
    assert_error(
        client.get(f"/api/v1/customers/{demo_data['plata']}", headers=headers), 404, "not_found"
    )


# ----------------------------------------------------------------------------- roles & grants
def test_new_role_permissions_apply_immediately(client, admin_headers, make_user):
    """New role + assignment applies without re-login; removing the assignment revokes it."""
    user_id, headers = make_user("nuevo.rol@trace.local", role="PICKER")
    assert client.get("/api/v1/customers", headers=headers).status_code == 403

    role_id = create_role(client, admin_headers, "CUSTOMER_VIEWER", ["customers.read"])
    roles = client.get("/api/v1/roles", headers=admin_headers).get_json()
    created = next(r for r in roles if r["id"] == role_id)
    assert created["permissions"] == ["customers.read"]
    assert created["is_system_role"] is False and created["is_active"] is True

    assignment = assign_role(client, admin_headers, user_id, role_id)
    assert assignment["role_name"] == "CUSTOMER_VIEWER" and assignment["customer_id"] is None

    assert client.get("/api/v1/customers", headers=headers).status_code == 200
    me = client.get("/api/v1/auth/me", headers=headers).get_json()
    assert "customers.read" in me["permissions"]

    r = client.delete(
        f"/api/v1/users/{user_id}/roles/{assignment['assignment_id']}", headers=admin_headers
    )
    assert r.status_code == 204
    assert client.get("/api/v1/customers", headers=headers).status_code == 403


def test_editing_role_permissions_applies_to_holders(client, admin_headers, make_user):
    _, headers = make_user("picker2@trace.local", role="PICKER")
    picker_id = role_ids(client, admin_headers)["PICKER"]

    r = client.put(
        f"/api/v1/roles/{picker_id}/permissions",
        json={"permission_codes": ["products.read", "inventory.read", "customers.read"]},
        headers=admin_headers,
    )
    assert r.status_code == 200
    assert r.get_json()["permissions"] == ["customers.read", "inventory.read", "products.read"]

    assert client.get("/api/v1/customers", headers=headers).status_code == 200


def test_inactive_role_grants_nothing(app, client, make_user):
    _, headers = make_user("inactivo.rol@trace.local", ["customers.read"])
    assert client.get("/api/v1/customers", headers=headers).status_code == 200
    with app.app_context():
        db.session.execute(sa.text("UPDATE roles SET is_active = false WHERE name = 'QA_ROLE_1'"))
        db.session.commit()
        db.session.remove()

    assert client.get("/api/v1/customers", headers=headers).status_code == 403


def test_assigning_inactive_role_is_rejected(app, client, admin_headers, demo_data):
    role_id = create_role(client, admin_headers, "TEMP_ROLE", ["products.read"])
    with app.app_context():
        db.session.execute(
            sa.text("UPDATE roles SET is_active = false WHERE id = :id"), {"id": role_id}
        )
        db.session.commit()
        db.session.remove()

    response = client.post(
        f"/api/v1/users/{demo_data['users'][SUPERVISOR]}/roles",
        json={"role_id": role_id},
        headers=admin_headers,
    )
    assert_error(response, 409, "role_inactive")


def test_duplicate_assignment_conflict(client, admin_headers, demo_data):
    uid = demo_data["users"][SUPERVISOR]
    picker = role_ids(client, admin_headers)["PICKER"]
    assign_role(client, admin_headers, uid, picker)

    response = client.post(
        f"/api/v1/users/{uid}/roles", json={"role_id": picker}, headers=admin_headers
    )
    assert_error(response, 409, "role_already_assigned")
    # Same role scoped to a customer is a different assignment.
    assign_role(client, admin_headers, uid, picker, demo_data["andina"])
    response = client.post(
        f"/api/v1/users/{uid}/roles",
        json={"role_id": picker, "customer_id": str(demo_data["andina"])},
        headers=admin_headers,
    )
    assert_error(response, 409, "role_already_assigned")


def test_assignment_input_validation(client, admin_headers, demo_data):
    uid = demo_data["users"][SUPERVISOR]
    for body in ({}, {"role_id": "1"}, {"role_id": 0}, {"role_id": 1, "x": 1}):
        assert_error(
            client.post(f"/api/v1/users/{uid}/roles", json=body, headers=admin_headers),
            422,
            "validation_error",
        )
    assert_error(
        client.post(f"/api/v1/users/{uid}/roles", json={"role_id": 99999}, headers=admin_headers),
        422,
        "validation_error",
    )
    assert_error(
        client.post(
            f"/api/v1/users/{uuid.uuid4()}/roles", json={"role_id": 1}, headers=admin_headers
        ),
        404,
        "not_found",
    )


# ----------------------------------------------------------------------------- escalation
def test_self_assignment_is_rejected(client, admin_headers, demo_data):
    admin_id = demo_data["users"][ADMIN]
    auditor_role = role_ids(client, admin_headers)["AUDITOR"]

    response = client.post(
        f"/api/v1/users/{admin_id}/roles", json={"role_id": auditor_role}, headers=admin_headers
    )

    assert_error(response, 403, "self_assignment_forbidden")


def test_self_unassignment_is_rejected(app, client, admin_headers, demo_data):
    admin_id = demo_data["users"][ADMIN]
    with app.app_context():
        assignment_id = db.session.scalar(
            sa.text("SELECT id FROM user_roles WHERE user_id = :u"), {"u": admin_id}
        )
        db.session.remove()

    response = client.delete(
        f"/api/v1/users/{admin_id}/roles/{assignment_id}", headers=admin_headers
    )
    assert_error(response, 403, "self_assignment_forbidden")


def _logistics_admin(client, admin_headers, make_user):
    """A LOGISTICS_ADMIN (everything but roles.manage)."""
    return make_user("logadmin@trace.local", role="LOGISTICS_ADMIN")


def test_cannot_grant_role_with_permissions_the_actor_lacks(
    client, admin_headers, make_user, demo_data
):
    _, headers = _logistics_admin(client, admin_headers, make_user)
    roles = role_ids(client, admin_headers)

    response = client.post(
        f"/api/v1/users/{demo_data['users'][AUDITOR]}/roles",
        json={"role_id": roles["SUPER_ADMIN"]},
        headers=headers,
    )

    error = assert_error(response, 403, "privilege_escalation")
    # LOGISTICS_ADMIN lacks roles.manage and (Etapa 9) audit.verify (SUPER_ADMIN/AUDITOR only).
    assert error["details"]["missing_permissions"] == ["audit.verify", "roles.manage"]
    # A role fully covered by the actor's permissions is fine.
    response = client.post(
        f"/api/v1/users/{demo_data['users'][AUDITOR]}/roles",
        json={"role_id": roles["PICKER"]},
        headers=headers,
    )
    assert response.status_code == 201


def test_cannot_act_on_a_more_privileged_user(client, admin_headers, make_user, demo_data):
    _, headers = _logistics_admin(client, admin_headers, make_user)
    admin_id = demo_data["users"][ADMIN]

    for response in (
        client.post(f"/api/v1/users/{admin_id}/disable", headers=headers),
        client.patch(f"/api/v1/users/{admin_id}", json={"first_name": "X"}, headers=headers),
    ):
        error = assert_error(response, 403, "privilege_escalation")
        assert "roles.manage" in error["details"]["missing_permissions"]


def test_cannot_remove_role_the_actor_could_not_grant(
    app, client, admin_headers, make_user, demo_data
):
    target_id, _ = make_user("otro.admin@trace.local", role="SUPER_ADMIN")
    _, headers = _logistics_admin(client, admin_headers, make_user)
    with app.app_context():
        assignment_id = db.session.scalar(
            sa.text("SELECT id FROM user_roles WHERE user_id = :u"), {"u": target_id}
        )
        db.session.remove()

    response = client.delete(f"/api/v1/users/{target_id}/roles/{assignment_id}", headers=headers)
    assert_error(response, 403, "privilege_escalation")


def test_scoped_assigner_only_reaches_its_customer(client, admin_headers, make_user, demo_data):
    """roles.assign held only for Andina: Andina users yes; Plata and internal users are hidden."""
    picker = role_ids(client, admin_headers)["PICKER"]
    _, headers = make_user(
        "asignador.andina@trace.local",
        # PICKER's permissions must be held by the assigner (no privilege escalation).
        [
            "roles.assign",
            "users.read",
            "products.read",
            "inventory.read",
            "warehouses.read",
            "orders.read",
            "picking.read",
            "picking.execute",
            "traceability.read",
            "notifications.read",
        ],
        role_scope=demo_data["andina"],
    )

    ok = client.post(
        f"/api/v1/users/{demo_data['users'][ANDINA_USER]}/roles",
        json={"role_id": picker},
        headers=headers,
    )
    assert ok.status_code == 201 and ok.get_json()["customer_id"] == str(demo_data["andina"])
    for email in (PLATA_USER, SUPERVISOR):
        response = client.post(
            f"/api/v1/users/{demo_data['users'][email]}/roles",
            json={"role_id": picker},
            headers=headers,
        )
        assert_error(response, 404, "not_found")


def test_role_management_requires_global_internal_scope(client, make_user, demo_data):
    """An external user holding roles.manage (clipped to its customer) cannot manage roles."""
    _, headers = make_user(
        "roles.externo@trace.local",
        ["roles.read", "roles.manage"],
        customer_id=demo_data["andina"],
    )
    me = client.get("/api/v1/auth/me", headers=headers).get_json()
    assert "roles.manage" in me["permissions"]

    response = client.post(
        "/api/v1/roles", json={"name": "HACK", "permission_codes": []}, headers=headers
    )
    assert_error(response, 403, "forbidden")


def test_cannot_create_role_with_permissions_the_actor_lacks(app, client, admin_headers, make_user):
    _, headers = make_user("gestor.roles@trace.local", ["roles.read", "roles.manage"])

    response = client.post(
        "/api/v1/roles",
        json={"name": "SUPERPODER", "permission_codes": ["users.create"]},
        headers=headers,
    )
    error = assert_error(response, 403, "privilege_escalation")
    assert error["details"]["missing_permissions"] == ["users.create"]

    ok = client.post(
        "/api/v1/roles",
        json={"name": "LECTOR_ROLES", "permission_codes": ["roles.read"]},
        headers=headers,
    )
    assert ok.status_code == 201
    response = client.put(
        f"/api/v1/roles/{ok.get_json()['id']}/permissions",
        json={"permission_codes": ["roles.read", "audit.read"]},
        headers=headers,
    )
    assert_error(response, 403, "privilege_escalation")


def test_external_user_cannot_get_role_outside_its_customer(client, admin_headers, demo_data):
    picker = role_ids(client, admin_headers)["PICKER"]
    response = client.post(
        f"/api/v1/users/{demo_data['users'][ANDINA_USER]}/roles",
        json={"role_id": picker, "customer_id": str(demo_data["plata"])},
        headers=admin_headers,
    )
    error = assert_error(response, 422, "validation_error")
    assert "customer_id" in error["details"]["errors"]["json"]

    # Without customer_id the scope is forced to the user's customer.
    assignment = assign_role(client, admin_headers, demo_data["users"][ANDINA_USER], picker)
    assert assignment["customer_id"] == str(demo_data["andina"])


def test_global_role_for_external_user_is_clipped_to_own_customer(client, make_user, demo_data):
    """Even if a (custom) role would be global, an external user only sees its own customer."""
    _, headers = make_user(
        "visor.plata@trace.local", ["customers.read"], customer_id=demo_data["plata"]
    )

    page = client.get("/api/v1/customers", headers=headers).get_json()
    assert [c["id"] for c in page["items"]] == [str(demo_data["plata"])]


def test_role_assignment_is_audited(client, admin_headers, demo_data):
    from tests.helpers import mongo_events

    picker = role_ids(client, admin_headers)["PICKER"]
    assign_role(client, admin_headers, demo_data["users"][SUPERVISOR], picker)

    event = mongo_events("user.role_assigned")[0]
    assert event["actor_user_id"] == str(demo_data["users"][ADMIN])
    assert event["payload"]["role_name"] == "PICKER"
