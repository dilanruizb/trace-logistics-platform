"""Etapa 8 — incident types: seed data, CRUD, duplicates, system / in-use, disabled types."""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import assert_error, mongo_events
from tests.incidents_helpers import API, create, new_incident, ok

pytestmark = pytest.mark.usefixtures("demo_data")

SYSTEM_CODES = {
    "SHORTAGE",
    "OVERAGE",
    "DAMAGED_GOODS",
    "INVENTORY_DIFFERENCE",
    "PICKING_ERROR",
    "DISPATCH_ERROR",
    "FAILED_DELIVERY",
    "DELAY",
    "LOSS",
    "DOCUMENT_ISSUE",
    "TRANSPORT_ISSUE",
}


def _new_type(client, headers, code="TIPO_QA", **extra):
    return client.post(
        f"{API}/incident-types", json={"code": code, "name": "Tipo QA", **extra}, headers=headers
    )


def test_seeded_system_types(client, inc):
    items = ok(client.get(f"{API}/incident-types", headers=inc["admin"]))["items"]
    by_code = {t["code"]: t for t in items}

    assert set(by_code) == SYSTEM_CODES
    assert all(t["is_system"] and t["is_active"] for t in items)
    assert {c for c, t in by_code.items() if t["requires_closure_approval"]} == {"LOSS"}
    assert by_code["LOSS"]["default_priority"] == "CRITICAL"
    assert by_code["SHORTAGE"]["default_priority"] == "HIGH"
    assert by_code["DOCUMENT_ISSUE"]["default_priority"] == "LOW"
    assert set(by_code["SHORTAGE"]) >= {
        "id",
        "code",
        "name",
        "description",
        "default_priority",
        "requires_closure_approval",
        "is_system",
        "is_active",
    }


def test_create_type(client, inc):
    r = _new_type(
        client,
        inc["admin"],
        description="Tipo propio",
        default_priority="HIGH",
        requires_closure_approval=True,
    )

    assert r.status_code == 201, r.get_json()
    created = r.get_json()
    assert created["code"] == "TIPO_QA" and created["is_system"] is False
    assert created["is_active"] is True and created["default_priority"] == "HIGH"
    assert created["requires_closure_approval"] is True
    listed = ok(client.get(f"{API}/incident-types", headers=inc["admin"]))["items"]
    assert len(listed) == 12
    assert mongo_events("incident_type_created")[0]["payload"]["code"] == "TIPO_QA"


def test_create_type_defaults(client, inc):
    created = ok(_new_type(client, inc["admin"]), 201)

    assert created["default_priority"] == "NORMAL"
    assert created["requires_closure_approval"] is False


def test_duplicate_code_is_rejected(client, inc, itypes):
    ok(_new_type(client, inc["admin"]), 201)

    assert_error(_new_type(client, inc["admin"]), 409, "incident_type_code_already_exists")
    assert_error(
        _new_type(client, inc["admin"], code="LOSS"), 409, "incident_type_code_already_exists"
    )
    assert len(ok(client.get(f"{API}/incident-types", headers=inc["admin"]))["items"]) == 12


@pytest.mark.parametrize(
    "body",
    [
        {"code": "ab", "name": "x"},
        {"code": "lower_case", "name": "x"},
        {"code": "1ABC", "name": "x"},
        {"code": "A" * 41, "name": "x"},
        {"code": "CON ESPACIO", "name": "x"},
        {"code": "OK_CODE"},
        {"code": "OK_CODE", "name": "   "},
        {"code": "OK_CODE", "name": "x" * 121},
        {"code": "OK_CODE", "name": "x", "default_priority": "URGENT"},
        {"code": "OK_CODE", "name": "x", "is_system": True},
        {"code": "OK_CODE", "name": "x", "unknown": 1},
        {"code": "OK_CODE", "name": "x", "description": "d" * 501},
    ],
)
def test_create_type_validation(client, inc, body):
    assert_error(
        client.post(f"{API}/incident-types", json=body, headers=inc["admin"]),
        422,
        "validation_error",
    )


