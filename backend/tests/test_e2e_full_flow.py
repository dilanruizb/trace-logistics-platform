"""Etapa 11 -- complete business scenario through the real API (14 steps) and its variants.

1 customer · 2 products · 3 receipt · 4 storage · 5 stock query · 6 request · 7 approval ·
8 reservation · 9 picking · 10 dispatch · 11 tracking · 12 delivery · 13 evidence ·
14 history / traceability.

After every scenario: balances equal movements and reservations equal allocations
(``flask inventory check`` equivalent), notifications were generated for the right people only,
and the critical actions are in the audit log.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal

import pytest

from tests.audit_helpers import audit_rows
from tests.deliveries_helpers import (
    PNG,
    attempt,
    attempt_data,
    items_of,
    return_shipment,
    returns_location,
)
from tests.helpers import ANDINA_USER, SUPERVISOR, assert_error
from tests.inventory_helpers import (
    balances,
    check_consistency,
    create_order,
    movements,
    receive,
    setup_warehouse,
    summary_row,
)
from tests.notifications_helpers import API, db_rows, dispatch, inbox
from tests.orders_helpers import (
    approve,
    complete_picking,
    confirm,
    create_picking,
    create_product,
    create_request,
    dispatch_location,
    get_order,
    get_picking,
    history,
    scalar,
    start_picking,
    submit,
)
from tests.shipments_helpers import (
    add_package,
    confirm_dispatch,
    create_dispatch,
    create_shipment,
    get_shipment,
    make_carrier,
    mark_ready,
    ok,
    tracking,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

NEW_TAX_ID = "30-71999999-7"


@pytest.fixture
def cast(client, app, admin_headers, auth_headers, make_user):
    """Admin, supervisor, the NEW customer (created through the API) and its user, and the
    demo customer Andina's user as 'the other customer'."""
    created = ok(
        client.post(
            f"{API}/customers",
            json={"business_name": "Cliente E2E S.A.", "tax_identifier": NEW_TAX_ID},
            headers=admin_headers,
        ),
        201,
    )
    customer_id = created["id"]
    user_id, customer = make_user(
        "cliente.e2e@qa.test", role="CUSTOMER_USER", customer_id=customer_id, role_scope=customer_id
    )
    return {
        "admin": admin_headers,
        "sup": auth_headers(SUPERVISOR),
        "customer_id": customer_id,
        "customer": customer,
        "customer_user_id": user_id,
        "customer_user_email": "cliente.e2e@qa.test",
        "other": auth_headers(ANDINA_USER),
    }


def _notified(app, email: str) -> list[tuple[str, str]]:
    rows = db_rows(
        app,
        "SELECT n.event_type, n.body FROM notifications n JOIN users u ON u.id = n.user_id "
        "WHERE u.email = :e ORDER BY n.created_at, n.id",
        e=email,
    )
    return [(r["event_type"], r["body"]) for r in rows]


def _audited(app, entity_type: str) -> int:
    return len(audit_rows(app, "entity_type = :t AND actor_user_id IS NOT NULL", t=entity_type))


def _ship_and_dispatch(client, cast, order, carrier, wid, quantity):
    admin = cast["admin"]
    line = order["lines"][0]
    shipment = ok(create_shipment(client, admin, order["id"], carrier), 201)
    ok(add_package(client, admin, shipment["id"], [(line["id"], quantity)]), 201)
    ok(mark_ready(client, admin, shipment["id"]))
    dispatch_doc = ok(create_dispatch(client, admin, wid, carrier["id"], [shipment["id"]]), 201)
    ok(confirm_dispatch(client, admin, dispatch_doc["id"]))
    return get_shipment(client, admin, shipment["id"])


def _track(client, headers, shipment_id, *statuses):
    for status in statuses:
        response = client.post(
            f"{API}/shipments/{shipment_id}/tracking-events",
            json={"status": status},
            headers=headers,
        )
        assert response.status_code == 201, response.get_json()


