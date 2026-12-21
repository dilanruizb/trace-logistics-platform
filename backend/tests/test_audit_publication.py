"""Etapa 9: publication of ``audit_log`` to MongoDB (``audit_events``): ``flask audit publish`` /
``reconcile`` / ``stats``. Idempotent upserts, watermark advanced only after Mongo confirms, rows
younger than 30 s held back, Mongo down => exit 1 without moving the watermark.

Uses the Mongo test database (``MONGO_DB`` ends in ``_test``; wiped by ``clean_db``).
"""

from __future__ import annotations

import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
import sqlalchemy as sa
from pymongo.errors import ServerSelectionTimeoutError

from app.core.events import AUDIT_EVENTS_COLLECTION
from app.extensions import db, mongo
from app.modules.audit import publication
from tests.audit_helpers import (
    age_audit_rows,
    audit_count,
    audit_rows,
    reset_audit,
    sql,
    tamper,
)
from tests.helpers import mongo_events

API = "/api/v1"
ROWS = 12


def _watermark(app) -> int:
    return int(sql(app, "SELECT last_audit_id FROM audit_publication WHERE id = 1"))


def _mongo_docs(app) -> dict[str, dict]:
    with app.app_context():
        return {d["_id"]: d for d in mongo.db[AUDIT_EVENTS_COLLECTION].find({})}


@pytest.fixture
def rows(app, clean_db):
    """``ROWS`` audit rows (one customer each), fresh (younger than 30 s), watermark at 0."""
    reset_audit(app)
    with app.app_context(), db.engine.begin() as connection:
        for index in range(ROWS):
            connection.execute(
                sa.text(
                    "INSERT INTO customers (id, business_name, tax_identifier) "
                    "VALUES (gen_random_uuid(), :n, :t)"
                ),
                {"n": f"Pub {index}", "t": f"PUB-{index}"},
            )
    assert audit_count(app) == ROWS
    return audit_rows(app)


def _cli(app, *args: str):
    return app.test_cli_runner().invoke(args=["audit", *args])


class _FailingMongo:
    """Stands in for the ``mongo`` extension: every ``bulk_write`` raises (or the n-th)."""

    def __init__(self, real, fail_from: int = 1, acknowledged: bool = True):
        self.real, self.fail_from, self.calls = real, fail_from, 0
        self.acknowledged = acknowledged
        outer = self

        class _Collection:
            def __init__(self, collection):
                self.collection = collection

            def bulk_write(self, operations, **kwargs):
                outer.calls += 1
                if outer.calls >= outer.fail_from:
                    if not outer.acknowledged:

                        class _Result:
                            acknowledged = False

                        return _Result()
                    raise ServerSelectionTimeoutError("mongo caído (simulado)")
                return self.collection.bulk_write(operations, **kwargs)

            def __getattr__(self, name):
                return getattr(self.collection, name)

        class _Db:
            def __getitem__(self, name):
                return _Collection(outer.real.db[name])

            def __getattr__(self, name):
                return getattr(outer.real.db, name)

        self.db = _Db()


# ------------------------------------------------------------------------------- age rule
def test_rows_younger_than_30_seconds_are_not_published(app, rows):
    result = _cli(app, "publish")
    assert result.exit_code == 0, result.output
    assert "Publicadas 0 fila(s)" in result.output and "recientes" in result.output
    assert _watermark(app) == 0
    assert _mongo_docs(app) == {}


def test_only_the_old_prefix_is_published_and_the_watermark_stops_there(app, rows):
    cutoff = rows[4]["id"]  # the first five rows are old; the rest are young
    tamper(
        app,
        "UPDATE audit_log SET occurred_at = occurred_at - interval '5 minutes' WHERE id <= :c",
        c=cutoff,
    )
    result = _cli(app, "publish")
    assert result.exit_code == 0, result.output
    assert "Publicadas 5 fila(s)" in result.output and "recientes" in result.output
    assert _watermark(app) == cutoff
    assert len(_mongo_docs(app)) == 5
    # the young rows are published once they age
    tamper(app, "UPDATE audit_log SET occurred_at = occurred_at - interval '5 minutes'")
    assert "Publicadas 7 fila(s)" in _cli(app, "publish").output
    assert _watermark(app) == rows[-1]["id"] and len(_mongo_docs(app)) == ROWS


