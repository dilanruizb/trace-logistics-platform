"""Etapa 4 — reservations: FEFO, no partial reservations, duplicates, release and consume."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tests.helpers import OPERATOR, assert_error, mongo_events
from tests.inventory_helpers import (
    API,
    balances,
    create_order,
    create_product,
    movements,
    ok,
    receive,
    setup_warehouse,
    stocked,
    summary_row,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


def _reserve(client, headers, product_id, warehouse_id, quantity, ref="PED-1", **extra):
    body = {
        "product_id": str(product_id),
        "warehouse_id": str(warehouse_id),
        "quantity": str(quantity),
        "reference_type": extra.pop("reference_type", "order"),
        "reference_id": ref,
        **{k: str(v) for k, v in extra.items()},
    }
    return client.post(f"{API}/inventory/reservations", json=body, headers=headers)


@pytest.fixture
def plain(client, admin_headers, demo_data):
    andina = demo_data["andina"]
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, andina)
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P01"], product["id"], 6)
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P02"], product["id"], 4)
    return {"wh": wh, "pid": product["id"], "andina": andina}


def test_reservation_shape_and_effect(client, admin_headers, plain):
    reservation = ok(
        _reserve(client, admin_headers, plain["pid"], plain["wh"]["warehouse"], 8, notes="Urgente"),
        201,
    )
    assert reservation["number"] == "RES-000001" and reservation["status"] == "ACTIVE"
    assert reservation["quantity"] == "8.000" and reservation["warehouse_code"] == "DEP1"
    assert sum(float(a["quantity"]) for a in reservation["allocations"]) == 8
    row = summary_row(client, admin_headers, plain["pid"], plain["wh"]["warehouse"])
    assert row["reserved_quantity"] == "8.000" and row["available_quantity"] == "2.000"
    assert row["physical_quantity"] == "10.000"
    assert mongo_events("inventory.reservation_created")[0]["payload"]["quantity"] == "8.000"


def test_no_partial_reservations(client, admin_headers, plain):
    error = assert_error(
        _reserve(client, admin_headers, plain["pid"], plain["wh"]["warehouse"], 11),
        409,
        "insufficient_stock",
    )
    assert error["details"]["available"] == "10.000" and error["details"]["requested"] == "11.000"
    assert ok(client.get(f"{API}/inventory/reservations", headers=admin_headers))["total"] == 0
    assert all(r["reserved_quantity"] == "0.000" for r in balances(client, admin_headers))


def test_duplicate_active_reference(client, admin_headers, plain):
    first = ok(_reserve(client, admin_headers, plain["pid"], plain["wh"]["warehouse"], 2), 201)
    assert_error(
        _reserve(client, admin_headers, plain["pid"], plain["wh"]["warehouse"], 1),
        409,
        "reservation_already_exists",
    )
    # Another reference is fine; after releasing, the same reference can be used again.
    ok(_reserve(client, admin_headers, plain["pid"], plain["wh"]["warehouse"], 1, ref="PED-2"), 201)
    ok(
        client.post(
            f"{API}/inventory/reservations/{first['id']}/release",
            json={"reason": "Pedido anulado"},
            headers=admin_headers,
        )
    )
    ok(_reserve(client, admin_headers, plain["pid"], plain["wh"]["warehouse"], 2), 201)


@pytest.mark.parametrize(
    "extra",
    [
        {"reference_type": "Order"},  # ^[a-z_]{2,30}$
        {"reference_type": "x"},
        {"quantity": "0"},
        {"quantity": "1.5"},  # UNIT is discrete
    ],
)
def test_reservation_validation(client, admin_headers, plain, extra):
    quantity = extra.pop("quantity", 1)
    assert_error(
        _reserve(client, admin_headers, plain["pid"], plain["wh"]["warehouse"], quantity, **extra),
        422,
    )


def test_release_restores_availability(client, admin_headers, plain):
    reservation = ok(
        _reserve(client, admin_headers, plain["pid"], plain["wh"]["warehouse"], 7), 201
    )
    url = f"{API}/inventory/reservations/{reservation['id']}"
    released = ok(client.post(f"{url}/release", json={"reason": "Anulado"}, headers=admin_headers))
    assert released["status"] == "RELEASED" and released["released_at"]
    row = summary_row(client, admin_headers, plain["pid"], plain["wh"]["warehouse"])
    assert row["reserved_quantity"] == "0.000" and row["available_quantity"] == "10.000"
    assert movements(client, admin_headers, reference_type="reservation") == []
    assert_error(
        client.post(f"{url}/release", json={}, headers=admin_headers), 409, "reservation_not_active"
    )
    assert_error(
        client.post(f"{url}/consume", json={}, headers=admin_headers), 409, "reservation_not_active"
    )


def test_consume_issues_the_reserved_stock(client, admin_headers, plain):
    reservation = ok(
        _reserve(client, admin_headers, plain["pid"], plain["wh"]["warehouse"], 7), 201
    )
    url = f"{API}/inventory/reservations/{reservation['id']}"
    consumed = ok(
        client.post(f"{url}/consume", json={"reason": "Despachado"}, headers=admin_headers)
    )
    assert consumed["status"] == "CONSUMED" and consumed["consumed_at"]
    issues = movements(
        client, admin_headers, reference_type="reservation", reference_id=reservation["id"]
    )
    assert {m["movement_type"] for m in issues} == {"ISSUE"}
    assert sum(float(m["quantity"]) for m in issues) == 7
    assert all(m["reference_number"] == "RES-000001" for m in issues)
    row = summary_row(client, admin_headers, plain["pid"], plain["wh"]["warehouse"])
    assert row["physical_quantity"] == "3.000" and row["reserved_quantity"] == "0.000"
    assert row["available_quantity"] == "3.000"
    assert_error(
        client.post(f"{url}/consume", json={}, headers=admin_headers), 409, "reservation_not_active"
    )


def test_fefo_with_expired_and_inactive_lots(client, admin_headers, demo_data):
    andina = demo_data["andina"]
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, andina, tracking_type="LOT")
    today = date.today()
    lots = {
        "LATE": (today + timedelta(days=300), wh["P01"]),
        "SOON": (today + timedelta(days=30), wh["P02"]),
        "EXPIRED": (today - timedelta(days=1), wh["P03"]),
        "QUAR": (today + timedelta(days=5), wh["receiving"]),
        "NOEXP": (None, wh["inspection"]),
    }
    for code, (expires, location) in lots.items():
        line = {"lot_code": code}
        if expires is not None:
            line["expires_on"] = expires.isoformat()
        stocked(client, admin_headers, andina, wh["warehouse"], location, product["id"], 5, **line)
    lot_ids = {
        r["lot_code"]: r["lot_id"]
        for r in balances(client, admin_headers, product_id=product["id"])
    }
    ok(
        client.patch(
            f"{API}/lots/{lot_ids['QUAR']}", json={"status": "QUARANTINE"}, headers=admin_headers
        )
    )

    # 13 units: SOON (5) -> LATE (5) -> NOEXP (3); EXPIRED and QUARANTINE never used.
    reservation = ok(_reserve(client, admin_headers, product["id"], wh["warehouse"], 13), 201)
    assert [(a["lot_code"], a["quantity"]) for a in reservation["allocations"]] == [
        ("SOON", "5.000"),
        ("LATE", "5.000"),
        ("NOEXP", "3.000"),
    ]
    # Only 2 eligible units remain (NOEXP): 3 would need the expired / quarantined lots.
    error = assert_error(
        _reserve(client, admin_headers, product["id"], wh["warehouse"], 3, ref="PED-2"),
        409,
        "insufficient_stock",
    )
    assert error["details"]["available"] == "2.000"
    # Explicit lot: the expired one is never reservable.
    assert_error(
        _reserve(
            client,
            admin_headers,
            product["id"],
            wh["warehouse"],
            1,
            ref="PED-3",
            lot_id=lot_ids["EXPIRED"],
        ),
        409,
        "insufficient_stock",
    )
    pinned = ok(
        _reserve(
            client,
            admin_headers,
            product["id"],
            wh["warehouse"],
            2,
            ref="PED-4",
            lot_id=lot_ids["NOEXP"],
        ),
        201,
    )
    assert pinned["lot_code"] == "NOEXP"


def test_reservation_ignores_held_stock_and_other_warehouses(client, admin_headers, demo_data):
    andina = demo_data["andina"]
    wh = setup_warehouse(client, admin_headers)
    other = setup_warehouse(client, admin_headers, "DEP2")
    product = create_product(client, admin_headers, andina)
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 2)])
    ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"product_id": product["id"], "quantity": "5", "damaged_quantity": "1"}],
        ),
        201,
    )  # 2 AVAILABLE, 3 INSPECTION, 1 BLOCKED
    stocked(client, admin_headers, andina, other["warehouse"], other["P01"], product["id"], 10)
    assert_error(
        _reserve(client, admin_headers, product["id"], wh["warehouse"], 3),
        409,
        "insufficient_stock",
    )
    ok(_reserve(client, admin_headers, product["id"], wh["warehouse"], 2), 201)


def test_inactive_product_and_lot_of_other_product(client, admin_headers, plain, demo_data):
    lot_product = create_product(
        client, admin_headers, plain["andina"], sku="LOTE", tracking_type="LOT"
    )
    foreign_lot = ok(
        client.post(
            f"{API}/lots",
            json={"product_id": lot_product["id"], "lot_code": "L1"},
            headers=admin_headers,
        ),
        201,
    )
    assert_error(
        _reserve(
            client,
            admin_headers,
            plain["pid"],
            plain["wh"]["warehouse"],
            1,
            lot_id=foreign_lot["id"],
        ),
        422,
    )
    ok(client.post(f"{API}/products/{plain['pid']}/disable", headers=admin_headers))
    assert_error(
        _reserve(client, admin_headers, plain["pid"], plain["wh"]["warehouse"], 1),
        409,
        "product_inactive",
    )


def test_reserve_permission(client, auth_headers, plain):
    # WAREHOUSE_OPERATOR lacks inventory.reserve.
    assert_error(
        _reserve(client, auth_headers(OPERATOR), plain["pid"], plain["wh"]["warehouse"], 1),
        403,
        "forbidden",
    )
