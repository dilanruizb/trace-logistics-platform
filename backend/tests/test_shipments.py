"""Etapa 6 — shipments: creation (readiness, carrier / service / coverage), an order split into
several shipments, packages (lot / serial, packable limits, service limits), edition rules, every
valid and invalid status transition, mark-ready / reopen / cancel / return, tracking events,
``by-tracking`` and list filters."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest

from tests.helpers import ADMIN, SUPERVISOR, assert_error
from tests.inventory_helpers import balances, movements
from tests.orders_helpers import (
    approved_order,
    complete_picking,
    confirm,
    create_location,
    create_picking,
    get_order,
    start_picking,
)
from tests.shipments_helpers import (
    API,
    DESTINATION,
    D,
    add_package,
    confirm_dispatch,
    create_dispatch,
    create_product,
    create_shipment,
    get_shipment,
    make_carrier,
    mark_ready,
    ok,
    ready_shipment,
    ship_env,
    stocked,
    tracking,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data)
    env["admin"] = admin_headers
    return env


def _track(client, headers, shipment_id, status=None, **body):
    return client.post(
        f"{API}/shipments/{shipment_id}/tracking-events",
        json={"status": status, **body},
        headers=headers,
    )


def _dispatched(client, admin, env, quantity=None):
    """A DISPATCHED shipment (and its confirmed dispatch) of the env order."""
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], quantity)
    dispatch = ok(
        create_dispatch(
            client, admin, env["wh"]["warehouse"], env["carrier"]["id"], [shipment["id"]]
        ),
        201,
    )
    ok(confirm_dispatch(client, admin, dispatch["id"]))
    return get_shipment(client, admin, shipment["id"]), dispatch


def _returns_location(client, admin, env):
    """The RETURNS location of the warehouse (created on first use)."""
    existing = ok(
        client.get(
            f"{API}/locations",
            query_string={"warehouse_id": env["wh"]["warehouse"], "q": "DEVOL"},
            headers=admin,
        )
    )["items"]
    if existing:
        return existing[0]["id"]
    return create_location(
        client, admin, env["wh"]["warehouse"], "DEVOL", "SPECIAL", special_purpose="RETURNS"
    )["id"]


# ----------------------------------------------------------------------------- creation
def test_create_shipment_shape_and_defaults(client, env, demo_data):
    admin = env["admin"]
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)

    assert shipment["number"] == "ENV-000001"
    assert re.fullmatch(r"TRC[A-Z0-9]{9}", shipment["tracking_code"])
    assert len(shipment["tracking_code"]) == 12
    assert shipment["status"] == "PENDING"
    assert shipment["order_id"] == env["order"]["id"]
    assert shipment["order_number"] == env["order"]["number"]
    assert shipment["customer_id"] == str(env["andina"])
    assert shipment["customer_name"] == "Distribuidora Andina S.A."
    assert shipment["warehouse_code"] == "DEP1"
    assert shipment["carrier_id"] == env["carrier"]["id"]
    assert shipment["carrier_service_id"] == env["carrier"]["service"]["id"]
    assert shipment["destination"]["recipient_name"] == DESTINATION["recipient_name"]
    assert shipment["destination"]["city"] == "Rosario"  # copy of the order's destination
    assert shipment["packages"] == [] and shipment["packages_count"] == 0
    assert shipment["items_summary"] == []
    assert shipment["total_weight_kg"] == "0.000"
    assert shipment["dispatch_id"] is None and shipment["dispatched_at"] is None
    assert shipment["external_reference"] is None and shipment["tracking_url"] is None
    assert shipment["created_by"]["id"] == str(demo_data["users"][ADMIN])
    # The order lists its shipments.
    order = get_order(client, admin, env["order"]["id"])
    assert [(s["id"], s["status"]) for s in order["shipments"]] == [(shipment["id"], "PENDING")]
    # The first tracking event is the creation.
    events = tracking(client, admin, shipment["id"])
    assert [(e["status"], e["source"], e["event_type"]) for e in events] == [
        ("PENDING", "SYSTEM", "STATUS_CHANGE")
    ]


def test_tracking_codes_are_unique_and_opaque(client, env):
    admin = env["admin"]
    codes = set()
    for _ in range(3):
        shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
        codes.add(shipment["tracking_code"])
        # No ambiguous characters and no data leaked from the order / customer.
        assert not set(shipment["tracking_code"][3:]) & set("0O1IL")
    assert len(codes) == 3


def test_create_shipment_with_custom_destination_and_notes(client, env):
    admin = env["admin"]
    destination = {**DESTINATION, "recipient_name": "Otro Destinatario", "city": "Rafaela"}
    shipment = ok(
        create_shipment(
            client,
            admin,
            env["order"]["id"],
            env["carrier"],
            destination=destination,
            notes="Frágil",
        ),
        201,
    )
    assert shipment["destination"]["recipient_name"] == "Otro Destinatario"
    assert shipment["destination"]["city"] == "Rafaela"
    assert shipment["notes"] == "Frágil"


def test_create_shipment_requires_a_picked_order(client, env, auth_headers):
    admin = env["admin"]
    wh = env["wh"]
    pid = create_product(client, admin, env["andina"], sku="NOPICK")["id"]
    stocked(client, admin, env["andina"], wh["warehouse"], wh["P02"], pid, 5)
    _, order = approved_order(
        client,
        admin,
        auth_headers(SUPERVISOR),
        wh["warehouse"],
        [(pid, 5)],
        customer_id=env["andina"],
    )
    assert order["status"] == "RESERVED"
    error = assert_error(
        create_shipment(client, admin, order["id"], env["carrier"]),
        409,
        "order_not_ready_for_dispatch",
    )
    assert "checks" in error["details"]


def test_create_shipment_order_in_picking_is_not_ready(client, env, auth_headers):
    admin = env["admin"]
    wh = env["wh"]
    pid = create_product(client, admin, env["andina"], sku="INPICK")["id"]
    stocked(client, admin, env["andina"], wh["warehouse"], wh["P02"], pid, 5)
    _, order = approved_order(
        client,
        admin,
        auth_headers(SUPERVISOR),
        wh["warehouse"],
        [(pid, 5)],
        customer_id=env["andina"],
    )
    picking = ok(create_picking(client, admin, order["id"], wh["dispatch"]), 201)
    ok(start_picking(client, admin, picking["id"]))
    assert_error(
        create_shipment(client, admin, order["id"], env["carrier"]),
        409,
        "order_not_ready_for_dispatch",
    )


def test_create_shipment_unknown_order_or_carrier(client, env):
    admin = env["admin"]
    assert_error(
        create_shipment(client, admin, "00000000-0000-4000-8000-000000000000", env["carrier"]), 404
    )
    ghost = {"id": "00000000-0000-4000-8000-000000000000", "service": env["carrier"]["service"]}
    assert_error(create_shipment(client, admin, env["order"]["id"], ghost), 422)


@pytest.mark.parametrize(
    "overrides",
    [
        {"carrier_id": None},
        {"carrier_service_id": None},
        {"carrier_id": "no-uuid"},
        {"notes": "x" * 1001},
        {"destination": {"address": "sin destinatario"}},
        {"campo_desconocido": 1},
    ],
)
def test_create_shipment_validation(client, env, overrides):
    body = {
        "carrier_id": env["carrier"]["id"],
        "carrier_service_id": env["carrier"]["service"]["id"],
        **overrides,
    }
    body = {k: v for k, v in body.items() if v is not None}
    assert_error(
        client.post(
            f"{API}/orders/{env['order']['id']}/shipments", json=body, headers=env["admin"]
        ),
        422,
        "validation_error",
    )


def test_service_of_another_carrier_is_rejected(client, env):
    admin = env["admin"]
    other = make_carrier(client, admin, "OTRO")
    mixed = {"id": env["carrier"]["id"], "service": other["service"]}
    assert_error(create_shipment(client, admin, env["order"]["id"], mixed), 422, "validation_error")


def test_inactive_service_is_rejected(client, env):
    admin = env["admin"]
    carrier = env["carrier"]
    ok(
        client.patch(
            f"{API}/carriers/{carrier['id']}/services/{carrier['service']['id']}",
            json={"is_active": False},
            headers=admin,
        )
    )
    assert_error(
        create_shipment(client, admin, env["order"]["id"], carrier), 409, "carrier_service_inactive"
    )


def test_destination_must_be_covered(client, env):
    admin = env["admin"]
    carrier = make_carrier(client, admin, "SOLOSF", coverage=False)
    ok(
        client.put(
            f"{API}/carriers/{carrier['id']}/coverage",
            json={"coverage": [{"province": "Mendoza"}]},
            headers=admin,
        )
    )
    error = assert_error(
        create_shipment(client, admin, env["order"]["id"], carrier), 409, "destination_not_covered"
    )
    assert error["details"]["province"] == "Santa Fe"
    # A covered custom destination works for the same carrier.
    destination = {**DESTINATION, "province": "Mendoza", "city": "Mendoza", "postal_code": "5500"}
    assert (
        ok(
            create_shipment(client, admin, env["order"]["id"], carrier, destination=destination),
            201,
        )["status"]
        == "PENDING"
    )


def test_pickup_orders_do_not_need_coverage(client, env, auth_headers):
    admin = env["admin"]
    wh = env["wh"]
    pid = create_product(client, admin, env["andina"], sku="PICKUP")["id"]
    stocked(client, admin, env["andina"], wh["warehouse"], wh["P03"], pid, 3)
    request_extra = {"request_type": "PICKUP", "destination": {"recipient_name": "Retira Pedro"}}
    _, order = approved_order(
        client,
        admin,
        auth_headers(SUPERVISOR),
        wh["warehouse"],
        [(pid, 3)],
        customer_id=env["andina"],
        **request_extra,
    )
    picking = ok(create_picking(client, admin, order["id"], wh["dispatch"]), 201)
    ok(start_picking(client, admin, picking["id"]))
    for line in picking["lines"]:
        ok(confirm(client, admin, picking["id"], line["id"], line["quantity_to_pick"]))
    ok(complete_picking(client, admin, picking["id"]))
    nowhere = make_carrier(client, admin, "NOCOVER", coverage=False)
    shipment = ok(create_shipment(client, admin, order["id"], nowhere), 201)
    assert shipment["destination"]["recipient_name"] == "Retira Pedro"


# ----------------------------------------------------------------------------- split in several
def test_order_split_into_several_shipments(client, env):
    admin = env["admin"]
    order = env["order"]
    first = ready_shipment(client, admin, order, env["carrier"], 4)
    second = ready_shipment(client, admin, order, env["carrier"], 3)
    third = ready_shipment(client, admin, order, env["carrier"], 3)

    assert [s["number"] for s in (first, second, third)] == [
        "ENV-000001",
        "ENV-000002",
        "ENV-000003",
    ]
    assert len({s["tracking_code"] for s in (first, second, third)}) == 3
    # Nothing left to pack: a fourth shipment cannot even be created.
    assert_error(
        create_shipment(client, admin, order["id"], env["carrier"]),
        409,
        "order_not_ready_for_dispatch",
    )
    # Dispatching one by one: PARTIALLY_SHIPPED, ..., SHIPPED.
    expected = [
        ("PARTIALLY_SHIPPED", "4.000"),
        ("PARTIALLY_SHIPPED", "7.000"),
        ("SHIPPED", "10.000"),
    ]
    for shipment, (status, shipped) in zip((first, second, third), expected, strict=True):
        dispatch = ok(
            create_dispatch(
                client, admin, env["wh"]["warehouse"], env["carrier"]["id"], [shipment["id"]]
            ),
            201,
        )
        ok(confirm_dispatch(client, admin, dispatch["id"]))
        current = get_order(client, admin, order["id"])
        assert current["status"] == status
        assert current["lines"][0]["shipped_quantity"] == shipped
    listed = get_order(client, admin, order["id"])["shipments"]
    assert [s["status"] for s in listed] == ["DISPATCHED"] * 3
    assert {s["number"] for s in listed} == {"ENV-000001", "ENV-000002", "ENV-000003"}


def test_split_with_different_carriers(client, env):
    admin = env["admin"]
    other = make_carrier(client, admin, "OTRO")
    a = ready_shipment(client, admin, env["order"], env["carrier"], 6)
    b = ready_shipment(client, admin, env["order"], other, 4)
    assert a["carrier_id"] != b["carrier_id"]
    assert get_order(client, admin, env["order"]["id"])["status"] == "PICKED"


def test_open_packed_quantities_count_against_the_order(client, env):
    admin = env["admin"]
    first = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    ok(add_package(client, admin, first["id"], [(env["line_id"], 6)]), 201)
    second = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    error = assert_error(
        add_package(client, admin, second["id"], [(env["line_id"], 5)]),
        409,
        "quantity_exceeds_packable",
    )
    assert error["details"]["packable"] == "4.000"
    ok(add_package(client, admin, second["id"], [(env["line_id"], 4)]), 201)


def test_cancelled_shipment_releases_packable_quantity(client, env):
    admin = env["admin"]
    first = ready_shipment(client, admin, env["order"], env["carrier"], 10)
    assert_error(
        create_shipment(client, admin, env["order"]["id"], env["carrier"]),
        409,
        "order_not_ready_for_dispatch",
    )
    ok(
        client.post(
            f"{API}/shipments/{first['id']}/cancel", json={"reason": "Error"}, headers=admin
        )
    )
    again = ready_shipment(client, admin, env["order"], env["carrier"], 10)
    assert again["status"] == "READY"


# ----------------------------------------------------------------------------- packages
def test_package_with_dimensions_volume_and_totals(client, env):
    admin = env["admin"]
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    package = ok(
        add_package(
            client,
            admin,
            shipment["id"],
            [(env["line_id"], 3)],
            "4.250",
            "PALLET",
            length_cm="100",
            width_cm="50",
            height_cm="40",
            label="Etiqueta 1",
        ),
        201,
    )
    assert package["number"] == "BUL-000001"
    assert package["package_type"] == "PALLET" and package["weight_kg"] == "4.250"
    assert D(package["volume_m3"]) == D("0.2")
    assert package["label"] == "Etiqueta 1"
    [item] = package["items"]
    assert item["product_sku"] == "SH-1" and item["quantity"] == "3.000"
    assert item["lot_id"] is None and item["serial_id"] is None

    second = ok(add_package(client, admin, shipment["id"], [(env["line_id"], 2)], "1.000"), 201)
    assert second["number"] == "BUL-000002"
    current = get_shipment(client, admin, shipment["id"])
    assert current["packages_count"] == 2 and current["total_weight_kg"] == "5.250"
    assert current["items_summary"] == [
        {
            "order_line_id": env["line_id"],
            "product_id": env["product"]["id"],
            "product_sku": "SH-1",
            "product_name": "Producto",
            "quantity": "5.000",
        }
    ]


@pytest.mark.parametrize(
    "overrides",
    [
        {"package_type": "CAJON"},
        {"weight_kg": "0"},
        {"weight_kg": "-1"},
        {"weight_kg": "abc"},
        {"items": []},
        {"items": [{"quantity": "1"}]},
        {"items": [{"order_line_id": "no-uuid", "quantity": "1"}]},
        {"length_cm": "-3"},
        {"label": "x" * 101},
        {"campo_desconocido": 1},
    ],
)
def test_package_validation(client, env, overrides):
    admin = env["admin"]
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    body = {
        "package_type": "BOX",
        "weight_kg": "1",
        "items": [{"order_line_id": env["line_id"], "quantity": "1"}],
        **overrides,
    }
    assert_error(
        client.post(f"{API}/shipments/{shipment['id']}/packages", json=body, headers=admin),
        422,
        "validation_error",
    )


def test_package_quantity_rules(client, env):
    admin = env["admin"]
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    sid = shipment["id"]
    error = assert_error(
        add_package(client, admin, sid, [(env["line_id"], 11)]), 409, "quantity_exceeds_packable"
    )
    assert error["details"]["packable"] == "10.000" and error["details"]["requested"] == "11.000"
    # Discrete units: no decimals; quantity must be positive.
    assert_error(add_package(client, admin, sid, [(env["line_id"], "1.5")]), 422)
    assert_error(add_package(client, admin, sid, [(env["line_id"], 0)]), 422)
    # A line that is not of the order.
    assert_error(
        add_package(client, admin, sid, [("00000000-0000-4000-8000-000000000000", 1)]), 422
    )
    # Duplicated line inside a package.
    error = assert_error(
        add_package(client, admin, sid, [(env["line_id"], 1), (env["line_id"], 1)]),
        422,
        "duplicate_item",
    )
    assert get_shipment(client, admin, sid)["packages"] == []


def test_package_exactly_the_packable_quantity(client, env):
    admin = env["admin"]
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    ok(add_package(client, admin, shipment["id"], [(env["line_id"], 10)]), 201)
    assert_error(
        add_package(client, admin, shipment["id"], [(env["line_id"], 1)]),
        409,
        "quantity_exceeds_packable",
    )


def test_package_update_replaces_items_and_remove(client, env):
    admin = env["admin"]
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    sid = shipment["id"]
    package = ok(add_package(client, admin, sid, [(env["line_id"], 10)]), 201)
    # The package being edited does not count against itself.
    updated = ok(
        client.patch(
            f"{API}/shipments/{sid}/packages/{package['id']}",
            json={
                "weight_kg": "9.5",
                "package_type": "PALLET",
                "items": [{"order_line_id": env["line_id"], "quantity": "8"}],
            },
            headers=admin,
        )
    )
    assert updated["weight_kg"] == "9.500" and updated["package_type"] == "PALLET"
    assert [i["quantity"] for i in updated["items"]] == ["8.000"]
    assert_error(
        client.patch(
            f"{API}/shipments/{sid}/packages/{package['id']}",
            json={"items": [{"order_line_id": env["line_id"], "quantity": "11"}]},
            headers=admin,
        ),
        409,
        "quantity_exceeds_packable",
    )
    removed = ok(
        client.post(f"{API}/shipments/{sid}/packages/{package['id']}/remove", headers=admin)
    )
    assert removed["packages"] == [] and removed["total_weight_kg"] == "0.000"
    assert_error(
        client.post(f"{API}/shipments/{sid}/packages/{package['id']}/remove", headers=admin), 404
    )
    # Everything is packable again.
    ok(add_package(client, admin, sid, [(env["line_id"], 10)]), 201)


def test_package_of_another_shipment_is_404(client, env):
    admin = env["admin"]
    a = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    b = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    package = ok(add_package(client, admin, a["id"], [(env["line_id"], 1)]), 201)
    assert_error(
        client.patch(
            f"{API}/shipments/{b['id']}/packages/{package['id']}",
            json={"label": "x"},
            headers=admin,
        ),
        404,
    )


def test_packages_only_while_pending(client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    sid = shipment["id"]
    package_id = shipment["packages"][0]["id"]
    assert_error(
        add_package(client, admin, sid, [(env["line_id"], 1)]), 409, "shipment_not_editable"
    )
    assert_error(
        client.patch(
            f"{API}/shipments/{sid}/packages/{package_id}", json={"label": "x"}, headers=admin
        ),
        409,
        "shipment_not_editable",
    )
    assert_error(
        client.post(f"{API}/shipments/{sid}/packages/{package_id}/remove", headers=admin),
        409,
        "shipment_not_editable",
    )


def test_service_weight_and_package_limits(client, env):
    admin = env["admin"]
    carrier = make_carrier(
        client, admin, "LIMITES", service={"max_weight_kg": "5", "max_packages": 2}
    )
    shipment = ok(create_shipment(client, admin, env["order"]["id"], carrier), 201)
    sid = shipment["id"]
    error = assert_error(
        add_package(client, admin, sid, [(env["line_id"], 1)], "5.001"),
        409,
        "service_weight_exceeded",
    )
    assert error["details"]["max_weight_kg"] == "5.000"
    ok(add_package(client, admin, sid, [(env["line_id"], 1)], "5"), 201)  # exactly the limit
    ok(add_package(client, admin, sid, [(env["line_id"], 1)], "1"), 201)
    ok(add_package(client, admin, sid, [(env["line_id"], 1)], "1"), 201)  # third package
    error = assert_error(mark_ready(client, admin, sid), 409, "service_packages_exceeded")
    assert error["details"] == {"max_packages": 2, "packages": 3}
    removed = get_shipment(client, admin, sid)["packages"][-1]["id"]
    ok(client.post(f"{API}/shipments/{sid}/packages/{removed}/remove", headers=admin))
    assert ok(mark_ready(client, admin, sid))["status"] == "READY"
    # PATCH of a package weight is checked as well.
    package_id = get_shipment(client, admin, sid)["packages"][0]["id"]
    assert_error(
        client.patch(
            f"{API}/shipments/{sid}/packages/{package_id}",
            json={"weight_kg": "9"},
            headers=admin,
        ),
        409,
        "shipment_not_editable",
    )


def test_changing_service_rechecks_packed_weights(client, env):
    admin = env["admin"]
    light = make_carrier(client, admin, "LIVIANO", service={"max_weight_kg": "2"})
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    ok(add_package(client, admin, shipment["id"], [(env["line_id"], 1)], "3"), 201)
    assert_error(
        client.patch(
            f"{API}/shipments/{shipment['id']}",
            json={"carrier_id": light["id"], "carrier_service_id": light["service"]["id"]},
            headers=admin,
        ),
        409,
        "service_weight_exceeded",
    )
    assert get_shipment(client, admin, shipment["id"])["carrier_id"] == env["carrier"]["id"]


# ----------------------------------------------------------------------------- lots and serials
@pytest.fixture
def tracked(client, env):
    """A second order with a LOT product (two lots) and a SERIAL product (three serials), PICKED."""
    admin = env["admin"]
    wh = env["wh"]
    lot_pid = create_product(client, admin, env["andina"], sku="T-LOT", tracking_type="LOT")["id"]
    ser_pid = create_product(client, admin, env["andina"], sku="T-SER", tracking_type="SERIAL")[
        "id"
    ]
    stocked(client, admin, env["andina"], wh["warehouse"], wh["P02"], lot_pid, 4, lot_code="L-A")
    stocked(client, admin, env["andina"], wh["warehouse"], wh["P02"], lot_pid, 4, lot_code="L-B")
    stocked(
        client,
        admin,
        env["andina"],
        wh["warehouse"],
        wh["P03"],
        ser_pid,
        3,
        serial_numbers=["S-1", "S-2", "S-3"],
    )
    return {"lot": lot_pid, "serial": ser_pid}


def _picked_tracked(client, admin, supervisor, env, tracked, lot_qty=6, serial_qty=3):
    wh = env["wh"]
    _, order = approved_order(
        client,
        admin,
        supervisor,
        wh["warehouse"],
        [(tracked["lot"], lot_qty), (tracked["serial"], serial_qty)],
        customer_id=env["andina"],
    )
    picking = ok(create_picking(client, admin, order["id"], wh["dispatch"]), 201)
    ok(start_picking(client, admin, picking["id"]))
    for line in picking["lines"]:
        extra = {}
        if line.get("lot_id"):
            extra["lot_id"] = line["lot_id"]
        if line.get("serial_id"):
            extra["serial_id"] = line["serial_id"]
        ok(confirm(client, admin, picking["id"], line["id"], line["quantity_to_pick"], **extra))
    ok(complete_picking(client, admin, picking["id"]))
    return get_order(client, admin, order["id"])


def test_packages_with_lot_and_serial(client, env, tracked, auth_headers):
    admin = env["admin"]
    order = _picked_tracked(client, admin, auth_headers(SUPERVISOR), env, tracked)
    assert order["status"] == "PICKED"
    lot_line = next(line for line in order["lines"] if line["product_sku"] == "T-LOT")
    ser_line = next(line for line in order["lines"] if line["product_sku"] == "T-SER")
    lot_balances = [
        b
        for b in balances(client, admin, product_id=tracked["lot"])
        if b["location_code"].endswith("DESPACHO")
    ]
    ser_balances = [
        b
        for b in balances(client, admin, product_id=tracked["serial"])
        if b["location_code"].endswith("DESPACHO")
    ]
    lots = {b["lot_code"]: (b["lot_id"], D(b["quantity"])) for b in lot_balances}
    serials = {b["serial_number"]: b["serial_id"] for b in ser_balances}
    assert sum(q for _, q in lots.values()) == 6 and set(serials) == {"S-1", "S-2", "S-3"}

    shipment = ok(create_shipment(client, admin, order["id"], env["carrier"]), 201)
    sid = shipment["id"]
    (code_a, (lot_a, qty_a)), (code_b, (lot_b, qty_b)) = sorted(lots.items())

    # LOT product: the lot is mandatory.
    assert_error(add_package(client, admin, sid, [(lot_line["id"], 1)]), 422, "tracking_required")
    # SERIAL product: one serial per item, quantity 1; the serial is mandatory.
    assert_error(add_package(client, admin, sid, [(ser_line["id"], 1)]), 422, "tracking_required")
    assert_error(
        add_package(
            client,
            admin,
            sid,
            [{"order_line_id": ser_line["id"], "serial_id": serials["S-1"], "quantity": "2"}],
        ),
        422,
    )
    # More than the lot has at the dispatch location.
    assert_error(
        add_package(
            client,
            admin,
            sid,
            [{"order_line_id": lot_line["id"], "lot_id": lot_a, "quantity": str(int(qty_a) + 1)}],
        ),
        409,
    )
    package = ok(
        add_package(
            client,
            admin,
            sid,
            [
                {"order_line_id": lot_line["id"], "lot_id": lot_a, "quantity": str(int(qty_a))},
                {"order_line_id": lot_line["id"], "lot_id": lot_b, "quantity": str(int(qty_b))},
                {"order_line_id": ser_line["id"], "serial_id": serials["S-1"], "quantity": "1"},
                {"order_line_id": ser_line["id"], "serial_id": serials["S-2"], "quantity": "1"},
            ],
        ),
        201,
    )
    by_key = {(i["lot_code"], i["serial_number"]): i["quantity"] for i in package["items"]}
    assert by_key[(code_a, None)] == f"{int(qty_a)}.000"
    assert by_key[(code_b, None)] == f"{int(qty_b)}.000"
    assert by_key[(None, "S-1")] == "1.000" and by_key[(None, "S-2")] == "1.000"

    # The same serial cannot go in another package / shipment.
    error = assert_error(
        add_package(
            client,
            admin,
            sid,
            [{"order_line_id": ser_line["id"], "serial_id": serials["S-1"], "quantity": "1"}],
        ),
        409,
    )
    assert error["code"] in (
        "quantity_exceeds_packable",
        "serial_already_in_shipment",
        "stock_not_at_dispatch",
    )
    ok(
        add_package(
            client,
            admin,
            sid,
            [{"order_line_id": ser_line["id"], "serial_id": serials["S-3"], "quantity": "1"}],
        ),
        201,
    )

    # Mark ready, dispatch: lots and serials leave with their identity.
    assert ok(mark_ready(client, admin, sid))["status"] == "READY"
    dispatch = ok(
        create_dispatch(client, admin, env["wh"]["warehouse"], env["carrier"]["id"], [sid]), 201
    )
    ok(confirm_dispatch(client, admin, dispatch["id"]))
    out = movements(client, admin, movement_type="SHIPMENT_OUT")
    out_serials = {m["serial_number"] for m in out if m["serial_number"]}
    out_lots = {m["lot_code"]: D(m["quantity"]) for m in out if m["lot_code"]}
    assert out_serials == {"S-1", "S-2", "S-3"}
    assert out_lots == {code_a: qty_a, code_b: qty_b}
    manifest = ok(client.get(f"{API}/dispatches/{dispatch['id']}/manifest", headers=admin))
    items = [i for p in manifest["shipments"][0]["packages"] for i in p["items"]]
    assert {i["serial_number"] for i in items if i["serial_number"]} == {"S-1", "S-2", "S-3"}
    assert {i["lot_code"] for i in items if i["lot_code"]} == {code_a, code_b}


def test_serial_already_in_another_shipment(client, env, tracked, auth_headers):
    admin = env["admin"]
    order = _picked_tracked(client, admin, auth_headers(SUPERVISOR), env, tracked, 2, 3)
    ser_line = next(line for line in order["lines"] if line["product_sku"] == "T-SER")
    serials = {
        b["serial_number"]: b["serial_id"]
        for b in balances(client, admin, product_id=tracked["serial"])
        if b["location_code"].endswith("DESPACHO")
    }
    a = ok(create_shipment(client, admin, order["id"], env["carrier"]), 201)
    b = ok(create_shipment(client, admin, order["id"], env["carrier"]), 201)
    item = {"order_line_id": ser_line["id"], "serial_id": serials["S-1"], "quantity": "1"}
    ok(add_package(client, admin, a["id"], [item]), 201)
    assert_error(add_package(client, admin, b["id"], [item]), 409)


# ----------------------------------------------------------------------------- mark-ready / reopen
def test_mark_ready_requires_packages_with_items(client, env):
    admin = env["admin"]
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    error = assert_error(mark_ready(client, admin, shipment["id"]), 409, "shipment_not_ready")
    assert error["details"]["reason"] == "no_packages"
    ok(add_package(client, admin, shipment["id"], [(env["line_id"], 2)]), 201)
    ready = ok(mark_ready(client, admin, shipment["id"]))
    assert ready["status"] == "READY"
    assert_error(mark_ready(client, admin, shipment["id"]), 409, "invalid_shipment_transition")
    assert [e["status"] for e in tracking(client, admin, shipment["id"])] == ["PENDING", "READY"]


def test_mark_ready_rechecks_carrier_and_coverage(client, env):
    admin = env["admin"]
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    ok(add_package(client, admin, shipment["id"], [(env["line_id"], 2)]), 201)
    ok(
        client.put(
            f"{API}/carriers/{env['carrier']['id']}/coverage", json={"coverage": []}, headers=admin
        )
    )
    assert_error(mark_ready(client, admin, shipment["id"]), 409, "destination_not_covered")
    ok(
        client.put(
            f"{API}/carriers/{env['carrier']['id']}/coverage",
            json={"coverage": [{}]},
            headers=admin,
        )
    )
    ok(client.post(f"{API}/carriers/{env['carrier']['id']}/disable", headers=admin))
    assert_error(mark_ready(client, admin, shipment["id"]), 409, "carrier_inactive")


def test_reopen_ready_shipment(client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    reopened = ok(client.post(f"{API}/shipments/{shipment['id']}/reopen", headers=admin))
    assert reopened["status"] == "PENDING"
    # Editable again.
    ok(add_package(client, admin, shipment["id"], [(env["line_id"], 2)]), 201)
    # Only READY can be reopened.
    assert_error(
        client.post(f"{API}/shipments/{shipment['id']}/reopen", headers=admin),
        409,
        "invalid_shipment_transition",
    )
    assert [e["status"] for e in tracking(client, admin, shipment["id"])] == [
        "PENDING",
        "READY",
        "PENDING",
    ]


def test_reopen_detaches_from_open_dispatch(client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    dispatch = ok(
        create_dispatch(
            client, admin, env["wh"]["warehouse"], env["carrier"]["id"], [shipment["id"]]
        ),
        201,
    )
    reopened = ok(client.post(f"{API}/shipments/{shipment['id']}/reopen", headers=admin))
    assert reopened["status"] == "PENDING" and reopened["dispatch_id"] is None
    assert ok(client.get(f"{API}/dispatches/{dispatch['id']}", headers=admin))["shipments"] == []


def test_reopen_after_dispatch_is_invalid(client, env):
    admin = env["admin"]
    shipment, _ = _dispatched(client, admin, env)
    assert_error(
        client.post(f"{API}/shipments/{shipment['id']}/reopen", headers=admin),
        409,
        "invalid_shipment_transition",
    )


# ----------------------------------------------------------------------------- cancel
@pytest.mark.parametrize("from_ready", [False, True])
def test_cancel_pending_or_ready_shipment(client, env, from_ready):
    admin = env["admin"]
    if from_ready:
        shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    else:
        shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
        ok(add_package(client, admin, shipment["id"], [(env["line_id"], 4)]), 201)
    cancelled = ok(
        client.post(
            f"{API}/shipments/{shipment['id']}/cancel",
            json={"reason": "Cliente lo pidió"},
            headers=admin,
        )
    )
    assert (
        cancelled["status"] == "CANCELLED" and cancelled["cancelled_reason"] == "Cliente lo pidió"
    )
    assert tracking(client, admin, shipment["id"])[-1]["status"] == "CANCELLED"
    # What was packed stays reserved for the order: the order is still PICKED, nothing shipped.
    order = get_order(client, admin, env["order"]["id"])
    assert order["status"] == "PICKED" and order["lines"][0]["shipped_quantity"] == "0.000"
    # Terminal: cannot be cancelled / marked ready / edited again.
    assert_error(
        client.post(
            f"{API}/shipments/{shipment['id']}/cancel", json={"reason": "otra vez"}, headers=admin
        ),
        409,
        "invalid_shipment_transition",
    )
    assert_error(mark_ready(client, admin, shipment["id"]), 409, "invalid_shipment_transition")
    assert_error(
        client.patch(f"{API}/shipments/{shipment['id']}", json={"notes": "x"}, headers=admin),
        409,
        "shipment_not_editable",
    )
    assert_error(
        add_package(client, admin, shipment["id"], [(env["line_id"], 1)]),
        409,
        "shipment_not_editable",
    )


def test_cancel_requires_reason_and_ready_leaves_open_dispatch(client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    for body in ({}, {"reason": ""}, {"reason": "   "}, {"reason": "x" * 501}):
        assert_error(
            client.post(f"{API}/shipments/{shipment['id']}/cancel", json=body, headers=admin),
            422,
            "validation_error",
        )
    dispatch = ok(
        create_dispatch(
            client, admin, env["wh"]["warehouse"], env["carrier"]["id"], [shipment["id"]]
        ),
        201,
    )
    ok(
        client.post(
            f"{API}/shipments/{shipment['id']}/cancel", json={"reason": "No sale"}, headers=admin
        )
    )
    assert ok(client.get(f"{API}/dispatches/{dispatch['id']}", headers=admin))["shipments"] == []


def test_cancel_dispatched_shipment_is_invalid(client, env):
    admin = env["admin"]
    shipment, _ = _dispatched(client, admin, env)
    assert_error(
        client.post(
            f"{API}/shipments/{shipment['id']}/cancel", json={"reason": "tarde"}, headers=admin
        ),
        409,
        "invalid_shipment_transition",
    )


def test_cannot_cancel_order_with_open_or_dispatched_shipments(client, env):
    admin = env["admin"]
    from tests.orders_helpers import cancel_order

    pending = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    assert_error(cancel_order(client, admin, env["order"]["id"]), 409, "order_has_open_shipments")
    ok(client.post(f"{API}/shipments/{pending['id']}/cancel", json={"reason": "x"}, headers=admin))
    _dispatched(client, admin, env, 4)
    assert_error(cancel_order(client, admin, env["order"]["id"]), 409, "order_has_shipments")


# ----------------------------------------------------------------------------- update
def test_update_pending_shipment_and_external_reference(client, env):
    admin = env["admin"]
    other = make_carrier(client, admin, "OTRO")
    shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    updated = ok(
        client.patch(
            f"{API}/shipments/{shipment['id']}",
            json={
                "carrier_id": other["id"],
                "carrier_service_id": other["service"]["id"],
                "notes": "Nota nueva",
                "destination": {**DESTINATION, "recipient_name": "Nuevo"},
                "external_reference": "GUIA-1",
            },
            headers=admin,
        )
    )
    assert updated["carrier_id"] == other["id"] and updated["notes"] == "Nota nueva"
    assert updated["destination"]["recipient_name"] == "Nuevo"
    assert updated["external_reference"] == "GUIA-1"
    # Changing the carrier requires its service.
    assert_error(
        client.patch(
            f"{API}/shipments/{shipment['id']}",
            json={"carrier_id": env["carrier"]["id"]},
            headers=admin,
        ),
        422,
    )
    # Service of another carrier.
    assert_error(
        client.patch(
            f"{API}/shipments/{shipment['id']}",
            json={"carrier_service_id": env["carrier"]["service"]["id"]},
            headers=admin,
        ),
        422,
    )


def test_external_reference_is_editable_after_ready_but_the_rest_is_not(client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    ok(
        client.patch(
            f"{API}/shipments/{shipment['id']}",
            json={"external_reference": "GUIA-9"},
            headers=admin,
        )
    )
    assert get_shipment(client, admin, shipment["id"])["external_reference"] == "GUIA-9"
    for body in (
        {"notes": "x"},
        {"destination": DESTINATION},
        {"carrier_id": env["carrier"]["id"], "carrier_service_id": env["carrier"]["service"]["id"]},
    ):
        assert_error(
            client.patch(f"{API}/shipments/{shipment['id']}", json=body, headers=admin),
            409,
            "shipment_not_editable",
        )
    assert_error(
        client.patch(
            f"{API}/shipments/{shipment['id']}", json={"status": "DELIVERED"}, headers=admin
        ),
        422,
    )


def test_tracking_url_template(client, env):
    admin = env["admin"]
    carrier = make_carrier(
        client, admin, "CONURL", tracking_url_template="https://track.test/?g={tracking}"
    )
    shipment = ok(create_shipment(client, admin, env["order"]["id"], carrier), 201)
    assert shipment["tracking_url"] is None
    updated = ok(
        client.patch(
            f"{API}/shipments/{shipment['id']}",
            json={"external_reference": "AB 12/3"},
            headers=admin,
        )
    )
    assert updated["tracking_url"] == "https://track.test/?g=AB%2012%2F3"


# ----------------------------------------------------------------------------- transitions
ALL_STATUSES = (
    "PENDING",
    "READY",
    "DISPATCHED",
    "IN_TRANSIT",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "FAILED_DELIVERY",
    "RETURNED",
    "CANCELLED",
)


def _to_status(client, admin, env, status):
    """Bring a fresh shipment of the env order to ``status`` (only the statuses reachable in
    this stage). Returns the shipment id."""
    if status == "PENDING":
        return ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)["id"]
    if status == "CANCELLED":
        shipment = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
        ok(
            client.post(
                f"{API}/shipments/{shipment['id']}/cancel", json={"reason": "x"}, headers=admin
            )
        )
        return shipment["id"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 1)
    if status == "READY":
        return shipment["id"]
    dispatch = ok(
        create_dispatch(
            client, admin, env["wh"]["warehouse"], env["carrier"]["id"], [shipment["id"]]
        ),
        201,
    )
    ok(confirm_dispatch(client, admin, dispatch["id"]))
    if status == "DISPATCHED":
        return shipment["id"]
    ok(_track(client, admin, shipment["id"], "IN_TRANSIT"), 201)
    if status == "IN_TRANSIT":
        return shipment["id"]
    ok(_track(client, admin, shipment["id"], "OUT_FOR_DELIVERY"), 201)
    if status == "OUT_FOR_DELIVERY":
        return shipment["id"]
    if status == "RETURNED":
        location = _returns_location(client, admin, env)
        ok(
            client.post(
                f"{API}/shipments/{shipment['id']}/return",
                json={"location_id": location, "reason": "Rechazado"},
                headers=admin,
            )
        )
        return shipment["id"]
    raise AssertionError(status)  # DELIVERED / FAILED_DELIVERY belong to Etapa 7


# (from, to) pairs reachable with tracking events in this stage.
TRACKING_OK = {
    ("DISPATCHED", "IN_TRANSIT"),
    ("IN_TRANSIT", "OUT_FOR_DELIVERY"),
    ("OUT_FOR_DELIVERY", "IN_TRANSIT"),
}


@pytest.mark.parametrize(
    "source",
    ["PENDING", "READY", "DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "RETURNED", "CANCELLED"],
)
@pytest.mark.parametrize("target", ["IN_TRANSIT", "OUT_FOR_DELIVERY"])
def test_tracking_event_transition_matrix(client, env, source, target):
    admin = env["admin"]
    sid = _to_status(client, admin, env, source)
    response = _track(client, admin, sid, target)
    if (source, target) in TRACKING_OK:
        event = ok(response, 201)
        assert event["status"] == target and event["event_type"] == "STATUS_CHANGE"
        assert get_shipment(client, admin, sid)["status"] == target
    elif source in ("PENDING", "READY"):
        assert_error(response, 409, "tracking_before_dispatch")
        assert get_shipment(client, admin, sid)["status"] == source
    else:
        assert_error(response, 409, "invalid_shipment_transition")
        assert get_shipment(client, admin, sid)["status"] == source


@pytest.mark.parametrize(
    "target",
    [
        "DISPATCHED",
        "DELIVERED",
        "FAILED_DELIVERY",
        "RETURNED",
        "PENDING",
        "READY",
        "CANCELLED",
        "ENTREGADO",
    ],
)
def test_tracking_events_reject_statuses_that_are_not_trackable(client, env, target):
    admin = env["admin"]
    sid = _to_status(client, admin, env, "IN_TRANSIT")
    # Only IN_TRANSIT / OUT_FOR_DELIVERY (or null = note) are accepted by the schema.
    assert_error(_track(client, admin, sid, target), 422, "validation_error")
    assert get_shipment(client, admin, sid)["status"] == "IN_TRANSIT"


@pytest.mark.parametrize("source", ["DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY"])
def test_return_from_every_returnable_status(client, env, source):
    admin = env["admin"]
    sid = _to_status(client, admin, env, source)
    location = _returns_location(client, admin, env)
    returned = ok(
        client.post(
            f"{API}/shipments/{sid}/return",
            json={"location_id": location, "reason": "Destinatario ausente", "notes": "3 intentos"},
            headers=admin,
        )
    )
    assert returned["status"] == "RETURNED"
    last = tracking(client, admin, sid)[-1]
    assert last["status"] == "RETURNED" and "Destinatario ausente" in last["notes"]


@pytest.mark.parametrize("source", ["PENDING", "READY", "RETURNED", "CANCELLED"])
def test_return_from_non_returnable_status_is_invalid(client, env, source):
    admin = env["admin"]
    sid = _to_status(client, admin, env, source)
    location = _returns_location(client, admin, env)
    assert_error(
        client.post(
            f"{API}/shipments/{sid}/return",
            json={"location_id": location, "reason": "x"},
            headers=admin,
        ),
        409,
        "invalid_shipment_transition",
    )


@pytest.mark.parametrize("source", ["IN_TRANSIT", "OUT_FOR_DELIVERY", "DISPATCHED", "RETURNED"])
def test_cancel_and_reopen_and_mark_ready_are_invalid_after_dispatch(client, env, source):
    admin = env["admin"]
    sid = _to_status(client, admin, env, source)
    for path, body in (("cancel", {"reason": "x"}), ("reopen", None), ("mark-ready", None)):
        assert_error(
            client.post(f"{API}/shipments/{sid}/{path}", json=body, headers=admin),
            409,
            "invalid_shipment_transition",
        )


def test_return_validation(client, env):
    admin = env["admin"]
    sid = _to_status(client, admin, env, "IN_TRANSIT")
    for body in ({}, {"reason": "x"}, {"location_id": "no-uuid", "reason": "x"}):
        assert_error(
            client.post(f"{API}/shipments/{sid}/return", json=body, headers=admin),
            422,
            "validation_error",
        )
    # Not a RETURNS location.
    error = assert_error(
        client.post(
            f"{API}/shipments/{sid}/return",
            json={"location_id": env["wh"]["P01"], "reason": "x"},
            headers=admin,
        ),
        422,
        "invalid_return_location",
    )
    assert error["details"]
    assert get_shipment(client, admin, sid)["status"] == "IN_TRANSIT"


# ----------------------------------------------------------------------------- tracking events
def test_tracking_flow_and_chronological_history(client, env):
    admin = env["admin"]
    shipment, _ = _dispatched(client, admin, env)
    sid = shipment["id"]
    base = datetime.fromisoformat(
        shipment["dispatched_at"]
    )  # events after the dispatch, not future
    ok(
        _track(
            client,
            admin,
            sid,
            "IN_TRANSIT",
            occurred_at=(base + timedelta(milliseconds=10)).isoformat(),
            location_text="Centro de distribución Rosario",
            notes="Sale del centro",
        ),
        201,
    )
    event = ok(
        _track(
            client,
            admin,
            sid,
            "OUT_FOR_DELIVERY",
            occurred_at=(base + timedelta(milliseconds=20)).isoformat(),
        ),
        201,
    )
    assert set(event) == {
        "id",
        "shipment_id",
        "status",
        "event_type",
        "occurred_at",
        "location_text",
        "notes",
        "source",
        "recorded_by",
        "external_event_id",
        "created_at",
    }
    assert event["source"] == "MANUAL" and event["recorded_by"]["id"]
    ok(
        _track(
            client,
            admin,
            sid,
            "IN_TRANSIT",
            occurred_at=(base + timedelta(milliseconds=30)).isoformat(),
        ),
        201,
    )
    history = tracking(client, admin, sid)
    assert [e["status"] for e in history] == [
        "PENDING",
        "READY",
        "DISPATCHED",
        "IN_TRANSIT",
        "OUT_FOR_DELIVERY",
        "IN_TRANSIT",
    ]
    stamps = [e["occurred_at"] for e in history]
    assert stamps == sorted(stamps)
    assert history[3]["location_text"] == "Centro de distribución Rosario"
    assert history[0]["source"] == "SYSTEM" and history[0]["recorded_by"] is None


def test_tracking_notes(client, env):
    admin = env["admin"]
    shipment, _ = _dispatched(client, admin, env, 4)
    sid = shipment["id"]
    note = ok(_track(client, admin, sid, None, notes="Llamó el conductor"), 201)
    assert note["event_type"] == "NOTE" and note["status"] == "DISPATCHED"
    assert get_shipment(client, admin, sid)["status"] == "DISPATCHED"
    # Notes need a trackable shipment (not PENDING / READY).
    pending = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    assert_error(
        _track(client, admin, pending["id"], None, notes="x"), 409, "tracking_before_dispatch"
    )


def test_tracking_occurred_at_rules(client, env):
    admin = env["admin"]
    shipment, _ = _dispatched(client, admin, env)
    sid = shipment["id"]
    future = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    assert_error(
        _track(client, admin, sid, "IN_TRANSIT", occurred_at=future), 422, "future_date_not_allowed"
    )
    before = (datetime.fromisoformat(shipment["dispatched_at"]) - timedelta(hours=1)).isoformat()
    assert_error(
        _track(client, admin, sid, "IN_TRANSIT", occurred_at=before),
        422,
        "tracking_before_dispatch",
    )
    assert_error(
        _track(client, admin, sid, "IN_TRANSIT", occurred_at="ayer"), 422, "validation_error"
    )
    assert get_shipment(client, admin, sid)["status"] == "DISPATCHED"
    # Without ``occurred_at`` it defaults to now.
    assert ok(_track(client, admin, sid, "IN_TRANSIT"), 201)["occurred_at"]


def test_tracking_events_are_immutable(client, env, app):
    import sqlalchemy as sa

    from app.extensions import db

    admin = env["admin"]
    shipment, _ = _dispatched(client, admin, env)
    with app.app_context():
        for sql in (
            "UPDATE shipment_tracking_events SET notes = 'adulterado'",
            "DELETE FROM shipment_tracking_events",
        ):
            with pytest.raises(sa.exc.DBAPIError):
                db.session.execute(sa.text(sql))
            db.session.rollback()
        db.session.remove()
    assert len(tracking(client, admin, shipment["id"])) == 3


# ----------------------------------------------------------------------------- reads
def test_by_tracking_and_list_filters(client, env):
    admin = env["admin"]
    a = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    b = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    ok(
        client.patch(
            f"{API}/shipments/{a['id']}", json={"external_reference": "GUIA-777"}, headers=admin
        )
    )

    found = ok(client.get(f"{API}/shipments/by-tracking/{a['tracking_code']}", headers=admin))
    assert found["id"] == a["id"] and found["packages"]
    # Case-insensitive and trimmed.
    assert (
        ok(client.get(f"{API}/shipments/by-tracking/{a['tracking_code'].lower()}", headers=admin))[
            "id"
        ]
        == a["id"]
    )
    assert_error(client.get(f"{API}/shipments/by-tracking/TRCNOEXISTE1", headers=admin), 404)

    def ids(**params):
        page = ok(
            client.get(
                f"{API}/shipments",
                query_string=params,
                headers=admin,
            )
        )
        assert set(page) == {"items", "page", "page_size", "total", "pages"}
        return {s["id"] for s in page["items"]}

    assert ids() == {a["id"], b["id"]}
    assert ids(status="READY") == {a["id"]}
    assert ids(status="PENDING") == {b["id"]}
    assert ids(q=a["number"]) == {a["id"]}
    assert ids(q=b["tracking_code"].lower()) == {b["id"]}
    assert ids(q="GUIA-777") == {a["id"]}
    assert ids(q="Juan") == {a["id"], b["id"]}  # recipient
    assert ids(q="inexistente") == set()
    assert ids(order_id=env["order"]["id"]) == {a["id"], b["id"]}
    assert ids(customer_id=env["andina"]) == {a["id"], b["id"]}
    assert ids(customer_id=env["plata"]) == set()
    assert ids(carrier_id=env["carrier"]["id"]) == {a["id"], b["id"]}
    assert ids(warehouse_id=env["wh"]["warehouse"]) == {a["id"], b["id"]}
    today = datetime.now(UTC).date()
    assert ids(date_from=today.isoformat(), date_to=today.isoformat()) == {a["id"], b["id"]}
    assert ids(date_from=(today + timedelta(days=1)).isoformat()) == set()
    assert ids(date_to=(today - timedelta(days=1)).isoformat()) == set()
    for bad in (
        {"status": "ENTREGADO"},
        {"page": 0},
        {"foo": 1},
        {"date_from": "2026-12-10", "date_to": "2026-12-01"},
    ):
        assert_error(client.get(f"{API}/shipments", query_string=bad, headers=admin), 422)
    page = ok(client.get(f"{API}/shipments", query_string={"page_size": 1}, headers=admin))
    assert page["total"] == 2 and page["pages"] == 2 and len(page["items"]) == 1


def test_unknown_shipment_is_404(client, env):
    admin = env["admin"]
    ghost = "00000000-0000-4000-8000-000000000000"
    assert_error(client.get(f"{API}/shipments/{ghost}", headers=admin), 404)
    assert_error(client.get(f"{API}/shipments/{ghost}/tracking", headers=admin), 404)
    assert_error(mark_ready(client, admin, ghost), 404)
    assert_error(_track(client, admin, ghost, "IN_TRANSIT"), 404)
