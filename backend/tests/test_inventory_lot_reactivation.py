"""Decisión 4 (2026-12-16) — receipts never enter lots/serials that are not ACTIVE (no partial
effects) and reactivating a BLOCKED/QUARANTINE lot or a BLOCKED serial requires an internal user
with ``lots.release`` and a ``status_reason`` (5..500); it is audited (``lot.reactivated`` /
``serial.reactivated``)."""

from __future__ import annotations

import pytest

from tests.catalog_helpers import create_lot, create_serial
from tests.helpers import SUPERVISOR, assert_error, mongo_events
from tests.inventory_helpers import (
    API,
    balances,
    create_order,
    create_product,
    ok,
    receive,
    setup_warehouse,
    table_counts,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

REASON = "Liberado por control de calidad"


@pytest.fixture
def env(client, admin_headers, demo_data):
    andina = demo_data["andina"]
    wh = setup_warehouse(client, admin_headers)
    lot_product = create_product(client, admin_headers, andina, sku="LOTE-1", tracking_type="LOT")
    serial_product = create_product(
        client, admin_headers, andina, sku="SERIE-1", tracking_type="SERIAL"
    )
    plain = create_product(client, admin_headers, andina, sku="SIMPLE-1")
    lot = create_lot(client, admin_headers, lot_product["id"], "L-REAC")
    serial = create_serial(client, admin_headers, serial_product["id"], "SN-REAC")
    return {
        "andina": andina,
        "plata": demo_data["plata"],
        "wh": wh,
        "lot_product": lot_product,
        "serial_product": serial_product,
        "plain": plain,
        "lot": lot,
        "serial": serial,
    }


def _patch(client, headers, kind, record_id, **body):
    return client.patch(f"{API}/{kind}/{record_id}", json=body, headers=headers)


def _set_status(client, headers, kind, record_id, status, reason=REASON):
    return ok(_patch(client, headers, kind, record_id, status=status, status_reason=reason))


def _order(client, headers, env):
    return create_order(
        client,
        headers,
        env["andina"],
        env["wh"]["warehouse"],
        [(env["plain"]["id"], 2), (env["lot_product"]["id"], 3), (env["serial_product"]["id"], 2)],
    )


def _lines(order, *, lot_code="L-REAC", serials=("SN-NUEVA", "SN-REAC")):
    plain, lot_line, serial_line = order["lines"]
    return [
        # A valid line first: it must not survive the rejection of a later line.
        {"order_line_id": plain["id"], "quantity": "2"},
        {"order_line_id": lot_line["id"], "quantity": "3", "lot_code": lot_code},
        {"order_line_id": serial_line["id"], "quantity": "2", "serial_numbers": list(serials)},
    ]


def _assert_nothing_received(app, client, headers, order, before):
    assert table_counts(app) == before
    current = ok(client.get(f"{API}/receipt-orders/{order['id']}", headers=headers))
    assert current["status"] == "OPEN" and current["receipts_count"] == 0
    assert all(line["received_quantity"] == "0.000" for line in current["lines"])
    assert balances(client, headers) == []


# --------------------------------------------------------------------------- receipts
@pytest.mark.parametrize("status", ["BLOCKED", "QUARANTINE", "INACTIVE"])
def test_receipt_into_inactive_lot_has_no_partial_effects(app, client, admin_headers, env, status):
    _set_status(client, admin_headers, "lots", env["lot"]["id"], status)
    order = _order(client, admin_headers, env)
    before = table_counts(app)
    error = assert_error(
        receive(client, admin_headers, order["id"], env["wh"]["P01"], _lines(order)),
        409,
        "lot_not_active",
    )
    assert error["details"]["status"] == status
    _assert_nothing_received(app, client, admin_headers, order, before)


@pytest.mark.parametrize("status", ["BLOCKED", "INACTIVE"])
def test_receipt_with_inactive_serial_has_no_partial_effects(
    app, client, admin_headers, env, status
):
    _set_status(client, admin_headers, "serials", env["serial"]["id"], status)
    order = _order(client, admin_headers, env)
    before = table_counts(app)
    error = assert_error(
        receive(
            client, admin_headers, order["id"], env["wh"]["P01"], _lines(order, lot_code="L-NEW")
        ),
        409,
        "serial_not_active",
    )
    assert error["details"]["status"] == status
    # Neither the new lot "L-NEW" nor the new serial "SN-NUEVA" were created.
    _assert_nothing_received(app, client, admin_headers, order, before)


# --------------------------------------------------------------------------- reactivation rules
@pytest.mark.parametrize(
    ("kind", "status"), [("lots", "BLOCKED"), ("lots", "QUARANTINE"), ("serials", "BLOCKED")]
)
def test_receiving_operator_cannot_reactivate(client, admin_headers, make_user, env, kind, status):
    record = env["lot"] if kind == "lots" else env["serial"]
    _set_status(client, admin_headers, kind, record["id"], status)
    _, operator = make_user("recepcion@trace.test", role="RECEIVING_OPERATOR")
    error = assert_error(
        _patch(client, operator, kind, record["id"], status="ACTIVE", status_reason=REASON),
        403,
        "forbidden",
    )
    assert error["details"]["required_permissions"] == ["lots.release"]
    assert ok(client.get(f"{API}/{kind}/{record['id']}", headers=admin_headers))["status"] == status
    # The operator still manages lots otherwise (lots.manage): a note is fine.
    ok(_patch(client, operator, kind, record["id"], notes="Revisado por recepción"))
    assert mongo_events(f"{kind[:-1]}.reactivated") == []


@pytest.mark.parametrize("kind", ["lots", "serials"])
def test_external_user_cannot_reactivate_even_with_permissions(
    client, admin_headers, make_user, env, kind
):
    record = env["lot"] if kind == "lots" else env["serial"]
    _set_status(client, admin_headers, kind, record["id"], "BLOCKED")
    _, external = make_user(
        "calidad@andina.test",
        ["lots.manage", "lots.release", "products.read"],
        customer_id=env["andina"],
        role_scope=env["andina"],
    )
    assert_error(
        _patch(client, external, kind, record["id"], status="ACTIVE", status_reason=REASON),
        403,
        "internal_user_required",
    )
    assert (
        ok(client.get(f"{API}/{kind}/{record['id']}", headers=admin_headers))["status"] == "BLOCKED"
    )


@pytest.mark.parametrize("kind", ["lots", "serials"])
@pytest.mark.parametrize("reason", [None, "", "   ", "abc", "x" * 501])
def test_reactivation_requires_a_valid_reason(client, admin_headers, env, kind, reason):
    record = env["lot"] if kind == "lots" else env["serial"]
    _set_status(client, admin_headers, kind, record["id"], "BLOCKED")
    body = {"status": "ACTIVE"}
    if reason is not None:
        body["status_reason"] = reason
    error = assert_error(_patch(client, admin_headers, kind, record["id"], **body), 422)
    assert "status_reason" in error["details"]["errors"]["json"], error
    assert (
        ok(client.get(f"{API}/{kind}/{record['id']}", headers=admin_headers))["status"] == "BLOCKED"
    )


@pytest.mark.parametrize(
    ("kind", "previous"), [("lots", "BLOCKED"), ("lots", "QUARANTINE"), ("serials", "BLOCKED")]
)
def test_reactivation_with_permission_and_reason_is_audited(
    client, admin_headers, auth_headers, demo_data, env, kind, previous
):
    record = env["lot"] if kind == "lots" else env["serial"]
    _set_status(client, admin_headers, kind, record["id"], previous)
    # SUPERVISOR holds lots.release.
    updated = ok(
        _patch(
            client,
            auth_headers(SUPERVISOR),
            kind,
            record["id"],
            status="ACTIVE",
            status_reason=REASON,
        )
    )
    assert updated["status"] == "ACTIVE"
    assert "status_reason" not in updated  # load-only
    [event] = mongo_events(f"{kind[:-1]}.reactivated")
    supervisor_id = str(demo_data["users"][SUPERVISOR])
    assert event["actor_user_id"] == supervisor_id
    assert event["customer_id"] == str(env["andina"])
    payload = event["payload"]
    assert payload["previous_status"] == previous and payload["status"] == "ACTIVE"
    assert payload["reason"] == REASON
    assert payload["actor_user_id"] == supervisor_id
    assert payload[f"{kind[:-1]}_id"] == record["id"]


@pytest.mark.parametrize("kind", ["lots", "serials"])
def test_inactive_to_active_does_not_require_lots_release(
    client, admin_headers, make_user, env, kind
):
    record = env["lot"] if kind == "lots" else env["serial"]
    _set_status(client, admin_headers, kind, record["id"], "INACTIVE")
    _, operator = make_user("recepcion@trace.test", role="RECEIVING_OPERATOR")
    updated = ok(_patch(client, operator, kind, record["id"], status="ACTIVE"))
    assert updated["status"] == "ACTIVE"
    assert mongo_events(f"{kind[:-1]}.reactivated") == []


def test_other_customer_scope_cannot_reactivate(client, admin_headers, make_user, env):
    _set_status(client, admin_headers, "lots", env["lot"]["id"], "BLOCKED")
    _, plata_quality = make_user(
        "calidad.plata@trace.test",
        ["lots.manage", "lots.release", "products.read"],
        role_scope=env["plata"],
    )
    assert_error(
        _patch(
            client, plata_quality, "lots", env["lot"]["id"], status="ACTIVE", status_reason=REASON
        ),
        404,
    )
    assert (
        ok(client.get(f"{API}/lots/{env['lot']['id']}", headers=admin_headers))["status"]
        == "BLOCKED"
    )
    assert mongo_events("lot.reactivated") == []


def test_reception_works_after_reactivation(app, client, admin_headers, env):
    _set_status(client, admin_headers, "lots", env["lot"]["id"], "QUARANTINE")
    _set_status(client, admin_headers, "serials", env["serial"]["id"], "BLOCKED")
    order = _order(client, admin_headers, env)
    assert_error(
        receive(client, admin_headers, order["id"], env["wh"]["P01"], _lines(order)),
        409,
        "lot_not_active",
    )
    _set_status(client, admin_headers, "lots", env["lot"]["id"], "ACTIVE")
    assert_error(
        receive(client, admin_headers, order["id"], env["wh"]["P01"], _lines(order)),
        409,
        "serial_not_active",
    )
    _set_status(client, admin_headers, "serials", env["serial"]["id"], "ACTIVE")
    receipt = ok(receive(client, admin_headers, order["id"], env["wh"]["P01"], _lines(order)), 201)
    assert {line["lot_id"] for line in receipt["lines"]} >= {env["lot"]["id"]}
    serials = {n for line in receipt["lines"] for n in line["serial_numbers"]}
    assert serials == {"SN-NUEVA", "SN-REAC"}
    current = ok(client.get(f"{API}/receipt-orders/{order['id']}", headers=admin_headers))
    assert current["status"] == "RECEIVED"


@pytest.mark.parametrize(
    ("kind", "status"), [("lots", "BLOCKED"), ("lots", "QUARANTINE"), ("serials", "BLOCKED")]
)
def test_hold_cannot_be_bypassed_through_inactive(
    client, admin_headers, make_user, env, kind, status
):
    """Leaving a hold for INACTIVE follows the release rules, so BLOCKED -> INACTIVE -> ACTIVE
    is not a way around ``lots.release``."""
    record = env["lot"] if kind == "lots" else env["serial"]
    _set_status(client, admin_headers, kind, record["id"], status)
    _, operator = make_user("recepcion@trace.test", role="RECEIVING_OPERATOR")
    error = assert_error(
        _patch(client, operator, kind, record["id"], status="INACTIVE", status_reason=REASON),
        403,
        "forbidden",
    )
    assert error["details"]["required_permissions"] == ["lots.release"]
    assert ok(client.get(f"{API}/{kind}/{record['id']}", headers=admin_headers))["status"] == status
    # With lots.release it still needs a reason, and it is not a reactivation event.
    assert_error(_patch(client, auth := admin_headers, kind, record["id"], status="INACTIVE"), 422)
    updated = ok(_patch(client, auth, kind, record["id"], status="INACTIVE", status_reason=REASON))
    assert updated["status"] == "INACTIVE"
    assert mongo_events(f"{kind[:-1]}.reactivated") == []


def test_moving_between_hold_statuses_needs_no_release(client, admin_headers, make_user, env):
    _set_status(client, admin_headers, "lots", env["lot"]["id"], "QUARANTINE")
    _, operator = make_user("recepcion@trace.test", role="RECEIVING_OPERATOR")
    updated = ok(_patch(client, operator, "lots", env["lot"]["id"], status="BLOCKED"))
    assert updated["status"] == "BLOCKED"