# ------------------------------------------------------------------------------- publish
def test_publish_upserts_every_row_with_its_content(app, rows):
    age_audit_rows(app)
    result = _cli(app, "publish")
    assert result.exit_code == 0, result.output
    assert (
        f"Publicadas {ROWS} fila(s) en 1 lote(s); marca de agua = {rows[-1]['id']}" in result.output
    )
    assert _watermark(app) == rows[-1]["id"]
    docs = _mongo_docs(app)
    assert set(docs) == {str(r["audit_id"]) for r in audit_rows(app)}
    for row in audit_rows(app):
        doc = docs[str(row["audit_id"])]
        assert doc["id"] == row["id"] and doc["audit_id"] == str(row["audit_id"])
        assert doc["entity_type"] == "customers" and doc["entity_id"] == str(row["entity_id"])
        assert doc["event_type"] == "customers.created" and doc["operation"] == "INSERT"
        assert doc["row_hash"] == row["row_hash"] and doc["prev_hash"] is None
        assert doc["changes"]["business_name"] == row["changes"]["business_name"]
        assert doc["source"] == "UNKNOWN" and doc["actor_type"] == "SYSTEM"
        assert doc["customer_id"] == str(row["customer_id"])
        assert doc["published_at"] is not None


def test_publish_is_idempotent_two_runs_same_count(app, rows):
    age_audit_rows(app)
    first = _cli(app, "publish")
    count_after_first = len(_mongo_docs(app))
    published_at = {k: v["published_at"] for k, v in _mongo_docs(app).items()}
    second = _cli(app, "publish")
    assert first.exit_code == second.exit_code == 0
    assert "Publicadas 0 fila(s)" in second.output
    assert len(_mongo_docs(app)) == count_after_first == ROWS
    # even replaying the whole log (watermark rewound) creates no duplicates and keeps published_at
    tamper(app, "UPDATE audit_publication SET last_audit_id = 0 WHERE id = 1")
    replay = _cli(app, "publish")
    assert f"Publicadas {ROWS} fila(s)" in replay.output
    docs = _mongo_docs(app)
    assert len(docs) == ROWS
    assert {k: v["published_at"] for k, v in docs.items()} == published_at
    with app.app_context():
        assert mongo.db[AUDIT_EVENTS_COLLECTION].count_documents({}) == ROWS


def test_publish_in_batches_resumes_from_the_watermark(app, rows):
    age_audit_rows(app)
    result = _cli(app, "publish", "--batch", "5", "--max-batches", "2")
    assert result.exit_code == 0, result.output
    assert "Publicadas 10 fila(s) en 2 lote(s)" in result.output
    assert _watermark(app) == rows[9]["id"] and len(_mongo_docs(app)) == 10
    result = _cli(app, "publish", "--batch", "5")
    assert "Publicadas 2 fila(s) en 1 lote(s)" in result.output
    assert _watermark(app) == rows[-1]["id"] and len(_mongo_docs(app)) == ROWS
    assert _cli(app, "publish", "--batch", "0").exit_code != 0  # out of range


def test_new_changes_after_a_publication_are_picked_up_next_time(app, rows):
    age_audit_rows(app)
    _cli(app, "publish")
    sql(app, "UPDATE customers SET notes = 'n' WHERE tax_identifier = 'PUB-0'")
    assert "Publicadas 0 fila(s)" in _cli(app, "publish").output  # the new row is still young
    tamper(
        app,
        "UPDATE audit_log SET occurred_at = occurred_at - interval '5 minutes' WHERE id > :m",
        m=rows[-1]["id"],
    )
    assert "Publicadas 1 fila(s)" in _cli(app, "publish").output
    assert len(_mongo_docs(app)) == ROWS + 1


