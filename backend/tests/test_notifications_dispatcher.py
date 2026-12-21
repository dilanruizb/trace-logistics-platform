"""Outbox dispatcher: idempotency, SKIP LOCKED, email channel (not configured / real SMTP / SMTP
down with backoff and FAILED), crash recovery."""

from __future__ import annotations

import threading
import uuid

import pytest
import sqlalchemy as sa

from app.extensions import db
from app.modules.notifications import dispatcher
from app.modules.notifications.emit import emit
from app.modules.notifications.models import NotificationOutbox
from tests.helpers import ANDINA_USER, assert_error
from tests.incidents_helpers import new_incident, types_by_code
from tests.notifications_helpers import (
    API,
    FakeSmtpServer,
    closed_port,
    db_exec,
    db_rows,
    db_scalar,
    dispatch,
    make_due,
    outbox,
    tolerate_array_any_deprecation,
)

pytestmark = pytest.mark.usefixtures("demo_data")


def _emit(app, customer_id, number="INC-1", event_type="incident.opened"):
    entity = uuid.uuid4()
    with app.app_context():
        emit(event_type, customer_id, "incident", entity, {"number": number})
        db.session.commit()
        db.session.remove()
    return entity


def _enable_email(client, headers, event_type="incident.opened"):
    response = client.put(
        f"{API}/notification-preferences",
        json={"items": [{"event_type": event_type, "channel": "email", "enabled": True}]},
        headers=headers,
    )
    assert response.status_code == 200, response.get_json()


def _smtp(app, port: int) -> None:
    app.config.update(
        SMTP_HOST="127.0.0.1", SMTP_PORT=port, SMTP_FROM="trace@test.local", SMTP_STARTTLS=False
    )


def _email(app):
    rows = db_rows(
        app,
        "SELECT d.* FROM notification_deliveries d "
        "JOIN notifications n ON n.id = d.notification_id "
        "JOIN users u ON u.id = n.user_id WHERE d.channel = 'email' AND u.email = :e",
        e=ANDINA_USER,
    )
    assert len(rows) == 1, rows
    return rows[0]


def _seconds_until_next(app):
    return float(
        db_scalar(
            app,
            "SELECT extract(epoch FROM d.next_attempt_at - now()) FROM notification_deliveries d "
            "WHERE d.channel = 'email'",
        )
    )


# --------------------------------------------------------------------------- idempotency
def test_backoff_is_exponential_and_capped():
    assert [dispatcher.backoff_seconds(n) for n in (0, 1, 2, 3, 4, 5)] == [
        30,
        30,
        60,
        120,
        240,
        480,
    ]
    assert dispatcher.backoff_seconds(50) == dispatcher.BACKOFF_MAX_SECONDS == 3600


def test_second_dispatch_creates_no_duplicates(app, demo_data):
    _emit(app, demo_data["andina"])
    first = dispatch(app)
    assert first["fan_out"]["events"] == 1 and first["fan_out"]["notifications"] == 4
    before = db_scalar(app, "SELECT count(*) FROM notifications")
    second = dispatch(app, rounds=2)
    assert second["fan_out"] == {"events": 0, "notifications": 0, "webhook_deliveries": 0}
    assert second["email"] == {"sent": 0, "skipped": 0, "retry": 0, "failed": 0}
    assert db_scalar(app, "SELECT count(*) FROM notifications") == before
    assert (
        db_scalar(app, "SELECT count(*) FROM notification_outbox WHERE processed_at IS NULL") == 0
    )
    # one in-app delivery per notification, UNIQUE (notification, channel)
    assert db_scalar(app, "SELECT count(*) FROM notification_deliveries") == before


def test_processed_outbox_rows_are_never_fanned_out_again(app, demo_data):
    entity = _emit(app, demo_data["andina"])
    dispatch(app)
    db_exec(app, "DELETE FROM notification_deliveries")
    db_exec(app, "DELETE FROM notifications")
    dispatch(app)
    assert db_scalar(app, "SELECT count(*) FROM notifications") == 0
    assert outbox(app, entity_id=entity)[0]["processed_at"] is not None


