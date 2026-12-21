"""Etapa 9: ``audit_log`` immutability and the per-entity hash chain (API and CLI verification).

Altering the chain on purpose needs ``session_replication_role = replica`` (superuser): the
append-only trigger refuses anything else.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.audit_helpers import (
    audit_count,
    audit_rows,
    entity_rows,
    get,
    login_headers,
    reset_audit,
    sql,
    tamper,
)
from tests.helpers import ADMIN, AUDITOR, DEMO_PASSWORD, assert_error

API = "/api/v1"
UNIT_SEP = chr(31)

pytestmark = pytest.mark.usefixtures("demo_data")


@pytest.fixture
def chain(app, demo_data):
    """One customer with an INSERT and four UPDATE rows (a chain of five)."""
    reset_audit(app)
    customer_id = uuid.uuid4()
    sql(
        app,
        "INSERT INTO customers (id, business_name, tax_identifier) "
        "VALUES (:i, 'Cadena SA', 'CH-1')",
        i=customer_id,
    )
    for index in range(4):
        sql(app, "UPDATE customers SET notes = :n WHERE id = :i", n=f"nota {index}", i=customer_id)
    rows = entity_rows(app, "customers", customer_id)
    assert len(rows) == 5
    return {"id": customer_id, "rows": rows}


def _integrity(client, headers, **query):
    response = client.get(f"{API}/audit/integrity", headers=headers, query_string=query or None)
    return response.status_code, response.get_json()


# ------------------------------------------------------------------------------- immutability
def test_audit_log_rows_cannot_be_updated_or_deleted(app, chain):
    row_id = chain["rows"][1]["id"]
    for statement in (
        "UPDATE audit_log SET changes = '{}'::jsonb WHERE id = :i",
        "UPDATE audit_log SET actor_user_id = NULL WHERE id = :i",
        "DELETE FROM audit_log WHERE id = :i",
    ):
        with pytest.raises(sa.exc.DBAPIError) as error:
            sql(app, statement, i=row_id)
        assert (
            "append-only" in str(error.value).lower()
            or "immutable" in str(error.value).lower()
            or ("audit_log" in str(error.value))
        ), error.value
    assert audit_rows(app, "id = :i", i=row_id)[0] == chain["rows"][1]


def test_audit_log_has_no_api_write_route(client, auth_headers, chain):
    headers = auth_headers(AUDITOR)
    for method in ("post", "put", "patch", "delete"):
        for path in (
            "/audit/events",
            f"/audit/events/{chain['rows'][0]['audit_id']}",
            "/audit/integrity",
        ):
            response = getattr(client, method)(f"{API}{path}", json={}, headers=headers)
            assert response.status_code in (404, 405), (method, path, response.status_code)


def test_publication_watermark_never_decreases_nor_is_deleted(app, demo_data):
    reset_audit(app)
    sql(app, "UPDATE audit_publication SET last_audit_id = 10 WHERE id = 1")
    with pytest.raises(sa.exc.DBAPIError) as error:
        sql(app, "UPDATE audit_publication SET last_audit_id = 9 WHERE id = 1")
    assert "never decreases" in str(error.value)
    with pytest.raises(sa.exc.DBAPIError) as error:
        sql(app, "DELETE FROM audit_publication WHERE id = 1")
    assert "never deleted" in str(error.value)
    sql(app, "UPDATE audit_publication SET last_audit_id = 10 WHERE id = 1")  # equal is fine
    sql(app, "UPDATE audit_publication SET last_audit_id = 25 WHERE id = 1")
    assert sql(app, "SELECT last_audit_id FROM audit_publication WHERE id = 1") == 25
    with pytest.raises(sa.exc.IntegrityError):
        sql(app, "INSERT INTO audit_publication (id, last_audit_id) VALUES (2, 0)")
    with pytest.raises(sa.exc.IntegrityError):
        sql(app, "UPDATE audit_publication SET last_audit_id = -1 WHERE id = 1")
    reset_audit(app)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("operation", "'UPSERT'"),
        ("actor_type", "'ROBOT'"),
        ("source", "'MAGIA'"),
        ("changes", "'[]'::jsonb"),
        ("row_hash", "'xyz'"),
        ("prev_hash", "'xyz'"),
    ],
)
def test_audit_log_check_constraints(app, chain, column, value):
    template = (
        "INSERT INTO audit_log (entity_type, entity_id, operation, event_type, row_hash) "
        "VALUES ('customers', gen_random_uuid(), 'INSERT', 'x.created', repeat('a', 64))"
    )
    assert sql(app, template + " RETURNING id") is not None
    forged = {
        "operation": "operation",
        "actor_type": "actor_type",
        "source": "source",
        "changes": "changes",
        "row_hash": "row_hash",
        "prev_hash": "prev_hash",
    }[column]
    columns = {
        "entity_type": "'customers'",
        "entity_id": "gen_random_uuid()",
        "operation": "'INSERT'",
        "event_type": "'x.created'",
        "row_hash": "repeat('a', 64)",
    }
    columns[forged] = value
    with pytest.raises(sa.exc.IntegrityError):
        sql(
            app,
            f"INSERT INTO audit_log ({', '.join(columns)}) "  # noqa: S608
            f"VALUES ({', '.join(columns.values())})",
        )


def test_audit_log_survives_deletion_of_the_audited_row(app, chain):
    """No foreign keys on purpose: the registry outlives (and never blocks) its subjects."""
    sql(app, "DELETE FROM customers WHERE id = :i", i=chain["id"])
    assert len(entity_rows(app, "customers", chain["id"])) == 5  # customers DELETE is not audited
    assert audit_count(app, "entity_id = :i", i=chain["id"]) == 5


# ------------------------------------------------------------------------------- hash formula
def _recompute(row: dict, changes_text: str) -> str:
    occurred = row["occurred_at"].astimezone(__import__("datetime").timezone.utc)
    parts = [
        str(row["audit_id"]),
        occurred.strftime("%Y-%m-%dT%H:%M:%S.%f"),
        row["entity_type"],
        str(row["entity_id"]),
        row["operation"],
        row["event_type"],
        str(row["customer_id"] or ""),
        str(row["actor_user_id"] or ""),
        row["actor_type"],
        row["source"],
        row["request_id"] or "",
        row["ip_address"] or "",
        row["status_from"] or "",
        row["status_to"] or "",
        ",".join(row["redacted_columns"] or []),
        changes_text,
        row["prev_hash"] or "",
    ]
    return hashlib.sha256(UNIT_SEP.join(parts).encode("utf-8")).hexdigest()


def test_row_hash_matches_the_documented_formula(app, chain):
    """sha256 over the fields joined with chr(31) (NULL as empty), ``changes::text``, prev_hash."""
    with app.app_context():
        texts = dict(db.session.execute(sa.text("SELECT id, changes::text FROM audit_log")).all())
        in_sql = db.session.scalars(
            sa.text("SELECT id FROM audit_log WHERE row_hash = trace_audit_row_hash(audit_log)")
        ).all()
        db.session.remove()
    rows = audit_rows(app)
    assert rows and len(in_sql) == len(rows)
    for row in rows:
        assert row["row_hash"] == _recompute(row, texts[row["id"]]), row["event_type"]
    # includes a row with an actor, a request id, redactions and a status change
    assert any(r["prev_hash"] is None for r in rows)


def test_chain_links_each_row_to_the_previous_one_of_the_same_entity(app, chain):
    rows = chain["rows"]
    assert rows[0]["prev_hash"] is None
    for previous, current in itertools.pairwise(rows):
        assert current["prev_hash"] == previous["row_hash"]
    other = uuid.uuid4()
    sql(
        app,
        "INSERT INTO customers (id, business_name, tax_identifier) VALUES (:i, 'Otra', 'CH-2')",
        i=other,
    )
    assert entity_rows(app, "customers", other)[0]["prev_hash"] is None  # chains are per entity


# ------------------------------------------------------------------------------- verification
def test_intact_chain_verifies_through_api_and_cli(app, client, auth_headers, chain):
    headers = auth_headers(AUDITOR)  # logging in updates users.last_login_at: one more audited row
    total = audit_count(app)
    assert total == 6
    status, body = _integrity(client, headers)
    assert (status, body["ok"], body["first_broken"]) == (200, True, None)
    assert body["checked"] == total
    status, body = _integrity(client, headers, entity_type="customers", entity_id=str(chain["id"]))
    assert (status, body) == (200, {"checked": 5, "ok": True, "first_broken": None})

    runner = app.test_cli_runner()
    result = runner.invoke(args=["audit", "verify"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {"checked": total, "ok": True, "first_broken": None}
    result = runner.invoke(
        args=["audit", "verify", "--entity-type", "customers", "--entity-id", str(chain["id"])]
    )
    assert result.exit_code == 0 and json.loads(result.output)["checked"] == 5
    assert json.loads(runner.invoke(args=["audit", "verify", "--last", "2"]).output)["checked"] == 2


def test_altered_content_is_detected(app, client, auth_headers, chain):
    victim = chain["rows"][2]
    tamper(
        app,
        "UPDATE audit_log SET changes = jsonb_set(changes, '{notes,new}', '\"ALTERADA\"') "
        "WHERE id = :i",
        i=victim["id"],
    )
    status, body = _integrity(
        client, auth_headers(AUDITOR), entity_type="customers", entity_id=str(chain["id"])
    )
    assert status == 200 and body["ok"] is False
    assert body["first_broken"] == {
        "audit_id": str(victim["audit_id"]),
        "reason": "row_hash_mismatch",
    }
    # also found by the global check, and the CLI exits non-zero
    assert _integrity(client, auth_headers(AUDITOR))[1]["ok"] is False
    result = app.test_cli_runner().invoke(args=["audit", "verify"])
    assert result.exit_code == 1
    assert (
        json.loads(result.output.splitlines()[0])["first_broken"]["reason"] == "row_hash_mismatch"
    )
    assert "alteraciones" in result.output


def test_altered_actor_is_detected(app, client, auth_headers, chain):
    victim = chain["rows"][3]
    tamper(
        app, "UPDATE audit_log SET actor_user_id = gen_random_uuid() WHERE id = :i", i=victim["id"]
    )
    _, body = _integrity(client, auth_headers(AUDITOR))
    assert body["first_broken"]["audit_id"] == str(victim["audit_id"])


def test_deleted_middle_row_is_detected(app, client, auth_headers, chain):
    middle, following = chain["rows"][2], chain["rows"][3]
    tamper(app, "DELETE FROM audit_log WHERE id = :i", i=middle["id"])
    status, body = _integrity(
        client, auth_headers(AUDITOR), entity_type="customers", entity_id=str(chain["id"])
    )
    assert status == 200 and body["ok"] is False
    assert body["checked"] == 4
    assert body["first_broken"] == {
        "audit_id": str(following["audit_id"]),
        "reason": "prev_hash_mismatch",
    }
    assert app.test_cli_runner().invoke(args=["audit", "verify"]).exit_code == 1


def test_deleted_first_row_is_detected(app, client, auth_headers, chain):
    first, second = chain["rows"][0], chain["rows"][1]
    tamper(app, "DELETE FROM audit_log WHERE id = :i", i=first["id"])
    _, body = _integrity(
        client, auth_headers(AUDITOR), entity_type="customers", entity_id=str(chain["id"])
    )
    assert body["ok"] is False
    assert body["first_broken"] == {
        "audit_id": str(second["audit_id"]),
        "reason": "prev_hash_mismatch",
    }


def test_forged_first_row_with_a_prev_hash_is_detected(app, client, auth_headers, chain):
    """The first row of a chain must have prev_hash NULL."""
    first = chain["rows"][0]
    tamper(app, "UPDATE audit_log SET prev_hash = repeat('b', 64) WHERE id = :i", i=first["id"])
    _, body = _integrity(client, auth_headers(AUDITOR))
    assert body["ok"] is False and body["first_broken"]["audit_id"] == str(first["audit_id"])


def test_reordered_rows_are_detected(app, client, auth_headers, chain):
    """Swapping the positions (ids) of two rows of the chain breaks the links."""
    a, b = chain["rows"][1], chain["rows"][2]
    tamper(app, "UPDATE audit_log SET id = -1 WHERE id = :a", a=a["id"])
    tamper(app, "UPDATE audit_log SET id = :a WHERE id = :b", a=a["id"], b=b["id"])
    tamper(app, "UPDATE audit_log SET id = :b WHERE id = -1", b=b["id"])
    _, body = _integrity(
        client, auth_headers(AUDITOR), entity_type="customers", entity_id=str(chain["id"])
    )
    assert body["ok"] is False and body["first_broken"]["reason"] == "prev_hash_mismatch"


def test_tampering_in_another_entity_does_not_flag_this_one(app, client, auth_headers, chain):
    other = uuid.uuid4()
    sql(
        app,
        "INSERT INTO customers (id, business_name, tax_identifier) VALUES (:i, 'Otra', 'CH-3')",
        i=other,
    )
    victim = entity_rows(app, "customers", other)[0]
    tamper(app, "UPDATE audit_log SET event_type = 'customers.hack' WHERE id = :i", i=victim["id"])
    headers = auth_headers(AUDITOR)
    _, ok_body = _integrity(client, headers, entity_type="customers", entity_id=str(chain["id"]))
    assert ok_body["ok"] is True
    assert (
        _integrity(client, headers, entity_type="customers", entity_id=str(other))[1]["ok"] is False
    )


def test_integrity_last_window_and_validation(client, auth_headers, chain):
    headers = auth_headers(AUDITOR)
    assert _integrity(client, headers, last=2)[1]["checked"] == 2
    for query in (
        {"last": 0},
        {"last": 10001},
        {"last": "x"},
        {"entity_type": "customers"},
        {"entity_id": str(chain["id"])},
        {"entity_id": "no-uuid", "entity_type": "customers"},
        {"foo": 1},
    ):
        status, body = _integrity(client, headers, **query)
        assert status == 422 and body["error"]["code"] == "validation_error", query


def test_cli_verify_requires_both_entity_options(app, chain):
    result = app.test_cli_runner().invoke(args=["audit", "verify", "--entity-type", "customers"])
    assert result.exit_code != 0 and "juntos" in result.output


# ------------------------------------------------------------------------------- permissions
def test_integrity_requires_audit_verify(client, auth_headers, make_user, chain):
    # AUDITOR and SUPER_ADMIN may verify...
    assert _integrity(client, auth_headers(AUDITOR))[0] == 200
    assert _integrity(client, auth_headers(ADMIN))[0] == 200
    # ...LOGISTICS_ADMIN reads the audit log but cannot verify it; supervisor / operator nothing.
    _, logistics = make_user("logadm@trace.local", role="LOGISTICS_ADMIN")
    status, body = _integrity(client, logistics)
    assert (status, body["error"]["code"]) == (403, "forbidden")
    assert body["error"]["details"]["required_permissions"] == ["audit.verify"]
    assert client.get(f"{API}/audit/events", headers=logistics).status_code == 200
    for email in ("supervisor@trace.local", "operador@trace.local"):
        assert _integrity(client, auth_headers(email))[0] == 403
    for email in ("cliente.andina@trace.local", "cliente.plata@trace.local"):
        status, body = _integrity(client, auth_headers(email))
        assert status == 403
    assert client.get(f"{API}/audit/integrity").status_code == 401


def test_scoped_verifier_only_checks_its_customers(app, client, auth_headers, make_user, demo_data):
    """An AUDITOR assigned to one customer verifies only that customer's rows."""
    reset_audit(app)
    andina, plata = demo_data["andina"], demo_data["plata"]
    for customer in (andina, plata):
        sql(app, "UPDATE customers SET notes = 'a' WHERE id = :i", i=customer)
        sql(app, "UPDATE customers SET notes = 'b' WHERE id = :i", i=customer)
    _, headers = make_user("aud.andina@trace.local", role="AUDITOR", role_scope=andina)
    status, body = _integrity(client, headers)
    scoped_rows = audit_count(app, "customer_id = :c", c=andina)
    assert scoped_rows >= 2
    assert (status, body["ok"], body["checked"]) == (200, True, scoped_rows)
    tamper(
        app,
        "UPDATE audit_log SET event_type = 'customers.hack' WHERE entity_id = :i",
        i=plata,
    )
    assert _integrity(client, headers)[1]["ok"] is True  # Plata's rows are out of its scope
    assert _integrity(client, auth_headers(AUDITOR))[1]["ok"] is False