# =============================================================================== the 14 steps
def test_complete_flow_from_customer_creation_to_traceability(client, app, cast):
    admin, sup, customer = cast["admin"], cast["sup"], cast["customer"]
    customer_id = cast["customer_id"]

    # 1. New customer (done by the fixture): active, with its own user; others cannot see it.
    detail = ok(client.get(f"{API}/customers/{customer_id}", headers=admin))
    assert detail["is_active"] is True and detail["tax_identifier"] == NEW_TAX_ID
    assert_error(client.get(f"{API}/customers/{customer_id}", headers=cast["other"]), 404)

    # 2. Products of that customer, identifiable by SKU (and found through the search).
    product = create_product(client, admin, customer_id, sku="E2E-001", name="Caja E2E")
    assert product["sku"] == "E2E-001" and product["customer_id"] == customer_id
    found = ok(client.get(f"{API}/products?q=E2E-001", headers=customer))["items"]
    assert [p["id"] for p in found] == [product["id"]]
    assert ok(client.get(f"{API}/products?q=E2E-001", headers=cast["other"]))["items"] == []

    # 3. Reception (receipt order + receipt) into the RECEIVING location.
    wh = setup_warehouse(client, admin, "E2E1")
    wh["dispatch"] = dispatch_location(client, admin, wh["warehouse"])
    order_in = create_order(client, admin, customer_id, wh["warehouse"], [(product["id"], 20)])
    receipt = ok(
        receive(
            client,
            admin,
            order_in["id"],
            wh["receiving"],
            [{"order_line_id": order_in["lines"][0]["id"], "quantity": "20"}],
        ),
        201,
    )
    assert receipt["number"].startswith("RCP-")

    # 4. Storage: from the receiving dock to a shelf position (relocation = movement pair).
    [move] = ok(
        client.post(
            f"{API}/inventory/relocations",
            json={
                "product_id": product["id"],
                "location_id": wh["receiving"],
                "to_location_id": wh["P01"],
                "quantity": 20,
                "reason": "Almacenamiento",
            },
            headers=admin,
        ),
        201,
    )
    assert move["movement_type"] == "RELOCATION"

    # 5. Stock query: physical, available and reserved are different things.
    row = summary_row(client, customer, product["id"], wh["warehouse"])
    assert Decimal(row["physical_quantity"]) == 20 and Decimal(row["available_quantity"]) == 20
    assert Decimal(row["reserved_quantity"]) == 0
    assert summary_row(client, cast["other"], product["id"], wh["warehouse"]) is None

    # 6. The customer requests 12 units and submits the request.
    request = create_request(
        client, customer, wh["warehouse"], [(product["id"], 12)], customer_id=customer_id
    )
    submitted = ok(submit(client, customer, request["id"]))
    assert submitted["status"] == "SUBMITTED"
    # No self-approval and no approval by an external user.
    assert_error(approve(client, customer, request["id"]), 403, "internal_user_required")

    # 7. Approval by an internal user other than the requester -> converted to an order.
    converted = ok(approve(client, sup, request["id"]))
    assert converted["status"] == "CONVERTED" and converted["order_id"]
    order_id = converted["order_id"]

    # 8. Reservation: 12 units reserved, availability drops, physical stock is unchanged.
    order = get_order(client, customer, order_id)
    assert order["status"] == "RESERVED"
    assert [line["reserved_quantity"] for line in order["lines"]] == ["12.000"]
    row = summary_row(client, admin, product["id"], wh["warehouse"])
    assert (
        Decimal(row["physical_quantity"]),
        Decimal(row["available_quantity"]),
        Decimal(row["reserved_quantity"]),
    ) == (
        20,
        8,
        12,
    )
    assert_error(client.get(f"{API}/orders/{order_id}", headers=cast["other"]), 404)

    # 9. Picking: created, started, confirmed line by line and completed.
    picking = ok(create_picking(client, admin, order_id, wh["dispatch"]), 201)
    ok(start_picking(client, admin, picking["id"]))
    for line in picking["lines"]:
        ok(confirm(client, admin, picking["id"], line["id"], line["quantity_to_pick"]))
    assert ok(complete_picking(client, admin, picking["id"]))["status"] == "COMPLETED"
    order = get_order(client, admin, order_id)
    assert order["status"] == "PICKED" and order["lines"][0]["picked_quantity"] == "12.000"

    # 10. Dispatch: a shipment with one package of 12 units leaves with a carrier.
    carrier = make_carrier(client, admin, code="E2ECAR")
    shipment = _ship_and_dispatch(client, cast, order, carrier, wh["warehouse"], 12)
    assert shipment["status"] == "DISPATCHED" and shipment["tracking_code"]
    assert get_order(client, admin, order_id)["status"] == "SHIPPED"
    assert (
        Decimal(summary_row(client, admin, product["id"], wh["warehouse"])["physical_quantity"])
        == 8
    )

    # 11. Tracking: the customer follows its own shipment, not the others'.
    _track(client, admin, shipment["id"], "IN_TRANSIT", "OUT_FOR_DELIVERY")
    events = tracking(client, customer, shipment["id"])
    assert [e["status"] for e in events][-2:] == ["IN_TRANSIT", "OUT_FOR_DELIVERY"]
    assert_error(client.get(f"{API}/shipments/{shipment['id']}", headers=cast["other"]), 404)

    # 12. Delivery with signature.
    delivered = ok(attempt(client, admin, shipment["id"], attempt_data("DELIVERED")), 201)
    assert (
        delivered["result"] == "DELIVERED"
        and get_shipment(client, admin, shipment["id"])["status"] == "DELIVERED"
    )

    # 13. Evidence: stored with its hash and downloadable by the customer, not by another one.
    [evidence] = delivered["evidences"]
    assert evidence["sha256"] == hashlib.sha256(PNG).hexdigest()
    path = f"{API}/delivery-attempts/{delivered['id']}/evidences/{evidence['id']}/download"
    download = client.get(path, headers=customer)
    assert download.status_code == 200 and download.data == PNG
    assert client.get(path, headers=cast["other"]).status_code == 404

    # 14. History and traceability: every stage is in the timeline of the order.
    kinds = {e["event_type"] for e in history(client, admin, order_id)}
    assert {"shipment_delivered"} <= kinds
    timeline = ok(client.get(f"{API}/traceability/timeline/order/{order_id}", headers=customer))
    titles = " | ".join(e["title"] for e in timeline["items"])
    stamps = [e["occurred_at"] for e in timeline["items"]]
    assert stamps == sorted(stamps) and timeline["total"] >= 8, titles
    assert {e["kind"] for e in timeline["items"]} >= {
        "REQUEST",
        "APPROVAL",
        "RESERVATION",
        "PICKING",
    }
    assert_error(
        client.get(f"{API}/traceability/timeline/order/{order_id}", headers=cast["other"]), 404
    )
    trajectory = ok(client.get(f"{API}/traceability/products/{product['id']}", headers=admin))
    assert trajectory

    # ---- balances = movements, reservations = allocations (flask inventory check equivalent)
    assert check_consistency(app) == []
    result = app.test_cli_runner().invoke(args=["inventory", "check"])
    assert result.exit_code == 0, result.output
    assert Decimal(sum(Decimal(b["quantity"]) for b in balances(client, admin))) == 8
    types = {m["movement_type"] for m in movements(client, admin)}
    assert {"RECEIPT", "RELOCATION", "SHIPMENT_OUT"} <= types or len(types) >= 3

    # ---- notifications generated for the customer and its own events only
    result = dispatch(app)
    assert result["fan_out"]["events"] >= 6
    mine = _notified(app, cast["customer_user_email"])
    # (one dispatcher round creates them in one transaction: compare without relying on order)
    assert sorted(t for t, _ in mine) == sorted(
        [
            "receipt.confirmed",
            "order.approved",
            "order.picked",
            "shipment.dispatched",
            "shipment.status_changed",
            "shipment.status_changed",
            "delivery.recorded",
        ]
    )
    assert any("ENV-" in body for _, body in mine) and all(body for _, body in mine)
    assert _notified(app, ANDINA_USER) == []  # the other customer gets nothing
    listing = inbox(client, customer)
    assert listing["total"] == 7 and all(i["customer_id"] == customer_id for i in listing["items"])
    assert inbox(client, cast["other"])["total"] == 0
    admin_events = [t for t, _ in _notified(app, "admin@trace.local")]
    assert "delivery.recorded" in admin_events and "order.approved" in admin_events

    # ---- audit of the critical actions
    for entity in (
        "customers",
        "products",
        "receipts",
        "operation_requests",
        "orders",
        "picking_orders",
        "shipments",
        "delivery_attempts",
    ):
        assert _audited(app, entity) > 0, entity
    assert any(
        r["operation"] == "INSERT" and r["actor_user_id"] is not None
        for r in audit_rows(app, "entity_type = 'customers'")
    )


