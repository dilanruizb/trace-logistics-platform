"""Etapa 4 — balances, summary, relocations, status changes, issues, adjustments and immutable
movements with compensating reversals."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests.helpers import AUDITOR, OPERATOR, assert_error, mongo_events
from tests.inventory_helpers import (
    API,
    D,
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


@pytest.fixture
def env(client, admin_headers, demo_data):
    andina = demo_data["andina"]
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, andina)
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P01"], product["id"], 10)
    return {"andina": andina, "wh": wh, "product": product, "pid": product["id"]}


def _post(client, headers, path, **body):
    body = {k: (str(v) if v is not None else None) for k, v in body.items()}
    return client.post(f"{API}/inventory/{path}", json=body, headers=headers)


def _rows(client, headers, product_id):
    return sorted(
        (
            r["location_code"].rsplit("/", 1)[-1],
            r["stock_status"],
            r["quantity"],
            r["reserved_quantity"],
        )
        for r in balances(client, headers, product_id=product_id)
    )


def _reserve(client, headers, env, quantity, ref="PED-1"):
    return ok(
        _post(
            client,
            headers,
            "reservations",
            product_id=env["pid"],
            warehouse_id=env["wh"]["warehouse"],
            quantity=quantity,
            reference_type="order",
            reference_id=ref,
        ),
        201,
    )


# --------------------------------------------------------------------------- summary
def test_summary_distinguishes_every_quantity(client, admin_headers, demo_data):
    andina = demo_data["andina"]
    wh = setup_warehouse(client, admin_headers)
    wh2 = setup_warehouse(client, admin_headers, "DEP2")
    product = create_product(client, admin_headers, andina)
    order = create_order(client, admin_headers, andina, wh["warehouse"], [(product["id"], 10)])
    ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"product_id": product["id"], "quantity": "12", "damaged_quantity": "1"}],
        ),
        201,
    )  # 10 AVAILABLE, 2 INSPECTION (overage), 1 BLOCKED (damaged)
    env = {"pid": product["id"], "wh": wh}
    _reserve(client, admin_headers, env, 3)
    ok(
        client.post(
            f"{API}/inventory/transfers",
            json={
                "to_location_id": wh2["P01"],
                "lines": [
                    {"product_id": product["id"], "from_location_id": wh["P01"], "quantity": "2"}
                ],
            },
            headers=admin_headers,
        ),
        201,
    )
    row = summary_row(client, admin_headers, product["id"], wh["warehouse"])
    assert {k: row[k] for k in row if k.endswith("_quantity")} == {
        "physical_quantity": "11.000",  # 8 AVAILABLE + 1 BLOCKED + 2 INSPECTION
        "available_quantity": "5.000",  # 8 - 3 reserved
        "reserved_quantity": "3.000",
        "blocked_quantity": "1.000",
        "inspection_quantity": "2.000",
        "in_transit_quantity": "0.000",
        "outbound_in_transit_quantity": "0.000",
    }
    dest = summary_row(client, admin_headers, product["id"], wh2["warehouse"])
    assert dest["in_transit_quantity"] == "2.000"
    assert dest["outbound_in_transit_quantity"] == "0.000"
    assert dest["physical_quantity"] == "0.000" and dest["available_quantity"] == "0.000"

    [available] = balances(
        client, admin_headers, product_id=product["id"], stock_status="AVAILABLE"
    )
    assert available["quantity"] == "8.000" and available["reserved_quantity"] == "3.000"
    assert available["available_quantity"] == "5.000"
    [blocked] = balances(client, admin_headers, product_id=product["id"], stock_status="BLOCKED")
    assert blocked["available_quantity"] == "0.000"
    assert balances(client, admin_headers, q="N1/P01", product_id=product["id"])
    assert balances(client, admin_headers, q="no-existe") == []


def test_include_zero_balances(client, admin_headers, env):
    ok(
        _post(
            client,
            admin_headers,
            "issues",
            product_id=env["pid"],
            location_id=env["wh"]["P01"],
            quantity=10,
            reason="Egreso total",
        ),
        201,
    )
    assert balances(client, admin_headers, product_id=env["pid"]) == []
    [zero] = balances(client, admin_headers, product_id=env["pid"], include_zero="true")
    assert zero["quantity"] == "0.000"
    assert summary_row(client, admin_headers, env["pid"], env["wh"]["warehouse"]) is None


# --------------------------------------------------------------------------- relocations
def test_relocation(client, admin_headers, env):
    wh = env["wh"]
    [move] = ok(
        _post(
            client,
            admin_headers,
            "relocations",
            product_id=env["pid"],
            location_id=wh["P01"],
            to_location_id=wh["P02"],
            quantity=4,
            reason="Reordenamiento",
        ),
        201,
    )
    assert move["movement_type"] == "RELOCATION"
    assert (move["from_location_code"], move["to_location_code"]) == (
        "DEP1/A/01/E1/N1/P01",
        "DEP1/A/01/E1/N1/P02",
    )
    assert _rows(client, admin_headers, env["pid"]) == [
        ("P01", "AVAILABLE", "6.000", "0.000"),
        ("P02", "AVAILABLE", "4.000", "0.000"),
    ]
    assert mongo_events("inventory.relocated")


def test_relocation_errors(client, admin_headers, env):
    wh = env["wh"]
    base = {"product_id": env["pid"], "location_id": wh["P01"], "quantity": 1}
    assert_error(_post(client, admin_headers, "relocations", **base, to_location_id=wh["P01"]), 422)
    other = setup_warehouse(client, admin_headers, "DEP2")
    assert_error(
        _post(client, admin_headers, "relocations", **base, to_location_id=other["P01"]),
        422,
        "location_warehouse_mismatch",
    )
    assert_error(
        _post(client, admin_headers, "relocations", **base, to_location_id=wh["level"]),
        422,
        "location_not_storable",
    )
    ok(
        client.patch(
            f"{API}/locations/{wh['P02']}", json={"inbound_blocked": True}, headers=admin_headers
        )
    )
    assert_error(
        _post(client, admin_headers, "relocations", **base, to_location_id=wh["P02"]),
        409,
        "location_inbound_blocked",
    )
    ok(client.patch(f"{API}/locations/{wh['P03']}", json={"max_units": "2"}, headers=admin_headers))
    assert_error(
        _post(
            client,
            admin_headers,
            "relocations",
            **{**base, "quantity": 3},
            to_location_id=wh["P03"],
        ),
        409,
        "location_capacity_exceeded",
    )
    error = assert_error(
        _post(
            client,
            admin_headers,
            "relocations",
            **{**base, "quantity": 11},
            to_location_id=wh["receiving"],
        ),
        409,
        "insufficient_stock",
    )
    assert error["details"]["available"] == "10.000"
    assert_error(
        _post(
            client,
            admin_headers,
            "relocations",
            **base,
            to_location_id=wh["receiving"],
            stock_status="IN_TRANSIT",
        ),
        422,
    )
    assert _rows(client, admin_headers, env["pid"]) == [("P01", "AVAILABLE", "10.000", "0.000")]


def test_reserved_stock_cannot_be_relocated_or_issued(client, admin_headers, env):
    _reserve(client, admin_headers, env, 7)
    wh = env["wh"]
    for path, extra in (
        ("relocations", {"to_location_id": wh["P02"]}),
        ("issues", {"reason": "Egreso de prueba"}),
        ("status-changes", {"from_status": "AVAILABLE", "to_status": "BLOCKED", "reason": "x"}),
    ):
        error = assert_error(
            _post(
                client,
                admin_headers,
                path,
                product_id=env["pid"],
                location_id=wh["P01"],
                quantity=4,
                **extra,
            ),
            409,
            "insufficient_stock",
        )
        assert error["details"]["available"] == "3.000"
    error = assert_error(
        _post(
            client,
            admin_headers,
            "adjustments",
            product_id=env["pid"],
            location_id=wh["P01"],
            quantity_delta=-4,
            reason="Ajuste por conteo",
        ),
        409,
        "insufficient_stock",
    )
    # The free part is still operable.
    ok(
        _post(
            client,
            admin_headers,
            "issues",
            product_id=env["pid"],
            location_id=wh["P01"],
            quantity=3,
            reason="Egreso libre",
        ),
        201,
    )
    assert _rows(client, admin_headers, env["pid"]) == [("P01", "AVAILABLE", "7.000", "7.000")]


# --------------------------------------------------------------------------- status changes
@pytest.mark.parametrize(
    "path",
    [
        [("AVAILABLE", "BLOCKED"), ("BLOCKED", "AVAILABLE")],
        [("AVAILABLE", "INSPECTION"), ("INSPECTION", "AVAILABLE")],
        [("AVAILABLE", "INSPECTION"), ("INSPECTION", "BLOCKED"), ("BLOCKED", "AVAILABLE")],
    ],
)
def test_valid_status_changes(client, admin_headers, env, path):
    for from_status, to_status in path:
        [move] = ok(
            _post(
                client,
                admin_headers,
                "status-changes",
                product_id=env["pid"],
                location_id=env["wh"]["P01"],
                quantity=4,
                from_status=from_status,
                to_status=to_status,
                reason="Control de calidad",
            ),
            201,
        )
        assert move["movement_type"] == "STATUS_CHANGE"
        assert (move["from_status"], move["to_status"]) == (from_status, to_status)
        assert move["from_location_id"] == move["to_location_id"] == env["wh"]["P01"]
        statuses = {r[1]: r[2] for r in _rows(client, admin_headers, env["pid"]) if r[2] != "0.000"}
        expected = (
            {"AVAILABLE": "10.000"}
            if to_status == "AVAILABLE"
            else {
                "AVAILABLE": "6.000",
                to_status: "4.000",
            }
        )
        assert statuses == expected


@pytest.mark.parametrize(
    ("from_status", "to_status"),
    [
        ("BLOCKED", "INSPECTION"),
        ("AVAILABLE", "AVAILABLE"),
        ("AVAILABLE", "IN_TRANSIT"),
        ("IN_TRANSIT", "AVAILABLE"),
        ("BLOCKED", "IN_TRANSIT"),
    ],
)
def test_invalid_status_changes(client, admin_headers, env, from_status, to_status):
    assert_error(
        _post(
            client,
            admin_headers,
            "status-changes",
            product_id=env["pid"],
            location_id=env["wh"]["P01"],
            quantity=1,
            from_status=from_status,
            to_status=to_status,
            reason="Prueba",
        ),
        422,
        "invalid_status_transition",
    )


def test_status_change_requires_stock_in_source_status(client, admin_headers, env):
    assert_error(
        _post(
            client,
            admin_headers,
            "status-changes",
            product_id=env["pid"],
            location_id=env["wh"]["P01"],
            quantity=1,
            from_status="BLOCKED",
            to_status="AVAILABLE",
            reason="Desbloqueo",
        ),
        409,
        "insufficient_stock",
    )


# --------------------------------------------------------------------------- issues & adjustments
def test_issue_and_insufficient_stock(client, admin_headers, env):
    base = {"product_id": env["pid"], "location_id": env["wh"]["P01"], "reason": "Venta"}
    [move] = ok(_post(client, admin_headers, "issues", **base, quantity=4), 201)
    assert move["movement_type"] == "ISSUE" and move["to_location_id"] is None
    error = assert_error(
        _post(client, admin_headers, "issues", **base, quantity=7), 409, "insufficient_stock"
    )
    assert error["details"]["available"] == "6.000" and error["details"]["requested"] == "7.000"
    assert_error(
        _post(client, admin_headers, "issues", **base, quantity=1, stock_status="BLOCKED"), 409
    )
    assert_error(
        _post(client, admin_headers, "issues", **base, quantity=1, stock_status="IN_TRANSIT"), 422
    )
    assert_error(_post(client, admin_headers, "issues", **base, quantity="1.5"), 422)
    assert_error(_post(client, admin_headers, "issues", **base, quantity=0), 422)
    assert_error(
        _post(client, admin_headers, "issues", **{**base, "reason": None}, quantity=1), 422
    )
    assert _rows(client, admin_headers, env["pid"]) == [("P01", "AVAILABLE", "6.000", "0.000")]


def test_adjustments(client, admin_headers, env):
    base = {"product_id": env["pid"], "location_id": env["wh"]["P01"], "reason": "Conteo cíclico"}
    [plus] = ok(_post(client, admin_headers, "adjustments", **base, quantity_delta=3), 201)
    assert plus["movement_type"] == "ADJUSTMENT" and plus["from_location_id"] is None
    assert plus["to_status"] == "AVAILABLE" and plus["quantity"] == "3.000"
    [minus] = ok(_post(client, admin_headers, "adjustments", **base, quantity_delta=-5), 201)
    assert minus["to_location_id"] is None and minus["from_status"] == "AVAILABLE"
    ok(
        _post(
            client,
            admin_headers,
            "adjustments",
            **base,
            quantity_delta=2,
            stock_status="BLOCKED",
        ),
        201,
    )
    assert _rows(client, admin_headers, env["pid"]) == [
        ("P01", "AVAILABLE", "8.000", "0.000"),
        ("P01", "BLOCKED", "2.000", "0.000"),
    ]
    assert_error(
        _post(client, admin_headers, "adjustments", **base, quantity_delta=-9),
        409,
        "insufficient_stock",
    )
    assert_error(_post(client, admin_headers, "adjustments", **base, quantity_delta=0), 422)
    assert_error(
        _post(client, admin_headers, "adjustments", **{**base, "reason": "abc"}, quantity_delta=1),
        422,
    )
    assert_error(
        _post(
            client,
            admin_headers,
            "adjustments",
            **base,
            quantity_delta=1,
            stock_status="IN_TRANSIT",
        ),
        422,
    )
    assert_error(
        _post(
            client,
            admin_headers,
            "adjustments",
            **{**base, "location_id": env["wh"]["zone"]},
            quantity_delta=1,
        ),
        422,
        "location_not_storable",
    )
    event = mongo_events("inventory.adjusted")[0]
    assert event["payload"]["quantity_delta"] == "3.000"


def test_adjustment_permission_and_inactive_product(client, admin_headers, auth_headers, env):
    # SUPERVISOR has inventory.adjust; the Andina WAREHOUSE_OPERATOR only inventory.move.
    body = {
        "product_id": env["pid"],
        "location_id": env["wh"]["P01"],
        "quantity_delta": "1",
        "reason": "Conteo cíclico",
    }
    assert_error(
        client.post(f"{API}/inventory/adjustments", json=body, headers=auth_headers(OPERATOR)),
        403,
        "forbidden",
    )
    ok(client.post(f"{API}/products/{env['pid']}/disable", headers=admin_headers))
    assert_error(
        client.post(f"{API}/inventory/adjustments", json=body, headers=admin_headers),
        409,
        "product_inactive",
    )
    # Outflows of an inactive product are still possible (stock must be able to leave).
    ok(
        client.post(
            f"{API}/inventory/adjustments",
            json={**body, "quantity_delta": "-1"},
            headers=admin_headers,
        ),
        201,
    )


def test_operator_scoped_to_andina_operates_andina(
    client, admin_headers, auth_headers, env, demo_data
):
    headers = auth_headers(OPERATOR)
    ok(
        _post(
            client,
            headers,
            "relocations",
            product_id=env["pid"],
            location_id=env["wh"]["P01"],
            to_location_id=env["wh"]["P02"],
            quantity=1,
        ),
        201,
    )
    plata_product = create_product(client, admin_headers, demo_data["plata"], sku="PLATA-1")
    stocked(
        client,
        admin_headers,
        demo_data["plata"],
        env["wh"]["warehouse"],
        env["wh"]["P03"],
        plata_product["id"],
        2,
    )
    assert_error(
        _post(
            client,
            headers,
            "issues",
            product_id=plata_product["id"],
            location_id=env["wh"]["P03"],
            quantity=1,
            reason="Intento cruzado",
        ),
        422,
    )
    assert_error(
        _post(
            client,
            headers,
            "issues",
            customer_id=demo_data["plata"],
            product_id=plata_product["id"],
            location_id=env["wh"]["P03"],
            quantity=1,
            reason="Intento cruzado",
        ),
        403,
        "customer_scope_violation",
    )


def test_tracking_rules_on_operations(client, admin_headers, demo_data):
    andina = demo_data["andina"]
    wh = setup_warehouse(client, admin_headers)
    lot_product = create_product(client, admin_headers, andina, sku="LOTE", tracking_type="LOT")
    serial_product = create_product(
        client, admin_headers, andina, sku="SERIE", tracking_type="SERIAL"
    )
    plain = create_product(client, admin_headers, andina, sku="PLAIN")
    stocked(
        client,
        admin_headers,
        andina,
        wh["warehouse"],
        wh["P01"],
        lot_product["id"],
        5,
        lot_code="L1",
    )
    [lot_row] = balances(client, admin_headers, product_id=lot_product["id"])
    base = {"location_id": wh["P01"], "reason": "Egreso de prueba"}
    assert_error(
        _post(client, admin_headers, "issues", product_id=lot_product["id"], quantity=1, **base),
        422,
        "tracking_required",
    )
    other_lot = ok(
        client.post(
            f"{API}/lots",
            json={"product_id": lot_product["id"], "lot_code": "OTRO"},
            headers=admin_headers,
        ),
        201,
    )
    assert_error(
        _post(
            client,
            admin_headers,
            "issues",
            product_id=lot_product["id"],
            lot_id=other_lot["id"],
            quantity=1,
            **base,
        ),
        409,
        "insufficient_stock",
    )
    ok(
        _post(
            client,
            admin_headers,
            "issues",
            product_id=lot_product["id"],
            lot_id=lot_row["lot_id"],
            quantity=1,
            **base,
        ),
        201,
    )
    stocked(
        client,
        admin_headers,
        andina,
        wh["warehouse"],
        wh["P02"],
        serial_product["id"],
        1,
        serial_numbers=["SN-1"],
    )
    [serial_row] = balances(client, admin_headers, product_id=serial_product["id"])
    assert_error(
        _post(
            client,
            admin_headers,
            "issues",
            product_id=serial_product["id"],
            quantity=1,
            **{**base, "location_id": wh["P02"]},
        ),
        422,
        "tracking_required",
    )
    assert_error(
        _post(
            client,
            admin_headers,
            "adjustments",
            product_id=serial_product["id"],
            serial_id=serial_row["serial_id"],
            location_id=wh["P02"],
            quantity_delta=2,
            reason="Ajuste serie",
        ),
        422,
    )
    # A serial already in stock cannot be adjusted in again somewhere else.
    assert_error(
        _post(
            client,
            admin_headers,
            "adjustments",
            product_id=serial_product["id"],
            serial_id=serial_row["serial_id"],
            location_id=wh["P03"],
            quantity_delta=1,
            reason="Ajuste serie",
        ),
        409,
        "serial_in_stock",
    )
    assert_error(
        _post(
            client,
            admin_headers,
            "issues",
            product_id=plain["id"],
            lot_id=lot_row["lot_id"],
            quantity=1,
            **base,
        ),
        422,
    )


# --------------------------------------------------------------------------- movements
def test_movements_are_immutable_in_postgresql(app, client, admin_headers, env):
    [movement] = movements(client, admin_headers, product_id=env["pid"])
    with app.app_context():
        for sql in (
            "UPDATE inventory_movements SET quantity = 999 WHERE id = :id",
            "UPDATE inventory_movements SET reason = 'cambio' WHERE id = :id",
            "DELETE FROM inventory_movements WHERE id = :id",
        ):
            with pytest.raises(IntegrityError) as excinfo:
                db.session.execute(sa.text(sql), {"id": movement["id"]})
            assert excinfo.value.orig.diag.constraint_name == "trg_inventory_movements_immutable"
            db.session.rollback()
        db.session.remove()
    [again] = movements(client, admin_headers, product_id=env["pid"])
    assert again == movement


def test_balance_constraints_in_postgresql(app, env):
    """CHECKs reject negative stock and reserved above the quantity even bypassing the API."""
    with app.app_context():
        for sql, constraint in (
            (
                "UPDATE inventory_balances SET quantity = -1 WHERE product_id = :p",
                "ck_inventory_balances_quantity_not_negative",
            ),
            (
                "UPDATE inventory_balances SET reserved_quantity = quantity + 1 "
                "WHERE product_id = :p",
                "ck_inventory_balances_reserved_within_quantity",
            ),
        ):
            with pytest.raises(IntegrityError) as excinfo:
                db.session.execute(sa.text(sql), {"p": env["pid"]})
            assert excinfo.value.orig.diag.constraint_name == constraint
            db.session.rollback()
        db.session.remove()


def test_movement_detail_and_filters(client, admin_headers, env):
    [receipt_move] = movements(client, admin_headers, product_id=env["pid"])
    detail = ok(
        client.get(f"{API}/inventory/movements/{receipt_move['id']}", headers=admin_headers)
    )
    assert detail["number"] == "MOV-000001" and detail["created_by"]["full_name"] == "Admin TRACE"
    assert detail["reversed_by_movement_id"] is None
    assert movements(client, admin_headers, movement_type="ISSUE") == []
    assert len(movements(client, admin_headers, location_id=env["wh"]["P01"])) == 1
    assert len(movements(client, admin_headers, warehouse_id=env["wh"]["warehouse"])) == 1
    assert movements(client, admin_headers, date_to="2000-01-01") == []
    assert_error(
        client.get(
            f"{API}/inventory/movements", query_string={"movement_type": "X"}, headers=admin_headers
        ),
        422,
    )
    assert_error(
        client.get(
            f"{API}/inventory/movements/00000000-0000-0000-0000-000000000001", headers=admin_headers
        ),
        404,
    )


def test_reverse_once(client, admin_headers, env):
    [issue] = ok(
        _post(
            client,
            admin_headers,
            "issues",
            product_id=env["pid"],
            location_id=env["wh"]["P01"],
            quantity=4,
            reason="Egreso equivocado",
        ),
        201,
    )
    url = f"{API}/inventory/movements/{issue['id']}/reverse"
    assert_error(client.post(url, json={}, headers=admin_headers), 422)
    reversal = ok(client.post(url, json={"reason": "Corrección"}, headers=admin_headers), 201)
    assert reversal["movement_type"] == "REVERSAL"
    assert reversal["reverses_movement_id"] == issue["id"]
    assert reversal["to_location_id"] == env["wh"]["P01"] and reversal["from_location_id"] is None
    assert reversal["to_status"] == "AVAILABLE" and reversal["quantity"] == "4.000"
    original = ok(client.get(f"{API}/inventory/movements/{issue['id']}", headers=admin_headers))
    assert original["reversed_by_movement_id"] == reversal["id"]
    assert original["quantity"] == "4.000"  # unchanged: compensating record only
    assert _rows(client, admin_headers, env["pid"]) == [("P01", "AVAILABLE", "10.000", "0.000")]

    error = assert_error(
        client.post(url, json={"reason": "Otra vez"}, headers=admin_headers),
        409,
        "movement_already_reversed",
    )
    assert error["details"]["reversed_by_movement_id"] == reversal["id"]
    assert_error(
        client.post(
            f"{API}/inventory/movements/{reversal['id']}/reverse",
            json={"reason": "Revertir la reversión"},
            headers=admin_headers,
        ),
        409,
        "movement_not_reversible",
    )
    assert mongo_events("inventory.movement_reversed")


def test_reverse_relocation_requires_stock_at_destination(client, admin_headers, env):
    wh = env["wh"]
    [relocation] = ok(
        _post(
            client,
            admin_headers,
            "relocations",
            product_id=env["pid"],
            location_id=wh["P01"],
            to_location_id=wh["P02"],
            quantity=4,
        ),
        201,
    )
    ok(
        _post(
            client,
            admin_headers,
            "issues",
            product_id=env["pid"],
            location_id=wh["P02"],
            quantity=2,
            reason="Egreso parcial",
        ),
        201,
    )
    error = assert_error(
        client.post(
            f"{API}/inventory/movements/{relocation['id']}/reverse",
            json={"reason": "Corrección"},
            headers=admin_headers,
        ),
        409,
        "insufficient_stock",
    )
    assert D(error["details"]["available"]) == 2


def test_receipt_and_transfer_movements_are_not_reversible(client, admin_headers, env):
    [receipt_move] = movements(client, admin_headers, product_id=env["pid"])
    assert receipt_move["movement_type"] == "RECEIPT"
    assert_error(
        client.post(
            f"{API}/inventory/movements/{receipt_move['id']}/reverse",
            json={"reason": "Corrección"},
            headers=admin_headers,
        ),
        409,
        "movement_not_reversible",
    )
    other = setup_warehouse(client, admin_headers, "DEP2")
    transfer = ok(
        client.post(
            f"{API}/inventory/transfers",
            json={
                "to_location_id": other["P01"],
                "lines": [
                    {
                        "product_id": env["pid"],
                        "from_location_id": env["wh"]["P01"],
                        "quantity": "1",
                    }
                ],
            },
            headers=admin_headers,
        ),
        201,
    )
    ok(
        client.post(
            f"{API}/inventory/transfers/{transfer['id']}/receive", json={}, headers=admin_headers
        )
    )
    for kind in ("TRANSFER_OUT", "TRANSFER_IN"):
        [move] = movements(client, admin_headers, movement_type=kind)
        assert_error(
            client.post(
                f"{API}/inventory/movements/{move['id']}/reverse",
                json={"reason": "Corrección"},
                headers=admin_headers,
            ),
            409,
            "movement_not_reversible",
        )


def test_reversing_an_adjustment_requires_adjust_permission(client, admin_headers, make_user, env):
    [adjustment] = ok(
        _post(
            client,
            admin_headers,
            "adjustments",
            product_id=env["pid"],
            location_id=env["wh"]["P01"],
            quantity_delta=2,
            reason="Conteo cíclico",
        ),
        201,
    )
    _, headers = make_user("mover@trace.local", ["inventory.read", "inventory.move"])
    assert_error(
        client.post(
            f"{API}/inventory/movements/{adjustment['id']}/reverse",
            json={"reason": "Corrección"},
            headers=headers,
        ),
        403,
    )
    ok(
        client.post(
            f"{API}/inventory/movements/{adjustment['id']}/reverse",
            json={"reason": "Corrección"},
            headers=admin_headers,
        ),
        201,
    )


def test_read_only_roles_cannot_operate(client, auth_headers, env):
    headers = auth_headers(AUDITOR)
    assert balances(client, headers, product_id=env["pid"])
    assert_error(
        _post(
            client,
            headers,
            "issues",
            product_id=env["pid"],
            location_id=env["wh"]["P01"],
            quantity=1,
            reason="Egreso",
        ),
        403,
        "forbidden",
    )
