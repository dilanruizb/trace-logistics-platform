"""Etapa 6 — carrier tracking webhook (``POST /integrations/carriers/{code}/tracking``): HMAC
signature (valid / invalid / missing), no secret or non-API carrier => 404, invalid payloads,
idempotency by ``event_id``, accepted / rejected updates, MongoDB logs and events."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from app.extensions import mongo
from tests.helpers import SUPERVISOR, assert_error, mongo_events
from tests.shipments_helpers import (
    API,
    WEBHOOK_SECRET,
    confirm_dispatch,
    create_dispatch,
    get_shipment,
    make_carrier,
    ok,
    post_webhook,
    ready_shipment,
    ship_env,
    tracking,
    webhook_signature,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


def _at(shipment, seconds: float = 0.01) -> str:
    """``occurred_at`` of an event ``seconds`` after the dispatch of ``shipment`` (now if it has no
    dispatch yet)."""
    base = shipment.get("dispatched_at")
    moment = datetime.fromisoformat(base) if base else datetime.now(UTC)
    return (moment + timedelta(seconds=seconds)).astimezone(UTC).isoformat().replace("+00:00", "Z")


def _event(shipment, event_id="EVT-1", status="IN_TRANSIT", seconds=0.01, **extra):
    body = {
        "event_id": event_id,
        "tracking_code": shipment["tracking_code"],
        "status": status,
        "occurred_at": _at(shipment, seconds),
        **extra,
    }
    return {k: v for k, v in body.items() if v is not None}


def _raw(**fields) -> bytes:
    """A one-event payload (as the carrier would send it) with the given fields."""
    event = {"event_id": "A", "tracking_code": "TRC123456789", **fields}
    return json.dumps({"events": [event]}).encode()


def _logs(source=None):
    query = {"source": source} if source else {}
    return list(mongo.db["integration_logs"].find(query, {"_id": 0}))


@pytest.fixture
def world(app, client, admin_headers, auth_headers, demo_data):
    """A DISPATCHED shipment of an API carrier (with a webhook secret)."""
    app.config["CARRIER_WEBHOOK_SECRETS"] = {"APICO": WEBHOOK_SECRET}
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data)
    carrier = make_carrier(client, admin_headers, "APICO", integration_type="API")
    shipment = ready_shipment(client, admin_headers, env["order"], carrier, 4)
    dispatch = ok(
        create_dispatch(
            client, admin_headers, env["wh"]["warehouse"], carrier["id"], [shipment["id"]]
        ),
        201,
    )
    ok(confirm_dispatch(client, admin_headers, dispatch["id"]))
    env.update(
        admin=admin_headers,
        api_carrier=carrier,
        shipment=get_shipment(client, admin_headers, shipment["id"]),
    )
    return env


def _status(client, env):
    return get_shipment(client, env["admin"], env["shipment"]["id"])["status"]


# ----------------------------------------------------------------------------- valid
def test_valid_signed_webhook_applies_the_update(client, world):
    shipment = world["shipment"]
    response = post_webhook(
        client,
        "APICO",
        {
            "events": [
                _event(
                    shipment, "EVT-1", "IN_TRANSIT", location="Hub Córdoba", notes="Salió del hub"
                )
            ]
        },
    )
    assert response.status_code == 200, response.get_json()
    assert response.get_json() == {"accepted": ["EVT-1"], "rejected": []}
    assert _status(client, world) == "IN_TRANSIT"
    last = tracking(client, world["admin"], shipment["id"])[-1]
    assert last["status"] == "IN_TRANSIT" and last["event_type"] == "EXTERNAL_UPDATE"
    assert last["source"] == "CARRIER_API" and last["external_event_id"] == "EVT-1"
    assert last["location_text"] == "Hub Córdoba" and last["notes"] == "Salió del hub"
    assert last["recorded_by"] is None


def test_webhook_needs_no_jwt_and_ignores_a_bearer(client, world, admin_headers):
    shipment = world["shipment"]
    raw = {"events": [_event(shipment)]}
    # No Authorization header at all (done by ``post_webhook``): 200. With a valid JWT but a bad
    # signature the request is still rejected (the signature is the only credential).
    assert post_webhook(client, "APICO", raw).status_code == 200
    bad = client.post(
        f"{API}/integrations/carriers/APICO/tracking",
        json=raw,
        headers={**admin_headers, "X-Trace-Signature": "sha256=" + "0" * 64},
    )
    assert_error(bad, 401, "invalid_signature")


def test_webhook_identifies_the_shipment_by_external_reference(client, world):
    admin, shipment = world["admin"], world["shipment"]
    ok(
        client.patch(
            f"{API}/shipments/{shipment['id']}",
            json={"external_reference": "GUIA-55"},
            headers=admin,
        )
    )
    payload = {
        "events": [
            {
                "event_id": "R-1",
                "reference": "GUIA-55",
                "status": "IN_TRANSIT",
                "occurred_at": _at(shipment),
            }
        ]
    }
    assert post_webhook(client, "APICO", payload).get_json() == {
        "accepted": ["R-1"],
        "rejected": [],
    }
    assert _status(client, world) == "IN_TRANSIT"


def test_webhook_applies_several_events_in_chronological_order(client, world):
    shipment = world["shipment"]
    payload = {
        "events": [  # sent out of order
            _event(shipment, "E-2", "OUT_FOR_DELIVERY", seconds=0.02),
            _event(shipment, "E-1", "IN_TRANSIT", seconds=0.01),
            _event(shipment, "E-3", None, seconds=0.03, notes="Intento de entrega"),
        ]
    }
    body = post_webhook(client, "APICO", payload).get_json()
    assert sorted(body["accepted"]) == ["E-1", "E-2", "E-3"] and body["rejected"] == []
    assert _status(client, world) == "OUT_FOR_DELIVERY"
    external = [
        e for e in tracking(client, world["admin"], shipment["id"]) if e["source"] == "CARRIER_API"
    ]
    assert [e["external_event_id"] for e in external] == ["E-1", "E-2", "E-3"]
    assert (
        external[-1]["event_type"] == "EXTERNAL_UPDATE"
        and external[-1]["status"] == "OUT_FOR_DELIVERY"
    )


def test_repeating_the_same_status_is_kept_as_a_note(client, world):
    shipment = world["shipment"]
    post_webhook(client, "APICO", {"events": [_event(shipment, "E-1", "IN_TRANSIT", seconds=0.01)]})
    body = post_webhook(
        client, "APICO", {"events": [_event(shipment, "E-2", "IN_TRANSIT", seconds=0.02)]}
    ).get_json()
    assert body == {"accepted": ["E-2"], "rejected": []}
    assert _status(client, world) == "IN_TRANSIT"


# ----------------------------------------------------------------------------- idempotency
def test_repeated_delivery_is_idempotent(client, world, app):
    shipment = world["shipment"]
    raw = {"events": [_event(shipment, "EVT-DUP", "IN_TRANSIT")]}
    first = post_webhook(client, "APICO", raw)
    count = len(tracking(client, world["admin"], shipment["id"]))
    events_before = len(mongo_events("shipment.tracking_external_update"))
    second = post_webhook(client, "APICO", raw)
    third = post_webhook(client, "APICO", raw)
    assert first.status_code == second.status_code == third.status_code == 200
    assert second.get_json() == {"accepted": ["EVT-DUP"], "rejected": []}
    assert len(tracking(client, world["admin"], shipment["id"])) == count  # no new event
    assert len(mongo_events("shipment.tracking_external_update")) == events_before == 1
    assert _status(client, world) == "IN_TRANSIT"


def test_a_repeated_event_id_is_not_applied_twice_even_with_new_content(client, world):
    shipment = world["shipment"]
    post_webhook(
        client, "APICO", {"events": [_event(shipment, "EVT-X", "IN_TRANSIT", seconds=0.01)]}
    )
    # The carrier reuses the id for a different status: treated as already received.
    body = post_webhook(
        client, "APICO", {"events": [_event(shipment, "EVT-X", "OUT_FOR_DELIVERY", seconds=0.02)]}
    ).get_json()
    assert body == {"accepted": ["EVT-X"], "rejected": []}
    assert _status(client, world) == "IN_TRANSIT"


# ----------------------------------------------------------------------------- signature
def test_invalid_signature_is_rejected_and_nothing_changes(client, world):
    shipment = world["shipment"]
    raw = {"events": [_event(shipment)]}
    for signature in (
        "sha256=" + "0" * 64,
        "sha256=",
        "sha256=zzzz",
        "md5=abc",
        "no-es-una-firma",
        webhook_signature(b"otro cuerpo"),
        webhook_signature(b"x", secret="otro-secreto"),
    ):
        assert_error(
            post_webhook(client, "APICO", raw, signature=signature), 401, "invalid_signature"
        )
    assert_error(post_webhook(client, "APICO", raw, signature=False), 401, "invalid_signature")
    assert_error(
        post_webhook(client, "APICO", raw, secret="secreto-equivocado"), 401, "invalid_signature"
    )
    assert _status(client, world) == "DISPATCHED"
    assert mongo_events("shipment.tracking_external_update") == []
    assert (
        _logs("carrier:APICO") == []
    )  # the payload of an unsigned request is not trusted / stored


def test_signature_covers_the_exact_body(client, world):
    shipment = world["shipment"]
    import json

    raw = json.dumps({"events": [_event(shipment)]}).encode()
    signature = webhook_signature(raw)
    tampered = raw.replace(b"IN_TRANSIT", b"OUT_FOR_DELIVERY")
    assert_error(
        post_webhook(client, "APICO", tampered, signature=signature), 401, "invalid_signature"
    )
    # Same bytes + same signature: accepted. Upper-case hex digits are accepted as well.
    assert post_webhook(client, "APICO", raw, signature=signature).status_code == 200
    assert (
        post_webhook(client, "APICO", raw, signature="sha256=" + signature[7:].upper()).status_code
        == 200
    )


def test_invalid_signature_error_does_not_leak_the_secret(client, world):
    response = post_webhook(client, "APICO", {"events": []}, signature="sha256=" + "1" * 64)
    assert WEBHOOK_SECRET not in response.get_data(as_text=True)


# ----------------------------------------------------------------------------- 404s
def test_no_secret_configured_is_404(app, client, world):
    app.config["CARRIER_WEBHOOK_SECRETS"] = {}
    raw = {"events": [_event(world["shipment"])]}
    assert_error(post_webhook(client, "APICO", raw), 404)
    assert _status(client, world) == "DISPATCHED"


def test_empty_secret_is_404(app, client, world):
    app.config["CARRIER_WEBHOOK_SECRETS"] = {"APICO": ""}
    assert_error(
        post_webhook(client, "APICO", {"events": [_event(world["shipment"])]}, secret=""), 404
    )


def test_unknown_carrier_is_404_even_with_secret(app, client, world):
    app.config["CARRIER_WEBHOOK_SECRETS"] = {"APICO": WEBHOOK_SECRET, "FANTASMA": WEBHOOK_SECRET}
    raw = {"events": [_event(world["shipment"])]}
    assert_error(post_webhook(client, "FANTASMA", raw), 404)
    assert_error(post_webhook(client, "NOEXISTE", raw), 404)


def test_manual_carrier_is_404_even_with_secret(app, client, world, admin_headers):
    make_carrier(client, admin_headers, "MANUAL1")  # integration_type = MANUAL
    app.config["CARRIER_WEBHOOK_SECRETS"] = {"APICO": WEBHOOK_SECRET, "MANUAL1": WEBHOOK_SECRET}
    assert_error(post_webhook(client, "MANUAL1", {"events": [_event(world["shipment"])]}), 404)


def test_other_carrier_secret_does_not_open_this_carrier(app, client, world, admin_headers):
    make_carrier(client, admin_headers, "APICO2", integration_type="API")
    app.config["CARRIER_WEBHOOK_SECRETS"] = {
        "APICO": WEBHOOK_SECRET,
        "APICO2": "otro-secreto-largo-1234",
    }
    raw = {"events": [_event(world["shipment"])]}
    assert_error(post_webhook(client, "APICO2", raw), 401, "invalid_signature")  # APICO's secret
    # APICO2 cannot touch APICO's shipment even with its own secret.
    body = post_webhook(client, "APICO2", raw, secret="otro-secreto-largo-1234").get_json()
    assert body["accepted"] == [] and body["rejected"][0]["code"] == "shipment_not_found"
    assert _status(client, world) == "DISPATCHED"


def test_carrier_code_is_case_insensitive(client, world):
    assert post_webhook(client, "apico", {"events": [_event(world["shipment"])]}).status_code == 200


# ----------------------------------------------------------------------------- invalid payloads
@pytest.mark.parametrize(
    "payload",
    [
        b"esto no es json",
        b"\xff\xfe\x00",
        b"[]",
        b'"texto"',
        b"{}",
        b'{"events": "no-es-lista"}',
        b'{"events": []}',
        b'{"events": [1]}',
        b'{"events": [{"tracking_code": "TRC123456789", "occurred_at": "2026-12-16T10:00:00Z"}]}',
        b'{"events": [{"event_id": "A", "occurred_at": "2026-12-16T10:00:00Z"}]}',
        b'{"events": [{"event_id": "A", "tracking_code": "TRC123456789"}]}',
        b'{"events": [{"event_id": "A", "tracking_code": "TRC123456789", "occurred_at": "ayer"}]}',
        _raw(occurred_at="2026-12-16T10:00:00"),  # no time zone
        _raw(occurred_at="2026-12-16T10:00:00Z", status="VOLANDO"),
        _raw(event_id=5, occurred_at="2026-12-16T10:00:00Z"),
    ],
)
def test_invalid_payloads_are_422_and_logged(client, world, payload):
    response = post_webhook(client, "APICO", payload)
    assert_error(response, 422, "invalid_payload")
    assert _status(client, world) == "DISPATCHED"
    [log] = _logs("carrier:APICO")
    assert log["status"] == "invalid_payload" and log["direction"] == "inbound"
    assert mongo_events("shipment.tracking_external_update") == []


def test_too_many_events_per_payload(client, world):
    shipment = world["shipment"]
    events = [_event(shipment, f"E-{i}") for i in range(101)]
    assert_error(post_webhook(client, "APICO", {"events": events}), 422, "invalid_payload")
    assert _status(client, world) == "DISPATCHED"


# ----------------------------------------------------------------------------- rejected updates
def test_unsupported_and_invalid_updates_are_reported_as_rejected(client, world, admin_headers):
    shipment = world["shipment"]
    other_env_shipment = {"tracking_code": "TRCNOEXISTE1"}
    payload = {
        "events": [
            _event(shipment, "OK-1", "IN_TRANSIT", seconds=0.01),
            _event(shipment, "DELIV", "DELIVERED", seconds=0.02),  # Etapa 7
            _event(shipment, "FAILED", "FAILED_DELIVERY", seconds=0.03),  # Etapa 7
            _event(shipment, "RET", "RETURNED", seconds=0.04),  # via /return only
            _event(shipment, "FUT", "OUT_FOR_DELIVERY", seconds=3600),
            _event(shipment, "OLD", "IN_TRANSIT", seconds=-86400 * 30),
            _event(shipment, "DISP", "DISPATCHED", seconds=0.05),  # already past DISPATCHED
            _event(other_env_shipment, "GHOST", "IN_TRANSIT"),
        ]
    }
    response = post_webhook(client, "APICO", payload)
    assert response.status_code == 200
    body = response.get_json()
    assert body["accepted"] == ["OK-1"]
    rejected = {r["external_event_id"]: r for r in body["rejected"]}
    assert set(rejected) == {"DELIV", "FAILED", "RET", "FUT", "OLD", "DISP", "GHOST"}
    assert all(set(r) == {"external_event_id", "code", "message"} for r in body["rejected"])
    assert rejected["DELIV"]["code"] == "transition_not_supported"
    assert rejected["FAILED"]["code"] == "transition_not_supported"
    assert rejected["RET"]["code"] == "transition_not_supported"
    assert rejected["FUT"]["code"] == "future_date_not_allowed"
    assert rejected["OLD"]["code"] == "tracking_before_dispatch"
    assert rejected["DISP"]["code"] == "invalid_shipment_transition"
    assert rejected["GHOST"]["code"] == "shipment_not_found"
    assert _status(client, world) == "IN_TRANSIT"
    assert len(mongo_events("shipment.tracking_external_update")) == 1


def test_webhook_cannot_update_shipments_not_yet_dispatched(client, world, admin_headers):
    ready = ready_shipment(
        client, admin_headers, _second_order(client, world), world["api_carrier"], 1
    )
    body = post_webhook(
        client, "APICO", {"events": [_event(ready, "PRE-1", "IN_TRANSIT")]}
    ).get_json()
    assert body["accepted"] == []
    assert body["rejected"][0]["code"] == "tracking_before_dispatch"
    assert get_shipment(client, admin_headers, ready["id"])["status"] == "READY"


def _second_order(client, world):
    """The env order still has 6 units picked: reuse it (order lines are re-read by the helper)."""
    from tests.shipments_helpers import get_order

    return get_order(client, world["admin"], world["order"]["id"])


# ----------------------------------------------------------------------------- Mongo
def test_webhook_payloads_and_events_are_stored_in_mongo(client, world):
    shipment = world["shipment"]
    payload = {"events": [_event(shipment, "M-1", "IN_TRANSIT", notes="x")]}
    assert post_webhook(client, "APICO", payload).status_code == 200
    [log] = _logs("carrier:APICO")
    assert log["direction"] == "inbound" and log["status"] == "received"
    assert log["payload"]["events"][0]["event_id"] == "M-1"
    [event] = mongo_events("shipment.tracking_external_update")
    assert event["customer_id"] == str(world["andina"])
    assert event["actor_user_id"] is None  # the carrier system, not a user
    assert event["payload"]["external_event_id"] == "M-1"
    assert event["payload"]["number"] == shipment["number"]
    assert event["payload"]["previous_status"] == "DISPATCHED"
    # The secret never reaches Mongo.
    assert WEBHOOK_SECRET not in str(_logs()) + str(mongo_events())


def test_webhook_logs_even_when_every_update_is_rejected(client, world):
    payload = {"events": [_event({"tracking_code": "TRCNOEXISTE1"}, "G-1")]}
    assert post_webhook(client, "APICO", payload).status_code == 200
    [log] = _logs("carrier:APICO")
    assert log["status"] == "received"
    assert mongo_events("shipment.tracking_external_update") == []