# =============================================================================== variants
def test_partial_receipt_with_damaged_units_keeps_discrepant_quantities_unavailable(
    client, app, cast
):
    admin, customer = cast["admin"], cast["customer"]
    product = create_product(client, admin, cast["customer_id"], sku="E2E-PAR", name="Parcial")
    wh = setup_warehouse(client, admin, "E2E2")
    order_in = create_order(
        client, admin, cast["customer_id"], wh["warehouse"], [(product["id"], 20)]
    )
    line = order_in["lines"][0]

    first = ok(
        receive(
            client,
            admin,
            order_in["id"],
            wh["P01"],
            [{"order_line_id": line["id"], "quantity": "9", "damaged_quantity": "3"}],
        ),
        201,
    )
    row = summary_row(client, admin, product["id"], wh["warehouse"])
    # 9 good units are available; the 3 damaged ones are BLOCKED (counted as received, never usable)
    assert Decimal(row["available_quantity"]) == 9
    assert Decimal(row["blocked_quantity"]) == 3 and Decimal(row["physical_quantity"]) == 12
    discrepancies = ok(client.get(f"{API}/discrepancies", headers=admin))["items"]
    assert len(discrepancies) == 1
    assert discrepancies[0]["receipt_id"] == first["id"]
    assert get_order_status(client, admin, order_in["id"]) == "PARTIALLY_RECEIVED"

    # Second (final) partial receipt completes the order.
    ok(
        receive(
            client,
            admin,
            order_in["id"],
            wh["P01"],
            [{"order_line_id": line["id"], "quantity": "8"}],
        ),
        201,
    )
    assert get_order_status(client, admin, order_in["id"]) == "RECEIVED"
    row = summary_row(client, admin, product["id"], wh["warehouse"])
    assert Decimal(row["available_quantity"]) == 17 and Decimal(row["physical_quantity"]) == 20
    assert Decimal(row["blocked_quantity"]) == 3
    assert check_consistency(app) == []

    dispatch(app)
    types = [t for t, _ in _notified(app, cast["customer_user_email"])]
    assert types.count("receipt.confirmed") == 2 and types.count("receipt.discrepancy") == 1
    assert [t for t, _ in _notified(app, ANDINA_USER)] == []
    body = next(
        b for t, b in _notified(app, cast["customer_user_email"]) if t == "receipt.discrepancy"
    )
    assert "discrepancias" in body and first["number"] in body
    assert inbox(client, customer, event_type="receipt.discrepancy")["total"] == 1


