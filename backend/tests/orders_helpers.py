"""Helpers for the requests / approvals / orders / picking tests (Etapa 5)."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa

from app.extensions import db
from tests.inventory_helpers import (
    API,
    D,
    create_location,
    create_product,
    ok,
    setup_warehouse,
    stocked,
)

__all__ = [
    "API",
    "DESTINATION",
    "D",
    "allocate",
    "approve",
    "approved_order",
    "cancel_order",
    "close_short",
    "complete_picking",
    "confirm",
    "create_picking",
    "create_policy",
    "create_product",
    "create_request",
    "dispatch_location",
    "get_order",
    "get_picking",
    "get_request",
    "has_field_error",
    "history",
    "line_body",
    "ok",
    "order_env",
    "picked_order",
    "readiness",
    "reject",
    "request_body",
    "scalar",
    "start_picking",
    "stocked",
    "submit",
]

DESTINATION = {
    "recipient_name": "Juan Pérez",
    "address": "Av. Siempre Viva 742",
    "city": "Rosario",
    "province": "Santa Fe",
    "postal_code": "2000",
}


def scalar(app, sql: str, **params) -> Any:
    """``SELECT`` a single value in its own app context."""
    with app.app_context():
        try:
            return db.session.scalar(sa.text(sql), params)
        finally:
            db.session.remove()


def has_field_error(error: dict[str, Any], path: str) -> bool:
    """Whether ``error.details`` (``field_error`` / webargs style) names the dotted ``path``."""
    node: Any = error["details"].get("errors", {}).get("json", {})
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


# --------------------------------------------------------------------------- environment
def dispatch_location(client, headers, warehouse_id, code: str = "DESPACHO", **extra) -> str:
    """A SPECIAL DISPATCH (staging) location of the warehouse."""
    return create_location(
        client, headers, warehouse_id, code, "SPECIAL", special_purpose="DISPATCH", **extra
    )["id"]


def order_env(client, headers, demo_data, code: str = "DEP1") -> dict[str, Any]:
    """``setup_warehouse`` + a DESPACHO staging location; also the demo customer ids."""
    wh = setup_warehouse(client, headers, code)
    wh["dispatch"] = dispatch_location(client, headers, wh["warehouse"])
    return {"wh": wh, "andina": demo_data["andina"], "plata": demo_data["plata"]}


# --------------------------------------------------------------------------- requests
def line_body(product_id, quantity, lot_id=None, **extra) -> dict[str, Any]:
    body: dict[str, Any] = {"product_id": str(product_id), "quantity": str(quantity), **extra}
    if lot_id is not None:
        body["lot_id"] = str(lot_id)
    return body


def request_body(
    warehouse_id, lines, *, customer_id=None, request_type: str = "DISPATCH", **extra
) -> dict[str, Any]:
    """``lines``: ``(product_id, quantity)`` / ``(product_id, quantity, lot_id)`` or dicts."""
    body: dict[str, Any] = {
        "request_type": request_type,
        "warehouse_id": str(warehouse_id),
        "lines": [line if isinstance(line, dict) else line_body(*line) for line in lines],
    }
    if request_type == "DISPATCH":
        body["destination"] = dict(DESTINATION)
    if request_type == "INBOUND":
        body["supplier_name"] = "Proveedor SA"
    if customer_id is not None:
        body["customer_id"] = str(customer_id)
    body.update(extra)
    return body


def create_request(client, headers, warehouse_id, lines, **kwargs) -> dict[str, Any]:
    response = client.post(
        f"{API}/requests", json=request_body(warehouse_id, lines, **kwargs), headers=headers
    )
    return ok(response, 201)


def get_request(client, headers, request_id) -> dict[str, Any]:
    return ok(client.get(f"{API}/requests/{request_id}", headers=headers))


def submit(client, headers, request_id):
    return client.post(f"{API}/requests/{request_id}/submit", headers=headers)


def approve(client, headers, request_id, **body):
    return client.post(f"{API}/requests/{request_id}/approve", json=body, headers=headers)


def reject(client, headers, request_id, reason: str = "No corresponde", **body):
    return client.post(
        f"{API}/requests/{request_id}/reject",
        json={"rejection_reason": reason, **body},
        headers=headers,
    )


def create_policy(client, headers, **body):
    body = {k: (str(v) if k == "customer_id" and v is not None else v) for k, v in body.items()}
    return client.post(f"{API}/approval-policies", json=body, headers=headers)


def approved_order(
    client, requester, approver, warehouse_id, lines, **kwargs
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Create (``requester``), submit and approve (``approver``) a request with the default policy
    (1 approval). Returns ``(request, order)``."""
    request = create_request(client, requester, warehouse_id, lines, **kwargs)
    ok(submit(client, requester, request["id"]))
    converted = ok(approve(client, approver, request["id"]))
    assert converted["status"] == "CONVERTED", converted
    return converted, get_order(client, approver, converted["order_id"])