# ------------------------------------------------------------------------------- Mongo failures
def test_mongo_down_exits_1_and_does_not_advance_the_watermark(app, rows, monkeypatch):
    age_audit_rows(app)
    monkeypatch.setattr(publication, "mongo", _FailingMongo(mongo))
    result = _cli(app, "publish")
    assert result.exit_code == 1
    assert "Publicación interrumpida" in result.output and "marca no avanzó" in result.output
    assert _watermark(app) == 0
    monkeypatch.undo()
    assert _mongo_docs(app) == {}
    # nothing was lost: the next run publishes everything
    result = _cli(app, "publish")
    assert result.exit_code == 0 and f"Publicadas {ROWS} fila(s)" in result.output
    assert len(_mongo_docs(app)) == ROWS and _watermark(app) == rows[-1]["id"]


def test_watermark_only_covers_batches_mongo_confirmed(app, rows, monkeypatch):
    age_audit_rows(app)
    monkeypatch.setattr(publication, "mongo", _FailingMongo(mongo, fail_from=2))
    result = _cli(app, "publish", "--batch", "5")
    assert result.exit_code == 1
    assert _watermark(app) == rows[4]["id"]  # first batch confirmed, second not
    monkeypatch.undo()
    assert len(_mongo_docs(app)) == 5
    result = _cli(app, "publish", "--batch", "5")
    assert result.exit_code == 0 and "Publicadas 7 fila(s)" in result.output
    assert len(_mongo_docs(app)) == ROWS


def test_unacknowledged_write_does_not_advance_the_watermark(app, rows, monkeypatch):
    age_audit_rows(app)
    monkeypatch.setattr(publication, "mongo", _FailingMongo(mongo, acknowledged=False))
    result = _cli(app, "publish")
    assert result.exit_code == 1 and _watermark(app) == 0


def test_mongo_down_never_blocks_the_business_transaction(app, rows, monkeypatch):
    """The audit trail is PostgreSQL: a broken Mongo cannot make a write fail or vanish."""
    monkeypatch.setattr(publication, "mongo", _FailingMongo(mongo))
    before = audit_count(app)
    sql(
        app,
        "INSERT INTO customers (id, business_name, tax_identifier) "
        "VALUES (gen_random_uuid(), 'X', 'MG-2')",
    )
    assert audit_count(app) == before + 1


# ------------------------------------------------------------------------------- reconcile
def test_reconcile_republishes_missing_and_different_documents(app, rows):
    age_audit_rows(app)
    _cli(app, "publish")
    stored = audit_rows(app)
    with app.app_context():
        collection = mongo.db[AUDIT_EVENTS_COLLECTION]
        collection.delete_many(
            {"_id": {"$in": [str(stored[0]["audit_id"]), str(stored[7]["audit_id"])]}}
        )
        collection.update_one({"_id": str(stored[3]["audit_id"])}, {"$set": {"row_hash": "0" * 64}})
        assert collection.count_documents({}) == ROWS - 2
    watermark = _watermark(app)

    result = _cli(app, "reconcile", "--from-id", "1", "--to-id", str(stored[-1]["id"]))
    assert result.exit_code == 0, result.output
    assert f"Revisadas {ROWS}; faltantes 2; con hash distinto 1; republicadas 3." in result.output
    docs = _mongo_docs(app)
    assert len(docs) == ROWS
    assert docs[str(stored[3]["audit_id"])]["row_hash"] == stored[3]["row_hash"]
    assert _watermark(app) == watermark  # reconcile never moves it
    again = _cli(app, "reconcile", "--from-id", "1", "--to-id", str(stored[-1]["id"]))
    assert "faltantes 0; con hash distinto 0; republicadas 0." in again.output


def test_reconcile_respects_the_range_and_validates_it(app, rows):
    age_audit_rows(
        app
    )  # nothing published yet: reconcile also publishes young/old rows of its range
    stored = audit_rows(app)
    result = _cli(
        app, "reconcile", "--from-id", str(stored[2]["id"]), "--to-id", str(stored[5]["id"])
    )
    assert "Revisadas 4; faltantes 4" in result.output
    assert len(_mongo_docs(app)) == 4 and _watermark(app) == 0
    bad = _cli(app, "reconcile", "--from-id", "5", "--to-id", "2")
    assert bad.exit_code != 0 and "no puede ser mayor" in bad.output
    assert _cli(app, "reconcile", "--from-id", "0", "--to-id", "2").exit_code != 0
    assert _cli(app, "reconcile", "--to-id", "2").exit_code != 0


