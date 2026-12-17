"""Etapa 7 — idempotency of ``POST /shipments/{id}/delivery-attempts``: the ``Idempotency-Key``
header is mandatory (428), validated (422), replays answer 200 with the original attempt and
``Idempotent-Replay: true``, a key reused on another shipment is a conflict (409)."""

from __future__ import annotations

import pytest

from tests.deliveries_helpers import (
    attempt,
    attempt_data,
    delivery,
    fail_attempt,
    out_for_delivery,
)
from tests.helpers import SUPERVISOR, assert_error
from tests.orders_helpers import scalar
from tests.shipments_helpers import ok, ship_env, tracking

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data, quantity=30)
    env["admin"] = admin_headers
    env["wid"] = env["wh"]["warehouse"]
    return env


def test_missing_key_is_428_and_invalid_keys_are_422(app, client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    assert_error(
        attempt(client, admin, sid, attempt_data("DELIVERED"), key=None),
        428,
        "idempotency_key_required",
    )
    for key in ("corta", "x" * 65, "clave con espacios!", "clave/invalida"):
        assert_error(
            attempt(client, admin, sid, attempt_data("DELIVERED"), key=key),
            422,
            "invalid_idempotency_key",
        )
    assert scalar(app, "SELECT count(*) FROM delivery_attempts") == 0


def test_replay_returns_the_original_attempt_without_duplicating(app, client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    first = attempt(client, admin, sid, attempt_data("DELIVERED"), key="qa-replay-key-1")
    original = ok(first, 201)
    assert "Idempotent-Replay" not in first.headers
    events = len(tracking(client, admin, sid))
    again = attempt(client, admin, sid, attempt_data("DELIVERED"), key="qa-replay-key-1")
    assert again.status_code == 200 and again.headers["Idempotent-Replay"] == "true"
    assert again.get_json()["id"] == original["id"]
    assert again.get_json()["number"] == original["number"]
    # Even with a different body or after the shipment moved on, the same key replays.
    other_body = attempt(client, admin, sid, attempt_data("FAILED"), key="qa-replay-key-1")
    assert other_body.status_code == 200 and other_body.get_json()["id"] == original["id"]
    assert scalar(app, "SELECT count(*) FROM delivery_attempts") == 1
    assert scalar(app, "SELECT count(*) FROM delivery_evidences") == 1
    assert scalar(app, "SELECT count(*) FROM delivery_attempt_items") == 1
    assert delivery(client, admin, sid)["items"][0]["delivered_quantity"] == "10.000"
    assert len(tracking(client, admin, sid)) == events


def test_replay_of_a_failed_attempt(client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    first = ok(attempt(client, admin, sid, attempt_data("FAILED"), key="qa-failed-key-1"), 201)
    again = attempt(client, admin, sid, attempt_data("FAILED"), key="qa-failed-key-1")
    assert again.status_code == 200 and again.get_json()["id"] == first["id"]
    assert delivery(client, admin, sid)["attempts_used"] == 1


def test_same_key_on_another_shipment_is_a_conflict(app, client, env):
    admin = env["admin"]
    one = out_for_delivery(client, env, 10)["id"]
    two = out_for_delivery(client, env, 10)["id"]
    ok(attempt(client, admin, one, attempt_data("DELIVERED"), key="qa-shared-key-1"), 201)
    assert_error(
        attempt(client, admin, two, attempt_data("DELIVERED"), key="qa-shared-key-1"),
        409,
        "idempotency_conflict",
    )
    assert delivery(client, admin, two)["shipment"]["status"] == "OUT_FOR_DELIVERY"
    assert scalar(app, "SELECT count(*) FROM delivery_attempts") == 1


def test_a_new_key_with_the_same_content_is_not_deduplicated(client, env):
    """Only the pending control prevents a double delivery: a second key finds the shipment
    already DELIVERED."""
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    ok(attempt(client, admin, sid, attempt_data("DELIVERED")), 201)
    assert_error(
        attempt(client, admin, sid, attempt_data("DELIVERED")), 409, "shipment_not_deliverable"
    )
    assert delivery(client, admin, sid)["items"][0]["delivered_quantity"] == "10.000"


def test_delivered_quantity_never_exceeds_the_pending(client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    [item] = delivery(client, admin, sid)["items"]
    over = attempt_data(
        "PARTIAL", items=[{"shipment_item_id": item["id"], "delivered_quantity": "10.001"}]
    )
    error = assert_error(attempt(client, admin, sid, over), 409, "delivery_exceeds_pending")
    assert error["details"]["pending"] == "10.000"
    ok(fail_attempt(client, admin, sid), 201)
    assert delivery(client, admin, sid)["items"][0]["pending_quantity"] == "10.000"