def get_order_status(client, headers, receipt_order_id):
    return ok(client.get(f"{API}/receipt-orders/{receipt_order_id}", headers=headers))["status"]


def test_partial_delivery_then_return_of_the_pending_units(client, app, cast):
    admin, sup = cast["admin"], cast["sup"]
    product = create_product(client, admin, cast["customer_id"], sku="E2E-DEV", name="Devolución")
    wh = setup_warehouse(client, admin, "E2E3")
    wh["dispatch"] = dispatch_location(client, admin, wh["warehouse"])
    order_in = create_order(
        client, admin, cast["customer_id"], wh["warehouse"], [(product["id"], 10)]
    )
    ok(
        receive(
            client,
            admin,
            order_in["id"],
            wh["P01"],
            [{"order_line_id": order_in["lines"][0]["id"], "quantity": "10"}],
        ),
        201,
    )
    request = create_request(
        client,
        cast["customer"],
        wh["warehouse"],
        [(product["id"], 10)],
        customer_id=cast["customer_id"],
    )
    ok(submit(client, cast["customer"], request["id"]))
    order_id = ok(approve(client, sup, request["id"]))["order_id"]
    picking = ok(create_picking(client, admin, order_id, wh["dispatch"]), 201)
    ok(start_picking(client, admin, picking["id"]))
    for line in get_picking(client, admin, picking["id"])["lines"]:
        ok(confirm(client, admin, picking["id"], line["id"], line["quantity_to_pick"]))
    ok(complete_picking(client, admin, picking["id"]))
    carrier = make_carrier(client, admin, code="E2EDEV")
    order = get_order(client, admin, order_id)
    line = order["lines"][0]
    shipment = ok(create_shipment(client, admin, order_id, carrier), 201)
    for quantity in (6, 4):  # two packages
        ok(add_package(client, admin, shipment["id"], [(line["id"], quantity)]), 201)
    ok(mark_ready(client, admin, shipment["id"]))
    dispatch_doc = ok(
        create_dispatch(client, admin, wh["warehouse"], carrier["id"], [shipment["id"]]), 201
    )
    ok(confirm_dispatch(client, admin, dispatch_doc["id"]))
    _track(client, admin, shipment["id"], "IN_TRANSIT", "OUT_FOR_DELIVERY")

    first, _ = items_of(client, admin, shipment["id"])
    partial = ok(
        attempt(
            client,
            admin,
            shipment["id"],
            attempt_data(
                "PARTIAL",
                failure_reason="REFUSED",
                items=[{"shipment_item_id": first["id"], "delivered_quantity": "6"}],
            ),
        ),
        201,
    )
    assert partial["result"] == "PARTIAL"
    location = returns_location(client, {"admin": admin, "wid": wh["warehouse"]})
    returned = ok(
        return_shipment(client, sup, shipment["id"], location, "Rechazado por el cliente")
    )
    assert returned["status"] == "RETURNED"

    # 4 units came back, held in the RETURNS location pending inspection (not available).
    back = [b for b in balances(client, admin) if b["location_code"].endswith("DEVOL")]
    assert sum(Decimal(b["quantity"]) for b in back) == 4
    row = summary_row(client, admin, product["id"], wh["warehouse"])
    assert Decimal(row["available_quantity"]) == 0
    delivered_total = scalar(
        app, "SELECT delivered_quantity FROM order_lines WHERE order_id = :o", o=order_id
    )
    assert delivered_total == 6
    assert Decimal(get_order(client, admin, order_id)["lines"][0]["returned_quantity"]) == 4
    assert check_consistency(app) == []
    assert app.test_cli_runner().invoke(args=["inventory", "check"]).exit_code == 0

    dispatch(app)
    mine = _notified(app, cast["customer_user_email"])
    results = [b for t, b in mine if t == "delivery.recorded"]
    assert len(results) == 1 and "PARTIAL" in results[0]
    changes = [b for t, b in mine if t == "shipment.status_changed"]
    assert any("RETURNED" in b for b in changes)
    assert [t for t, _ in _notified(app, ANDINA_USER)] == []