def test_cli_dispatch_once_runs_a_round(app, demo_data):
    _emit(app, demo_data["andina"])
    runner = app.test_cli_runner()
    with tolerate_array_any_deprecation():
        result = runner.invoke(args=["notifications", "dispatch", "--once"])
    assert result.exit_code == 0, result.output
    assert '"events": 1' in result.output
    assert db_scalar(app, "SELECT count(*) FROM notifications") == 4


# --------------------------------------------------------------------------- failures of fan-out
def test_a_crash_in_fan_out_leaves_the_event_unprocessed_and_it_is_retried(
    app, demo_data, monkeypatch
):
    good = _emit(app, demo_data["andina"], "INC-OK")
    bad = _emit(app, demo_data["andina"], "INC-BAD")
    from app.modules.notifications import services

    original = services.fan_out

    def flaky(outbox_row):
        if outbox_row.entity_id == bad:
            raise RuntimeError("fan-out crashed")
        return original(outbox_row)

    monkeypatch.setattr(services, "fan_out", flaky)
    result = dispatch(app)
    assert result["fan_out"]["events"] == 1  # the good one is not blocked by the bad one
    assert outbox(app, entity_id=good)[0]["processed_at"] is not None
    assert outbox(app, entity_id=bad)[0]["processed_at"] is None
    # nothing half-written for the failed event
    assert db_scalar(app, "SELECT count(*) FROM notifications WHERE entity_id = :e", e=bad) == 0

    monkeypatch.setattr(services, "fan_out", original)
    again = dispatch(app)
    assert again["fan_out"]["events"] == 1
    assert outbox(app, entity_id=bad)[0]["processed_at"] is not None
    assert db_scalar(app, "SELECT count(*) FROM notifications WHERE entity_id = :e", e=bad) == 4


def test_skip_locked_does_not_process_rows_locked_by_another_session(app, demo_data):
    for n in range(3):
        _emit(app, demo_data["andina"], f"INC-{n}")
    locked, release = threading.Event(), threading.Event()
    errors: list[BaseException] = []

    def holder():
        try:
            with app.app_context():
                rows = db.session.scalars(
                    sa.select(NotificationOutbox)
                    .where(NotificationOutbox.processed_at.is_(None))
                    .with_for_update(skip_locked=True)
                ).all()
                assert len(rows) == 3
                locked.set()
                release.wait(20)
                db.session.rollback()
                db.session.remove()
        except BaseException as exc:
            errors.append(exc)
            locked.set()

    thread = threading.Thread(target=holder)
    thread.start()
    assert locked.wait(10)
    try:
        during = dispatch(app)  # must not block nor process the locked rows
    finally:
        release.set()
        thread.join(10)
    assert not errors, errors
    assert during["fan_out"]["events"] == 0
    assert db_scalar(app, "SELECT count(*) FROM notifications") == 0
    after = dispatch(app)
    assert after["fan_out"]["events"] == 3 and after["fan_out"]["notifications"] == 12


def test_two_concurrent_workers_process_every_event_exactly_once(app, demo_data):
    events = 12
    for n in range(events):
        _emit(app, demo_data["andina"], f"INC-{n}")
    totals: list[int] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def worker():
        done = 0
        try:
            barrier.wait(10)
            with app.app_context():
                while True:
                    result = dispatcher.fan_out_batch(2)
                    db.session.remove()
                    if result["events"] == 0:
                        break
                    done += result["events"]
        except BaseException as exc:
            errors.append(exc)
        totals.append(done)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    # ``warnings.catch_warnings`` is process-global: enter it once, from the main thread.
    with tolerate_array_any_deprecation():
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
    assert not errors, errors
    assert sum(totals) == events
    assert (
        db_scalar(app, "SELECT count(*) FROM notification_outbox WHERE processed_at IS NULL") == 0
    )
    duplicates = db_rows(
        app,
        "SELECT user_id, entity_id, count(*) FROM notifications GROUP BY user_id, entity_id "
        "HAVING count(*) > 1",
    )
    assert duplicates == []
    assert db_scalar(app, "SELECT count(*) FROM notifications") == events * 4


