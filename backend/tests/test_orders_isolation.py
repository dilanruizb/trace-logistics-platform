"""Etapa 5 — multi-customer isolation (A = Andina, B = Plata) on requests, approvals, orders,
availability, picking and differences; customer users: own requests and orders yes, every internal
operation 403 ``internal_user_required``."""

from __future__ import annotations

import pytest

from tests.helpers import ANDINA_USER, PLATA_USER, SUPERVISOR, assert_error
from tests.orders_helpers import (
    API,
    approved_order,
    confirm,
    create_picking,
    create_product,
    create_request,
    line_body,
    ok,
    order_env,
    request_body,
    start_picking,
    stocked,
    submit,
)
from tests.orders_helpers import history as history_items

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

MISSING = "00000000-0000-4000-8000-000000000000"


@pytest.fixture
def world(client, admin_headers, auth_headers, demo_data):
    """For each customer: a draft request, a submitted request, an order with an open picking
    order (one line confirmed with a difference)."""
    env = order_env(client, admin_headers, demo_data)
    wh = env["wh"]
    supervisor = auth_headers(SUPERVISOR)
    world = {"wh": wh, "andina": env["andina"], "plata": env["plata"]}
    for key in ("andina", "plata"):
        customer_id = env[key]
        pid = create_product(client, admin_headers, customer_id, sku=f"ISO-{key}")["id"]
        pid2 = create_product(client, admin_headers, customer_id, sku=f"ISO2-{key}")["id"]
        location = wh["P01"] if key == "andina" else wh["P02"]
        stocked(client, admin_headers, customer_id, wh["warehouse"], location, pid, 5)
        stocked(client, admin_headers, customer_id, wh["warehouse"], location, pid2, 5)
        draft = create_request(
            client, admin_headers, wh["warehouse"], [(pid, 1)], customer_id=customer_id
        )
        pending = create_request(
            client, admin_headers, wh["warehouse"], [(pid2, 1)], customer_id=customer_id
        )
        ok(submit(client, admin_headers, pending["id"]))
        _, order = approved_order(
            client,
            admin_headers,
            supervisor,
            wh["warehouse"],
            [(pid, 2), (pid2, 2)],
            customer_id=customer_id,
        )
        picking = ok(create_picking(client, admin_headers, order["id"], wh["dispatch"]), 201)
        ok(start_picking(client, admin_headers, picking["id"]))
        ok(
            confirm(
                client,
                admin_headers,
                picking["id"],
                picking["lines"][0]["id"],
                "1",
                difference_reason="NOT_FOUND",
            )
        )
        difference = ok(
            client.get(
                f"{API}/picking-differences",
                query_string={"order_id": order["id"]},
                headers=admin_headers,
            )
        )["items"][0]
        world[key + "_data"] = {
            "pid": pid,
            "draft": draft,
            "pending": pending,
            "order": order,
            "picking": picking,
            "difference": difference,
        }
    return world


def _reads(data) -> tuple[list[str], list[str]]:
    """(paths readable by customer users, internal-only reads) of a customer's data."""
    request, order, picking = data["pending"], data["order"], data["picking"]
    return [
        f"/requests/{request['id']}",
        f"/orders/{order['id']}",
        f"/orders/{order['id']}/history",
    ], [
        f"/picking-orders/{picking['id']}",
        f"/orders/{order['id']}/dispatch-readiness",
    ]


# =========================================================================== customer users
def test_customer_user_reads_only_its_own(client, auth_headers, world):
    andina = auth_headers(ANDINA_USER)
    own = world["andina_data"]
    other = world["plata_data"]
    own_reads, _ = _reads(own)
    other_reads, _ = _reads(other)
    for path in own_reads:
        assert client.get(f"{API}{path}", headers=andina).status_code == 200, path
    for path in other_reads:
        assert_error(client.get(f"{API}{path}", headers=andina), 404, "not_found")

    requests = ok(client.get(f"{API}/requests", headers=andina))["items"]
    assert {r["customer_id"] for r in requests} == {str(world["andina"])}
    orders = ok(client.get(f"{API}/orders", headers=andina))["items"]
    assert [o["id"] for o in orders] == [own["order"]["id"]]
    assert orders[0]["picking_orders"] == []  # customer users never see picking orders
    for path in ("/requests", "/orders"):
        assert_error(
            client.get(
                f"{API}{path}", query_string={"customer_id": str(world["plata"])}, headers=andina
            ),
            403,
            "customer_scope_violation",
        )