def test_update_type(client, inc):
    created = ok(_new_type(client, inc["admin"]), 201)

    r = client.patch(
        f"{API}/incident-types/{created['id']}",
        json={
            "name": "Nuevo nombre",
            "description": "Otra",
            "default_priority": "LOW",
            "requires_closure_approval": True,
        },
        headers=inc["admin"],
    )

    updated = ok(r)
    assert updated["name"] == "Nuevo nombre" and updated["default_priority"] == "LOW"
    assert updated["requires_closure_approval"] is True and updated["code"] == "TIPO_QA"
    assert mongo_events("incident_type_updated")


@pytest.mark.parametrize("body", [{}, {"code": "OTRO_CODIGO"}, {"is_system": True}])
def test_update_type_rejects_code_and_system_flag(client, inc, body):
    created = ok(_new_type(client, inc["admin"]), 201)

    assert_error(
        client.patch(f"{API}/incident-types/{created['id']}", json=body, headers=inc["admin"]),
        422,
        "validation_error",
    )


def test_update_system_type_keeps_code_and_flag(client, inc, itypes):
    r = client.patch(
        f"{API}/incident-types/{itypes['DELAY']['id']}",
        json={"name": "Demora (renombrada)"},
        headers=inc["admin"],
    )

    updated = ok(r)
    assert updated["is_system"] is True and updated["code"] == "DELAY"
    assert updated["name"] == "Demora (renombrada)"


def test_unknown_type_is_404(client, inc):
    missing = uuid.uuid4()
    for method, url, body in (
        ("patch", f"/incident-types/{missing}", {"name": "x"}),
        ("post", f"/incident-types/{missing}/disable", None),
        ("post", f"/incident-types/{missing}/enable", None),
    ):
        r = getattr(client, method)(f"{API}{url}", json=body, headers=inc["admin"])
        assert_error(r, 404)


def test_disable_and_enable_type_blocks_new_incidents(client, inc):
    created = ok(_new_type(client, inc["admin"]), 201)
    tid = created["id"]
    ok(create(client, inc["admin"], tid, inc["andina"]), 201)  # active: allowed

    disabled = ok(client.post(f"{API}/incident-types/{tid}/disable", headers=inc["admin"]))
    assert disabled["is_active"] is False
    assert mongo_events("incident_type_disabled")

    # Both internal and customer users are rejected; no new incident is written.
    assert_error(create(client, inc["admin"], tid, inc["andina"]), 409, "incident_type_inactive")
    assert_error(create(client, inc["ca"], tid), 409, "incident_type_inactive")
    items = ok(client.get(f"{API}/incidents", headers=inc["admin"]))["items"]
    assert len(items) == 1
    # Filter by activity.
    active = ok(
        client.get(f"{API}/incident-types?is_active=true", headers=inc["admin"]),
    )["items"]
    assert tid not in {t["id"] for t in active}
    inactive = ok(client.get(f"{API}/incident-types?is_active=false", headers=inc["admin"]))[
        "items"
    ]
    assert [t["id"] for t in inactive] == [tid]

    # An existing incident of the disabled type remains and keeps working.
    assert items[0]["type"]["code"] == "TIPO_QA"
    enabled = ok(client.post(f"{API}/incident-types/{tid}/enable", headers=inc["admin"]))
    assert enabled["is_active"] is True
    ok(create(client, inc["ca"], tid), 201)
    assert mongo_events("incident_type_enabled")


def test_disable_system_type_in_use_is_rejected(client, inc, itypes):
    loss = itypes["LOSS"]
    incident = new_incident(client, inc["admin"], loss["id"], inc["andina"])

    r = client.post(f"{API}/incident-types/{loss['id']}/disable", headers=inc["admin"])

    assert_error(r, 409, "incident_type_in_use")
    types = ok(client.get(f"{API}/incident-types", headers=inc["admin"]))["items"]
    assert next(t for t in types if t["code"] == "LOSS")["is_active"] is True

    # Once the incident is closed the system type can be disabled.
    ok(
        client.post(
            f"{API}/incidents/{incident['id']}/assign",
            json={"assignee_id": inc["sup_id"]},
            headers=inc["admin"],
        )
    )
    ok(
        client.post(
            f"{API}/incidents/{incident['id']}/transition",
            json={"status": "IN_RESOLUTION"},
            headers=inc["admin"],
        )
    )
    ok(
        client.post(
            f"{API}/incidents/{incident['id']}/resolve",
            json={"cause": "c", "corrective_action": "a", "result": "OTHER"},
            headers=inc["admin"],
        )
    )
    ok(client.post(f"{API}/incidents/{incident['id']}/close", json={}, headers=inc["sup"]))
    disabled = ok(client.post(f"{API}/incident-types/{loss['id']}/disable", headers=inc["admin"]))
    assert disabled["is_active"] is False