# --------------------------------------------------------------------------- email channel
def test_email_without_smtp_configuration_is_skipped_never_sent(
    client, app, auth_headers, demo_data
):
    assert not app.config.get("SMTP_HOST")
    _enable_email(client, auth_headers(ANDINA_USER))
    _emit(app, demo_data["andina"])
    result = dispatch(app)
    assert result["email"]["skipped"] == 1 and result["email"]["sent"] == 0
    row = _email(app)
    assert row["status"] == "SKIPPED" and row["sent_at"] is None
    assert "SMTP no configurado" in row["last_error"]
    assert (
        db_scalar(
            app,
            "SELECT count(*) FROM notification_deliveries "
            "WHERE status = 'SENT' AND channel = 'email'",
        )
        == 0
    )
    # in_app stays delivered (SENT) and visible
    assert (
        db_scalar(
            app,
            "SELECT count(*) FROM notification_deliveries "
            "WHERE channel = 'in_app' AND status = 'SENT'",
        )
        == 4
    )


def test_smtp_host_without_sender_is_still_not_configured(client, app, auth_headers, demo_data):
    app.config.update(
        SMTP_HOST="127.0.0.1", SMTP_PORT=closed_port(), SMTP_FROM=None, SMTP_USER=None
    )
    _enable_email(client, auth_headers(ANDINA_USER))
    _emit(app, demo_data["andina"])
    result = dispatch(app)
    assert result["email"]["skipped"] == 1
    assert _email(app)["status"] == "SKIPPED"
    assert (
        client.get(f"{API}/notification-preferences", headers=auth_headers(ANDINA_USER)).get_json()[
            "email_available"
        ]
        is False
    )


def test_email_is_really_sent_through_a_local_smtp_server(client, app, auth_headers, demo_data):
    incident_headers = auth_headers("admin@trace.local")
    _enable_email(client, auth_headers(ANDINA_USER))
    with FakeSmtpServer() as smtp:
        _smtp(app, smtp.port)
        assert (
            client.get(
                f"{API}/notification-preferences", headers=auth_headers(ANDINA_USER)
            ).get_json()["email_available"]
            is True
        )
        incident = new_incident(
            client,
            incident_headers,
            types_by_code(client, incident_headers)["DELAY"]["id"],
            demo_data["andina"],
        )
        result = dispatch(app)
        assert result["email"] == {"sent": 1, "skipped": 0, "retry": 0, "failed": 0}
        assert len(smtp.messages) == 1
        message = smtp.messages[0]
        assert ANDINA_USER in message["to"][0] and "trace@test.local" in message["from"]
        assert "Subject: Incidencia abierta" in message["data"]
        assert incident["number"] in message["data"]
        row = _email(app)
        assert row["status"] == "SENT" and row["sent_at"] is not None and row["last_error"] is None
        assert row["attempts"] == 1
        # Idempotent: another round does not send it again.
        dispatch(app, rounds=2)
        assert len(smtp.messages) == 1


def test_smtp_down_retries_with_exponential_backoff_and_fails_at_the_maximum(
    client, app, auth_headers, demo_data
):
    app.config["NOTIFY_MAX_ATTEMPTS"] = 3
    _smtp(app, closed_port())
    _enable_email(client, auth_headers(ANDINA_USER))
    _emit(app, demo_data["andina"])

    first = dispatch(app)
    assert first["email"]["retry"] == 1 and first["email"]["sent"] == 0
    row = _email(app)
    assert (row["status"], row["attempts"]) == ("PENDING", 1)
    assert row["last_error"] and row["sent_at"] is None
    assert 20 <= _seconds_until_next(app) <= 30  # 30 s backoff

    # Not due yet: another round does not try again (the attempts do not move).
    assert dispatch(app)["email"] == {"sent": 0, "skipped": 0, "retry": 0, "failed": 0}
    assert _email(app)["attempts"] == 1

    make_due(app)
    assert dispatch(app)["email"]["retry"] == 1
    row = _email(app)
    assert (row["status"], row["attempts"]) == ("PENDING", 2)
    assert 50 <= _seconds_until_next(app) <= 60  # doubled

    make_due(app)
    last = dispatch(app)
    assert last["email"]["failed"] == 1
    row = _email(app)
    assert (row["status"], row["attempts"], row["next_attempt_at"]) == ("FAILED", 3, None)
    assert row["last_error"] and row["sent_at"] is None

    make_due(app)
    assert dispatch(app)["email"] == {"sent": 0, "skipped": 0, "retry": 0, "failed": 0}
    assert _email(app)["status"] == "FAILED"  # terminal: never retried automatically


