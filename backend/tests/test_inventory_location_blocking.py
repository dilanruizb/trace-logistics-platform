"""Decisión 5 (2026-12-16) — location blocking by direction: ``inbound_blocked`` rejects every
ingress (409 ``location_inbound_blocked``), ``outbound_blocked`` rejects outbound operations
(409 ``location_outbound_blocked``) and contributes no stock to reservations; relocations, status
changes, reversals and discrepancy resolutions are not outbound operations."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tests.helpers import assert_error, mongo_events
from tests.inventory_helpers import (
    API,
    balances,
    create_order,
    create_product,
    discrepancies,
    movements,
    ok,
    receive,
    setup_warehouse,
    stocked,
    table_counts,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, demo_data):
    andina = demo_data["andina"]
    wh = setup_warehouse(client, admin_headers, "DEP1")
    dst = setup_warehouse(client, admin_headers, "DEP2")
    product = create_product(client, admin_headers, andina, sku="BLQ-1")
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P01"], product["id"], 10)
    return {"andina": andina, "wh": wh, "dst": dst, "pid": product["id"]}


def _block(client, headers, location_id, inbound=None, outbound=None):
    body = {}
    if inbound is not None:
        body["inbound_blocked"] = inbound
    if outbound is not None:
        body["outbound_blocked"] = outbound
    return ok(client.patch(f"{API}/locations/{location_id}", json=body, headers=headers))


def _post(client, headers, path, body):
    return client.post(f"{API}/inventory/{path}", json=body, headers=headers)


def _reserve(client, headers, product_id, warehouse_id, quantity, ref="PED-1", **extra):
    body = {
        "product_id": str(product_id),
        "warehouse_id": str(warehouse_id),
        "quantity": str(quantity),
        "reference_type": "order",
        "reference_id": ref,
        **{k: str(v) for k, v in extra.items()},
    }
    return client.post(f"{API}/inventory/reservations", json=body, headers=headers)


def _dispatch(client, headers, env, from_location, to_location, quantity="2"):
    return client.post(
        f"{API}/inventory/transfers",
        json={
            "to_location_id": to_location,
            "lines": [
                {"product_id": env["pid"], "from_location_id": from_location, "quantity": quantity}
            ],
        },
        headers=headers,
    )


# --------------------------------------------------------------------------- location contract
def test_location_exposes_both_flags_and_rejects_is_blocked(client, admin_headers, env):
    url = f"{API}/locations/{env['wh']['P02']}"
    location = ok(client.get(url, headers=admin_headers))
    assert location["inbound_blocked"] is False and location["outbound_blocked"] is False
    assert "is_blocked" not in location
    assert_error(client.patch(url, json={"is_blocked": True}, headers=admin_headers), 422)
    assert_error(client.patch(url, json={"inbound_blocked": "talvez"}, headers=admin_headers), 422)
    assert_error(client.patch(url, json={"outbound_blocked": None}, headers=admin_headers), 422)
    updated = _block(client, admin_headers, env["wh"]["P02"], inbound=True, outbound=True)
    assert updated["inbound_blocked"] is True and updated["outbound_blocked"] is True
    listed = ok(
        client.get(
            f"{API}/locations",
            query_string={"warehouse_id": env["wh"]["warehouse"], "q": "P02"},
            headers=admin_headers,
        )
    )["items"]
    assert [(i["inbound_blocked"], i["outbound_blocked"]) for i in listed] == [(True, True)]


def test_block_changes_are_audited(client, admin_headers, env):
    location_id = env["wh"]["P02"]
    _block(client, admin_headers, location_id, inbound=True)
    _block(client, admin_headers, location_id, outbound=True)
    _block(client, admin_headers, location_id, inbound=False, outbound=False)
    # No block change -> no block event.
    _block(client, admin_headers, location_id, inbound=False)
    ok(client.patch(f"{API}/locations/{location_id}", json={"name": "Otra"}, headers=admin_headers))
    events = mongo_events("location.block_changed")
    assert [(e["payload"]["before"], e["payload"]["after"]) for e in events] == [
        (
            {"inbound_blocked": False, "outbound_blocked": False},
            {"inbound_blocked": True, "outbound_blocked": False},
        ),
        (
            {"inbound_blocked": True, "outbound_blocked": False},
            {"inbound_blocked": True, "outbound_blocked": True},
        ),
        (
            {"inbound_blocked": True, "outbound_blocked": True},
            {"inbound_blocked": False, "outbound_blocked": False},
        ),
    ]
    assert all(e["payload"]["location_id"] == location_id for e in events)
    assert all(e["actor_user_id"] for e in events)
    assert events[0]["payload"]["full_code"] == "DEP1/A/01/E1/N1/P02"


# --------------------------------------------------------------------------- inbound blocked
def test_inbound_blocked_rejects_receipt(app, client, admin_headers, env):
    _block(client, admin_headers, env["wh"]["P02"], inbound=True)
    order = create_order(
        client, admin_headers, env["andina"], env["wh"]["warehouse"], [(env["pid"], 3)]
    )
    line = {"order_line_id": order["lines"][0]["id"], "quantity": "3"}
    before = table_counts(app)
    assert_error(
        receive(client, admin_headers, order["id"], env["wh"]["P02"], [line]),
        409,
        "location_inbound_blocked",
    )
    # Per-line location override too.
    assert_error(
        receive(
            client,
            admin_headers,
            order["id"],
            env["wh"]["P03"],
            [{**line, "location_id": env["wh"]["P02"]}],
        ),
        409,
        "location_inbound_blocked",
    )
    assert table_counts(app) == before
    # Blocked only for outbound: receiving is allowed.
    _block(client, admin_headers, env["wh"]["P03"], outbound=True)
    ok(receive(client, admin_headers, order["id"], env["wh"]["P03"], [line]), 201)


def test_inbound_blocked_rejects_relocation_and_positive_adjustment(
    app, client, admin_headers, env
):
    _block(client, admin_headers, env["wh"]["P02"], inbound=True)
    before = table_counts(app)
    key = {"product_id": env["pid"], "location_id": env["wh"]["P01"]}
    assert_error(
        _post(
            client,
            admin_headers,
            "relocations",
            {**key, "to_location_id": env["wh"]["P02"], "quantity": "2"},
        ),
        409,
        "location_inbound_blocked",
    )
    assert_error(
        _post(
            client,
            admin_headers,
            "adjustments",
            {
                "product_id": env["pid"],
                "location_id": env["wh"]["P02"],
                "quantity_delta": "2",
                "reason": "Conteo cíclico",
            },
        ),
        409,
        "location_inbound_blocked",
    )
    assert table_counts(app) == before


def test_inbound_blocked_allows_negative_adjustment_and_outbound(client, admin_headers, env):
    """Blocked only for inbound: stock there is still reserved, consumed, issued and adjusted
    down."""
    _block(client, admin_headers, env["wh"]["P01"], inbound=True)
    ok(
        _post(
            client,
            admin_headers,
            "adjustments",
            {
                "product_id": env["pid"],
                "location_id": env["wh"]["P01"],
                "quantity_delta": "-1",
                "reason": "Rotura en góndola",
            },
        ),
        201,
    )
    reservation = ok(_reserve(client, admin_headers, env["pid"], env["wh"]["warehouse"], 3), 201)
    assert [a["location_id"] for a in reservation["allocations"]] == [env["wh"]["P01"]]
    ok(
        client.post(
            f"{API}/inventory/reservations/{reservation['id']}/consume",
            json={"reason": "Despacho"},
            headers=admin_headers,
        )
    )
    ok(
        _post(
            client,
            admin_headers,
            "issues",
            {
                "product_id": env["pid"],
                "location_id": env["wh"]["P01"],
                "quantity": "2",
                "reason": "Egreso manual",
            },
        ),
        201,
    )
    ok(_dispatch(client, admin_headers, env, env["wh"]["P01"], env["dst"]["P01"]), 201)
    [row] = [
        r
        for r in balances(client, admin_headers, product_id=env["pid"])
        if r["location_id"] == env["wh"]["P01"]
    ]
    assert row["quantity"] == "2.000"


def test_inbound_blocked_rejects_transfer_dispatch_and_receipt(app, client, admin_headers, env):
    # Dispatch to an inbound-blocked destination is rejected.
    _block(client, admin_headers, env["dst"]["P01"], inbound=True)
    before = table_counts(app)
    assert_error(
        _dispatch(client, admin_headers, env, env["wh"]["P01"], env["dst"]["P01"]),
        409,
        "location_inbound_blocked",
    )
    assert table_counts(app) == before
    # Dispatched to another location, then received into the blocked one -> 409, still in transit.
    transfer = ok(_dispatch(client, admin_headers, env, env["wh"]["P01"], env["dst"]["P02"]), 201)
    url = f"{API}/inventory/transfers/{transfer['id']}"
    assert_error(
        client.post(
            f"{url}/receive", json={"location_id": env["dst"]["P01"]}, headers=admin_headers
        ),
        409,
        "location_inbound_blocked",
    )
    assert ok(client.get(url, headers=admin_headers))["status"] == "IN_TRANSIT"
    # Destination of the dispatch blocked for inbound afterwards -> receive there fails too.
    _block(client, admin_headers, env["dst"]["P02"], inbound=True)
    assert_error(
        client.post(f"{url}/receive", json={}, headers=admin_headers),
        409,
        "location_inbound_blocked",
    )
    # An outbound-only block does not stop the arrival.
    _block(client, admin_headers, env["dst"]["P03"], outbound=True)
    received = ok(
        client.post(
            f"{url}/receive", json={"location_id": env["dst"]["P03"]}, headers=admin_headers
        )
    )
    assert received["status"] == "RECEIVED"


# --------------------------------------------------------------------------- outbound blocked
def test_outbound_blocked_rejects_issue(app, client, admin_headers, env):
    _block(client, admin_headers, env["wh"]["P01"], outbound=True)
    before = table_counts(app)
    error = assert_error(
        _post(
            client,
            admin_headers,
            "issues",
            {
                "product_id": env["pid"],
                "location_id": env["wh"]["P01"],
                "quantity": "1",
                "reason": "Egreso manual",
            },
        ),
        409,
        "location_outbound_blocked",
    )
    assert error["details"]["location_id"] == env["wh"]["P01"]
    assert table_counts(app) == before


def test_outbound_blocked_rejects_transfer_dispatch(app, client, admin_headers, env):
    _block(client, admin_headers, env["wh"]["P01"], outbound=True)
    before = table_counts(app)
    assert_error(
        _dispatch(client, admin_headers, env, env["wh"]["P01"], env["dst"]["P01"]),
        409,
        "location_outbound_blocked",
    )
    assert table_counts(app) == before
    [row] = balances(client, admin_headers, product_id=env["pid"])
    assert (row["location_id"], row["quantity"], row["stock_status"]) == (
        env["wh"]["P01"],
        "10.000",
        "AVAILABLE",
    )


def test_outbound_blocked_rejects_consumption_but_allows_release(client, admin_headers, env):
    reservation = ok(_reserve(client, admin_headers, env["pid"], env["wh"]["warehouse"], 4), 201)
    _block(client, admin_headers, env["wh"]["P01"], outbound=True)
    url = f"{API}/inventory/reservations/{reservation['id']}"
    moves_before = movements(client, admin_headers)
    assert_error(
        client.post(f"{url}/consume", json={"reason": "Despacho"}, headers=admin_headers),
        409,
        "location_outbound_blocked",
    )
    assert ok(client.get(url, headers=admin_headers))["status"] == "ACTIVE"
    assert movements(client, admin_headers) == moves_before
    [row] = balances(client, admin_headers, product_id=env["pid"])
    assert row["reserved_quantity"] == "4.000" and row["quantity"] == "10.000"
    # Releasing is not an outbound operation.
    released = ok(
        client.post(f"{url}/release", json={"reason": "Pedido anulado"}, headers=admin_headers)
    )
    assert released["status"] == "RELEASED"


def test_outbound_blocked_allows_relocation_status_change_and_ingress(client, admin_headers, env):
    _block(client, admin_headers, env["wh"]["P01"], outbound=True)
    key = {"product_id": env["pid"], "location_id": env["wh"]["P01"]}
    ok(
        _post(
            client,
            admin_headers,
            "relocations",
            {**key, "to_location_id": env["wh"]["P02"], "quantity": "3"},
        ),
        201,
    )
    ok(
        _post(
            client,
            admin_headers,
            "status-changes",
            {
                **key,
                "quantity": "2",
                "from_status": "AVAILABLE",
                "to_status": "BLOCKED",
                "reason": "Control de calidad",
            },
        ),
        201,
    )
    # Ingress into it is allowed (relocation back and positive adjustment).
    ok(
        _post(
            client,
            admin_headers,
            "relocations",
            {
                "product_id": env["pid"],
                "location_id": env["wh"]["P02"],
                "to_location_id": env["wh"]["P01"],
                "quantity": "1",
            },
        ),
        201,
    )
    ok(
        _post(
            client,
            admin_headers,
            "adjustments",
            {**key, "quantity_delta": "1", "reason": "Conteo cíclico"},
        ),
        201,
    )
    by_key = {
        (r["location_id"], r["stock_status"]): r["quantity"]
        for r in balances(client, admin_headers, product_id=env["pid"])
    }
    assert by_key == {
        (env["wh"]["P01"], "AVAILABLE"): "7.000",
        (env["wh"]["P01"], "BLOCKED"): "2.000",
        (env["wh"]["P02"], "AVAILABLE"): "2.000",
    }


def test_outbound_blocked_allows_reversal(client, admin_headers, env):
    """A reversal is a correction: reversing a relocation into an outbound-blocked location takes
    the stock out of it."""
    [relocation] = ok(
        _post(
            client,
            admin_headers,
            "relocations",
            {
                "product_id": env["pid"],
                "location_id": env["wh"]["P01"],
                "to_location_id": env["wh"]["P02"],
                "quantity": "3",
            },
        ),
        201,
    )
    _block(client, admin_headers, env["wh"]["P02"], outbound=True)
    ok(
        client.post(
            f"{API}/inventory/movements/{relocation['id']}/reverse",
            json={"reason": "Ubicación equivocada"},
            headers=admin_headers,
        ),
        201,
    )
    by_location = {
        r["location_id"]: r["quantity"]
        for r in balances(client, admin_headers, product_id=env["pid"])
    }
    assert by_location == {env["wh"]["P01"]: "10.000"}


def test_outbound_blocked_allows_discrepancy_resolution(client, admin_headers, env):
    """Write-off / return of held goods from an outbound-blocked location is a correction."""
    order = create_order(
        client, admin_headers, env["andina"], env["wh"]["warehouse"], [(env["pid"], 2)]
    )
    ok(
        receive(
            client,
            admin_headers,
            order["id"],
            env["wh"]["P03"],
            [{"order_line_id": order["lines"][0]["id"], "quantity": "0", "damaged_quantity": "2"}],
        ),
        201,
    )
    [disc] = discrepancies(client, admin_headers, receipt_order_id=order["id"])
    _block(client, admin_headers, env["wh"]["P03"], outbound=True)
    resolved = ok(
        client.post(
            f"{API}/discrepancies/{disc['id']}/resolve",
            json={"resolution": "WRITE_OFF", "notes": "Destrucción certificada"},
            headers=admin_headers,
        )
    )
    assert resolved["status"] == "RESOLVED"


def test_reservation_skips_outbound_blocked_even_with_earliest_expiry(client, admin_headers, env):
    andina, wh = env["andina"], env["wh"]
    product = create_product(client, admin_headers, andina, sku="BLQ-LOT", tracking_type="LOT")
    today = date.today()
    stocked(
        client,
        admin_headers,
        andina,
        wh["warehouse"],
        wh["P02"],
        product["id"],
        5,
        lot_code="SOON",
        expires_on=(today + timedelta(days=10)).isoformat(),
    )
    stocked(
        client,
        admin_headers,
        andina,
        wh["warehouse"],
        wh["P03"],
        product["id"],
        5,
        lot_code="LATE",
        expires_on=(today + timedelta(days=200)).isoformat(),
    )
    _block(client, admin_headers, wh["P02"], outbound=True)

    reservation = ok(_reserve(client, admin_headers, product["id"], wh["warehouse"], 4), 201)
    assert [
        (a["lot_code"], a["location_id"], a["quantity"]) for a in reservation["allocations"]
    ] == [("LATE", wh["P03"], "4.000")]
    # 1 free unit outside the blocked location; 5 more sit in it -> 409 with the detail.
    error = assert_error(
        _reserve(client, admin_headers, product["id"], wh["warehouse"], 3, ref="PED-2"),
        409,
        "insufficient_stock",
    )
    assert error["details"]["available"] == "1.000"
    assert error["details"]["outbound_blocked"] == "5.000"
    assert error["details"]["requested"] == "3.000"
    # Pinned to the blocked lot: nothing available either.
    soon_lot = next(
        r["lot_id"]
        for r in balances(client, admin_headers, product_id=product["id"])
        if r["lot_code"] == "SOON"
    )
    error = assert_error(
        _reserve(
            client, admin_headers, product["id"], wh["warehouse"], 1, ref="PED-3", lot_id=soon_lot
        ),
        409,
        "insufficient_stock",
    )
    assert error["details"]["outbound_blocked"] == "5.000"
    # Unblocked, FEFO uses the earliest expiry again.
    _block(client, admin_headers, wh["P02"], outbound=False)
    again = ok(_reserve(client, admin_headers, product["id"], wh["warehouse"], 3, ref="PED-4"), 201)
    assert [(a["lot_code"], a["quantity"]) for a in again["allocations"]] == [("SOON", "3.000")]


def test_reservation_without_blocked_stock_reports_zero_outbound_blocked(
    client, admin_headers, env
):
    error = assert_error(
        _reserve(client, admin_headers, env["pid"], env["wh"]["warehouse"], 11),
        409,
        "insufficient_stock",
    )
    assert error["details"]["outbound_blocked"] == "0.000"
    assert error["details"]["available"] == "10.000"
