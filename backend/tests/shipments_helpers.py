"""Helpers for the carriers / shipments / dispatches tests (Etapa 6)."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from tests.orders_helpers import (
    API,
    DESTINATION,
    D,
    create_product,
    get_order,
    ok,
    order_env,
    picked_order,
    stocked,
)

__all__ = [
    "API",
    "DESTINATION",
    "PDF",
    "D",
    "add_package",
    "carrier_user",
    "confirm_dispatch",
    "create_dispatch",
    "create_product",
    "create_shipment",
    "get_order",
    "get_shipment",
    "make_carrier",
    "mark_ready",
    "ok",
    "order_env",
    "picked_order",
    "post_webhook",
    "ready_shipment",
    "ship_env",
    "stocked",
    "tracking",
    "webhook_signature",
]

PDF = b"%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"
WEBHOOK_SECRET = "qa-webhook-secret-123456"


# --------------------------------------------------------------------------- carriers
def make_carrier(
    client,
    headers,
    code: str = "TRANS1",
    *,
    coverage: bool = True,
    service: dict[str, Any] | None = None,
    **extra,
) -> dict[str, Any]:
    """Create a carrier with one STANDARD service (``STD``) and national coverage.

    Returns the carrier JSON plus ``service`` (the first service)."""
    body = {"code": code, "name": f"Transportista {code}", **extra}
    carrier = ok(client.post(f"{API}/carriers", json=body, headers=headers), 201)
    svc_body = {"code": "STD", "name": "Estándar", "service_type": "STANDARD", **(service or {})}
    svc = ok(
        client.post(f"{API}/carriers/{carrier['id']}/services", json=svc_body, headers=headers), 201
    )
    if coverage:
        carrier = ok(
            client.put(
                f"{API}/carriers/{carrier['id']}/coverage",
                json={"coverage": [{"country_code": "AR"}]},
                headers=headers,
            )
        )
    carrier["service"] = svc
    return carrier


def carrier_user(
    client, admin_headers, auth_headers, carrier_id, email="transportista@trace.local"
):
    """User of a carrier with the CARRIER role. Returns ``(user_id, headers)``."""
    from tests.helpers import TEST_PASSWORD, assign_role, role_ids

    response = client.post(
        f"{API}/users",
        json={
            "email": email,
            "password": TEST_PASSWORD,
            "first_name": "Chofer",
            "last_name": "Prueba",
            "carrier_id": str(carrier_id),
        },
        headers=admin_headers,
    )
    user_id = ok(response, 201)["id"]
    assign_role(client, admin_headers, user_id, role_ids(client, admin_headers)["CARRIER"])
    return user_id, auth_headers(email, TEST_PASSWORD)


# --------------------------------------------------------------------------- environment
def ship_env(
    client, admin, supervisor, demo_data, quantity: int = 10, *, code: str = "DEP1", sku="SH-1"
) -> dict[str, Any]:
    """Warehouse + a PICKED order of ``quantity`` units for Andina + a carrier with coverage."""
    env = order_env(client, admin, demo_data, code)
    env["product"] = create_product(client, admin, env["andina"], sku=sku)
    env["order"] = picked_order(client, admin, supervisor, env, env["product"]["id"], quantity)
    assert env["order"]["status"] == "PICKED", env["order"]
    env["line_id"] = env["order"]["lines"][0]["id"]
    env["carrier"] = make_carrier(client, admin)
    return env


# --------------------------------------------------------------------------- shipments
def create_shipment(client, headers, order_id, carrier, **extra):
    """POST /orders/{id}/shipments; returns the raw response."""
    body = {
        "carrier_id": carrier["id"],
        "carrier_service_id": carrier["service"]["id"],
        **extra,
    }
    return client.post(f"{API}/orders/{order_id}/shipments", json=body, headers=headers)


def add_package(
    client, headers, shipment_id, items, weight: str = "2.5", package_type: str = "BOX", **extra
):
    """POST a package; ``items``: ``(order_line_id, quantity)`` or dicts. Raw response."""
    body = {
        "package_type": package_type,
        "weight_kg": weight,
        "items": [
            item
            if isinstance(item, dict)
            else {"order_line_id": str(item[0]), "quantity": str(item[1])}
            for item in items
        ],
        **extra,
    }
    return client.post(f"{API}/shipments/{shipment_id}/packages", json=body, headers=headers)


def mark_ready(client, headers, shipment_id):
    return client.post(f"{API}/shipments/{shipment_id}/mark-ready", headers=headers)


def get_shipment(client, headers, shipment_id) -> dict[str, Any]:
    return ok(client.get(f"{API}/shipments/{shipment_id}", headers=headers))


def tracking(client, headers, shipment_id) -> list[dict[str, Any]]:
    return ok(client.get(f"{API}/shipments/{shipment_id}/tracking", headers=headers))["items"]


def ready_shipment(
    client, headers, order, carrier, quantity=None, *, weight: str = "2.5", **extra
) -> dict[str, Any]:
    """Create a shipment of ``quantity`` units of the order's first line (all of it by default),
    with one package, and mark it READY. Returns the READY shipment."""
    line = order["lines"][0]
    if quantity is None:
        quantity = line["picked_quantity"]
    shipment = ok(create_shipment(client, headers, order["id"], carrier, **extra), 201)
    ok(add_package(client, headers, shipment["id"], [(line["id"], quantity)], weight), 201)
    return ok(mark_ready(client, headers, shipment["id"]))


# --------------------------------------------------------------------------- dispatches
def create_dispatch(client, headers, warehouse_id, carrier_id, shipment_ids=None, **extra):
    body: dict[str, Any] = {
        "warehouse_id": str(warehouse_id),
        "carrier_id": str(carrier_id),
        **extra,
    }
    if shipment_ids is not None:
        body["shipment_ids"] = [str(s) for s in shipment_ids]
    return client.post(f"{API}/dispatches", json=body, headers=headers)


def confirm_dispatch(client, headers, dispatch_id, **body):
    return client.post(f"{API}/dispatches/{dispatch_id}/confirm", json=body, headers=headers)


# --------------------------------------------------------------------------- webhook
def webhook_signature(raw: bytes, secret: str = WEBHOOK_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def post_webhook(client, carrier_code: str, payload: Any, *, signature=True, secret=WEBHOOK_SECRET):
    """Signed POST of ``payload`` (dict, or raw ``bytes``). ``signature=False`` omits the header;
    a string is sent as is."""
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if signature is True:
        headers["X-Trace-Signature"] = webhook_signature(raw, secret)
    elif isinstance(signature, str):
        headers["X-Trace-Signature"] = signature
    return client.post(
        f"{API}/integrations/carriers/{carrier_code}/tracking", data=raw, headers=headers
    )
