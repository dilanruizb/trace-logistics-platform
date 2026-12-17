"""Helpers for the Etapa 8 (incidents) tests; build on the shipments / deliveries helpers."""

from __future__ import annotations

import io
import struct
import zlib
from typing import Any

from tests.helpers import ADMIN, ANDINA_USER, AUDITOR, OPERATOR, PLATA_USER, SUPERVISOR
from tests.shipments_helpers import API, ok

__all__ = [
    "API",
    "JPEG",
    "PDF",
    "PNG",
    "WEBP",
    "add_comment",
    "advance",
    "assign",
    "build_env",
    "close",
    "comments",
    "create",
    "detail",
    "download",
    "make_png",
    "new_incident",
    "ok",
    "reopen",
    "resolve",
    "resolve_body",
    "timeline",
    "transition",
    "types_by_code",
    "upload",
    "void_evidence",
]

PDF = b"%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
WEBP = b"RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"


def make_png(extra: int = 0) -> bytes:
    """A valid 1x1 PNG, optionally followed by ``extra`` padding bytes."""

    def chunk(kind: bytes, payload: bytes) -> bytes:
        body = struct.pack(">I", len(payload)) + kind + payload
        return body + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
        + chunk(b"IEND", b"")
        + b"\x00" * extra
    )


PNG = make_png()


# --------------------------------------------------------------------------- actors
def build_env(
    client, auth_headers, make_user, demo_data, *, carrier: bool = True
) -> dict[str, Any]:
    """Headers and ids of every actor used by the incident tests.

    ``admin`` (SUPER_ADMIN), ``sup`` (SUPERVISOR: manage + approve_closure + reopen, no
    configure), ``disp`` (DISPATCH_OPERATOR scoped to Andina: read/create/manage), ``audit``,
    ``oper`` (no incident permission), ``ca`` / ``cp`` (customer users of Andina / Plata) and, with
    ``carrier``, ``carrier`` (CARRIER role)."""
    env: dict[str, Any] = {
        "admin": auth_headers(ADMIN),
        "sup": auth_headers(SUPERVISOR),
        "audit": auth_headers(AUDITOR),
        "oper": auth_headers(OPERATOR),
        "ca": auth_headers(ANDINA_USER),
        "cp": auth_headers(PLATA_USER),
        "andina": str(demo_data["andina"]),
        "plata": str(demo_data["plata"]),
    }
    users = demo_data["users"]
    env["admin_id"] = str(users[ADMIN])
    env["sup_id"] = str(users[SUPERVISOR])
    env["audit_id"] = str(users[AUDITOR])
    env["oper_id"] = str(users[OPERATOR])
    env["ca_id"] = str(users[ANDINA_USER])
    env["cp_id"] = str(users[PLATA_USER])
    env["disp_id"], env["disp"] = make_user(
        "despachante@trace.local", role="DISPATCH_OPERATOR", role_scope=demo_data["andina"]
    )
    if carrier:
        from tests.shipments_helpers import carrier_user, make_carrier

        env["carrier_row"] = make_carrier(client, env["admin"], code="INCCAR")
        env["carrier_id"], env["carrier"] = carrier_user(
            client, env["admin"], auth_headers, env["carrier_row"]["id"], "chofer-inc@trace.local"
        )
    return env


# --------------------------------------------------------------------------- types / incidents
def types_by_code(client, headers) -> dict[str, dict[str, Any]]:
    items = ok(client.get(f"{API}/incident-types", headers=headers))["items"]
    return {t["code"]: t for t in items}


def create(client, headers, type_id, customer_id=None, **extra):
    """POST /incidents; returns the raw response."""
    body: dict[str, Any] = {
        "type_id": str(type_id),
        "title": extra.pop("title", "Incidencia de prueba"),
        "description": extra.pop("description", "Descripción de la incidencia"),
        **extra,
    }
    if customer_id is not None:
        body["customer_id"] = str(customer_id)
    return client.post(f"{API}/incidents", json=body, headers=headers)


