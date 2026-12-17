"""Helpers for the Etapa 7 (deliveries and evidences) tests; build on ``shipments_helpers``."""

from __future__ import annotations

import io
import json
import struct
import uuid
import zlib
from typing import Any

from tests.inventory_helpers import create_location
from tests.shipments_helpers import (
    API,
    PDF,
    add_package,
    confirm_dispatch,
    create_dispatch,
    create_shipment,
    get_shipment,
    mark_ready,
    ok,
)

__all__ = [
    "API",
    "PDF",
    "PNG",
    "SIG",
    "attempt",
    "attempt_data",
    "delivery",
    "dispatched_shipment",
    "download",
    "fail_attempt",
    "items_of",
    "out_for_delivery",
    "post_evidence",
    "reschedule",
    "return_shipment",
    "returns_location",
    "void",
]


def _png() -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        body = struct.pack(">I", len(payload)) + kind + payload
        return body + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
        + chunk(b"IEND", b"")
    )


PNG = _png()
SIG = {"field": "file0", "evidence_type": "SIGNATURE"}


# --------------------------------------------------------------------------- setup
def dispatched_shipment(client, env, quantity: int = 10, *, packages: int = 1) -> dict[str, Any]:
    """A DISPATCHED shipment of ``quantity`` units split into ``packages`` equal packages."""
    admin = env["admin"]
    order = env.get("current_order") or env["order"]
    line = order["lines"][0]
    shipment = ok(create_shipment(client, admin, order["id"], env["carrier"]), 201)
    per_package = quantity // packages
    for _ in range(packages):
        ok(add_package(client, admin, shipment["id"], [(line["id"], per_package)]), 201)
    ok(mark_ready(client, admin, shipment["id"]))
    dispatch = ok(
        create_dispatch(client, admin, env["wid"], env["carrier"]["id"], [shipment["id"]]), 201
    )
    ok(confirm_dispatch(client, admin, dispatch["id"]))
    return get_shipment(client, admin, shipment["id"])


def out_for_delivery(client, env, quantity: int = 10, *, packages: int = 1) -> dict[str, Any]:
    """A shipment in OUT_FOR_DELIVERY (through the manual tracking events of Etapa 6)."""
    shipment = dispatched_shipment(client, env, quantity, packages=packages)
    for status in ("IN_TRANSIT", "OUT_FOR_DELIVERY"):
        response = client.post(
            f"{API}/shipments/{shipment['id']}/tracking-events",
            json={"status": status},
            headers=env["admin"],
        )
        assert response.status_code == 201, response.get_json()
    return get_shipment(client, env["admin"], shipment["id"])


def returns_location(client, env, code: str = "DEVOL") -> str:
    return create_location(
        client, env["admin"], env["wid"], code, "SPECIAL", special_purpose="RETURNS"
    )["id"]


# --------------------------------------------------------------------------- requests
def attempt_data(result: str = "DELIVERED", **extra: Any) -> dict[str, Any]:
    """Valid ``data`` for ``result`` (with one signature evidence ``file0`` unless overridden)."""
    data: dict[str, Any] = {"result": result}
    if result in ("DELIVERED", "PARTIAL"):
        data["receiver_name"] = "Juan Pérez"
        data["evidences"] = [SIG]
    if result in ("PARTIAL", "FAILED"):
        data["failure_reason"] = "ABSENT"
    data.update(extra)
    return data


def attempt(
    client,
    headers,
    shipment_id,
    data: dict[str, Any] | None = None,
    *,
    files: dict[str, tuple[bytes, str, str]] | None = None,
    key: Any = "auto",
):
    """POST /shipments/{id}/delivery-attempts (multipart). ``files``: ``{field: (content,
    filename, mime)}``; default one PNG ``file0`` when ``data`` has evidences. ``key=None``
    omits the Idempotency-Key header. Returns the raw response (``.key`` has the key used)."""
    data = data if data is not None else attempt_data()
    if files is None:
        files = {"file0": (PNG, "firma.png", "image/png")} if data.get("evidences") else {}
    form: dict[str, Any] = {"data": json.dumps(data)}
    for field, (content, name, mime) in files.items():
        form[field] = (io.BytesIO(content), name, mime)
    sent = dict(headers)
    if key == "auto":
        key = "qa-" + uuid.uuid4().hex
    if key is not None:
        sent["Idempotency-Key"] = key
    response = client.post(
        f"{API}/shipments/{shipment_id}/delivery-attempts",
        data=form,
        headers=sent,
        content_type="multipart/form-data",
    )
    response.key = key  # type: ignore[attr-defined]
    return response


def fail_attempt(client, headers, shipment_id, reason: str = "ABSENT", **extra):
    return attempt(
        client,
        headers,
        shipment_id,
        attempt_data("FAILED", failure_reason=reason, **extra),
    )


def delivery(client, headers, shipment_id) -> dict[str, Any]:
    return ok(client.get(f"{API}/shipments/{shipment_id}/delivery", headers=headers))


def items_of(client, headers, shipment_id) -> list[dict[str, Any]]:
    return delivery(client, headers, shipment_id)["items"]


def reschedule(client, headers, shipment_id, scheduled_for: str = "2099-01-01", **extra):
    return client.post(
        f"{API}/shipments/{shipment_id}/reschedule",
        json={"scheduled_for": scheduled_for, **extra},
        headers=headers,
    )


def return_shipment(client, headers, shipment_id, location_id, reason: str = "Sin entregar"):
    return client.post(
        f"{API}/shipments/{shipment_id}/return",
        json={"location_id": location_id, "reason": reason},
        headers=headers,
    )


def post_evidence(
    client,
    headers,
    attempt_id,
    *,
    evidence_type: str = "PHOTO",
    content: bytes = PNG,
    name: str = "foto.png",
    mime: str = "image/png",
    **fields: Any,
):
    form = {"evidence_type": evidence_type, "file": (io.BytesIO(content), name, mime), **fields}
    return client.post(
        f"{API}/delivery-attempts/{attempt_id}/evidences",
        data=form,
        headers=headers,
        content_type="multipart/form-data",
    )


def void(client, headers, attempt_id, evidence_id, reason: str = "Foto ilegible"):
    return client.post(
        f"{API}/delivery-attempts/{attempt_id}/evidences/{evidence_id}/void",
        json={"reason": reason},
        headers=headers,
    )


def download(client, headers, attempt_id, evidence_id):
    return client.get(
        f"{API}/delivery-attempts/{attempt_id}/evidences/{evidence_id}/download", headers=headers
    )