# --------------------------------------------------------------------------- orders
def get_order(client, headers, order_id) -> dict[str, Any]:
    return ok(client.get(f"{API}/orders/{order_id}", headers=headers))


def allocate(client, headers, order_id):
    return client.post(f"{API}/orders/{order_id}/allocate", headers=headers)


def close_short(client, headers, order_id, reason: str = "Sin stock", lines=None):
    body: dict[str, Any] = {"reason": reason}
    if lines is not None:
        body["lines"] = [
            {"line_id": str(line_id), "quantity": str(quantity)} for line_id, quantity in lines
        ]
    return client.post(f"{API}/orders/{order_id}/close-short", json=body, headers=headers)


def cancel_order(client, headers, order_id, reason: str = "Cancelado por el cliente"):
    return client.post(f"{API}/orders/{order_id}/cancel", json={"reason": reason}, headers=headers)


def history(client, headers, order_id) -> list[dict[str, Any]]:
    return ok(client.get(f"{API}/orders/{order_id}/history", headers=headers))["items"]


def readiness(client, headers, order_id) -> dict[str, Any]:
    return ok(client.get(f"{API}/orders/{order_id}/dispatch-readiness", headers=headers))


# --------------------------------------------------------------------------- picking
def create_picking(client, headers, order_id, staging_id, **extra):
    body = {
        "staging_location_id": str(staging_id),
        **{
            k: ([str(i) for i in v] if isinstance(v, list) else (str(v) if v else v))
            for k, v in extra.items()
        },
    }
    return client.post(f"{API}/orders/{order_id}/picking-orders", json=body, headers=headers)


def get_picking(client, headers, picking_id) -> dict[str, Any]:
    return ok(client.get(f"{API}/picking-orders/{picking_id}", headers=headers))


def start_picking(client, headers, picking_id):
    return client.post(f"{API}/picking-orders/{picking_id}/start", headers=headers)


def confirm(client, headers, picking_id, line_id, picked, **extra):
    body = {
        "picked_quantity": str(picked),
        **{k: (str(v) if k.endswith("_id") and v is not None else v) for k, v in extra.items()},
    }
    return client.post(
        f"{API}/picking-orders/{picking_id}/lines/{line_id}/confirm", json=body, headers=headers
    )


def complete_picking(client, headers, picking_id):
    return client.post(f"{API}/picking-orders/{picking_id}/complete", headers=headers)


def picked_order(client, admin, supervisor, env, product_id, quantity) -> dict[str, Any]:
    """Stock ``quantity`` at P01, order it, pick everything and complete: a PICKED order."""
    wh = env["wh"]
    stocked(client, admin, env["andina"], wh["warehouse"], wh["P01"], product_id, quantity)
    _, order = approved_order(
        client,
        admin,
        supervisor,
        wh["warehouse"],
        [(product_id, quantity)],
        customer_id=env["andina"],
    )
    picking = ok(create_picking(client, admin, order["id"], wh["dispatch"]), 201)
    ok(start_picking(client, admin, picking["id"]))
    for line in picking["lines"]:
        ok(confirm(client, admin, picking["id"], line["id"], line["quantity_to_pick"]))
    ok(complete_picking(client, admin, picking["id"]))
    return get_order(client, admin, order["id"])