def test_customer_user_manages_its_own_requests(client, auth_headers, world):
    andina = auth_headers(ANDINA_USER)
    own, other = world["andina_data"], world["plata_data"]
    # Own draft: edit, submit, withdraw and cancel.
    draft_id = own["draft"]["id"]
    ok(client.patch(f"{API}/requests/{draft_id}", json={"notes": "Urgente"}, headers=andina))
    ok(submit(client, andina, draft_id))
    ok(
        client.post(
            f"{API}/requests/{draft_id}/withdraw", json={"reason": "Corregir"}, headers=andina
        )
    )
    ok(client.post(f"{API}/requests/{draft_id}/cancel", json={"reason": "No va"}, headers=andina))
    # The other customer's requests do not exist for it.
    for method, path, body in (
        ("patch", f"/requests/{other['draft']['id']}", {"notes": "x"}),
        ("post", f"/requests/{other['draft']['id']}/submit", None),
        ("post", f"/requests/{other['pending']['id']}/withdraw", {"reason": "x"}),
        ("post", f"/requests/{other['pending']['id']}/cancel", {"reason": "x"}),
    ):
        response = getattr(client, method)(f"{API}{path}", json=body, headers=andina)
        assert_error(response, 404, "not_found")
    # Products of the other customer cannot be requested.
    assert_error(
        client.post(
            f"{API}/requests",
            json=request_body(world["wh"]["warehouse"], [line_body(other["pid"], 1)]),
            headers=andina,
        ),
        422,
    )


def test_customer_user_internal_operations_forbidden(client, auth_headers, world):
    andina = auth_headers(ANDINA_USER)
    own = world["andina_data"]
    order_id, picking_id = own["order"]["id"], own["picking"]["id"]
    line_id = own["picking"]["lines"][1]["id"]
    calls = [
        ("get", f"/orders/{order_id}/dispatch-readiness", None),
        ("post", f"/orders/{order_id}/allocate", None),
        ("post", f"/orders/{order_id}/close-short", {"reason": "x"}),
        ("post", f"/orders/{order_id}/cancel", {"reason": "x"}),
        ("post", f"/orders/{order_id}/picking-orders", {"staging_location_id": MISSING}),
        ("get", "/picking-orders", None),
        ("get", f"/picking-orders/{picking_id}", None),
        ("get", f"/picking-orders/{picking_id}/assignable-users", None),
        ("post", f"/picking-orders/{picking_id}/assign", {"assigned_to_id": MISSING}),
        ("post", f"/picking-orders/{picking_id}/start", None),
        ("post", f"/picking-orders/{picking_id}/lines/{line_id}/confirm", {"picked_quantity": "1"}),
        ("post", f"/picking-orders/{picking_id}/complete", None),
        ("post", f"/picking-orders/{picking_id}/cancel", {"reason": "x"}),
        ("get", "/picking-differences", None),
        ("post", f"/picking-differences/{own['difference']['id']}/review", {"notes": "x"}),
        ("get", "/approvals/pending", None),
        ("post", f"/requests/{own['pending']['id']}/approve", {}),
        ("post", f"/requests/{own['pending']['id']}/reject", {"rejection_reason": "No va más"}),
        ("get", "/approval-policies", None),
    ]
    for method, path, body in calls:
        kwargs = {"json": body} if body is not None else {}
        response = getattr(client, method)(f"{API}{path}", headers=andina, **kwargs)
        assert_error(response, 403, "internal_user_required")


