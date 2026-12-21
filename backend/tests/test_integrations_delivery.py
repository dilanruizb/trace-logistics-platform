"""Outbound webhook delivery against a real local HTTP receiver: HMAC signature and headers,
retries with backoff, FAILED at the maximum, manual retry, /test, /status and secret hygiene."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
import uuid

import pytest

from app.extensions import mongo
from tests.audit_helpers import audit_rows
from tests.helpers import assert_error
from tests.incidents_helpers import new_incident, types_by_code
from tests.notifications_helpers import (
    API,
    WebhookReceiver,
    closed_port,
    db_exec,
    db_rows,
    db_scalar,
    dispatch,
    make_due,
    outbox,
)

pytestmark = pytest.mark.usefixtures("demo_data")

SECRET_ENV = "QA_HOOK_SECRET"
SECRET = "qa-webhook-secret-NEVER-LEAK-77c1"


@pytest.fixture(autouse=True)
def _env(app, monkeypatch):
    monkeypatch.setenv(SECRET_ENV, SECRET)
    app.config["INTEGRATIONS_ALLOW_PRIVATE_HOSTS"] = True  # the receiver listens on 127.0.0.1


@pytest.fixture
def log_lines():
    """Every log record (message, extras and traceback) emitted during the test."""
    lines: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(self.format(record) + " " + json.dumps(vars(record), default=str))

    handler = Capture(level=logging.DEBUG)
    handler.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    previous = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    yield lines
    root.removeHandler(handler)
    root.setLevel(previous)


def make_endpoint(client, headers, customer_id, url, **extra):
    data = {
        "customer_id": str(customer_id),
        "name": f"Hook {uuid.uuid4().hex[:6]}",
        "url": url,
        "event_types": ["incident.opened"],
        "secret_env": SECRET_ENV,
        "is_active": True,
        **extra,
    }
    response = client.post(f"{API}/integrations/endpoints", json=data, headers=headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def open_incident(client, headers, customer_id):
    types = types_by_code(client, headers)
    return new_incident(client, headers, types["DELAY"]["id"], customer_id)


def deliveries(app, **where):
    clause = " AND ".join(f"{k} = :{k}" for k in where) or "true"
    return db_rows(
        app,
        f"SELECT * FROM integration_deliveries WHERE {clause} ORDER BY created_at",  # noqa: S608
        **where,
    )


def expected_signature(secret: str, timestamp: str, body: bytes) -> str:
    return (
        "sha256="
        + hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    )


# --------------------------------------------------------------------------- signed delivery
def test_event_is_delivered_with_a_valid_hmac_signature_and_headers(
    client, app, admin_headers, demo_data
):
    with WebhookReceiver() as receiver:
        endpoint = make_endpoint(client, admin_headers, demo_data["andina"], receiver.url)
        incident = open_incident(client, admin_headers, demo_data["andina"])
        result = dispatch(app)
        assert result["fan_out"]["webhook_deliveries"] == 1
        assert result["webhooks"] == {"sent": 1, "skipped": 0, "retry": 0, "failed": 0}
        assert len(receiver.requests) == 1
        request = receiver.requests[0]

    assert request["path"] == "/hook"
    headers = {k.lower(): v for k, v in request["headers"].items()}
    outbox_row = outbox(app, "incident.opened")[0]
    assert headers["content-type"] == "application/json"
    assert headers["user-agent"] == "TRACE-Webhook/1.0"
    assert headers["x-trace-event-type"] == "incident.opened"
    assert headers["x-trace-event-id"] == str(outbox_row["id"])
    assert abs(int(headers["x-trace-timestamp"]) - time.time()) < 60
    # signature = sha256= HMAC(secret, "<timestamp>.<raw body>")
    assert headers["x-trace-signature"] == expected_signature(
        SECRET, headers["x-trace-timestamp"], request["body"]
    )
    assert headers["x-trace-signature"] != expected_signature(
        "other-secret", headers["x-trace-timestamp"], request["body"]
    )
    # tampering with the body or the timestamp invalidates it
    assert headers["x-trace-signature"] != expected_signature(
        SECRET, headers["x-trace-timestamp"], request["body"] + b" "
    )
    assert headers["x-trace-signature"] != expected_signature(SECRET, "1", request["body"])

    payload = json.loads(request["body"])
    assert payload["id"] == str(outbox_row["id"]) and payload["event_type"] == "incident.opened"
    assert payload["customer_id"] == str(demo_data["andina"])
    assert payload["entity"] == {"type": "incident", "id": incident["id"]}
    assert payload["data"]["number"] == incident["number"]
    assert payload["occurred_at"]
    assert SECRET not in request["body"].decode()

    row = deliveries(app, endpoint_id=endpoint["id"])[0]
    assert (row["status"], row["attempts"], row["last_status_code"], row["last_error"]) == (
        "SENT",
        1,
        200,
        None,
    )
    assert row["next_attempt_at"] is None
    # idempotent: another round does not post it again
    with WebhookReceiver() as other:
        dispatch(app, rounds=2)
        assert other.requests == []
    assert len(deliveries(app)) == 1


def test_webhooks_only_go_to_active_subscribed_endpoints_of_the_events_customer(
    client, app, admin_headers, demo_data
):
    with (
        WebhookReceiver() as mine,
        WebhookReceiver() as plata,
        WebhookReceiver() as off,
        WebhookReceiver() as other_event,
    ):
        make_endpoint(client, admin_headers, demo_data["andina"], mine.url, name="mine")
        make_endpoint(client, admin_headers, demo_data["plata"], plata.url, name="plata")
        make_endpoint(
            client, admin_headers, demo_data["andina"], off.url, name="off", is_active=False
        )
        make_endpoint(
            client,
            admin_headers,
            demo_data["andina"],
            other_event.url,
            name="other",
            event_types=["shipment.dispatched"],
        )
        open_incident(client, admin_headers, demo_data["andina"])
        dispatch(app)
        assert len(mine.requests) == 1
        assert plata.requests == [] and off.requests == [] and other_event.requests == []
    assert len(deliveries(app)) == 1
    # Customer B's event is delivered only to B's endpoint and carries no A data.
    with WebhookReceiver() as plata2, WebhookReceiver() as mine2:
        db_exec(app, "DELETE FROM integration_deliveries")
        db_exec(app, "UPDATE integration_endpoints SET url = :u WHERE name = 'plata'", u=plata2.url)
        db_exec(app, "UPDATE integration_endpoints SET url = :u WHERE name = 'mine'", u=mine2.url)
        open_incident(client, admin_headers, demo_data["plata"])
        dispatch(app)
        assert mine2.requests == [] and len(plata2.requests) == 1
        body = plata2.requests[0]["body"].decode()
        assert str(demo_data["andina"]) not in body and str(demo_data["plata"]) in body


def test_deactivating_an_endpoint_after_enqueue_skips_the_delivery(
    client, app, admin_headers, demo_data
):
    with WebhookReceiver() as receiver:
        endpoint = make_endpoint(client, admin_headers, demo_data["andina"], receiver.url)
        open_incident(client, admin_headers, demo_data["andina"])
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("app.modules.notifications.dispatcher.deliver_webhooks", lambda size: {})
            dispatch(app)  # fan-out only: delivery PENDING
        client.patch(
            f"{API}/integrations/endpoints/{endpoint['id']}",
            json={"is_active": False},
            headers=admin_headers,
        )
        result = dispatch(app)
        assert result["webhooks"]["skipped"] == 1 and receiver.requests == []
    row = deliveries(app)[0]
    assert row["status"] == "SKIPPED" and "inactivo" in row["last_error"]


def test_delivery_is_skipped_if_the_event_does_not_belong_to_the_endpoint_customer(
    client, app, admin_headers, demo_data
):
    """Tenant guard of the dispatcher: even a tampered outbox row never reaches another customer."""
    with WebhookReceiver() as receiver:
        make_endpoint(client, admin_headers, demo_data["andina"], receiver.url)
        open_incident(client, admin_headers, demo_data["andina"])
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("app.modules.notifications.dispatcher.deliver_webhooks", lambda size: {})
            dispatch(app)
        db_exec(app, "UPDATE notification_outbox SET customer_id = :c", c=demo_data["plata"])
        result = dispatch(app)
        assert result["webhooks"]["skipped"] == 1 and receiver.requests == []
    assert "inconsistente" in deliveries(app)[0]["last_error"]


# --------------------------------------------------------------------------- retries
def test_server_errors_are_retried_with_backoff_and_then_succeed(
    client, app, admin_headers, demo_data
):
    with WebhookReceiver([500, 503, 200]) as receiver:
        make_endpoint(client, admin_headers, demo_data["andina"], receiver.url)
        open_incident(client, admin_headers, demo_data["andina"])

        assert dispatch(app)["webhooks"]["retry"] == 1
        row = deliveries(app)[0]
        assert (row["status"], row["attempts"], row["last_status_code"]) == ("PENDING", 1, 500)
        assert row["last_error"] == "HTTP 500"
        wait = float(
            db_scalar(
                app,
                "SELECT extract(epoch FROM next_attempt_at - now()) FROM integration_deliveries",
            )
        )
        assert 20 <= wait <= 30

        # not due: no new request
        dispatch(app)
        assert len(receiver.requests) == 1

        make_due(app, "integration_deliveries")
        assert dispatch(app)["webhooks"]["retry"] == 1
        row = deliveries(app)[0]
        assert (row["attempts"], row["last_status_code"]) == (2, 503)
        wait = float(
            db_scalar(
                app,
                "SELECT extract(epoch FROM next_attempt_at - now()) FROM integration_deliveries",
            )
        )
        assert 50 <= wait <= 60

        make_due(app, "integration_deliveries")
        assert dispatch(app)["webhooks"]["sent"] == 1
        row = deliveries(app)[0]
        assert (row["status"], row["attempts"], row["last_status_code"], row["last_error"]) == (
            "SENT",
            3,
            200,
            None,
        )
        assert len(receiver.requests) == 3
        ids = {r["headers"]["X-Trace-Event-Id"] for r in receiver.requests}
        assert len(ids) == 1  # the receiver can deduplicate by event id
        timestamps = [r["headers"]["X-Trace-Timestamp"] for r in receiver.requests]
        assert len(timestamps) == 3


def test_failed_at_the_maximum_attempts_and_manual_retry(client, app, admin_headers, demo_data):
    app.config["NOTIFY_MAX_ATTEMPTS"] = 2
    with WebhookReceiver([500, 500, 500, 200]) as receiver:
        make_endpoint(client, admin_headers, demo_data["andina"], receiver.url)
        open_incident(client, admin_headers, demo_data["andina"])
        dispatch(app)
        delivery_id = str(deliveries(app)[0]["id"])

        # 409 while it is not FAILED (PENDING)
        assert_error(
            client.post(
                f"{API}/integrations/deliveries/{delivery_id}/retry", headers=admin_headers
            ),
            409,
            "delivery_not_retryable",
        )
        make_due(app, "integration_deliveries")
        assert dispatch(app)["webhooks"]["failed"] == 1
        row = deliveries(app)[0]
        assert (row["status"], row["attempts"], row["next_attempt_at"]) == ("FAILED", 2, None)
        # terminal: never retried by itself
        make_due(app, "integration_deliveries")
        dispatch(app)
        assert len(receiver.requests) == 2

        listing = client.get(
            f"{API}/integrations/deliveries?status=FAILED", headers=admin_headers
        ).get_json()
        assert listing["total"] == 1
        item = listing["items"][0]
        assert item["event_type"] == "incident.opened" and item["endpoint_name"]
        assert item["status"] == "FAILED" and item["last_status_code"] == 500

        retried = client.post(
            f"{API}/integrations/deliveries/{delivery_id}/retry", headers=admin_headers
        )
        assert retried.status_code == 200, retried.get_json()
        assert retried.get_json()["status"] == "PENDING" and retried.get_json()["attempts"] == 0
        # second retry request right away: it is PENDING now -> 409
        assert_error(
            client.post(
                f"{API}/integrations/deliveries/{delivery_id}/retry", headers=admin_headers
            ),
            409,
            "delivery_not_retryable",
        )
        dispatch(app)  # still 500 (third scripted response)
        assert deliveries(app)[0]["attempts"] == 1
        make_due(app, "integration_deliveries")
        assert dispatch(app)["webhooks"]["sent"] == 1  # 200 at last
    assert deliveries(app)[0]["status"] == "SENT"
    assert_error(
        client.post(f"{API}/integrations/deliveries/{delivery_id}/retry", headers=admin_headers),
        409,
        "delivery_not_retryable",
    )
    assert_error(
        client.post(f"{API}/integrations/deliveries/{uuid.uuid4()}/retry", headers=admin_headers),
        404,
    )


def test_retry_of_another_customers_delivery_is_404_for_a_scoped_user(
    client, app, admin_headers, make_user, demo_data
):
    app.config["NOTIFY_MAX_ATTEMPTS"] = 1
    with WebhookReceiver([500]) as receiver:
        make_endpoint(client, admin_headers, demo_data["plata"], receiver.url)
        open_incident(client, admin_headers, demo_data["plata"])
        dispatch(app)
    delivery = deliveries(app)[0]
    assert delivery["status"] == "FAILED"
    _, scoped = make_user(
        "scoped-retry@qa.test", ["integrations.manage"], role_scope=demo_data["andina"]
    )
    assert_error(
        client.post(f"{API}/integrations/deliveries/{delivery['id']}/retry", headers=scoped), 404
    )
    assert client.get(f"{API}/integrations/deliveries", headers=scoped).get_json()["total"] == 0
    assert_error(
        client.get(
            f"{API}/integrations/deliveries?customer_id={demo_data['plata']}", headers=scoped
        ),
        403,
        "customer_scope_violation",
    )
    assert deliveries(app)[0]["status"] == "FAILED"  # untouched
    assert (
        client.post(
            f"{API}/integrations/deliveries/{delivery['id']}/retry", headers=admin_headers
        ).status_code
        == 200
    )


def test_timeouts_connection_errors_and_missing_secrets_are_failures_not_successes(
    client, app, admin_headers, demo_data, monkeypatch
):
    app.config["NOTIFY_TIMEOUT_SECONDS"] = 1
    with WebhookReceiver([200], delay=2.5) as slow:
        make_endpoint(client, admin_headers, demo_data["andina"], slow.url, name="slow")
        open_incident(client, admin_headers, demo_data["andina"])
        started = time.monotonic()
        assert dispatch(app)["webhooks"]["retry"] == 1
        assert time.monotonic() - started < 2.4  # gave up after the 1 s timeout
    row = deliveries(app)[0]
    assert row["status"] == "PENDING" and row["last_status_code"] is None
    assert "Tiempo de espera" in row["last_error"]

    db_exec(app, "DELETE FROM integration_deliveries")
    db_exec(
        app, "UPDATE integration_endpoints SET url = :u", u=f"http://127.0.0.1:{closed_port()}/x"
    )
    db_exec(app, "UPDATE notification_outbox SET processed_at = NULL")
    dispatch(app)
    row = deliveries(app)[0]
    assert row["status"] == "PENDING" and "Error de conexión" in row["last_error"]

    # The secret variable disappears from the server: failure, nothing posted.
    with WebhookReceiver() as receiver:
        db_exec(app, "DELETE FROM integration_deliveries")
        db_exec(app, "UPDATE integration_endpoints SET url = :u", u=receiver.url)
        db_exec(app, "UPDATE notification_outbox SET processed_at = NULL")
        monkeypatch.delenv(SECRET_ENV)
        dispatch(app)
        assert receiver.requests == []
    row = deliveries(app)[0]
    assert row["status"] == "PENDING" and "secret_env" in row["last_error"]
    assert SECRET not in str(row)


def test_redirects_are_never_followed(client, app, admin_headers, demo_data):
    with WebhookReceiver() as target, WebhookReceiver() as redirector:
        redirector.responses = [302]
        redirector.location = target.url
        make_endpoint(client, admin_headers, demo_data["andina"], redirector.url)
        open_incident(client, admin_headers, demo_data["andina"])
        dispatch(app)
        assert len(redirector.requests) == 1
        assert target.requests == []  # the Location was not requested
    row = deliveries(app)[0]
    assert row["status"] == "PENDING" and row["last_status_code"] == 302
    assert "redirección no seguida" in row["last_error"]


def test_destination_is_revalidated_at_delivery_time(client, app, admin_headers, demo_data):
    """If the private-hosts flag is off when the delivery runs, nothing is sent."""
    with WebhookReceiver() as receiver:
        make_endpoint(client, admin_headers, demo_data["andina"], receiver.url)
        open_incident(client, admin_headers, demo_data["andina"])
        app.config["INTEGRATIONS_ALLOW_PRIVATE_HOSTS"] = False
        dispatch(app)
        assert receiver.requests == []
    row = deliveries(app)[0]
    assert row["status"] == "PENDING" and "no está permitido" in row["last_error"]


# --------------------------------------------------------------------------- /test and /status
def test_ping_sends_a_real_signed_event_and_reports_the_real_result(
    client, app, admin_headers, demo_data
):
    with WebhookReceiver([200, 500]) as receiver:
        endpoint = make_endpoint(client, admin_headers, demo_data["andina"], receiver.url)
        url = f"{API}/integrations/endpoints/{endpoint['id']}/test"
        ok = client.post(url, headers=admin_headers)
        assert ok.status_code == 200, ok.get_json()
        result = ok.get_json()
        assert result["ok"] is True and result["status_code"] == 200 and result["error"] is None
        assert result["duration_ms"] >= 0 and uuid.UUID(result["event_id"])
        request = receiver.requests[0]
        headers = {k.lower(): v for k, v in request["headers"].items()}
        assert headers["x-trace-event-type"] == "ping"
        assert headers["x-trace-event-id"] == result["event_id"]
        assert headers["x-trace-signature"] == expected_signature(
            SECRET, headers["x-trace-timestamp"], request["body"]
        )
        assert json.loads(request["body"])["event_type"] == "ping"

        bad = client.post(url, headers=admin_headers).get_json()
        assert bad["ok"] is False and bad["status_code"] == 500 and bad["error"] == "HTTP 500"
    # A ping is not a delivery: nothing queued, nothing in the outbox.
    assert deliveries(app) == [] and outbox(app) == []

    refused = f"http://127.0.0.1:{closed_port()}/x"
    db_exec(app, "UPDATE integration_endpoints SET url = :u", u=refused)
    down = client.post(url, headers=admin_headers).get_json()
    assert down["ok"] is False and down["status_code"] is None and "conexión" in down["error"]


def test_ping_without_the_secret_variable_fails_honestly(
    client, app, admin_headers, demo_data, monkeypatch
):
    with WebhookReceiver() as receiver:
        endpoint = make_endpoint(client, admin_headers, demo_data["andina"], receiver.url)
        monkeypatch.delenv(SECRET_ENV)
        result = client.post(
            f"{API}/integrations/endpoints/{endpoint['id']}/test", headers=admin_headers
        ).get_json()
        assert result["ok"] is False and "secret_env" in result["error"]
        assert receiver.requests == []
        listed = client.get(f"{API}/integrations/endpoints", headers=admin_headers).get_json()
        assert listed["items"][0]["secret_configured"] is False


def test_status_reports_what_is_really_configured(client, app, admin_headers, demo_data):
    with WebhookReceiver([500]) as receiver:
        make_endpoint(client, admin_headers, demo_data["andina"], receiver.url, name="a1")
        make_endpoint(
            client, admin_headers, demo_data["andina"], receiver.url, name="a2", is_active=False
        )
        make_endpoint(client, admin_headers, demo_data["plata"], receiver.url, name="p1")
        open_incident(client, admin_headers, demo_data["andina"])
        before = client.get(f"{API}/integrations/status", headers=admin_headers).get_json()
        assert before["outbox"] == {"pending": 1}
        dispatch(app)
    status = client.get(f"{API}/integrations/status", headers=admin_headers).get_json()
    assert status["in_app"] == {"enabled": True}
    assert status["email"]["configured"] is False
    assert status["email"]["message"] == "SMTP no configurado"
    assert (
        status["webhooks"]["endpoints_active"] == 2
        and status["webhooks"]["endpoints_inactive"] == 1
    )
    assert status["webhooks"]["deliveries"] == {"PENDING": 1}
    assert status["outbox"] == {"pending": 0}
    only_andina = client.get(
        f"{API}/integrations/status?customer_id={demo_data['andina']}", headers=admin_headers
    ).get_json()
    assert only_andina["webhooks"]["endpoints_active"] == 1
    assert SECRET not in json.dumps(status)

    app.config.update(SMTP_HOST="mail.example.test", SMTP_FROM="trace@example.test")
    configured = client.get(f"{API}/integrations/status", headers=admin_headers).get_json()
    assert configured["email"]["configured"] is True and configured["email"]["message"] is None


# --------------------------------------------------------------------------- secret hygiene
def test_no_secret_appears_in_responses_logs_mongo_database_or_audit(
    client, app, admin_headers, demo_data, log_lines
):
    seen: list[str] = []
    with WebhookReceiver([500, 200]) as receiver:
        endpoint = make_endpoint(client, admin_headers, demo_data["andina"], receiver.url)
        seen.append(json.dumps(endpoint))
        open_incident(client, admin_headers, demo_data["andina"])
        dispatch(app)
        make_due(app, "integration_deliveries")
        dispatch(app)
        ping = client.post(
            f"{API}/integrations/endpoints/{endpoint['id']}/test", headers=admin_headers
        )
        seen.append(json.dumps(ping.get_json()))
        for path in (
            "/integrations/endpoints",
            f"/integrations/endpoints/{endpoint['id']}",
            "/integrations/deliveries",
            "/integrations/status",
        ):
            response = client.get(f"{API}{path}", headers=admin_headers)
            assert response.status_code == 200
            seen.append(response.get_data(as_text=True))
        signatures = [r["headers"]["X-Trace-Signature"] for r in receiver.requests]
    assert len(signatures) == 3

    blob_response = "\n".join(seen)
    assert SECRET not in blob_response
    assert not any(sig in blob_response for sig in signatures)

    logs = "\n".join(log_lines)
    assert SECRET not in logs
    assert not any(sig in logs for sig in signatures)

    with app.app_context():
        documents = list(mongo.db["integration_logs"].find({}, {"_id": 0})) + list(
            mongo.db["events"].find({}, {"_id": 0})
        )
    text = json.dumps(documents, default=str)
    assert SECRET not in text and not any(sig in text for sig in signatures)
    outbound_logs = [d for d in documents if d.get("direction") == "outbound"]
    assert len(outbound_logs) == 3  # 2 delivery attempts + 1 ping
    for log in outbound_logs:
        assert set(log["payload"]) == {
            "event_type",
            "host",
            "status_code",
            "error",
            "duration_ms",
            "attempt",
        }
        assert log["payload"]["host"] == "127.0.0.1"  # host only: no path, no query, no body
        assert log["source"] == f"webhook:{endpoint['id']}"
        assert log["customer_id"] == str(demo_data["andina"])
    statuses = [d["status"] for d in outbound_logs]
    assert "failed" in statuses and "delivered" in statuses

    tables = db_rows(
        app,
        "SELECT (SELECT string_agg(t::text, ' ') FROM integration_endpoints t) AS a, "
        "(SELECT string_agg(t::text, ' ') FROM integration_deliveries t) AS b, "
        "(SELECT string_agg(t::text, ' ') FROM notification_outbox t) AS c",
    )[0]
    assert SECRET not in str(tables)
    assert SECRET not in str(audit_rows(app))
