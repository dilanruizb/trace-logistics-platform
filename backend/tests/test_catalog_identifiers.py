"""Etapa 3 — identifiers: barcodes (check digit), internal codes, opaque QR, scanner lookup."""

from __future__ import annotations

import pytest

from app.modules.products.services import gs1_check_digit_ok, normalize_scanned_code
from tests.catalog_helpers import (
    API,
    EAN_8,
    EAN_13,
    EAN_13_ALT,
    GTIN_14,
    UPC_A,
    add_identifier,
    create_lot,
    create_product,
    create_serial,
    ok,
)
from tests.helpers import ANDINA_USER, PLATA_USER, assert_error, mongo_events

pytestmark = pytest.mark.usefixtures("demo_data")


@pytest.mark.parametrize("code", [EAN_13, EAN_13_ALT, EAN_8, UPC_A, GTIN_14])
def test_gs1_check_digit_valid(code):
    assert gs1_check_digit_ok(code)


@pytest.mark.parametrize("code", ["4006381333932", "96385075", "036000291453"])
def test_gs1_check_digit_invalid(code):
    assert not gs1_check_digit_ok(code)


def test_normalize_scanned_code():
    assert normalize_scanned_code("  4006381333931\r\n") == "4006381333931"
    assert normalize_scanned_code("\x1d0104006381333931\t") == "0104006381333931"


def test_barcodes_validation_and_duplicates(client, admin_headers, demo_data):
    p1 = create_product(client, admin_headers, demo_data["andina"], sku="P1")
    p2 = create_product(client, admin_headers, demo_data["andina"], sku="P2")
    other = create_product(client, admin_headers, demo_data["plata"], sku="P1")

    created = ok(
        add_identifier(
            client,
            admin_headers,
            p1["id"],
            identifier_type="BARCODE",
            barcode_format="EAN_13",
            value=EAN_13,
            is_primary=True,
        ),
        201,
    )
    assert created["value"] == EAN_13 and created["is_primary"] is True
    assert created["customer_id"] == str(demo_data["andina"])

    assert_error(
        add_identifier(
            client,
            admin_headers,
            p1["id"],
            identifier_type="BARCODE",
            barcode_format="EAN_13",
            value="4006381333932",
        ),
        422,
        "invalid_check_digit",
    )
    assert_error(
        add_identifier(
            client,
            admin_headers,
            p1["id"],
            identifier_type="BARCODE",
            barcode_format="EAN_13",
            value="123",
        ),
        422,
    )
    assert_error(
        add_identifier(
            client, admin_headers, p1["id"], identifier_type="BARCODE", value=EAN_13_ALT
        ),
        422,
    )  # format required
    assert_error(
        add_identifier(
            client, admin_headers, p1["id"], identifier_type="BARCODE", barcode_format="EAN_13"
        ),
        422,
    )  # value required: never generated
    assert_error(
        add_identifier(
            client,
            admin_headers,
            p1["id"],
            identifier_type="INTERNAL",
            barcode_format="EAN_13",
            value="X",
        ),
        422,
    )
    # Duplicate value inside the same customer (even for another product / type) -> 409.
    assert_error(
        add_identifier(
            client,
            admin_headers,
            p2["id"],
            identifier_type="BARCODE",
            barcode_format="EAN_13",
            value=EAN_13,
        ),
        409,
        "identifier_already_exists",
    )
    assert_error(
        add_identifier(client, admin_headers, p2["id"], identifier_type="INTERNAL", value=EAN_13),
        409,
        "identifier_already_exists",
    )
    # Another customer may hold the same commercial barcode.
    ok(
        add_identifier(
            client,
            admin_headers,
            other["id"],
            identifier_type="BARCODE",
            barcode_format="EAN_13",
            value=EAN_13,
        ),
        201,
    )
    code39 = ok(
        add_identifier(
            client,
            admin_headers,
            p2["id"],
            identifier_type="BARCODE",
            barcode_format="CODE_39",
            value="ab-12",
        ),
        201,
    )
    assert code39["value"] == "AB-12"
    assert mongo_events("product_identifier.created")


def test_generated_internal_and_qr_values_are_opaque(client, admin_headers, demo_data):
    product = create_product(
        client, admin_headers, demo_data["andina"], sku="SECRETO-1", name="Producto confidencial"
    )
    qr = ok(add_identifier(client, admin_headers, product["id"], identifier_type="QR"), 201)
    assert qr["value"].startswith("TRC-") and len(qr["value"]) == 20
    for sensitive in ("SECRETO", "confidencial", "Andina", demo_data["andina"].hex[:8]):
        assert sensitive.lower() not in qr["value"].lower()
    assert_error(
        add_identifier(
            client,
            admin_headers,
            product["id"],
            identifier_type="QR",
            value="https://example.test/?sku=SECRETO-1",
        ),
        422,
    )
    internal = ok(
        add_identifier(client, admin_headers, product["id"], identifier_type="INTERNAL"), 201
    )
    assert internal["value"].startswith("INT-")
    manual = ok(
        add_identifier(
            client, admin_headers, product["id"], identifier_type="INTERNAL", value="UBI-0001"
        ),
        201,
    )
    assert manual["value"] == "UBI-0001"
    detail = ok(client.get(f"{API}/products/{product['id']}", headers=admin_headers))
    assert detail["identifiers_count"] == 3