def test_reconcile_with_mongo_down_exits_1(app, rows, monkeypatch):
    monkeypatch.setattr(publication, "mongo", _FailingMongo(mongo))
    result = _cli(app, "reconcile", "--from-id", "1", "--to-id", str(rows[-1]["id"]))
    assert result.exit_code == 1


# ---------------------------------------------------------------------------- stats / concurrency
def test_stats_reports_counters_and_mongo_documents(app, rows):
    age_audit_rows(app)
    before = json.loads(_cli(app, "stats").output)
    assert before["total"] == ROWS and before["watermark"] == 0
    assert before["pending"] == ROWS and before["pending_publishable"] == ROWS
    assert before["by_source"] == {"UNKNOWN": ROWS} and before["by_actor_type"] == {"SYSTEM": ROWS}
    assert before["mongo_documents"] == 0
    _cli(app, "publish")
    after = json.loads(_cli(app, "stats").output)
    assert after["watermark"] == after["last_id"] == rows[-1]["id"]
    assert after["pending"] == 0 and after["mongo_documents"] == ROWS


def test_concurrent_publishers_do_not_duplicate_or_skip(app, rows):
    age_audit_rows(app)
    barrier = threading.Barrier(3)

    def run(_: int):
        with app.app_context():
            barrier.wait()
            try:
                return publication.publish(batch_size=4)
            finally:
                db.session.remove()

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(run, range(3)))
    assert sum(r.published for r in results) == ROWS  # each row was published exactly once
    assert len(_mongo_docs(app)) == ROWS and _watermark(app) == rows[-1]["id"]


# ------------------------------------------------------------------------------- legacy events
def test_publication_does_not_touch_the_legacy_mongo_events(demo_data, app, client, admin_headers):
    """``events`` / ``integration_logs`` (Etapas 2-8) are untouched by the audit publication."""
    response = client.post(
        f"{API}/customers",
        json={"business_name": "Evento previo", "tax_identifier": "EV-1"},
        headers=admin_headers,
    )
    assert response.status_code == 201
    with app.app_context():
        legacy_before = list(mongo.db["events"].find({}).sort("_id", 1))
        names_before = set(mongo.db.list_collection_names())
    assert legacy_before and mongo_events("customer.created")
    age_audit_rows(app)
    assert _cli(app, "publish").exit_code == 0
    reconcile = _cli(app, "reconcile", "--from-id", "1", "--to-id", str(audit_count(app) + 5))
    assert reconcile.exit_code == 0
    with app.app_context():
        legacy_after = list(mongo.db["events"].find({}).sort("_id", 1))
        names_after = set(mongo.db.list_collection_names())
    assert legacy_after == legacy_before
    assert names_after - names_before <= {AUDIT_EVENTS_COLLECTION}
    assert AUDIT_EVENTS_COLLECTION in names_after
    assert mongo_events("customer.created")[0]["customer_id"] == response.get_json()["id"]
    # the audit event of the same change is a different document in a different collection
    with app.app_context():
        assert (
            mongo.db[AUDIT_EVENTS_COLLECTION].count_documents(
                {"entity_id": response.get_json()["id"]}
            )
            == 1
        )


def test_published_changes_never_contain_secrets(app, demo_data):
    age_audit_rows(app)
    assert _cli(app, "publish").exit_code == 0
    docs = _mongo_docs(app).values()
    users = [d for d in docs if d["entity_type"] == "users"]
    assert users
    for doc in docs:
        assert "password_hash" not in doc["changes"]
        assert "$argon" not in json.dumps(doc, default=str)
    assert all(
        d["redacted_columns"] == ["password_hash"] for d in users if d["operation"] == "INSERT"
    )


def test_publication_keeps_a_unique_id_per_audit_row(app, rows):
    age_audit_rows(app)
    _cli(app, "publish")
    with app.app_context():
        collection = mongo.db[AUDIT_EVENTS_COLLECTION]
        assert len(collection.distinct("_id")) == collection.count_documents({}) == ROWS
        assert str(uuid.UUID(collection.find_one({})["_id"]))  # _id is the audit_id (uuid text)