def new_incident(client, headers, type_id, customer_id=None, **extra) -> dict[str, Any]:
    return ok(create(client, headers, type_id, customer_id, **extra), 201)


def detail(client, headers, incident_id) -> dict[str, Any]:
    return ok(client.get(f"{API}/incidents/{incident_id}", headers=headers))


def timeline(client, headers, incident_id) -> list[dict[str, Any]]:
    return ok(client.get(f"{API}/incidents/{incident_id}/timeline", headers=headers))["items"]


def comments(client, headers, incident_id) -> list[dict[str, Any]]:
    return ok(client.get(f"{API}/incidents/{incident_id}/comments", headers=headers))["items"]


def _post(client, headers, incident_id, action: str, body: dict[str, Any] | None = None):
    return client.post(f"{API}/incidents/{incident_id}/{action}", json=body or {}, headers=headers)


def assign(client, headers, incident_id, assignee_id, **extra):
    return _post(client, headers, incident_id, "assign", {"assignee_id": str(assignee_id), **extra})


def transition(client, headers, incident_id, status: str, **extra):
    return _post(client, headers, incident_id, "transition", {"status": status, **extra})


def resolve_body(**extra) -> dict[str, Any]:
    return {
        "cause": "Error de conteo",
        "corrective_action": "Se corrigió el registro",
        "result": "CORRECTED",
        **extra,
    }


def resolve(client, headers, incident_id, **extra):
    return _post(client, headers, incident_id, "resolve", resolve_body(**extra))


def close(client, headers, incident_id, **extra):
    return _post(client, headers, incident_id, "close", extra)


def reopen(client, headers, incident_id, reason: str = "Reclamo del cliente"):
    return _post(client, headers, incident_id, "reopen", {"reason": reason})


def add_comment(client, headers, incident_id, body: str = "Un comentario", **extra):
    return client.post(
        f"{API}/incidents/{incident_id}/comments", json={"body": body, **extra}, headers=headers
    )


def upload(
    client,
    headers,
    incident_id,
    *,
    content: bytes = PNG,
    name: str = "foto.png",
    mime: str = "image/png",
    evidence_type: str = "PHOTO",
    **fields: Any,
):
    form: dict[str, Any] = {
        "evidence_type": evidence_type,
        "file": (io.BytesIO(content), name, mime),
        **fields,
    }
    return client.post(
        f"{API}/incidents/{incident_id}/evidences",
        data=form,
        headers=headers,
        content_type="multipart/form-data",
    )


def download(client, headers, incident_id, evidence_id):
    return client.get(
        f"{API}/incidents/{incident_id}/evidences/{evidence_id}/download", headers=headers
    )


def void_evidence(client, headers, incident_id, evidence_id, reason: str = "Foto equivocada"):
    return client.post(
        f"{API}/incidents/{incident_id}/evidences/{evidence_id}/void",
        json={"reason": reason},
        headers=headers,
    )


# --------------------------------------------------------------------------- walking the graph
def advance(client, headers, incident_id, target: str, *, assignee_id=None, resolver=None):
    """Drive an OPEN incident to ``target`` along the main path (assign -> IN_RESOLUTION ->
    RESOLVED -> CLOSED / REOPENED). ``assignee_id`` is the responsible user; ``resolver`` the
    headers that resolve (default ``headers``). Every step must succeed. Returns the detail."""
    if target == "OPEN":
        return detail(client, headers, incident_id)
    if target == "IN_ANALYSIS":
        ok(transition(client, headers, incident_id, "IN_ANALYSIS"))
        return detail(client, headers, incident_id)
    assert assignee_id is not None, "advance() needs an assignee_id"
    ok(assign(client, headers, incident_id, assignee_id))
    if target != "ASSIGNED":
        ok(transition(client, headers, incident_id, "IN_RESOLUTION"))
    if target in ("RESOLVED", "CLOSED", "REOPENED"):
        ok(resolve(client, resolver or headers, incident_id))
    if target == "CLOSED":
        ok(close(client, headers, incident_id))
    if target == "REOPENED":
        ok(reopen(client, headers, incident_id))
    return detail(client, headers, incident_id)


