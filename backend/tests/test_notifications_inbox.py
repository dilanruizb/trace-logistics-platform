"""Notification recipients, A/B isolation, inbox endpoints and preferences (Etapa 11)."""

from __future__ import annotations

import uuid

import pytest

from app.extensions import db
from app.modules.notifications.emit import emit
from app.modules.notifications.models import EVENT_TYPES
from tests.helpers import ANDINA_USER, PLATA_USER, assert_error
from tests.incidents_helpers import new_incident, types_by_code
from tests.notifications_helpers import (
    API,
    db_exec,
    db_rows,
    db_scalar,
    dispatch,
    inbox,
    notifications_of,
)
from tests.shipments_helpers import carrier_user, make_carrier

pytestmark = pytest.mark.usefixtures("demo_data")

ADMIN = "admin@trace.local"
SUPERVISOR = "supervisor@trace.local"
OPERATOR = "operador@trace.local"  # WAREHOUSE_OPERATOR scoped to Andina
AUDITOR = "auditor@trace.local"


def _open_incident(client, headers, customer_id, **extra):
    types = types_by_code(client, headers)
    return new_incident(client, headers, types["DELAY"]["id"], customer_id, **extra)


def _emit(app, event_type, customer_id, payload=None):
    entity = uuid.uuid4()
    with app.app_context():
        emit(event_type, customer_id, "test_entity", entity, payload or {"number": "T-1"})
        db.session.commit()
        db.session.remove()
    return entity


def _counts(app, event_type=None):
    where = "WHERE n.event_type = :t" if event_type else ""
    rows = db_rows(
        app,
        f"SELECT u.email, count(*) AS n FROM notifications n JOIN users u ON u.id = n.user_id "  # noqa: S608
        f"{where} GROUP BY u.email",
        t=event_type,
    )
    return {r["email"]: r["n"] for r in rows}


# --------------------------------------------------------------------------- recipients
def test_incident_event_reaches_only_entitled_users_of_that_customer(
    client, app, admin_headers, demo_data
):
    incident = _open_incident(client, admin_headers, demo_data["andina"])
    result = dispatch(app)
    assert result["fan_out"]["events"] == 1
    counts = _counts(app, "incident.opened")
    # incidents.read + notifications.read: admin, supervisor, auditor and the Andina customer user.
    assert counts == {ADMIN: 1, SUPERVISOR: 1, AUDITOR: 1, ANDINA_USER: 1}
    assert result["fan_out"]["notifications"] == 4
    # Never the other customer, nor the operator (no incidents.read).
    assert PLATA_USER not in counts and OPERATOR not in counts
    row = notifications_of(app, ANDINA_USER)[0]
    assert row["title"] == "Incidencia abierta"
    assert row["body"] == f"Se abrió la incidencia {incident['number']}."
    assert row["customer_id"] == demo_data["andina"] and row["entity_type"] == "incident"
    assert str(row["entity_id"]) == incident["id"] and row["read_at"] is None


def test_customer_b_never_receives_nor_reads_events_of_customer_a(
    client, app, admin_headers, auth_headers, demo_data
):
    _open_incident(client, admin_headers, demo_data["andina"])
    _open_incident(client, admin_headers, demo_data["plata"])
    dispatch(app)
    andina, plata = auth_headers(ANDINA_USER), auth_headers(PLATA_USER)

    a_items = inbox(client, andina)["items"]
    b_items = inbox(client, plata)["items"]
    assert len(a_items) == 1 and len(b_items) == 1
    assert a_items[0]["customer_id"] == str(demo_data["andina"])
    assert b_items[0]["customer_id"] == str(demo_data["plata"])
    assert a_items[0]["id"] != b_items[0]["id"]

    # B cannot mark A's notification as read (404, not 403: its existence is not revealed).
    response = client.post(f"{API}/notifications/{a_items[0]['id']}/read", headers=plata)
    assert_error(response, 404)
    assert (
        db_scalar(app, "SELECT read_at FROM notifications WHERE id = :i", i=a_items[0]["id"])
        is None
    )
    # read-all of B leaves A's untouched.
    assert client.post(f"{API}/notifications/read-all", headers=plata).get_json() == {"updated": 1}
    assert client.get(f"{API}/notifications/unread-count", headers=andina).get_json() == {
        "unread": 1
    }
    # B's inbox never contains A's entity, even with filters.
    assert inbox(client, plata, event_type="incident.opened")["total"] == 1