def test_disable_non_system_type_with_open_incidents_is_allowed(client, inc):
    created = ok(_new_type(client, inc["admin"]), 201)
    new_incident(client, inc["admin"], created["id"], inc["andina"])

    r = client.post(f"{API}/incident-types/{created['id']}/disable", headers=inc["admin"])

    assert ok(r)["is_active"] is False


def test_incident_default_priority_comes_from_type(client, inc):
    created = ok(_new_type(client, inc["admin"], default_priority="CRITICAL"), 201)

    default = new_incident(client, inc["admin"], created["id"], inc["andina"])
    explicit = new_incident(client, inc["admin"], created["id"], inc["andina"], priority="LOW")

    assert default["priority"] == "CRITICAL" and explicit["priority"] == "LOW"


def test_type_permissions(client, inc, itypes):
    tid = itypes["DELAY"]["id"]
    body = {"code": "OTRO_TIPO", "name": "x"}

    # Reading: any incidents.read holder (customers, auditor, supervisor, scoped dispatcher).
    for key in ("ca", "cp", "audit", "sup", "disp"):
        assert client.get(f"{API}/incident-types", headers=inc[key]).status_code == 200, key
    # No incidents.read: operador (403), carrier (403), no token (401).
    assert_error(client.get(f"{API}/incident-types", headers=inc["oper"]), 403)
    assert_error(client.get(f"{API}/incident-types", headers=inc["carrier"]), 403)
    assert_error(client.get(f"{API}/incident-types"), 401)

    # Writing needs incidents.configure (SUPER_ADMIN / LOGISTICS_ADMIN only) and an internal user.
    for key in ("sup", "disp", "audit", "oper", "carrier"):
        assert_error(client.post(f"{API}/incident-types", json=body, headers=inc[key]), 403)
        assert_error(
            client.patch(f"{API}/incident-types/{tid}", json={"name": "x"}, headers=inc[key]), 403
        )
        assert_error(client.post(f"{API}/incident-types/{tid}/disable", headers=inc[key]), 403)
        assert_error(client.post(f"{API}/incident-types/{tid}/enable", headers=inc[key]), 403)
    for key in ("ca", "cp"):
        assert_error(client.post(f"{API}/incident-types", json=body, headers=inc[key]), 403)
        assert_error(client.post(f"{API}/incident-types/{tid}/disable", headers=inc[key]), 403)
    types = ok(client.get(f"{API}/incident-types", headers=inc["admin"]))["items"]
    assert len(types) == 11 and all(t["is_active"] for t in types)


def test_database_protects_incident_types(app, client, inc, itypes):
    """The database never deletes types and never changes ``code`` / ``is_system``."""
    created = ok(_new_type(client, inc["admin"]), 201)
    with app.app_context():
        for sql, constraint in (
            ("DELETE FROM incident_types WHERE code = 'DELAY'", "trg_incident_types_no_delete"),
            (
                "DELETE FROM incident_types WHERE code = 'TIPO_QA'",
                "trg_incident_types_no_delete",
            ),
            (
                "UPDATE incident_types SET code = 'OTRO_X' WHERE code = 'TIPO_QA'",
                "trg_incident_types_code_immutable",
            ),
            (
                "UPDATE incident_types SET is_system = true WHERE code = 'TIPO_QA'",
                "trg_incident_types_system_immutable",
            ),
            (
                "UPDATE incident_types SET is_system = false WHERE code = 'DELAY'",
                "trg_incident_types_system_immutable",
            ),
            (
                "UPDATE incident_types SET default_priority = 'X' WHERE code = 'DELAY'",
                "ck_incident_types_default_priority_valid",
            ),
            (
                "UPDATE incident_types SET name = '  ' WHERE code = 'DELAY'",
                "ck_incident_types_name_not_blank",
            ),
        ):
            with pytest.raises(sa.exc.IntegrityError) as excinfo:
                db.session.execute(sa.text(sql))
            assert excinfo.value.orig.diag.constraint_name == constraint, sql
            db.session.rollback()
        db.session.remove()
    assert created["id"]
