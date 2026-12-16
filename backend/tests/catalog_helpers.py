"""Helpers for the catalogue tests (Etapa 3)."""

from __future__ import annotations

from typing import Any

API = "/api/v1"

# Valid GS1 codes (check digit verified).
EAN_13 = "4006381333931"
EAN_13_ALT = "5901234123457"
EAN_8 = "96385074"
UPC_A = "036000291452"
GTIN_14 = "10012345678902"


def ok(response, status: int = 200) -> Any:
    assert response.status_code == status, (response.status_code, response.get_json())
    return response.get_json()


def create_product(client, headers, customer_id=None, **overrides) -> dict[str, Any]:
    body: dict[str, Any] = {"sku": "SKU-1", "name": "Producto", "unit_of_measure": "UNIT"}
    if customer_id is not None:
        body["customer_id"] = str(customer_id)
    body.update(overrides)
    return ok(client.post(f"{API}/products", json=body, headers=headers), 201)


def create_category(client, headers, name: str, **extra) -> dict[str, Any]:
    body = {"name": name, **{k: (str(v) if v is not None else None) for k, v in extra.items()}}
    return ok(client.post(f"{API}/categories", json=body, headers=headers), 201)


def create_lot(client, headers, product_id, code: str = "L-001", **extra) -> dict[str, Any]:
    body = {"product_id": str(product_id), "lot_code": code, **extra}
    return ok(client.post(f"{API}/lots", json=body, headers=headers), 201)


def create_serial(client, headers, product_id, number: str = "SN-001", **extra) -> dict[str, Any]:
    body = {"product_id": str(product_id), "serial_number": number, **extra}
    return ok(client.post(f"{API}/serials", json=body, headers=headers), 201)


def add_identifier(client, headers, product_id, **body) -> Any:
    return client.post(f"{API}/products/{product_id}/identifiers", json=body, headers=headers)
