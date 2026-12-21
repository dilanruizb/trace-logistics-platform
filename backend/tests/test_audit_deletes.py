"""Etapa 9: physical DELETEs of the audited permission / logistics tables leave an audit row.

``user_roles``, ``role_permissions``, ``roles``, ``carrier_coverage``, ``shipment_packages``,
``shipment_items`` and ``inventory_reservation_allocations`` are audited ``AFTER ... DELETE``
(``operation = DELETE``, ``event_type = '<table>.deleted'``, ``changes = {col: old}``) and the
chain of hashes of the entity stays valid. ``audit_log`` itself stays append-only.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import uuid
from contextlib import contextmanager

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.audit_helpers import audit_count, audit_rows, entity_rows, reset_audit, sql
from tests.helpers import ADMIN, AUDITOR, SUPERVISOR, assign_role, create_role, role_ids
from tests.shipments_helpers import add_package, create_shipment, make_carrier, ok, ship_env

API = "/api/v1"
DELETE_TABLES = (
    "user_roles",
    "role_permissions",
    "roles",
    "carrier_coverage",
    "shipment_packages",
    "shipment_items",
    "inventory_reservation_allocations",
)


@pytest.fixture
def clean_audit(app, demo_data):
    reset_audit(app)
    return demo_data


def _deleted(app, table: str, **params):
    where = "entity_type = :t AND operation = 'DELETE'"
    extra = " AND ".join(f"changes->>'{k}' = :{k}" for k in params)
    return audit_rows(app, f"{where} AND {extra}" if extra else where, t=table, **params)


def _md5_uuid(text: str) -> uuid.UUID:
    return uuid.UUID(hashlib.md5(text.encode(), usedforsecurity=False).hexdigest())


def _assert_delete_row(row: dict, table: str, actor_id, source: str = "API") -> None:
    assert row["operation"] == "DELETE"
    assert row["event_type"] == f"{table}.deleted"
    assert row["entity_type"] == table
    assert row["actor_user_id"] == actor_id and row["actor_type"] == "USER"
    assert row["source"] == source
    assert row["status_to"] is None
    # {col: old}: plain values, never the {"old", "new"} pair of an UPDATE
    assert row["changes"] and "updated_at" not in row["changes"]
    assert not any(
        isinstance(v, dict) and set(v) == {"old", "new"} for v in row["changes"].values()
    )
    assert len(row["row_hash"]) == 64


def _assert_chain_ok(app, client, headers, table: str, entity_id) -> None:
    """Chain of one entity: prev_hash links; API and CLI verification agree."""
    rows = entity_rows(app, table, entity_id)
    assert rows and rows[0]["prev_hash"] is None
    for previous, current in itertools.pairwise(rows):
        assert current["prev_hash"] == previous["row_hash"]
    response = client.get(
        f"{API}/audit/integrity",
        headers=headers,
        query_string={"entity_type": table, "entity_id": str(entity_id)},
    )
    assert response.status_code == 200, response.get_json()
    assert response.get_json() == {"checked": len(rows), "ok": True, "first_broken": None}
    result = app.test_cli_runner().invoke(
        args=["audit", "verify", "--entity-type", table, "--entity-id", str(entity_id)]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {"checked": len(rows), "ok": True, "first_broken": None}


def _assert_global_chain_ok(app, client, headers) -> None:
    response = client.get(f"{API}/audit/integrity", headers=headers)
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body["ok"] is True and body["first_broken"] is None
    assert body["checked"] == audit_count(app)
    result = app.test_cli_runner().invoke(args=["audit", "verify", "--last", "1000000"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["ok"] is True


@contextmanager
def _tx(app, **settings: str):
    with app.app_context(), db.engine.begin() as connection:
        for name, value in settings.items():
            connection.execute(
                sa.text("SELECT set_config(:n, :v, true)"), {"n": f"trace.{name}", "v": value}
            )
        yield connection


# ------------------------------------------------------------------------------- user_roles
def test_revoking_a_role_writes_user_roles_deleted(
    clean_audit, app, client, admin_headers, auth_headers
):
    admin_id = clean_audit["users"][ADMIN]
    user_id = clean_audit["users"][SUPERVISOR]
    auditor_role = role_ids(client, admin_headers)["AUDITOR"]
    assignment = assign_role(client, admin_headers, user_id, auditor_role)
    entity = _md5_uuid(f"user_roles:{assignment['assignment_id']}")
    assert [r["event_type"] for r in entity_rows(app, "user_roles", entity)] == [
        "user_roles.created"
    ]

    response = client.delete(
        f"{API}/users/{user_id}/roles/{assignment['assignment_id']}", headers=admin_headers
    )
    assert response.status_code == 204

    rows = entity_rows(app, "user_roles", entity)
    assert [r["event_type"] for r in rows] == ["user_roles.created", "user_roles.deleted"]
    deleted = rows[-1]
    _assert_delete_row(deleted, "user_roles", admin_id)
    assert deleted["changes"]["role_id"] == auditor_role
    assert deleted["changes"]["user_id"] == str(user_id)
    assert deleted["changes"] == rows[0]["changes"]  # old values == the values it was created with
    _assert_chain_ok(app, client, auth_headers(AUDITOR), "user_roles", entity)


def test_revoking_a_role_with_customer_scope_keeps_the_customer_in_the_row(
    clean_audit, app, client, admin_headers
):
    andina = clean_audit["andina"]
    user_id = clean_audit["users"][SUPERVISOR]
    assignment = assign_role(
        client, admin_headers, user_id, role_ids(client, admin_headers)["AUDITOR"], andina
    )
    assert (
        client.delete(
            f"{API}/users/{user_id}/roles/{assignment['assignment_id']}", headers=admin_headers
        ).status_code
        == 204
    )
    [deleted] = _deleted(app, "user_roles")
    assert deleted["customer_id"] == uuid.UUID(str(andina))
    assert deleted["changes"]["customer_id"] == str(andina)


# ------------------------------------------------------------------------------- role_permissions
def test_removing_permissions_writes_role_permissions_deleted(
    clean_audit, app, client, admin_headers, auth_headers
):
    admin_id = clean_audit["users"][ADMIN]
    role_id = create_role(client, admin_headers, "QA_REVOKE", ["users.read", "products.read"])
    with app.app_context():
        permission_id = db.session.scalar(
            sa.text("SELECT id FROM permissions WHERE code = 'products.read'")
        )
        db.session.remove()
    entity = _md5_uuid(f"role_permissions:{role_id}:{permission_id}")

    response = client.put(
        f"{API}/roles/{role_id}/permissions",
        json={"permission_codes": ["users.read"]},
        headers=admin_headers,
    )
    assert response.status_code == 200

    rows = entity_rows(app, "role_permissions", entity)
    assert [r["event_type"] for r in rows] == [
        "role_permissions.created",
        "role_permissions.deleted",
    ]
    _assert_delete_row(rows[-1], "role_permissions", admin_id)
    assert rows[-1]["changes"]["role_id"] == role_id
    assert rows[-1]["changes"]["permission_id"] == permission_id
    assert len(_deleted(app, "role_permissions")) == 1  # users.read stayed
    _assert_chain_ok(app, client, auth_headers(AUDITOR), "role_permissions", entity)

    # granting it again continues the very same chain: created, deleted, created
    response = client.put(
        f"{API}/roles/{role_id}/permissions",
        json={"permission_codes": ["users.read", "products.read"]},
        headers=admin_headers,
    )
    assert response.status_code == 200
    assert [r["event_type"] for r in entity_rows(app, "role_permissions", entity)] == [
        "role_permissions.created",
        "role_permissions.deleted",
        "role_permissions.created",
    ]
    _assert_chain_ok(app, client, auth_headers(AUDITOR), "role_permissions", entity)


def test_replacing_with_the_same_permissions_deletes_nothing(
    clean_audit, app, client, admin_headers
):
    role_id = create_role(client, admin_headers, "QA_SAME", ["users.read"])
    before = audit_count(app)
    response = client.put(
        f"{API}/roles/{role_id}/permissions",
        json={"permission_codes": ["users.read"]},
        headers=admin_headers,
    )
    assert response.status_code == 200
    assert audit_count(app, "operation = 'DELETE'") == 0
    assert audit_count(app) == before


# ------------------------------------------------------------------------------- roles (cascade)
def test_deleting_a_role_cascades_to_role_permissions_deleted(
    clean_audit, app, client, admin_headers, auth_headers
):
    admin_id = clean_audit["users"][ADMIN]
    role_id = create_role(client, admin_headers, "QA_CASCADE", ["users.read", "products.read"])
    with app.app_context():
        permission_ids = sorted(
            db.session.scalars(
                sa.text("SELECT permission_id FROM role_permissions WHERE role_id = :r"),
                {"r": role_id},
            )
        )
        db.session.remove()
    assert len(permission_ids) == 2

    with _tx(app, actor_id=str(admin_id), actor_type="USER", source="CLI") as connection:
        connection.execute(sa.text("DELETE FROM roles WHERE id = :r"), {"r": role_id})

    role_entity = _md5_uuid(f"roles:{role_id}")
    role_rows = entity_rows(app, "roles", role_entity)
    assert [r["event_type"] for r in role_rows] == ["roles.created", "roles.deleted"]
    _assert_delete_row(role_rows[-1], "roles", admin_id, source="CLI")
    assert role_rows[-1]["changes"]["name"] == "QA_CASCADE"

    cascaded = _deleted(app, "role_permissions")
    assert len(cascaded) == 2
    assert {r["entity_id"] for r in cascaded} == {
        _md5_uuid(f"role_permissions:{role_id}:{pid}") for pid in permission_ids
    }
    for row in cascaded:
        _assert_delete_row(row, "role_permissions", admin_id, source="CLI")
        assert row["changes"]["role_id"] == role_id
    assert {r["changes"]["permission_id"] for r in cascaded} == set(permission_ids)

    headers = auth_headers(AUDITOR)
    _assert_chain_ok(app, client, headers, "roles", role_entity)
    for row in cascaded:
        _assert_chain_ok(app, client, headers, "role_permissions", row["entity_id"])
    _assert_global_chain_ok(app, client, headers)


def test_deleting_a_user_cascades_to_user_roles_deleted(clean_audit, app, client, admin_headers):
    user_id = clean_audit["users"][SUPERVISOR]
    with app.app_context():
        assigned = db.session.scalar(
            sa.text("SELECT count(*) FROM user_roles WHERE user_id = :u"), {"u": user_id}
        )
        db.session.remove()
    assert assigned >= 1
    sql(app, "DELETE FROM auth_sessions WHERE user_id = :u", u=user_id)
    with _tx(app) as connection:
        connection.execute(sa.text("DELETE FROM user_roles WHERE user_id = :u"), {"u": user_id})
    deleted = _deleted(app, "user_roles", user_id=str(user_id))
    assert len(deleted) == assigned
    assert {r["actor_type"] for r in deleted} == {"SYSTEM"}  # no context: no invented actor


# ------------------------------------------------------------------------------- carrier_coverage
def test_replacing_coverage_audits_the_deleted_rows(
    clean_audit, app, client, admin_headers, auth_headers
):
    admin_id = clean_audit["users"][ADMIN]
    carrier = make_carrier(client, admin_headers, code="DELCOV")
    [old] = carrier["coverage"]
    created = entity_rows(app, "carrier_coverage", old["id"])
    assert [r["event_type"] for r in created] == ["carrier_coverage.created"]

    ok(
        client.put(
            f"{API}/carriers/{carrier['id']}/coverage",
            json={"coverage": [{"country_code": "AR", "province": "Cordoba"}]},
            headers=admin_headers,
        )
    )
    rows = entity_rows(app, "carrier_coverage", old["id"])
    assert [r["event_type"] for r in rows] == [
        "carrier_coverage.created",
        "carrier_coverage.deleted",
    ]
    _assert_delete_row(rows[-1], "carrier_coverage", admin_id)
    assert rows[-1]["changes"]["country_code"] == "AR"
    assert rows[-1]["changes"]["carrier_id"] == carrier["id"]
    _assert_chain_ok(app, client, auth_headers(AUDITOR), "carrier_coverage", old["id"])

    # clearing the coverage removes the new row too
    ok(
        client.put(
            f"{API}/carriers/{carrier['id']}/coverage",
            json={"coverage": []},
            headers=admin_headers,
        )
    )
    assert len(_deleted(app, "carrier_coverage")) == 2


# ------------------------------------------------------------------------------- packages / items
def test_removing_a_package_audits_package_and_items(
    clean_audit, app, client, admin_headers, auth_headers
):
    admin_id = clean_audit["users"][ADMIN]
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), clean_audit)
    shipment = ok(create_shipment(client, admin_headers, env["order"]["id"], env["carrier"]), 201)
    package = ok(add_package(client, admin_headers, shipment["id"], [(env["line_id"], 4)]), 201)
    package_id = package["id"] if "id" in package else package["packages"][-1]["id"]
    assert audit_count(app, "operation = 'DELETE' AND entity_type LIKE 'shipment_%'") == 0

    ok(
        client.post(
            f"{API}/shipments/{shipment['id']}/packages/{package_id}/remove", headers=admin_headers
        )
    )

    [package_row] = [
        r for r in _deleted(app, "shipment_packages") if str(r["entity_id"]) == str(package_id)
    ]
    _assert_delete_row(package_row, "shipment_packages", admin_id)
    assert package_row["changes"]["shipment_id"] == shipment["id"]
    [item_row] = _deleted(app, "shipment_items", package_id=str(package_id))
    _assert_delete_row(item_row, "shipment_items", admin_id)
    assert item_row["changes"]["order_line_id"] == env["line_id"]
    assert item_row["changes"]["quantity"] is not None
    headers = auth_headers(AUDITOR)
    _assert_chain_ok(app, client, headers, "shipment_packages", package_row["entity_id"])
    _assert_chain_ok(app, client, headers, "shipment_items", item_row["entity_id"])


def test_editing_package_items_audits_the_replaced_items(
    clean_audit, app, client, admin_headers, auth_headers
):
    admin_id = clean_audit["users"][ADMIN]
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), clean_audit)
    shipment = ok(create_shipment(client, admin_headers, env["order"]["id"], env["carrier"]), 201)
    package = ok(add_package(client, admin_headers, shipment["id"], [(env["line_id"], 4)]), 201)
    package_id = package["id"] if "id" in package else package["packages"][-1]["id"]
    ok(
        client.patch(
            f"{API}/shipments/{shipment['id']}/packages/{package_id}",
            json={"items": [{"order_line_id": env["line_id"], "quantity": "3"}]},
            headers=admin_headers,
        )
    )
    [old_item] = _deleted(app, "shipment_items", package_id=str(package_id))
    _assert_delete_row(old_item, "shipment_items", admin_id)
    assert float(old_item["changes"]["quantity"]) == 4.0  # the OLD value, not the new 3
    assert _deleted(app, "shipment_packages") == []  # the package itself stays


# ------------------------------------------------------------------------------- allocations
def test_consumed_allocations_are_audited_when_deleted(
    clean_audit, app, client, admin_headers, auth_headers
):
    """Picking the whole reservation deletes its allocation row (``db.session.delete``)."""
    supervisor_id = clean_audit["users"][SUPERVISOR]
    admin_id = clean_audit["users"][ADMIN]
    ship_env(client, admin_headers, auth_headers(SUPERVISOR), clean_audit)
    deleted = audit_rows(
        app, "entity_type = 'inventory_reservation_allocations' AND operation = 'DELETE'"
    )
    assert deleted, "the picked order must have consumed its allocation"
    for row in deleted:
        _assert_delete_row(row, "inventory_reservation_allocations", row["actor_user_id"])
        assert row["actor_user_id"] in {admin_id, supervisor_id}
        assert row["changes"]["reservation_id"]
        entity = row["entity_id"]
        rows = entity_rows(app, "inventory_reservation_allocations", entity)
        assert [r["event_type"] for r in rows][-1] == "inventory_reservation_allocations.deleted"
        assert rows[0]["event_type"] == "inventory_reservation_allocations.created"
        _assert_chain_ok(app, client, auth_headers(AUDITOR), row["entity_type"], entity)


# ------------------------------------------------------------------------------- API and filters
def test_api_filters_by_operation_delete(clean_audit, app, client, admin_headers, auth_headers):
    role_id = create_role(client, admin_headers, "QA_FILTER", ["users.read", "products.read"])
    client.put(
        f"{API}/roles/{role_id}/permissions",
        json={"permission_codes": ["users.read"]},
        headers=admin_headers,
    )
    headers = auth_headers(AUDITOR)
    response = client.get(
        f"{API}/audit/events", headers=headers, query_string={"operation": "DELETE"}
    )
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body["total"] == audit_count(app, "operation = 'DELETE'") == 1
    [item] = body["items"]
    assert item["operation"] == "DELETE" and item["event_type"] == "role_permissions.deleted"
    assert item["entity_type"] == "role_permissions"

    detail = client.get(f"{API}/audit/events/{item['audit_id']}", headers=headers).get_json()
    assert detail["changes"]["role_id"] == role_id
    assert detail["operation"] == "DELETE"

    combo = client.get(
        f"{API}/audit/events",
        headers=headers,
        query_string={"operation": "DELETE", "event_type": "role_permissions.deleted"},
    ).get_json()
    assert combo["total"] == 1
    none = client.get(
        f"{API}/audit/events",
        headers=headers,
        query_string={"operation": "DELETE", "entity_type": "customers"},
    ).get_json()
    assert none["total"] == 0
    other = client.get(
        f"{API}/audit/events", headers=headers, query_string={"operation": "INSERT"}
    ).get_json()
    assert all(i["operation"] == "INSERT" for i in other["items"])
    bad = client.get(f"{API}/audit/events", headers=headers, query_string={"operation": "TRUNCATE"})
    assert bad.status_code == 422


def test_deleted_rows_appear_in_the_entity_history_endpoint(
    clean_audit, app, client, admin_headers, auth_headers
):
    user_id = clean_audit["users"][SUPERVISOR]
    assignment = assign_role(
        client, admin_headers, user_id, role_ids(client, admin_headers)["AUDITOR"]
    )
    client.delete(
        f"{API}/users/{user_id}/roles/{assignment['assignment_id']}", headers=admin_headers
    )
    entity = _md5_uuid(f"user_roles:{assignment['assignment_id']}")
    response = client.get(
        f"{API}/audit/entities/user_roles/{entity}", headers=auth_headers(AUDITOR)
    )
    assert response.status_code == 200, response.get_json()
    items = response.get_json()["items"]
    assert [i["event_type"] for i in items] == ["user_roles.created", "user_roles.deleted"]
    assert items[1]["prev_hash"] == items[0]["row_hash"]


# ------------------------------------------------------------------------------- invariants
def test_non_audited_delete_tables_and_other_deletes_are_unchanged(clean_audit, app):
    """Deleting a row of a table outside the DELETE-audited set still writes nothing."""
    with _tx(app) as connection:
        customer_id = uuid.uuid4()
        connection.execute(
            sa.text(
                "INSERT INTO customers (id, business_name, tax_identifier) "
                "VALUES (:i, 'Borrable', :t)"
            ),
            {"i": customer_id, "t": f"T-{customer_id.hex[:8]}"},
        )
    before = audit_count(app)
    sql(app, "DELETE FROM customers WHERE id = :i", i=customer_id)
    assert audit_count(app) == before
    assert audit_count(app, "operation = 'DELETE'") == 0


def test_delete_triggers_exist_exactly_on_the_documented_tables(clean_audit, app):
    with app.app_context():
        rows = db.session.execute(
            sa.text(
                "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "WHERE t.tgname LIKE 'trg\\_audit\\_%' AND NOT t.tgisinternal "
                "AND (t.tgtype & 8) <> 0 "
                "AND c.relname NOT IN ('audit_log', 'audit_publication') ORDER BY 1"
            )
        ).scalars()
        with_delete = sorted(rows)
        db.session.remove()
    assert with_delete == sorted(DELETE_TABLES)


def test_delete_rows_do_not_break_audit_log_immutability(
    clean_audit, app, client, admin_headers, auth_headers
):
    role_id = create_role(client, admin_headers, "QA_IMMUT", ["users.read"])
    client.put(
        f"{API}/roles/{role_id}/permissions", json={"permission_codes": []}, headers=admin_headers
    )
    [row] = _deleted(app, "role_permissions")
    for statement in (
        "UPDATE audit_log SET changes = '{}'::jsonb WHERE id = :i",
        "UPDATE audit_log SET operation = 'INSERT' WHERE id = :i",
        "DELETE FROM audit_log WHERE id = :i",
    ):
        with pytest.raises(sa.exc.DBAPIError):
            sql(app, statement, i=row["id"])
    assert audit_rows(app, "id = :i", i=row["id"]) == [row]
    # the audited DELETE statement itself never produces a DELETE of audit_log (no cascade FKs)
    assert audit_count(app, "entity_type = 'audit_log'") == 0
    _assert_global_chain_ok(app, client, auth_headers(AUDITOR))


def test_tampering_with_a_deleted_row_is_detected(
    clean_audit, app, client, admin_headers, auth_headers
):
    from tests.audit_helpers import tamper

    role_id = create_role(client, admin_headers, "QA_TAMPER", ["users.read"])
    client.put(
        f"{API}/roles/{role_id}/permissions", json={"permission_codes": []}, headers=admin_headers
    )
    [row] = _deleted(app, "role_permissions")
    tamper(app, "UPDATE audit_log SET actor_user_id = NULL WHERE id = :i", i=row["id"])
    response = client.get(
        f"{API}/audit/integrity",
        headers=auth_headers(AUDITOR),
        query_string={"entity_type": "role_permissions", "entity_id": str(row["entity_id"])},
    )
    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is False and body["first_broken"] is not None


def test_failed_request_with_a_delete_rolls_the_delete_audit_back(
    clean_audit, app, client, admin_headers
):
    """A rolled-back DELETE leaves no ``.deleted`` row (same transaction)."""
    role_id = create_role(client, admin_headers, "QA_ROLLBACK", ["users.read"])
    before = audit_count(app, "operation = 'DELETE'")
    with pytest.raises(RuntimeError), _tx(app) as connection:
        connection.execute(
            sa.text("DELETE FROM role_permissions WHERE role_id = :r"), {"r": role_id}
        )
        raise RuntimeError("abort")
    assert audit_count(app, "operation = 'DELETE'") == before
    with app.app_context():
        left = db.session.scalar(
            sa.text("SELECT count(*) FROM role_permissions WHERE role_id = :r"), {"r": role_id}
        )
        db.session.remove()
    assert left == 1