# --------------------------------------------------------------------------- full operations world
def build_world(app, client, inc, demo_data) -> dict[str, Any]:
    """Every kind of operation an incident can point at, for Andina (and a few of Plata).

    Returns ``ids`` of: receipt_order, receipt, discrepancy, order, picking_order, shipment,
    delivery_attempt, dispatch, movement (all Andina), product / lot / serial (Andina) and the
    ``plata_*`` product, order-less ones of the other customer: ``plata_product`` /
    ``plata_receipt_order``; plus ``env`` (the shipments environment)."""
    import sqlalchemy as sa

    from app.extensions import db
    from tests.catalog_helpers import create_lot, create_serial
    from tests.deliveries_helpers import fail_attempt, out_for_delivery
    from tests.inventory_helpers import create_order, create_product, discrepancies, receive
    from tests.shipments_helpers import ship_env

    admin = inc["admin"]
    env = ship_env(client, admin, inc["sup"], demo_data, quantity=40)
    env["admin"] = admin
    env["wid"] = env["wh"]["warehouse"]
    shipment = out_for_delivery(client, env, 10)
    attempt_response = fail_attempt(client, admin, shipment["id"])
    assert attempt_response.status_code in (200, 201), attempt_response.get_json()
    attempt = attempt_response.get_json()

    andina = demo_data["andina"]
    lot_product = create_product(client, admin, andina, sku="INC-LOT", tracking_type="LOT")
    lot = create_lot(client, admin, lot_product["id"], "INC-L1")
    serial_product = create_product(client, admin, andina, sku="INC-SER", tracking_type="SERIAL")
    serial = create_serial(client, admin, serial_product["id"], "INC-S1")
    plain = create_product(client, admin, andina, sku="INC-PLAIN")
    damaged = create_product(client, admin, andina, sku="INC-DMG")
    receipt_order = create_order(client, admin, andina, env["wid"], [(damaged["id"], 5)])
    received = receive(
        client,
        admin,
        receipt_order["id"],
        env["wh"]["P02"],
        [{"product_id": damaged["id"], "quantity": "0", "damaged_quantity": "2"}],
    )
    assert received.status_code == 201, received.get_json()
    found = discrepancies(client, admin)
    assert found, "the damaged receipt must create a discrepancy"

    plata_product = create_product(client, admin, demo_data["plata"], sku="INC-PLATA")
    plata_order = create_order(
        client, admin, demo_data["plata"], env["wid"], [(plata_product["id"], 3)]
    )

    def one(sql: str, **params):
        with app.app_context():
            try:
                return str(db.session.scalar(sa.text(sql), params))
            finally:
                db.session.remove()

    ids = {
        "receipt_order": env["order"].get("receipt_order_id")
        or one(
            "SELECT id FROM receipt_orders WHERE customer_id = :c ORDER BY created_at LIMIT 1",
            c=andina,
        ),
        "receipt": one(
            "SELECT id FROM receipts WHERE customer_id = :c ORDER BY created_at LIMIT 1", c=andina
        ),
        "discrepancy": found[0]["id"],
        "order": env["order"]["id"],
        "picking_order": one("SELECT id FROM picking_orders LIMIT 1"),
        "shipment": shipment["id"],
        "delivery_attempt": attempt.get("id") or one("SELECT id FROM delivery_attempts LIMIT 1"),
        "dispatch": shipment["dispatch_id"],
        "movement": one(
            "SELECT id FROM inventory_movements WHERE customer_id = :c ORDER BY created_at LIMIT 1",
            c=andina,
        ),
        "product": lot_product["id"],
        "lot": lot["id"],
        "serial_product": serial_product["id"],
        "serial": serial["id"],
        "plain_product": plain["id"],
        "plata_product": plata_product["id"],
        "plata_receipt_order": plata_order["id"],
        "plata_order": one(
            "SELECT id FROM receipt_orders WHERE customer_id = :c LIMIT 1", c=demo_data["plata"]
        ),
    }
    ids["env"] = env
    return ids