def test_customer_receives_nothing_for_events_without_the_domain_permission(
    client, app, make_user, demo_data
):
    """A user with notifications.read but without the domain read permission gets no event, and
    one with the domain permission but without notifications.read neither."""
    _, only_inbox = make_user("solo-bandeja@qa.test", ["notifications.read"])
    _, no_inbox = make_user("sin-bandeja@qa.test", ["incidents.read"])
    _, both = make_user("ambos@qa.test", ["notifications.read", "incidents.read"])
    _emit(app, "incident.opened", demo_data["andina"])
    dispatch(app)
    counts = {k: v for k, v in _counts(app).items() if k.endswith("@qa.test")}
    assert counts == {"ambos@qa.test": 1}
    assert inbox(client, only_inbox)["total"] == 0
    assert inbox(client, both)["total"] == 1
    # without notifications.read the endpoint itself is forbidden
    assert_error(client.get(f"{API}/notifications", headers=no_inbox), 403, "forbidden")


def test_scoped_internal_user_only_receives_events_of_its_customers(client, app, demo_data):
    """The demo operator holds receipts.read only for Andina."""
    _emit(app, "receipt.confirmed", demo_data["plata"])
    dispatch(app)
    assert OPERATOR not in _counts(app, "receipt.confirmed")
    _emit(app, "receipt.confirmed", demo_data["andina"])
    dispatch(app)
    counts = _counts(app, "receipt.confirmed")
    assert counts[OPERATOR] == 1
    assert counts[ADMIN] == 2  # global scope: both customers


def test_event_without_customer_reaches_only_global_internal_users(client, app, demo_data):
    _emit(app, "receipt.confirmed", None)
    dispatch(app)
    counts = _counts(app, "receipt.confirmed")
    assert ADMIN in counts
    assert ANDINA_USER not in counts and PLATA_USER not in counts
    assert OPERATOR not in counts  # scoped to Andina, not global


def test_carrier_users_inactive_users_and_inactive_customers_are_not_recipients(
    client, app, admin_headers, auth_headers, demo_data
):
    carrier = make_carrier(client, admin_headers, code="NCAR")
    carrier_user(client, admin_headers, auth_headers, carrier["id"], "chofer-notif@qa.test")
    db_exec(
        app,
        "UPDATE users SET is_active = false WHERE email = :e",
        e=SUPERVISOR,
    )
    db_exec(app, "UPDATE customers SET is_active = false WHERE id = :c", c=demo_data["plata"])
    _emit(app, "delivery.recorded", demo_data["andina"], {"number": "INT-1", "result": "DELIVERED"})
    _emit(app, "delivery.recorded", demo_data["plata"], {"number": "INT-2", "result": "FAILED"})
    dispatch(app)
    counts = _counts(app, "delivery.recorded")
    assert "chofer-notif@qa.test" not in counts  # carriers: never
    assert SUPERVISOR not in counts  # inactive user
    assert PLATA_USER not in counts  # inactive customer
    assert counts[ANDINA_USER] == 1  # its own event
    assert counts[ADMIN] == 2  # internal global scope still sees both customers' events


def test_every_event_type_renders_a_title_and_body(app, demo_data):
    for event_type in EVENT_TYPES:
        _emit(
            app,
            event_type,
            demo_data["andina"],
            {"number": "N-9", "status": "DELIVERED", "result": "OK"},
        )
    dispatch(app)
    rows = db_rows(app, "SELECT DISTINCT event_type, title, body FROM notifications")
    assert {r["event_type"] for r in rows} == set(EVENT_TYPES)
    assert all(r["title"] and "N-9" in r["body"] for r in rows)


