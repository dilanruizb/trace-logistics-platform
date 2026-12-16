"""MongoDB event store: what is recorded, and that Mongo failures never break the operation."""

from __future__ import annotations

import uuid

import pytest
from pymongo.errors import PyMongoError, ServerSelectionTimeoutError

from app.core import events as events_module
from app.core.events import EventStore, IntegrationLogStore, ensure_indexes
from app.extensions import mongo
from tests.helpers import ADMIN, assert_error, mongo_events


class _BrokenCollection:
    def insert_one(self, *_args, **_kwargs):
        raise ServerSelectionTimeoutError("mongo down")


class _BrokenDatabase:
    def __getitem__(self, _name):
        return _BrokenCollection()


@pytest.fixture
def mongo_down(monkeypatch):
    """Make every Mongo write fail (and the health ping)."""

    class _BrokenMongo:
        db = _BrokenDatabase()

        def ping(self):
            raise ServerSelectionTimeoutError("mongo down")

    monkeypatch.setattr(events_module, "mongo", _BrokenMongo())
    monkeypatch.setattr(mongo, "ping", _BrokenMongo().ping)


@pytest.mark.usefixtures("clean_db")
def test_health_reports_mongo_up(client):
    assert client.get("/api/v1/health").get_json()["services"]["mongodb"] == "up"


@pytest.mark.usefixtures("clean_db", "mongo_down")
def test_health_reports_mongo_down(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.get_json()["services"]["mongodb"] == "down"


@pytest.mark.usefixtures("clean_db")
def test_event_store_record_document(app):
    actor, customer = uuid.uuid4(), uuid.uuid4()
    with app.test_request_context("/x", headers={"X-Request-ID": "req-42", "User-Agent": "qa"}):
        ok = EventStore.record(
            "qa.event",
            actor_user_id=actor,
            customer_id=customer,
            payload={"ids": {uuid.uuid4()}, "nested": {"id": customer}},
        )
    assert ok is True
    [event] = mongo_events("qa.event")
    assert event["actor_user_id"] == str(actor)
    assert event["customer_id"] == str(customer)
    assert event["payload"]["nested"]["id"] == str(customer)
    assert isinstance(event["payload"]["ids"][0], str)
    assert event["user_agent"] == "qa"
    assert {"event_id", "occurred_at", "request_id", "ip_address"} <= set(event)


@pytest.mark.usefixtures("clean_db")
def test_event_store_outside_request(app):
    assert EventStore.record("qa.cli") is True
    [event] = mongo_events("qa.cli")
    assert event["request_id"] is None and event["actor_user_id"] is None


@pytest.mark.usefixtures("clean_db", "mongo_down")
def test_event_store_failure_returns_false(app, caplog):
    with caplog.at_level("WARNING"):
        assert EventStore.record("qa.event") is False
        assert IntegrationLogStore.record("erp", "inbound", payload={"a": 1}) is False
    assert "Event store write failed" in caplog.text


@pytest.mark.usefixtures("clean_db")
def test_event_store_swallows_pymongo_errors(monkeypatch):
    class _Failing:
        def __getitem__(self, _name):
            class _C:
                def insert_one(self, *_a, **_k):
                    raise PyMongoError("boom")

            return _C()

    class _M:
        db = _Failing()

    monkeypatch.setattr(events_module, "mongo", _M())
    assert EventStore.record("qa.event") is False


@pytest.mark.usefixtures("demo_data")
def test_login_is_recorded(client, login):
    user = login(ADMIN).get_json()["user"]

    [event] = mongo_events("auth.login_succeeded")
    assert event["actor_user_id"] == user["id"]
    assert event["customer_id"] is None


@pytest.mark.usefixtures("demo_data", "mongo_down")
def test_login_and_business_operations_work_when_mongo_is_down(client, login):
    response = login(ADMIN)
    assert response.status_code == 200
    headers = {"Authorization": f"Bearer {response.get_json()['access_token']}"}

    # Failed login: still a clean 401, not a 500.
    assert_error(login(ADMIN, "Bad-password-1"), 401, "invalid_credentials")
    # Writes that emit audit events still commit in PostgreSQL.
    r = client.post(
        "/api/v1/customers",
        json={"business_name": "Sin Mongo SA", "tax_identifier": "30-5"},
        headers=headers,
    )
    assert r.status_code == 201
    page = client.get("/api/v1/customers?q=Sin Mongo", headers=headers).get_json()
    assert page["total"] == 1


@pytest.mark.usefixtures("clean_db")
def test_integration_log_store(app):
    assert IntegrationLogStore.record(
        "erp",
        "inbound",
        customer_id=uuid.uuid4(),
        payload={"sku": "A"},
        status="ok",
        correlation_id="c-1",
    )
    [log] = list(mongo.db["integration_logs"].find({}, {"_id": 0}))
    assert (
        log["source"] == "erp" and log["payload"] == {"sku": "A"} and log["correlation_id"] == "c-1"
    )


@pytest.mark.usefixtures("clean_db")
def test_ensure_indexes_is_idempotent(app):
    first = ensure_indexes()
    second = ensure_indexes()
    assert first == second
    names = set(mongo.db["events"].index_information())
    assert {"uq_event_id", "ix_type_time", "ix_customer_time"} <= names


@pytest.mark.usefixtures("demo_data")
def test_mongo_holds_no_transactional_data(client, login):
    """Only events/integration logs live in Mongo (no users, customers, sessions...)."""
    login(ADMIN)
    assert set(mongo.db.list_collection_names()) <= {"events", "integration_logs"}
