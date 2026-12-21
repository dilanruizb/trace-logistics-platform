"""Etapa 9: ``trg_audit_<table>`` triggers -- what each write records, in the same transaction.

Function-scoped (``clean_db`` + ``demo_data``); the audit log is emptied after the seed so each
test reads only its own rows.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.audit_helpers import audit_count, audit_rows, entity_rows, reset_audit
from tests.helpers import ADMIN, SUPERVISOR, assign_role, create_role, create_user
from tests.shipments_helpers import (
    WEBHOOK_SECRET,
    confirm_dispatch,
    create_dispatch,
    get_shipment,
    make_carrier,
    ok,
    post_webhook,
    ready_shipment,
    ship_env,
)

API = "/api/v1"


def _md5(text: str):
    """The deterministic entity id the trigger derives for tables without a uuid ``id``."""
    return hashlib.md5(text.encode(), usedforsecurity=False)  # mirrors md5() of the trigger


@pytest.fixture
def clean_audit(app, demo_data):
    """Demo data present, audit log empty."""
    reset_audit(app)
    return demo_data


@contextmanager
def tx(app, **settings: str):
    """A transaction on its own connection with ``trace.*`` settings (``set_config(.., true)``)."""
    with app.app_context(), db.engine.begin() as connection:
        for name, value in settings.items():
            connection.execute(
                sa.text("SELECT set_config(:n, :v, true)"),
                {"n": f"trace.{name}", "v": value},
            )
        yield connection


def _new_customer(connection, name: str = "Cliente QA", **extra) -> uuid.UUID:
    customer_id = uuid.uuid4()
    columns = {
        "id": customer_id,
        "business_name": name,
        "tax_identifier": f"T-{customer_id.hex[:8]}",
    }
    columns.update(extra)
    connection.execute(
        sa.text(
            f"INSERT INTO customers ({', '.join(columns)}) "  # noqa: S608
            f"VALUES ({', '.join(':' + c for c in columns)})"
        ),
        columns,
    )
    return customer_id


# ------------------------------------------------------------------------------- customers
def test_customer_create_update_disable_events(clean_audit, app, client, admin_headers):
    admin_id = clean_audit["users"][ADMIN]
    response = client.post(
        f"{API}/customers",
        json={"business_name": "Nuevo SA", "tax_identifier": "30-99999999-9"},
        headers={**admin_headers, "X-Request-ID": "qa-cust-create"},
    )
    assert response.status_code == 201
    customer_id = response.get_json()["id"]
    created = entity_rows(app, "customers", customer_id)
    assert len(created) == 1
    row = created[0]
    assert (row["operation"], row["event_type"], row["status_from"], row["status_to"]) == (
        "INSERT",
        "customers.created",
        None,
        None,
    )
    assert row["customer_id"] == uuid.UUID(customer_id)  # a customer is its own customer
    assert row["actor_user_id"] == admin_id and row["actor_type"] == "USER"
    assert (row["source"], row["request_id"], row["ip_address"]) == (
        "API",
        "qa-cust-create",
        "127.0.0.1",
    )
    assert row["changes"]["business_name"] == "Nuevo SA"
    assert row["prev_hash"] is None and len(row["row_hash"]) == 64

    patched = client.patch(
        f"{API}/customers/{customer_id}",
        json={"business_name": "Nuevo SA (editado)", "email": "info@nuevo.test"},
        headers={**admin_headers, "X-Request-ID": "qa-cust-edit"},
    )
    assert patched.status_code == 200
    assert (
        client.post(f"{API}/customers/{customer_id}/disable", headers=admin_headers).status_code
        == 200
    )

    history = entity_rows(app, "customers", customer_id)
    assert [r["operation"] for r in history] == ["INSERT", "UPDATE", "UPDATE"]
    edit = history[1]
    assert edit["event_type"] == "customers.updated" and edit["request_id"] == "qa-cust-edit"
    assert edit["changes"]["business_name"] == {"old": "Nuevo SA", "new": "Nuevo SA (editado)"}
    assert edit["changes"]["email"] == {"old": None, "new": "info@nuevo.test"}
    assert set(edit["changes"]) == {"business_name", "email", "updated_by_id"} or set(
        edit["changes"]
    ) <= {"business_name", "email", "updated_by_id"}
    disable = history[2]
    assert disable["changes"]["is_active"] == {"old": True, "new": False}
    assert disable["status_from"] is None  # customers have no ``status`` column
    assert history[1]["prev_hash"] == history[0]["row_hash"]
    assert history[2]["prev_hash"] == history[1]["row_hash"]


def test_failed_request_leaves_no_audit_row(clean_audit, app, client, admin_headers):
    body = {"business_name": "Dup SA", "tax_identifier": "30-12345678-0"}
    assert client.post(f"{API}/customers", json=body, headers=admin_headers).status_code == 201
    before = audit_count(app)
    duplicate = client.post(f"{API}/customers", json=body, headers=admin_headers)
    assert duplicate.status_code == 409
    invalid = client.post(f"{API}/customers", json={"business_name": ""}, headers=admin_headers)
    assert invalid.status_code == 422
    assert audit_count(app) == before


# ------------------------------------------------------------------------------- master data
def test_product_lot_events(clean_audit, app, client, admin_headers):
    andina = str(clean_audit["andina"])
    response = client.post(
        f"{API}/products",
        json={
            "sku": "QA-LOT-1",
            "name": "Con lote",
            "unit_of_measure": "UNIT",
            "customer_id": andina,
            "tracking_type": "LOT",
        },
        headers=admin_headers,
    )
    assert response.status_code == 201
    product_id = response.get_json()["id"]
    edited = client.patch(
        f"{API}/products/{product_id}", json={"name": "Con lote v2"}, headers=admin_headers
    )
    assert edited.status_code == 200
    lot = client.post(
        f"{API}/lots", json={"product_id": product_id, "lot_code": "L-QA"}, headers=admin_headers
    )
    assert lot.status_code == 201
    quarantined = client.patch(
        f"{API}/lots/{lot.get_json()['id']}", json={"status": "QUARANTINE"}, headers=admin_headers
    )
    assert quarantined.status_code == 200

    product_rows = [
        r for r in entity_rows(app, "products", product_id) if r["operation"] == "UPDATE"
    ]
    assert product_rows[0]["changes"]["name"] == {"old": "Con lote", "new": "Con lote v2"}
    assert product_rows[0]["customer_id"] == uuid.UUID(andina)
    lot_rows = entity_rows(app, "product_lots", lot.get_json()["id"])
    assert [r["event_type"] for r in lot_rows] == [
        "product_lots.created",
        "product_lots.status_changed",
    ]
    assert (lot_rows[1]["status_from"], lot_rows[1]["status_to"]) == ("ACTIVE", "QUARANTINE")
    assert lot_rows[1]["customer_id"] == uuid.UUID(andina)
    # Identifiers (SKU / barcode) are audited too.
    added = client.post(
        f"{API}/products/{product_id}/identifiers",
        json={"identifier_type": "BARCODE", "barcode_format": "EAN_13", "value": "4006381333931"},
        headers=admin_headers,
    )
    assert added.status_code == 201, added.get_json()
    identifiers = audit_rows(app, "entity_type = 'product_identifiers'")
    assert identifiers and all(r["customer_id"] == uuid.UUID(andina) for r in identifiers)


# ------------------------------------------------------------------------------- users / roles
def test_user_role_and_permission_events(clean_audit, app, client, admin_headers):
    admin_id = clean_audit["users"][ADMIN]
    role_id = create_role(client, admin_headers, "QA_AUDITED", ["users.read", "products.read"])
    user_id = create_user(client, admin_headers, "audited@trace.local")
    assigned = assign_role(client, admin_headers, user_id, role_id)

    # roles use an integer id: the entity id is the deterministic md5 uuid
    role_entity = uuid.UUID(_md5(f"roles:{role_id}").hexdigest())
    role_rows = entity_rows(app, "roles", role_entity)
    assert [r["event_type"] for r in role_rows] == ["roles.created"]
    assert role_rows[0]["changes"]["name"] == "QA_AUDITED"
    assert role_rows[0]["actor_user_id"] == admin_id

    permissions = audit_rows(app, "entity_type = 'role_permissions' AND operation = 'INSERT'")
    assert len(permissions) == 2
    with app.app_context():
        permission_ids = {
            row.code: row.id
            for row in db.session.execute(
                sa.text(
                    "SELECT id, code FROM permissions WHERE code IN ('users.read','products.read')"
                )
            )
        }
        db.session.remove()
    expected = {
        uuid.UUID(_md5(f"role_permissions:{role_id}:{pid}").hexdigest())
        for pid in permission_ids.values()
    }
    assert {r["entity_id"] for r in permissions} == expected
    assert all(r["actor_user_id"] == admin_id and r["source"] == "API" for r in permissions)

    user_rows = entity_rows(app, "users", user_id)
    assert user_rows[0]["event_type"] == "users.created"
    assert user_rows[0]["redacted_columns"] == ["password_hash"]
    assert "password_hash" not in user_rows[0]["changes"]
    assert user_rows[0]["changes"]["email"] == "audited@trace.local"

    user_role_entity = uuid.UUID(_md5(f"user_roles:{assigned['assignment_id']}").hexdigest())
    user_role_rows = entity_rows(app, "user_roles", user_role_entity)
    assert [r["event_type"] for r in user_role_rows] == ["user_roles.created"]
    assert user_role_rows[0]["changes"]["role_id"] == role_id
    assert user_role_rows[0]["changes"]["user_id"] == user_id

    # editing / disabling the user
    assert (
        client.patch(
            f"{API}/users/{user_id}", json={"first_name": "Editado"}, headers=admin_headers
        ).status_code
        == 200
    )
    assert client.post(f"{API}/users/{user_id}/disable", headers=admin_headers).status_code == 200
    edits = [r for r in entity_rows(app, "users", user_id) if r["operation"] == "UPDATE"]
    assert edits[0]["changes"]["first_name"] == {"old": "Usuario", "new": "Editado"}
    assert edits[1]["changes"]["is_active"] == {"old": True, "new": False}

    # changing the permissions of a role: the new grant is a role_permissions INSERT
    before = audit_count(app, "entity_type = 'role_permissions'")
    response = client.put(
        f"{API}/roles/{role_id}/permissions",
        json={"permission_codes": ["users.read", "products.read", "inventory.read"]},
        headers=admin_headers,
    )
    assert response.status_code == 200
    assert audit_count(app, "entity_type = 'role_permissions'") == before + 1


# ------------------------------------------------------------------------------- core rules
def test_rollback_leaves_no_audit_row_and_commit_is_atomic(clean_audit, app):
    """The audit row lives in the audited transaction: invisible to others until commit, gone on
    rollback."""
    with app.app_context():
        connection = db.engine.connect()
        outer = connection.begin()
        customer_id = _new_customer(connection)
        own = connection.execute(
            sa.text("SELECT count(*) FROM audit_log WHERE entity_id = :i"), {"i": customer_id}
        ).scalar()
        assert own == 1  # visible in the same transaction
        assert audit_count(app, "entity_id = :i", i=customer_id) == 0  # not for other sessions
        outer.rollback()
        connection.close()
        db.session.remove()
    assert audit_count(app, "entity_id = :i", i=customer_id) == 0

    with tx(app) as connection:
        committed = _new_customer(connection)
    assert audit_count(app, "entity_id = :i", i=committed) == 1


def test_statement_failing_after_the_audited_write_rolls_back_the_audit(clean_audit, app):
    with pytest.raises(sa.exc.IntegrityError), tx(app) as connection:
        _new_customer(connection, "Primero", tax_identifier="DUP-TAX")
        _new_customer(connection, "Segundo", tax_identifier="DUP-TAX")  # unique violation
    assert audit_count(app, "entity_type = 'customers'") == 0


def test_update_without_relevant_changes_writes_nothing(clean_audit, app):
    with tx(app) as connection:
        customer_id = _new_customer(connection)
    assert audit_count(app, "entity_id = :i", i=customer_id) == 1
    with tx(app) as connection:
        connection.execute(
            sa.text("UPDATE customers SET business_name = business_name WHERE id = :i"),
            {"i": customer_id},
        )
        connection.execute(
            sa.text("UPDATE customers SET updated_at = now() + interval '1 hour' WHERE id = :i"),
            {"i": customer_id},
        )
    assert audit_count(app, "entity_id = :i", i=customer_id) == 1  # updated_at is noise
    with tx(app) as connection:
        connection.execute(
            sa.text("UPDATE customers SET notes = 'x' WHERE id = :i"), {"i": customer_id}
        )
    rows = entity_rows(app, "customers", customer_id)
    assert len(rows) == 2 and rows[1]["changes"] == {"notes": {"old": None, "new": "x"}}


def test_changes_only_include_changed_columns_and_skip_noise(clean_audit, app):
    with tx(app) as connection:
        customer_id = _new_customer(connection, email="a@a.test")
        connection.execute(
            sa.text("UPDATE customers SET email = 'b@b.test', notes = 'n' WHERE id = :i"),
            {"i": customer_id},
        )
    insert, update = entity_rows(app, "customers", customer_id)
    assert "updated_at" not in insert["changes"] and "updated_at" not in update["changes"]
    assert insert["changes"]["email"] == "a@a.test"
    assert update["changes"] == {
        "email": {"old": "a@a.test", "new": "b@b.test"},
        "notes": {"old": None, "new": "n"},
    }


def test_redacted_column_only_change_still_writes_a_row(clean_audit, app):
    admin_id = clean_audit["users"][ADMIN]
    with tx(app, actor_id=str(admin_id), actor_type="USER", source="API") as connection:
        connection.execute(
            sa.text("UPDATE users SET password_hash = 'otro-hash-secreto' WHERE id = :i"),
            {"i": admin_id},
        )
    row = entity_rows(app, "users", admin_id)[-1]
    assert row["operation"] == "UPDATE" and row["event_type"] == "users.updated"
    assert row["changes"] == {}
    assert row["redacted_columns"] == ["password_hash"]
    assert "otro-hash-secreto" not in str(audit_rows(app))


def test_token_like_columns_are_redacted_by_name(clean_audit, app):
    """Anything matching password_hash|token_hash|secret|api_key|private_key is not copied."""
    with app.app_context():
        columns = db.session.execute(
            sa.text(
                "SELECT table_name, column_name FROM information_schema.columns c "
                "JOIN pg_trigger t ON t.tgrelid = ('public.' || c.table_name)::regclass "
                "WHERE c.table_schema = 'public' AND t.tgname = 'trg_audit_' || c.table_name "
                "AND c.column_name ~ 'password_hash|token_hash|secret|api_key|private_key'"
            )
        ).all()
        db.session.remove()
    assert ("users", "password_hash") in {tuple(c) for c in columns}
    rows = audit_rows(app)
    for table, column in columns:
        for row in rows:
            if row["entity_type"] == table:
                assert column not in row["changes"]


def test_status_change_sets_status_from_and_to(clean_audit, app):
    andina = clean_audit["andina"]
    with tx(app) as connection:
        product_id = uuid.uuid4()
        connection.execute(
            sa.text(
                "INSERT INTO products (id, customer_id, sku, name, unit_of_measure, tracking_type) "
                "VALUES (:i, :c, 'ST-1', 'Estado', 'UNIT', 'LOT')"
            ),
            {"i": product_id, "c": andina},
        )
        lot_id = uuid.uuid4()
        connection.execute(
            sa.text(
                "INSERT INTO product_lots (id, product_id, customer_id, lot_code, status) "
                "VALUES (:i, :p, :c, 'L1', 'ACTIVE')"
            ),
            {"i": lot_id, "p": product_id, "c": andina},
        )
        connection.execute(
            sa.text("UPDATE product_lots SET status = 'BLOCKED' WHERE id = :i"), {"i": lot_id}
        )
        connection.execute(
            sa.text("UPDATE product_lots SET status = 'ACTIVE' WHERE id = :i"), {"i": lot_id}
        )
    rows = entity_rows(app, "product_lots", lot_id)
    assert [(r["event_type"], r["status_from"], r["status_to"]) for r in rows] == [
        ("product_lots.created", None, "ACTIVE"),
        ("product_lots.status_changed", "ACTIVE", "BLOCKED"),
        ("product_lots.status_changed", "BLOCKED", "ACTIVE"),
    ]


# ------------------------------------------------------------------------------- attribution
def test_actor_fallback_uses_the_row_audit_columns(clean_audit, app):
    admin_id = clean_audit["users"][ADMIN]
    supervisor_id = clean_audit["users"][SUPERVISOR]
    # No context at all: created_by_id on INSERT, updated_by_id on UPDATE, else SYSTEM.
    with tx(app) as connection:
        with_creator = _new_customer(connection, created_by_id=admin_id)
        anonymous = _new_customer(connection, "Sin actor")
        connection.execute(
            sa.text("UPDATE customers SET notes = 'a', updated_by_id = :u WHERE id = :i"),
            {"u": supervisor_id, "i": with_creator},
        )
        connection.execute(
            sa.text("UPDATE customers SET notes = 'b' WHERE id = :i"), {"i": anonymous}
        )
    created = entity_rows(app, "customers", with_creator)
    assert (created[0]["actor_user_id"], created[0]["actor_type"]) == (admin_id, "USER")
    assert (created[1]["actor_user_id"], created[1]["actor_type"]) == (supervisor_id, "USER")
    assert created[0]["source"] == "UNKNOWN" and created[0]["request_id"] is None
    assert created[0]["ip_address"] is None
    anon = entity_rows(app, "customers", anonymous)
    assert [(r["actor_user_id"], r["actor_type"], r["source"]) for r in anon] == [
        (None, "SYSTEM", "UNKNOWN"),
        (None, "SYSTEM", "UNKNOWN"),
    ]


def test_session_actor_wins_over_the_row_columns(clean_audit, app):
    admin_id = clean_audit["users"][ADMIN]
    supervisor_id = clean_audit["users"][SUPERVISOR]
    with tx(app, actor_id=str(supervisor_id), actor_type="USER", source="API") as connection:
        customer_id = _new_customer(connection, created_by_id=admin_id)
    assert entity_rows(app, "customers", customer_id)[0]["actor_user_id"] == supervisor_id


def test_invalid_actor_setting_falls_back_without_aborting(clean_audit, app):
    admin_id = clean_audit["users"][ADMIN]
    with tx(app, actor_id="no-es-un-uuid", source="OTRO") as connection:
        customer_id = _new_customer(connection, created_by_id=admin_id)
    row = entity_rows(app, "customers", customer_id)[0]
    assert row["actor_user_id"] == admin_id and row["source"] == "UNKNOWN"


def test_carrier_api_actor_never_falls_back_to_a_user(clean_audit, app):
    admin_id = clean_audit["users"][ADMIN]
    with tx(app, actor_type="CARRIER_API", source="WEBHOOK") as connection:
        customer_id = _new_customer(connection, created_by_id=admin_id, updated_by_id=admin_id)
    row = entity_rows(app, "customers", customer_id)[0]
    assert (row["actor_type"], row["actor_user_id"], row["source"]) == (
        "CARRIER_API",
        None,
        "WEBHOOK",
    )


def test_user_actor_type_without_actor_becomes_system(clean_audit, app):
    with tx(app, actor_type="USER", source="CLI") as connection:
        customer_id = _new_customer(connection)
    row = entity_rows(app, "customers", customer_id)[0]
    assert (row["actor_type"], row["actor_user_id"], row["source"]) == ("SYSTEM", None, "CLI")


def test_request_id_and_ip_are_truncated_not_rejected(clean_audit, app):
    with tx(app, request_id="r" * 200, ip="1" * 100, source="API") as connection:
        customer_id = _new_customer(connection)
    row = entity_rows(app, "customers", customer_id)[0]
    assert row["request_id"] == "r" * 64 and row["ip_address"] == "1" * 45


def test_incoming_request_id_header_is_used_and_invalid_ones_replaced(
    clean_audit, app, client, admin_headers
):
    response = client.patch(
        f"{API}/customers/{clean_audit['andina']}",
        json={"notes": "con id propio"},
        headers={**admin_headers, "X-Request-ID": "qa-header-123"},
    )
    assert response.status_code == 200
    response = client.patch(
        f"{API}/customers/{clean_audit['andina']}",
        json={"notes": "id inválido"},
        headers={**admin_headers, "X-Request-ID": "x" * 300},
    )
    assert response.status_code == 200
    rows = entity_rows(app, "customers", clean_audit["andina"])
    assert rows[-2]["request_id"] == "qa-header-123"
    assert rows[-1]["request_id"] == response.headers["X-Request-ID"]
    assert len(rows[-1]["request_id"]) <= 64


# ------------------------------------------------------------------------------- webhook
@pytest.fixture
def api_shipment(clean_audit, app, client, admin_headers, auth_headers):
    app.config["CARRIER_WEBHOOK_SECRETS"] = {"APICO": WEBHOOK_SECRET}
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), clean_audit)
    carrier = make_carrier(client, admin_headers, "APICO", integration_type="API")
    shipment = ready_shipment(client, admin_headers, env["order"], carrier, 4)
    dispatch = ok(
        create_dispatch(
            client, admin_headers, env["wh"]["warehouse"], carrier["id"], [shipment["id"]]
        ),
        201,
    )
    ok(confirm_dispatch(client, admin_headers, dispatch["id"]))
    return get_shipment(client, admin_headers, shipment["id"])


def test_carrier_webhook_changes_are_attributed_to_the_carrier_api(app, client, api_shipment):
    moment = datetime.fromisoformat(api_shipment["dispatched_at"]) + timedelta(seconds=1)
    payload = {
        "events": [
            {
                "event_id": "QA-E9-1",
                "tracking_code": api_shipment["tracking_code"],
                "status": "IN_TRANSIT",
                "occurred_at": moment.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            }
        ]
    }
    marker = audit_rows(app)[-1]["id"]
    response = post_webhook(client, "APICO", payload)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["accepted"] == ["QA-E9-1"]

    new = audit_rows(app, "id > :m", m=marker)
    assert new, "el webhook modificó el envío: debe auditarse"
    assert {r["actor_type"] for r in new} == {"CARRIER_API"}
    assert {r["source"] for r in new} == {"WEBHOOK"}
    assert {r["actor_user_id"] for r in new} == {None}
    assert all(r["request_id"] for r in new)
    shipment_rows = [r for r in new if r["entity_type"] == "shipments"]
    assert shipment_rows and shipment_rows[-1]["status_to"] == "IN_TRANSIT"
    assert shipment_rows[-1]["status_from"] == "DISPATCHED"


def test_invalid_webhook_signature_audits_nothing(app, client, api_shipment):
    before = audit_count(app)
    response = post_webhook(client, "APICO", {"events": []}, signature="sha256=00")
    assert response.status_code in (401, 403)
    assert audit_count(app) == before


# ------------------------------------------------------------------------------- CLI
def test_cli_seed_is_audited_as_cli_system(app, clean_db):
    result = app.test_cli_runner().invoke(args=["seed", "demo"])
    assert result.exit_code == 0, result.output
    rows = audit_rows(app)
    assert {r["entity_type"] for r in rows} >= {"users", "customers", "user_roles", "products"}
    assert {(r["source"], r["actor_type"], r["actor_user_id"]) for r in rows} == {
        ("CLI", "SYSTEM", None)
    }
    assert all(r["request_id"] is None and r["ip_address"] is None for r in rows)
    # idempotent second run: nothing changes, nothing is audited
    count = len(rows)
    assert app.test_cli_runner().invoke(args=["seed", "demo"]).exit_code == 0
    assert audit_count(app) == count


def test_cli_create_admin_is_audited_and_hides_the_password(app, clean_db):
    result = app.test_cli_runner().invoke(
        args=["users", "create-admin", "--email", "root@trace.local"],
        input="Clave-root-123\nClave-root-123\n",
    )
    assert result.exit_code == 0, result.output
    rows = audit_rows(app, "entity_type = 'users'")
    assert len(rows) == 1
    assert (rows[0]["source"], rows[0]["actor_type"]) == ("CLI", "SYSTEM")
    assert rows[0]["redacted_columns"] == ["password_hash"]
    assert "Clave-root-123" not in str(rows[0]["changes"])


def test_cli_context_does_not_leak_to_the_next_transaction_outside_a_command(app, clean_db):
    assert app.test_cli_runner().invoke(args=["seed", "demo"]).exit_code == 0
    with tx(app) as connection:  # plain connection: no context, no CLI source
        customer_id = _new_customer(connection)
    assert entity_rows(app, "customers", customer_id)[0]["source"] == "UNKNOWN"


# ---------------------------------------------------------------------- context re-application
def test_context_is_reapplied_after_commit_and_rollback_inside_one_request(clean_audit, app):
    from app.core.audit_context import current_audit_context, set_actor
    from app.modules.categories.models import Category

    admin_id = clean_audit["users"][ADMIN]
    names = []
    with app.test_request_context(
        "/api/v1/zz",
        headers={"X-Request-ID": "qa-reapply"},
        environ_base={"REMOTE_ADDR": "10.1.2.3"},
    ):
        app.preprocess_request()
        set_actor(admin_id)
        assert current_audit_context()["source"] == "API"
        for index in range(3):  # three consecutive transactions of the same request
            category = Category(name=f"QA reapply {index}")
            db.session.add(category)
            db.session.commit()
            names.append(category.id)
        discarded = Category(name="QA descartada")
        db.session.add(discarded)
        db.session.flush()
        db.session.rollback()
        after = Category(name="QA tras rollback")
        db.session.add(after)
        db.session.commit()
        names.append(after.id)
        db.session.remove()
    rows = audit_rows(app, "entity_type = 'product_categories'")
    assert [r["entity_id"] for r in rows] == names  # the rolled back one left nothing
    for row in rows:
        assert (row["actor_user_id"], row["actor_type"], row["source"]) == (admin_id, "USER", "API")
        assert (row["request_id"], row["ip_address"]) == ("qa-reapply", "10.1.2.3")

    # A later context-less transaction does not inherit anything.
    with app.app_context():
        db.session.add(Category(name="QA sin contexto"))
        db.session.commit()
        db.session.remove()
    last = audit_rows(app, "entity_type = 'product_categories'")[-1]
    assert (last["actor_type"], last["source"], last["request_id"], last["ip_address"]) == (
        "SYSTEM",
        "UNKNOWN",
        None,
        None,
    )


def test_context_does_not_leak_between_pooled_connections(clean_audit, app, client, admin_headers):
    """After an API request, a plain connection of the same pool carries no ``trace.*`` setting
    (settings are transaction local)."""
    assert (
        client.patch(
            f"{API}/customers/{clean_audit['andina']}", json={"notes": "x"}, headers=admin_headers
        ).status_code
        == 200
    )
    with app.app_context():
        for _ in range(3):
            values = db.session.execute(
                sa.text(
                    "SELECT current_setting('trace.actor_id', true), "
                    "current_setting('trace.source', true), "
                    "current_setting('trace.request_id', true)"
                )
            ).one()
            assert all(v in (None, "") for v in values), values
            db.session.rollback()
        db.session.remove()


# ------------------------------------------------------------------------------- performance
def test_trigger_overhead_is_reported(clean_audit, app, capsys):
    """Measures (does not assert a threshold) the cost of the audit triggers: a batch of inserts
    and updates with the triggers enabled vs. the same work with them skipped."""
    count = 300

    def batch(label: str, replica: bool) -> float:
        with app.app_context(), db.engine.connect() as connection:
            if replica:
                connection.execute(sa.text("SET session_replication_role = replica"))
            started = time.perf_counter()
            for index in range(count):
                customer_id = uuid.uuid4()
                connection.execute(
                    sa.text(
                        "INSERT INTO customers (id, business_name, tax_identifier) "
                        "VALUES (:i, :n, :t)"
                    ),
                    {"i": customer_id, "n": f"{label}-{index}", "t": f"{label}-{index}"},
                )
                connection.execute(
                    sa.text("UPDATE customers SET notes = 'n' WHERE id = :i"),
                    {"i": customer_id},
                )
            connection.commit()
            elapsed = time.perf_counter() - started
            connection.execute(sa.text("SET session_replication_role = origin"))
            connection.commit()
        return elapsed

    plain = batch("PLAIN", True)
    audited = batch("AUDIT", False)
    rows = audit_count(app, "entity_type = 'customers'")
    assert rows == count * 2
    with capsys.disabled():
        print(
            f"\n[audit-perf] {count} inserts + {count} updates: sin triggers {plain:.2f}s, "
            f"con triggers {audited:.2f}s ({audited / plain:.1f}x; "
            f"{(audited - plain) / (count * 2) * 1000:.2f} ms extra por escritura auditada)"
        )
    assert audited < 120  # sanity bound only, not a performance requirement