def test_free_text_and_unknown_payload_keys_are_not_rendered(app, demo_data):
    _emit(
        app,
        "incident.opened",
        demo_data["andina"],
        {"number": "INC-7", "secret": "NO-RENDERIZAR", "nested": {"x": 1}},
    )
    dispatch(app)
    body = db_rows(app, "SELECT body FROM notifications LIMIT 1")[0]["body"]
    assert body == "Se abrió la incidencia INC-7." and "NO-RENDERIZAR" not in body


# --------------------------------------------------------------------------- inbox endpoints
def test_inbox_pagination_unread_filter_read_and_read_all(client, app, auth_headers, demo_data):
    for n in range(5):
        _emit(app, "incident.opened", demo_data["andina"], {"number": f"INC-{n}"})
    _emit(app, "incident.resolved", demo_data["andina"], {"number": "INC-0", "result": "OK"})
    dispatch(app)
    andina = auth_headers(ANDINA_USER)

    page1 = inbox(client, andina, page=1, page_size=4)
    assert page1["total"] == 6 and len(page1["items"]) == 4
    page2 = inbox(client, andina, page=2, page_size=4)
    assert len(page2["items"]) == 2
    ids = [i["id"] for i in page1["items"] + page2["items"]]
    assert len(set(ids)) == 6
    stamps = [i["created_at"] for i in page1["items"] + page2["items"]]
    assert stamps == sorted(stamps, reverse=True)  # newest first
    assert inbox(client, andina, event_type="incident.resolved")["total"] == 1
    assert client.get(f"{API}/notifications/unread-count", headers=andina).get_json() == {
        "unread": 6
    }

    first = page1["items"][0]
    read = client.post(f"{API}/notifications/{first['id']}/read", headers=andina)
    assert read.status_code == 200 and read.get_json()["read_at"] is not None
    stamp = read.get_json()["read_at"]
    again = client.post(f"{API}/notifications/{first['id']}/read", headers=andina)
    assert again.status_code == 200 and again.get_json()["read_at"] == stamp  # idempotent
    assert client.get(f"{API}/notifications/unread-count", headers=andina).get_json() == {
        "unread": 5
    }
    unread = inbox(client, andina, unread_only="true")
    assert unread["total"] == 5 and first["id"] not in {i["id"] for i in unread["items"]}
    assert inbox(client, andina)["total"] == 6  # read ones stay in the full list

    assert client.post(f"{API}/notifications/read-all", headers=andina).get_json() == {"updated": 5}
    assert client.post(f"{API}/notifications/read-all", headers=andina).get_json() == {"updated": 0}
    assert inbox(client, andina, unread_only="true")["total"] == 0
    assert client.get(f"{API}/notifications/unread-count", headers=andina).get_json() == {
        "unread": 0
    }


def test_inbox_rejects_bad_queries_unknown_ids_and_missing_auth(client, auth_headers):
    andina = auth_headers(ANDINA_USER)
    assert_error(client.get(f"{API}/notifications?page_size=1000", headers=andina), 422)
    assert_error(client.get(f"{API}/notifications?event_type=nope", headers=andina), 422)
    assert_error(client.get(f"{API}/notifications?surprise=1", headers=andina), 422)
    assert_error(client.post(f"{API}/notifications/{uuid.uuid4()}/read", headers=andina), 404)
    assert_error(client.get(f"{API}/notifications"), 401)
    assert_error(client.post(f"{API}/notifications/read-all"), 401)
    assert_error(client.get(f"{API}/notification-preferences"), 401)


