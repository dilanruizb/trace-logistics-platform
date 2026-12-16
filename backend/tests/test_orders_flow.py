"""Etapa 5 — complete flows through the API.

1. Customer request -> 2 approvals -> order (partial reservation) -> receipt + allocate -> picking
   with a shortage -> close-short -> PICKED -> difference reviewed -> dispatch readiness ready.
2. INBOUND request -> approval -> receipt order (Etapa 4) -> receipt -> stock usable by an order.
"""

from __future__ import annotations

import io

import pytest

from tests.helpers import ANDINA_USER, PLATA_USER, SUPERVISOR, assert_error
from tests.inventory_helpers import balances, receive, summary_row
from tests.orders_helpers import (
    API,
    DESTINATION,
    allocate,
    approve,
    close_short,
    complete_picking,
    confirm,
    create_picking,
    create_policy,
    create_product,
    get_order,
    get_request,
    history,
    ok,
    order_env,
    readiness,
    request_body,
    start_picking,
    stocked,
    submit,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

PDF = b"%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"


def test_dispatch_flow_end_to_end(client, admin_headers, auth_headers, make_user, demo_data):
    env = order_env(client, admin_headers, demo_data)
    wh, andina = env["wh"], env["andina"]
    customer = auth_headers(ANDINA_USER)
    supervisor = auth_headers(SUPERVISOR)
    _, supervisor2 = make_user("supervisor2@trace.local", role="SUPERVISOR")
    picker_id, picker = make_user("picker@trace.local", role="PICKER")
    shirt = create_product(client, admin_headers, andina, sku="REM-001", name="Remera")["id"]
    cap = create_product(client, admin_headers, andina, sku="GOR-001", name="Gorra")["id"]
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P01"], shirt, 6)
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P02"], cap, 5)
    ok(create_policy(client, admin_headers, customer_id=andina, required_approvals=2), 201)

    # 1. The customer creates, documents and submits its request.
    request = ok(
        client.post(
            f"{API}/requests",
            json=request_body(
                wh["warehouse"],
                [(shirt, 10), (cap, 4)],
                priority="HIGH",
                notes="Entrega en horario comercial",
            ),
            headers=customer,
        ),
        201,
    )
    ok(
        client.post(
            f"{API}/requests/{request['id']}/attachments",
            data={"file": (io.BytesIO(PDF), "orden-compra.pdf", "application/pdf")},
            headers=customer,
            content_type="multipart/form-data",
        ),
        201,
    )
    submitted = ok(submit(client, customer, request["id"]))
    assert submitted["status"] == "SUBMITTED" and submitted["required_approvals"] == 2
    assert_error(approve(client, customer, request["id"]), 403, "internal_user_required")

    # 2. Two internal approvals (the second one converts in the same transaction).
    assert ok(approve(client, supervisor, request["id"]))["status"] == "SUBMITTED"
    converted = ok(approve(client, supervisor2, request["id"], notes="OK comercial"))
    assert converted["status"] == "CONVERTED" and converted["order_number"] == "PED-000001"
    order_id = converted["order_id"]

    # The customer follows its order (quantities and status, no picking orders).
    seen = get_order(client, customer, order_id)
    assert seen["status"] == "PARTIALLY_RESERVED" and seen["picking_orders"] == []
    assert seen["destination"]["recipient_name"] == DESTINATION["recipient_name"]
    assert [line["reserved_quantity"] for line in seen["lines"]] == ["6.000", "4.000"]
    assert_error(client.get(f"{API}/orders/{order_id}", headers=auth_headers(PLATA_USER)), 404)

    # 3. More stock arrives and the backorder is allocated (same reservation extended).
    stocked(client, admin_headers, andina, wh["warehouse"], wh["P03"], shirt, 4)
    allocated = ok(allocate(client, supervisor, order_id))
    assert allocated["status"] == "RESERVED" and allocated["skipped"] == []

    # 4. Picking assigned to a picker, with a shortage on one line.
    picking = ok(
        create_picking(client, supervisor, order_id, wh["dispatch"], assigned_to_id=picker_id), 201
    )
    assert get_order(client, supervisor, order_id)["status"] == "IN_PICKING"
    ok(start_picking(client, picker, picking["id"]))
    for line in picking["lines"]:
        if line["product_sku"] == "GOR-001":
            ok(
                confirm(
                    client,
                    picker,
                    picking["id"],
                    line["id"],
                    "3",
                    difference_reason="NOT_FOUND",
                    difference_notes="Falta una gorra en la posición",
                    from_location_id=line["from_location_id"],
                )
            )
        else:
            ok(confirm(client, picker, picking["id"], line["id"], line["quantity_to_pick"]))
    completed = ok(complete_picking(client, picker, picking["id"]))
    assert completed["status"] == "COMPLETED"
    order = get_order(client, supervisor, order_id)
    assert order["status"] == "PARTIALLY_PICKED"
    assert [(line["picked_quantity"], line["pending_quantity"]) for line in order["lines"]] == [
        ("10.000", "0.000"),
        ("3.000", "1.000"),
    ]

    # 5. The missing unit is closed as short: the order is PICKED but the difference is pending.
    closed = ok(close_short(client, supervisor, order_id, "Faltante de picking aceptado"))
    assert closed["status"] == "PICKED" and closed["ready_for_dispatch"] is False
    assert readiness(client, supervisor, order_id)["ready"] is False
    [difference] = ok(
        client.get(
            f"{API}/picking-differences", query_string={"order_id": order_id}, headers=supervisor
        )
    )["items"]
    ok(
        client.post(
            f"{API}/picking-differences/{difference['id']}/review",
            json={"notes": "Se ajustará con inventario"},
            headers=supervisor,
        )
    )

    # 6. Ready for dispatch: everything picked is reserved at DESPACHO.
    result = readiness(client, supervisor, order_id)
    assert result["ready"] is True and all(check["ok"] for check in result["checks"])
    final = get_order(client, customer, order_id)
    assert final["status"] == "PICKED" and final["ready_for_dispatch"] is True
    staged = {
        r["product_sku"]: (r["quantity"], r["reserved_quantity"])
        for r in balances(client, admin_headers, location_id=wh["dispatch"])
    }
    assert staged == {"REM-001": ("10.000", "10.000"), "GOR-001": ("3.000", "3.000")}
    blocked = balances(client, admin_headers, product_id=cap, stock_status="BLOCKED")
    assert [(r["location_id"], r["quantity"]) for r in blocked] == [(wh["P02"], "1.000")]
    assert [e["event_type"] for e in history(client, customer, order_id)] == [
        "created",
        "allocated",
        "picking_created",
        "picking_line_confirmed",  # REM-001 at P01
        "picking_difference",  # GOR-001 at P02
        "picking_line_confirmed",  # REM-001 at P03
        "picking_completed",
        "short_closed",
        "picking_difference_reviewed",
    ]
    assert get_request(client, customer, request["id"])["order_number"] == "PED-000001"


def test_inbound_flow_creates_receipt_order(client, admin_headers, auth_headers, demo_data):
    env = order_env(client, admin_headers, demo_data)
    wh, andina = env["wh"], env["andina"]
    customer = auth_headers(ANDINA_USER)
    supervisor = auth_headers(SUPERVISOR)
    pid = create_product(client, admin_headers, andina, sku="ING-001")["id"]
    other = create_product(client, admin_headers, andina, sku="ING-002")["id"]

    request = ok(
        client.post(
            f"{API}/requests",
            json=request_body(
                wh["warehouse"],
                [(pid, 12), (other, 5)],
                request_type="INBOUND",
                supplier_name="Textil del Sur",
                required_date="2027-02-01",
            ),
            headers=customer,
        ),
        201,
    )
    ok(submit(client, customer, request["id"]))
    lines = {line["product_sku"]: line["id"] for line in request["lines"]}
    converted = ok(
        approve(
            client,
            supervisor,
            request["id"],
            lines=[{"line_id": lines["ING-002"], "approved_quantity": "0"}],
        )
    )
    assert converted["status"] == "CONVERTED" and converted["order_id"] is None
    assert converted["receipt_order_number"].startswith("REC-")

    receipt_order = ok(
        client.get(f"{API}/receipt-orders/{converted['receipt_order_id']}", headers=admin_headers)
    )
    assert receipt_order["supplier_name"] == "Textil del Sur"
    assert receipt_order["supplier_reference"] == request["number"]
    assert receipt_order["customer_id"] == str(andina)
    # Lines approved in 0 are not part of the receipt order.
    assert [
        (line["product_sku"], line["expected_quantity"]) for line in receipt_order["lines"]
    ] == [("ING-001", "12.000")]
    ok(
        receive(
            client,
            admin_headers,
            receipt_order["id"],
            wh["P01"],
            [{"order_line_id": receipt_order["lines"][0]["id"], "quantity": "12"}],
        ),
        201,
    )
    row = summary_row(client, admin_headers, pid, wh["warehouse"])
    assert row["available_quantity"] == "12.000"