def test_email_recovers_when_the_smtp_server_comes_back(client, app, auth_headers, demo_data):
    app.config["NOTIFY_MAX_ATTEMPTS"] = 5
    _smtp(app, closed_port())
    _enable_email(client, auth_headers(ANDINA_USER))
    _emit(app, demo_data["andina"])
    dispatch(app)
    make_due(app)
    dispatch(app)
    assert (_email(app)["status"], _email(app)["attempts"]) == ("PENDING", 2)
    with FakeSmtpServer() as smtp:
        _smtp(app, smtp.port)  # the service is back
        make_due(app)
        assert dispatch(app)["email"]["sent"] == 1
        assert len(smtp.messages) == 1
    row = _email(app)
    assert (row["status"], row["attempts"]) == ("SENT", 3) and row["last_error"] is None


def test_smtp_transient_refusal_counts_as_failure_not_as_sent(client, app, auth_headers, demo_data):
    _enable_email(client, auth_headers(ANDINA_USER))
    _emit(app, demo_data["andina"])
    with FakeSmtpServer() as smtp:
        smtp.reject_data = True
        _smtp(app, smtp.port)
        result = dispatch(app)
        assert result["email"]["sent"] == 0 and result["email"]["retry"] == 1
        assert smtp.messages == []
        assert _email(app)["status"] == "PENDING"
        smtp.reject_data = False
        make_due(app)
        assert dispatch(app)["email"]["sent"] == 1
        assert len(smtp.messages) == 1


def test_worker_that_died_mid_send_is_recovered_when_the_lease_expires(
    client, app, auth_headers, demo_data
):
    _enable_email(client, auth_headers(ANDINA_USER))
    _emit(app, demo_data["andina"])
    with FakeSmtpServer() as smtp:
        _smtp(app, smtp.port)
        with app.app_context(), tolerate_array_any_deprecation():
            # A worker claims the delivery (lease) and dies before sending anything.
            fan = dispatcher.fan_out_batch(10)
            claimed = dispatcher._claim(
                dispatcher.NotificationDelivery,
                (dispatcher.NotificationDelivery.channel == "email",),
                10,
            )
            db.session.remove()
        assert fan["events"] == 1 and len(claimed) == 1 and claimed[0][1] == 1
        # Leased: other workers do not pick it up and nothing is sent yet.
        assert dispatch(app)["email"]["sent"] == 0 and smtp.messages == []
        assert _seconds_until_next(app) > 250
        make_due(app)  # the lease expires
        assert dispatch(app)["email"]["sent"] == 1
        assert len(smtp.messages) == 1
        assert _email(app)["attempts"] == 2


def test_email_to_an_inactive_recipient_is_skipped(client, app, auth_headers, demo_data):
    _enable_email(client, auth_headers(ANDINA_USER))
    _emit(app, demo_data["andina"])
    with FakeSmtpServer() as smtp:
        _smtp(app, smtp.port)
        with app.app_context(), tolerate_array_any_deprecation():
            dispatcher.fan_out_batch(10)
            db.session.remove()
        db_exec(app, "UPDATE users SET is_active = false WHERE email = :e", e=ANDINA_USER)
        result = dispatch(app)
        assert result["email"]["skipped"] == 1 and smtp.messages == []
    assert _email(app)["status"] == "SKIPPED"


def test_notification_endpoints_need_authentication_even_with_pending_data(client, app, demo_data):
    _emit(app, demo_data["andina"])
    dispatch(app)
    assert_error(client.get(f"{API}/notifications"), 401)