# =========================================================================== scoped internal users
def test_scoped_internal_user_only_reaches_its_customer(client, make_user, world):
    _, headers = make_user(
        "operaciones.andina@trace.local",
        [
            "requests.read",
            "orders.create",
            "approvals.decide",
            "orders.read",
            "orders.manage",
            "picking.read",
            "picking.manage",
            "picking.execute",
            "inventory.read",
        ],
        role_scope=world["andina"],
    )
    other = world["plata_data"]
    own_reads, own_internal = _reads(world["andina_data"])
    other_reads, other_internal = _reads(other)
    for path in own_reads + own_internal:
        assert client.get(f"{API}{path}", headers=headers).status_code == 200, path
    for path in other_reads + other_internal:
        assert_error(client.get(f"{API}{path}", headers=headers), 404, "not_found")

    order_id, picking_id = other["order"]["id"], other["picking"]["id"]
    for path, body in (
        (f"/orders/{order_id}/allocate", None),
        (f"/orders/{order_id}/close-short", {"reason": "x"}),
        (f"/orders/{order_id}/cancel", {"reason": "x"}),
        (f"/orders/{order_id}/picking-orders", {"staging_location_id": world["wh"]["dispatch"]}),
        (f"/picking-orders/{picking_id}/cancel", {"reason": "x"}),
        (f"/picking-orders/{picking_id}/complete", None),
        (f"/picking-differences/{other['difference']['id']}/review", {"notes": "x"}),
        (f"/requests/{other['pending']['id']}/approve", {}),
    ):
        kwargs = {"json": body} if body is not None else {}
        assert_error(client.post(f"{API}{path}", headers=headers, **kwargs), 404, "not_found")

    for path, key in (
        ("/orders", "customer_id"),
        ("/picking-orders", "customer_id"),
        ("/picking-differences", "customer_id"),
        ("/requests", "customer_id"),
        ("/approvals/pending", "customer_id"),
    ):
        items = ok(client.get(f"{API}{path}", headers=headers))["items"]
        assert {item[key] for item in items} <= {str(world["andina"])}, path
        assert items, path
        assert_error(
            client.get(
                f"{API}{path}", query_string={"customer_id": str(world["plata"])}, headers=headers
            ),
            403,
            "customer_scope_violation",
        )


def test_plata_customer_user_sees_nothing_of_andina(client, auth_headers, world):
    plata = auth_headers(PLATA_USER)
    andina_reads, _ = _reads(world["andina_data"])
    for path in andina_reads:
        assert_error(client.get(f"{API}{path}", headers=plata), 404, "not_found")
    orders = ok(client.get(f"{API}/orders", headers=plata))["items"]
    assert [o["customer_id"] for o in orders] == [str(world["plata"])]


# Keys of the order history ``data`` that describe picking orders / warehouse internals.
PICKING_KEYS = {
    "picking_order_id",
    "picking_number",
    "picking_line_id",
    "movement_ids",
    "from_location_id",
    "staging_location_id",
    "difference_id",
    "difference_number",
}


def test_customer_history_does_not_expose_picking_orders(
    client, admin_headers, auth_headers, world
):
    """Contract (Permisos): customer users "consultan sus solicitudes y pedidos (cantidades y
    estado) ... no ven órdenes de preparación" -- ``Order.picking_orders`` is already emptied for
    them. Regression: ``GET /orders/{id}/history`` used to return the picking events with the
    picking order id/number, picking line, movement ids and warehouse locations to the customer
    user."""
    order_id = world["andina_data"]["order"]["id"]
    internal = history_items(client, admin_headers, order_id)
    assert any(PICKING_KEYS & set(item["data"]) for item in internal)  # internal users see them
    exposed = [
        (item["event_type"], sorted(PICKING_KEYS & set(item["data"])))
        for item in history_items(client, auth_headers(ANDINA_USER), order_id)
        if PICKING_KEYS & set(item["data"])
    ]
    assert exposed == [], exposed
