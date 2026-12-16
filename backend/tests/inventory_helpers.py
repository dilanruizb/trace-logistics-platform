"""Helpers for the warehouses / receipts / inventory tests (Etapa 4)."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import sqlalchemy as sa

from app.extensions import db
from tests.catalog_helpers import API, create_product, ok

__all__ = [
    "API",
    "D",
    "balances",
    "check_consistency",
    "create_location",
    "create_order",
    "create_product",
    "create_warehouse",
    "discrepancies",
    "idempotency_key",
    "movements",
    "ok",
    "receive",
    "setup_warehouse",
    "stocked",
    "summary_row",
    "table_counts",
]


def D(value: Any) -> Decimal:
    """Decimal from an API quantity string."""
    return Decimal(str(value))


# --------------------------------------------------------------------------- master data
def create_warehouse(client, headers, code: str = "DEP1", **extra) -> dict[str, Any]:
    body = {"code": code, "name": f"Depósito {code}", **extra}
    return ok(client.post(f"{API}/warehouses", json=body, headers=headers), 201)


def create_location(
    client, headers, warehouse_id, code: str, location_type: str, parent_id=None, **extra
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "warehouse_id": str(warehouse_id),
        "code": code,
        "location_type": location_type,
        **{k: (str(v) if v is not None and k == "customer_id" else v) for k, v in extra.items()},
    }
    if parent_id is not None:
        body["parent_id"] = str(parent_id)
    return ok(client.post(f"{API}/locations", json=body, headers=headers), 201)


def setup_warehouse(client, headers, code: str = "DEP1") -> dict[str, Any]:
    """Warehouse with ZONE A > AISLE 01 > SHELF E1 > LEVEL N1 > POSITION P01/P02/P03 plus the
    special locations RECEPCION (RECEIVING) and INSPECCION (INSPECTION). Returns ids by key."""
    warehouse = create_warehouse(client, headers, code)
    wid = warehouse["id"]
    zone = create_location(client, headers, wid, "A", "ZONE")
    aisle = create_location(client, headers, wid, "01", "AISLE", zone["id"])
    shelf = create_location(client, headers, wid, "E1", "SHELF", aisle["id"])
    level = create_location(client, headers, wid, "N1", "LEVEL", shelf["id"])
    positions = {
        name: create_location(client, headers, wid, name, "POSITION", level["id"])["id"]
        for name in ("P01", "P02", "P03")
    }
    receiving = create_location(
        client, headers, wid, "RECEPCION", "SPECIAL", special_purpose="RECEIVING"
    )
    inspection = create_location(
        client, headers, wid, "INSPECCION", "SPECIAL", special_purpose="INSPECTION"
    )
    return {
        "warehouse": wid,
        "code": warehouse["code"],
        "zone": zone["id"],
        "aisle": aisle["id"],
        "shelf": shelf["id"],
        "level": level["id"],
        **positions,
        "receiving": receiving["id"],
        "inspection": inspection["id"],
    }


# --------------------------------------------------------------------------- receipts
def create_order(client, headers, customer_id, warehouse_id, lines, **extra) -> dict[str, Any]:
    """``lines``: list of ``(product_id, expected_quantity)``."""
    body: dict[str, Any] = {
        "warehouse_id": str(warehouse_id),
        "supplier_name": "Proveedor SA",
        "lines": [
            {"product_id": str(product_id), "expected_quantity": str(quantity)}
            for product_id, quantity in lines
        ],
        **extra,
    }
    if customer_id is not None:
        body["customer_id"] = str(customer_id)
    return ok(client.post(f"{API}/receipt-orders", json=body, headers=headers), 201)


_AUTO = object()


def idempotency_key() -> str:
    """A fresh valid ``Idempotency-Key`` (``^[A-Za-z0-9_-]{8,64}$``)."""
    return f"qa-{uuid.uuid4().hex}"


def receive(client, headers, order_id, location_id, lines, *, key: Any = _AUTO, **extra):
    """POST a receipt; returns the raw response. ``lines`` are dicts (ids converted to str).

    ``key``: the ``Idempotency-Key`` header (a fresh one by default; ``None`` omits it)."""
    request_headers = dict(headers)
    if key is _AUTO:
        key = idempotency_key()
    if key is not None:
        request_headers["Idempotency-Key"] = key
    body = {
        "location_id": str(location_id),
        "lines": [
            {k: (str(v) if k.endswith("_id") and v is not None else v) for k, v in line.items()}
            for line in lines
        ],
        **extra,
    }
    return client.post(
        f"{API}/receipt-orders/{order_id}/receipts", json=body, headers=request_headers
    )


def stocked(
    client, headers, customer_id, warehouse_id, location_id, product_id, quantity, **line
) -> dict[str, Any]:
    """Put ``quantity`` AVAILABLE units of a product in a location through a full receipt."""
    order = create_order(client, headers, customer_id, warehouse_id, [(product_id, quantity)])
    body = {"order_line_id": order["lines"][0]["id"], "quantity": str(quantity), **line}
    return ok(receive(client, headers, order["id"], location_id, [body]), 201)


# --------------------------------------------------------------------------- reads
def _get(client, headers, path: str, **params) -> dict[str, Any]:
    query = {k: str(v) for k, v in params.items() if v is not None}
    return ok(client.get(f"{API}{path}", query_string=query, headers=headers))


def balances(client, headers, **params) -> list[dict[str, Any]]:
    return _get(client, headers, "/inventory/balances", page_size=100, **params)["items"]


def movements(client, headers, **params) -> list[dict[str, Any]]:
    return _get(client, headers, "/inventory/movements", page_size=100, **params)["items"]


def discrepancies(client, headers, **params) -> list[dict[str, Any]]:
    return _get(client, headers, "/discrepancies", page_size=100, **params)["items"]


def summary_row(client, headers, product_id, warehouse_id) -> dict[str, Any] | None:
    items = _get(
        client,
        headers,
        "/inventory/summary",
        product_id=product_id,
        warehouse_id=warehouse_id,
    )["items"]
    assert len(items) <= 1, items
    return items[0] if items else None


# --------------------------------------------------------------------------- consistency
def check_consistency(app) -> list[dict[str, Any]]:
    """``app.modules.inventory.services.check_consistency()`` in its own app context."""
    from app.modules.inventory.services import check_consistency as _check

    with app.app_context():
        try:
            return _check()
        finally:
            db.session.remove()


# Tables touched by receipts and inventory operations (``table_counts``).
COUNTED_TABLES = (
    "receipts",
    "receipt_lines",
    "receipt_line_serials",
    "receipt_discrepancies",
    "receipt_evidences",
    "inventory_movements",
    "inventory_balances",
    "inventory_reservations",
    "inventory_reservation_allocations",
    "inventory_transfers",
    "product_lots",
    "product_serials",
)


def table_counts(app) -> dict[str, int]:
    """Row count of each table in ``COUNTED_TABLES`` (to prove that nothing was written)."""
    with app.app_context():
        try:
            return {
                # Fixed table names (no user input).
                table: db.session.scalar(sa.text(f"SELECT count(*) FROM {table}"))  # noqa: S608
                for table in COUNTED_TABLES
            }
        finally:
            db.session.remove()
