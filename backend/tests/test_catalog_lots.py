"""Etapa 3 — lots and serial numbers."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tests.catalog_helpers import API, create_lot, create_product, create_serial, ok
from tests.helpers import ANDINA_USER, OPERATOR, PLATA_USER, assert_error, mongo_events

pytestmark = pytest.mark.usefixtures("demo_data")


def test_lot_crud_and_rules(client, admin_headers, demo_data):
    product = create_product(
        client, admin_headers, demo_data["andina"], tracking_type="LOT", requires_expiration=True
    )
    plain = create_product(client, admin_headers, demo_data["andina"], sku="PLAIN")
    assert_error(
        client.post(
            f"{API}/lots", json={"product_id": plain["id"], "lot_code": "L1"}, headers=admin_headers
        ),
        409,
        "product_not_lot_tracked",
    )
    error = assert_error(
        client.post(
            f"{API}/lots",
            json={"product_id": product["id"], "lot_code": "L1"},
            headers=admin_headers,
        ),
        422,
    )
    assert "expires_on" in error["details"]["errors"]["json"]
    assert_error(
        client.post(
            f"{API}/lots",
            json={
                "product_id": product["id"],
                "lot_code": "L1",
                "manufactured_on": "2026-05-01",
                "expires_on": "2026-04-01",
            },
            headers=admin_headers,
        ),
        422,
    )
    lot = create_lot(
        client,
        admin_headers,
        product["id"],
        "L-2026-01",
        manufactured_on="2026-01-10",
        expires_on="2027-01-10",
        notes="Primer lote",
    )
    assert lot["product_sku"] == "SKU-1" and lot["customer_name"] == "Distribuidora Andina S.A."
    assert lot["status"] == "ACTIVE" and lot["is_expired"] is False
    assert lot["created_by"]["full_name"] == "Admin TRACE"
    assert_error(
        client.post(
            f"{API}/lots",
            json={"product_id": product["id"], "lot_code": "l-2026-01", "expires_on": "2027-01-01"},
            headers=admin_headers,
        ),
        409,
        "lot_already_exists",
    )
    assert_error(
        client.post(
            f"{API}/lots",
            json={
                "product_id": product["id"],
                "lot_code": "CON ESPACIO",
                "expires_on": "2027-01-01",
            },
            headers=admin_headers,
        ),
        422,
    )

    updated = ok(
        client.patch(
            f"{API}/lots/{lot['id']}", json={"status": "QUARANTINE"}, headers=admin_headers
        )
    )
    assert updated["status"] == "QUARANTINE"
    assert_error(
        client.patch(f"{API}/lots/{lot['id']}", json={"expires_on": None}, headers=admin_headers),
        422,
    )
    assert_error(
        client.patch(f"{API}/lots/{lot['id']}", json={"lot_code": "X"}, headers=admin_headers), 422
    )
    assert mongo_events("lot.created") and mongo_events("lot.updated")
    assert client.delete(f"{API}/lots/{lot['id']}", headers=admin_headers).status_code == 405


def test_lot_filters(client, admin_headers, demo_data):
    product = create_product(client, admin_headers, demo_data["andina"], tracking_type="LOT")
    yesterday = (date.today() - timedelta(days=2)).isoformat()
    expired = create_lot(client, admin_headers, product["id"], "OLD", expires_on=yesterday)
    fresh = create_lot(client, admin_headers, product["id"], "NEW", expires_on="2099-01-01")
    no_date = create_lot(client, admin_headers, product["id"], "NODATE", status="BLOCKED")
    assert expired["is_expired"] is True

    def ids(query):
        return [
            x["id"] for x in ok(client.get(f"{API}/lots?{query}", headers=admin_headers))["items"]
        ]

    assert ids("expired=true") == [expired["id"]]
    assert set(ids("expired=false")) == {fresh["id"], no_date["id"]}
    assert ids("status=BLOCKED") == [no_date["id"]]
    assert ids("q=new") == [fresh["id"]]
    assert ids("expires_before=2050-01-01") == [expired["id"]]
    assert ids(f"product_id={product['id']}")[0] == expired["id"]  # ordered by expiration


def test_serials(client, admin_headers, demo_data):
    product = create_product(client, admin_headers, demo_data["andina"], tracking_type="SERIAL")
    lot_product = create_product(
        client, admin_headers, demo_data["andina"], sku="LOT", tracking_type="LOT"
    )
    assert_error(
        client.post(
            f"{API}/serials",
            json={"product_id": lot_product["id"], "serial_number": "S1"},
            headers=admin_headers,
        ),
        409,
        "product_not_serial_tracked",
    )
    serial = create_serial(client, admin_headers, product["id"], "SN-0001", notes="Caja 1")
    assert serial["registered_at"] and serial["status"] == "ACTIVE"
    assert_error(
        client.post(
            f"{API}/serials",
            json={"product_id": product["id"], "serial_number": "sn-0001"},
            headers=admin_headers,
        ),
        409,
        "serial_already_exists",
    )
    # The same serial number on another product is fine.
    other = create_product(
        client, admin_headers, demo_data["andina"], sku="OTHER", tracking_type="SERIAL"
    )
    create_serial(client, admin_headers, other["id"], "SN-0001")
    blocked = ok(
        client.patch(
            f"{API}/serials/{serial['id']}", json={"status": "BLOCKED"}, headers=admin_headers
        )
    )
    assert blocked["status"] == "BLOCKED"
    assert ok(client.get(f"{API}/serials?status=BLOCKED", headers=admin_headers))["total"] == 1
    assert ok(client.get(f"{API}/serials?q=sn-0001", headers=admin_headers))["total"] == 2
    assert_error(
        client.patch(
            f"{API}/serials/{serial['id']}", json={"status": "SOLD"}, headers=admin_headers
        ),
        422,
    )
    detail = ok(client.get(f"{API}/products/{product['id']}", headers=admin_headers))
    assert detail["serials_count"] == 1
    assert mongo_events("serial.created") and mongo_events("serial.updated")


def test_lots_and_serials_isolation(client, admin_headers, auth_headers, make_user, demo_data):
    a = create_product(client, admin_headers, demo_data["andina"], tracking_type="LOT")
    b = create_product(client, admin_headers, demo_data["plata"], tracking_type="SERIAL")
    lot = create_lot(client, admin_headers, a["id"])
    serial = create_serial(client, admin_headers, b["id"])
    andina, plata = auth_headers(ANDINA_USER), auth_headers(PLATA_USER)

    assert [x["id"] for x in ok(client.get(f"{API}/lots", headers=andina))["items"]] == [lot["id"]]
    assert ok(client.get(f"{API}/lots", headers=plata))["total"] == 0
    assert_error(client.get(f"{API}/lots/{lot['id']}", headers=plata), 404)
    assert_error(client.get(f"{API}/serials/{serial['id']}", headers=andina), 404)
    assert ok(client.get(f"{API}/serials", headers=andina))["total"] == 0
    # Customer users cannot register lots.
    assert_error(
        client.post(f"{API}/lots", json={"product_id": a["id"], "lot_code": "X"}, headers=andina),
        403,
    )
    # A lots.manage user scoped to Andina cannot use (nor discover) Plata's products.
    _, scoped = make_user(
        "lots.andina@trace.local", ["products.read", "lots.manage"], role_scope=demo_data["andina"]
    )
    create_lot(client, scoped, a["id"], "L-SCOPED")
    error = assert_error(
        client.post(
            f"{API}/serials", json={"product_id": b["id"], "serial_number": "X"}, headers=scoped
        ),
        422,
    )
    assert "product_id" in error["details"]["errors"]["json"]
    assert_error(
        client.patch(f"{API}/serials/{serial['id']}", json={"notes": "x"}, headers=scoped), 404
    )
    # WAREHOUSE_OPERATOR has identifiers.manage but not lots.manage.
    assert_error(
        client.post(
            f"{API}/lots",
            json={"product_id": a["id"], "lot_code": "Y"},
            headers=auth_headers(OPERATOR),
        ),
        403,
    )