# ------------------------------------------------------------------------------- concurrency
def test_concurrent_writes_to_one_entity_keep_a_single_linear_chain(app, demo_data):
    reset_audit(app)
    customer_id = demo_data["andina"]
    workers = 8
    barrier = threading.Barrier(workers)

    def task(index: int) -> None:
        with app.app_context():
            barrier.wait()
            db.session.execute(
                sa.text("UPDATE customers SET notes = :n WHERE id = :i"),
                {"n": f"hilo-{index}", "i": customer_id},
            )
            db.session.commit()
            db.session.remove()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(task, range(workers)))

    rows = entity_rows(app, "customers", customer_id)
    assert len(rows) == workers
    assert rows[0]["prev_hash"] is None
    assert [r["prev_hash"] for r in rows[1:]] == [r["row_hash"] for r in rows[:-1]]
    assert len({r["prev_hash"] for r in rows}) == workers  # no two rows share a parent (no fork)
    with app.app_context():
        from app.modules.audit.services import verify_chain

        result = verify_chain(entity_type="customers", entity_id=customer_id)
        db.session.remove()
    assert result == {"checked": workers, "ok": True, "first_broken": None}


def test_concurrent_api_updates_keep_the_chain_valid(app, demo_data):
    reset_audit(app)
    customer_id = demo_data["plata"]
    workers = 6
    barrier = threading.Barrier(workers)

    def task(index: int) -> int:
        headers = login_headers(app.test_client(), "admin@trace.local", DEMO_PASSWORD)
        client = app.test_client()
        barrier.wait()
        response = client.patch(
            f"{API}/customers/{customer_id}", json={"notes": f"api-{index}"}, headers=headers
        )
        return response.status_code

    with ThreadPoolExecutor(max_workers=workers) as pool:
        statuses = list(pool.map(task, range(workers)))
    assert statuses == [200] * workers
    rows = list(entity_rows(app, "customers", customer_id))
    assert len(rows) == workers
    assert [r["prev_hash"] for r in rows[1:]] == [r["row_hash"] for r in rows[:-1]]
    assert {r["actor_type"] for r in rows} == {"USER"}
    assert len({r["request_id"] for r in rows}) == workers
    headers = login_headers(app.test_client(), "auditor@trace.local")
    result = get(app.test_client(), "/audit/integrity", headers)
    assert result["ok"] is True


def test_assert_error_shape_of_integrity_403(client, auth_headers, chain):
    assert_error(
        client.get(f"{API}/audit/integrity", headers=auth_headers("supervisor@trace.local")),
        403,
        "forbidden",
    )