def test_incident_opened_and_resolved_notifies_the_customer_and_stays_private(
    client, app, cast, demo_data
):
    from tests.incidents_helpers import advance, new_incident, types_by_code

    admin = cast["admin"]
    types = types_by_code(client, admin)
    incident = new_incident(
        client, admin, types["DELAY"]["id"], cast["customer_id"], title="Demora E2E"
    )
    admin_id = db_rows(app, "SELECT id::text AS i FROM users WHERE email = 'admin@trace.local'")[0][
        "i"
    ]
    advance(client, admin, incident["id"], "RESOLVED", assignee_id=admin_id)
    dispatch(app)
    mine = _notified(app, cast["customer_user_email"])
    bodies = dict(mine)
    assert sorted(bodies) == ["incident.opened", "incident.resolved"]
    assert bodies["incident.opened"] == f"Se abrió la incidencia {incident['number']}."
    assert bodies["incident.resolved"] == f"Se resolvió la incidencia {incident['number']}."
    assert _notified(app, ANDINA_USER) == []
    # The other customer can neither read the incident nor its notifications.
    assert_error(client.get(f"{API}/incidents/{incident['id']}", headers=cast["other"]), 404)
    assert inbox(client, cast["other"])["total"] == 0
    assert _audited(app, "incidents") > 0