# --------------------------------------------------------------------------- preferences
def test_preferences_defaults_upsert_and_validation(client, auth_headers):
    andina = auth_headers(ANDINA_USER)
    default = client.get(f"{API}/notification-preferences", headers=andina).get_json()
    assert default["email_available"] is False  # SMTP not configured in tests
    assert len(default["items"]) == len(EVENT_TYPES) * 2
    assert all(i["is_default"] for i in default["items"])
    assert all(i["enabled"] for i in default["items"] if i["channel"] == "in_app")
    assert not any(i["enabled"] for i in default["items"] if i["channel"] == "email")

    body = {
        "items": [
            {"event_type": "incident.opened", "channel": "email", "enabled": True},
            {"event_type": "incident.opened", "channel": "in_app", "enabled": False},
        ]
    }
    updated = client.put(f"{API}/notification-preferences", json=body, headers=andina)
    assert updated.status_code == 200, updated.get_json()
    items = {(i["event_type"], i["channel"]): i for i in updated.get_json()["items"]}
    assert items[("incident.opened", "email")]["enabled"] is True
    assert items[("incident.opened", "email")]["is_default"] is False
    assert items[("incident.opened", "in_app")]["enabled"] is False
    assert items[("incident.resolved", "in_app")]["is_default"] is True

    # Upsert: same keys again flip the values, no duplicates (UNIQUE) and no error.
    body["items"][0]["enabled"] = False
    again = client.put(f"{API}/notification-preferences", json=body, headers=andina)
    assert again.status_code == 200
    assert {(i["event_type"], i["channel"]): i["enabled"] for i in again.get_json()["items"]}[
        ("incident.opened", "email")
    ] is False

    for bad in (
        {"items": []},
        {"items": [{"event_type": "x.y", "channel": "email", "enabled": True}]},
        {"items": [{"event_type": "incident.opened", "channel": "sms", "enabled": True}]},
        {"items": [{"event_type": "incident.opened", "channel": "email"}]},
        {"items": body["items"] + body["items"]},
        {},
    ):
        assert_error(client.put(f"{API}/notification-preferences", json=bad, headers=andina), 422)


def test_preferences_are_per_user(client, auth_headers):
    andina, plata = auth_headers(ANDINA_USER), auth_headers(PLATA_USER)
    client.put(
        f"{API}/notification-preferences",
        json={"items": [{"event_type": "incident.opened", "channel": "in_app", "enabled": False}]},
        headers=andina,
    )
    other = client.get(f"{API}/notification-preferences", headers=plata).get_json()["items"]
    assert all(i["is_default"] for i in other)


def test_disabled_in_app_preference_skips_the_delivery_and_hides_the_notification(
    client, app, auth_headers, demo_data
):
    andina = auth_headers(ANDINA_USER)
    client.put(
        f"{API}/notification-preferences",
        json={"items": [{"event_type": "incident.opened", "channel": "in_app", "enabled": False}]},
        headers=andina,
    )
    _emit(app, "incident.opened", demo_data["andina"], {"number": "INC-OFF"})
    dispatch(app)
    # Both channels off: no notification row at all for that user.
    assert notifications_of(app, ANDINA_USER) == []
    assert inbox(client, andina)["total"] == 0
    assert client.get(f"{API}/notifications/unread-count", headers=andina).get_json() == {
        "unread": 0
    }

    # in_app off but email on: the row exists, its in_app delivery is SKIPPED and it is not listed.
    client.put(
        f"{API}/notification-preferences",
        json={"items": [{"event_type": "incident.opened", "channel": "email", "enabled": True}]},
        headers=andina,
    )
    _emit(app, "incident.opened", demo_data["andina"], {"number": "INC-MAIL"})
    dispatch(app)
    rows = db_rows(
        app,
        "SELECT d.channel, d.status FROM notification_deliveries d "
        "JOIN notifications n ON n.id = d.notification_id JOIN users u ON u.id = n.user_id "
        "WHERE u.email = :e ORDER BY d.channel",
        e=ANDINA_USER,
    )
    assert rows == [
        {"channel": "email", "status": "SKIPPED"},
        {"channel": "in_app", "status": "SKIPPED"},
    ]
    assert inbox(client, andina)["total"] == 0
    # The other users keep receiving it.
    assert (
        db_scalar(
            app,
            "SELECT count(*) FROM notifications n JOIN users u ON u.id = n.user_id "
            "WHERE u.email = :e",
            e=ADMIN,
        )
        == 2
    )