def test_primary_switch_and_deactivation(client, admin_headers, demo_data):
    product = create_product(client, admin_headers, demo_data["andina"])
    first = ok(
        add_identifier(client, admin_headers, product["id"], identifier_type="QR", is_primary=True),
        201,
    )
    second = ok(
        add_identifier(
            client, admin_headers, product["id"], identifier_type="INTERNAL", is_primary=True
        ),
        201,
    )
    listing = ok(client.get(f"{API}/products/{product['id']}/identifiers", headers=admin_headers))
    assert [i["id"] for i in listing if i["is_primary"]] == [second["id"]]
    ok(
        client.patch(
            f"{API}/identifiers/{first['id']}", json={"is_primary": True}, headers=admin_headers
        )
    )
    off = ok(
        client.patch(
            f"{API}/identifiers/{first['id']}", json={"is_active": False}, headers=admin_headers
        )
    )
    assert off["is_active"] is False and off["is_primary"] is False
    assert_error(
        client.patch(
            f"{API}/identifiers/{first['id']}", json={"value": "X"}, headers=admin_headers
        ),
        422,
    )
    active = ok(
        client.get(
            f"{API}/products/{product['id']}/identifiers?is_active=true", headers=admin_headers
        )
    )
    assert [i["id"] for i in active] == [second["id"]]


def test_lookup_for_scanners(client, admin_headers, demo_data):
    lot_product = create_product(
        client,
        admin_headers,
        demo_data["andina"],
        sku="LOTE-P",
        tracking_type="LOT",
        internal_code="ICODE-9",
    )
    serial_product = create_product(
        client, admin_headers, demo_data["andina"], sku="SER-P", tracking_type="SERIAL"
    )
    ok(
        add_identifier(
            client,
            admin_headers,
            lot_product["id"],
            identifier_type="BARCODE",
            barcode_format="EAN_13",
            value=EAN_13,
        ),
        201,
    )
    create_lot(client, admin_headers, lot_product["id"], "L-2026-01")
    create_serial(client, admin_headers, serial_product["id"], "SN-777")

    def lookup(code, headers=admin_headers):
        return ok(
            client.get(f"{API}/identifiers/lookup", query_string={"code": code}, headers=headers)
        )

    result = lookup(f"{EAN_13}\r\n")  # keyboard-wedge scanners send CR/LF
    assert result["code"] == EAN_13
    assert [m["match_type"] for m in result["matches"]] == ["identifier"]
    assert result["matches"][0]["product"]["sku"] == "LOTE-P"
    assert result["matches"][0]["identifier"]["barcode_format"] == "EAN_13"
    assert lookup("lote-p")["matches"][0]["match_type"] == "sku"
    assert lookup("icode-9")["matches"][0]["match_type"] == "internal_code"
    lot_match = lookup("l-2026-01")["matches"][0]
    assert lot_match["match_type"] == "lot" and lot_match["lot"]["lot_code"] == "L-2026-01"
    serial_match = lookup("SN-777")["matches"][0]
    assert serial_match["match_type"] == "serial"
    assert serial_match["serial"]["product_sku"] == "SER-P"
    assert lookup("NO-EXISTE")["matches"] == []
    assert_error(
        client.get(
            f"{API}/identifiers/lookup", query_string={"code": "\r\n"}, headers=admin_headers
        ),
        422,
    )


def test_lookup_isolation(client, admin_headers, auth_headers, demo_data):
    a = create_product(client, admin_headers, demo_data["andina"], sku="SAME")
    b = create_product(client, admin_headers, demo_data["plata"], sku="SAME")
    for product in (a, b):
        ok(
            add_identifier(
                client,
                admin_headers,
                product["id"],
                identifier_type="BARCODE",
                barcode_format="EAN_13",
                value=EAN_13,
            ),
            201,
        )
    andina, plata = auth_headers(ANDINA_USER), auth_headers(PLATA_USER)
    result = ok(client.get(f"{API}/identifiers/lookup?code={EAN_13}", headers=andina))
    assert {m["product"]["id"] for m in result["matches"]} == {a["id"]}
    result = ok(client.get(f"{API}/identifiers/lookup?code=SAME", headers=plata))
    assert {m["product"]["id"] for m in result["matches"]} == {b["id"]}
    both = ok(client.get(f"{API}/identifiers/lookup?code={EAN_13}", headers=admin_headers))
    assert len(both["matches"]) == 2
    only = ok(
        client.get(
            f"{API}/identifiers/lookup?code={EAN_13}&customer_id={demo_data['plata']}",
            headers=admin_headers,
        )
    )
    assert {m["product"]["id"] for m in only["matches"]} == {b["id"]}
    assert_error(
        client.get(
            f"{API}/identifiers/lookup?code=x&customer_id={demo_data['plata']}", headers=andina
        ),
        403,
        "customer_scope_violation",
    )
    # Identifiers of another customer cannot be modified (not even seen).
    identifier = ok(client.get(f"{API}/products/{b['id']}/identifiers", headers=admin_headers))[0]
    assert_error(
        client.patch(f"{API}/identifiers/{identifier['id']}", json={"notes": "x"}, headers=andina),
        403,
    )  # customer users lack identifiers.manage
