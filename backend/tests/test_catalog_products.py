"""Etapa 3 — products: CRUD, SKU per customer, measures, ownership, inactive products, A/B."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests.catalog_helpers import (
    API,
    EAN_13,
    add_identifier,
    create_category,
    create_lot,
    create_product,
    ok,
)
from tests.helpers import (
    ANDINA_USER,
    OPERATOR,
    PLATA_USER,
    SUPERVISOR,
    assert_error,
    mongo_events,
)

pytestmark = pytest.mark.usefixtures("demo_data")

PRODUCT_KEYS = {
    "id",
    "customer_id",
    "customer_name",
    "sku",
    "name",
    "description",
    "brand",
    "model",
    "category_id",
    "category_name",
    "category_path",
    "internal_code",
    "unit_of_measure",
    "weight_kg",
    "length_cm",
    "width_cm",
    "height_cm",
    "volume_m3",
    "tracking_type",
    "requires_expiration",
    "is_active",
    "identifiers_count",
    "lots_count",
    "serials_count",
    "created_at",
    "updated_at",
    "created_by",
    "updated_by",
}


def test_product_crud(client, admin_headers, demo_data):
    category = create_category(client, admin_headers, "Bebidas")
    product = create_product(
        client,
        admin_headers,
        demo_data["andina"],
        sku="AGU-500",
        name="Agua mineral 500 ml",
        description="Sin gas",
        brand="Andes",
        model="PET",
        category_id=category["id"],
        internal_code="INT-77",
        unit_of_measure="UNIT",
        weight_kg="0.52",
        length_cm="6.5",
        width_cm="6.5",
        height_cm="21",
        tracking_type="LOT",
        requires_expiration=True,
    )
    assert set(product) == PRODUCT_KEYS
    assert product["customer_name"] == "Distribuidora Andina S.A."
    assert product["category_path"] == "Bebidas"
    assert product["weight_kg"] == "0.520"
    assert product["volume_m3"] == "0.000887"  # 6.5 * 6.5 * 21 / 1e6 = 0.00088725
    assert product["created_by"]["full_name"] == "Admin TRACE"
    assert mongo_events("product.created")[0]["payload"]["sku"] == "AGU-500"

    listing = ok(client.get(f"{API}/products?q=agua", headers=admin_headers))
    assert [p["id"] for p in listing["items"]] == [product["id"]]
    assert (
        ok(client.get(f"{API}/products?tracking_type=SERIAL", headers=admin_headers))["total"] == 0
    )
    assert (
        ok(client.get(f"{API}/products?category_id={category['id']}", headers=admin_headers))[
            "total"
        ]
        == 1
    )

    updated = ok(
        client.patch(
            f"{API}/products/{product['id']}",
            json={"name": "Agua 500", "height_cm": 20, "brand": ""},
            headers=admin_headers,
        )
    )
    assert updated["name"] == "Agua 500" and updated["brand"] is None
    assert updated["volume_m3"] == "0.000845"  # recomputed
    assert mongo_events("product.updated")
    assert (
        client.delete(f"{API}/products/{product['id']}", headers=admin_headers).status_code == 405
    )


def test_sku_unique_per_customer(client, admin_headers, demo_data):
    create_product(client, admin_headers, demo_data["andina"], sku="ABC-1")
    response = client.post(
        f"{API}/products",
        json={
            "customer_id": str(demo_data["andina"]),
            "sku": "abc-1",
            "name": "Otro",
            "unit_of_measure": "BOX",
        },
        headers=admin_headers,
    )
    error = assert_error(response, 409, "sku_already_exists")
    assert "sku" in error["details"]["errors"]["json"]
    # Same SKU for another customer is allowed.
    create_product(client, admin_headers, demo_data["plata"], sku="ABC-1")
    # Invalid SKU characters.
    assert_error(
        client.post(
            f"{API}/products",
            json={
                "customer_id": str(demo_data["andina"]),
                "sku": "ABC 2",
                "name": "X",
                "unit_of_measure": "UNIT",
            },
            headers=admin_headers,
        ),
        422,
    )


def test_immutable_fields_and_validation(client, admin_headers, demo_data):
    product = create_product(client, admin_headers, demo_data["andina"])
    url = f"{API}/products/{product['id']}"
    for body in ({"sku": "NEW"}, {"customer_id": str(demo_data["plata"])}):
        assert_error(client.patch(url, json=body, headers=admin_headers), 422, "validation_error")
    assert_error(client.patch(url, json={"weight_kg": "-1"}, headers=admin_headers), 422)
    assert_error(client.patch(url, json={"weight_kg": "1.2345"}, headers=admin_headers), 422)
    assert_error(client.patch(url, json={"unit_of_measure": "XX"}, headers=admin_headers), 422)
    assert_error(client.patch(url, json={"requires_expiration": True}, headers=admin_headers), 422)
    error = assert_error(
        client.patch(
            url,
            json={"length_cm": 10, "width_cm": 10, "height_cm": 10, "volume_m3": "5"},
            headers=admin_headers,
        ),
        422,
    )
    assert "volume_m3" in error["details"]["errors"]["json"]
    # Manual volume without dimensions is accepted.
    assert (
        ok(client.patch(url, json={"volume_m3": "0.5"}, headers=admin_headers))["volume_m3"]
        == "0.500000"
    )
    # Internal users must say who owns the product.
    assert_error(
        client.post(
            f"{API}/products",
            json={"sku": "X", "name": "X", "unit_of_measure": "UNIT"},
            headers=admin_headers,
        ),
        422,
    )


def test_category_rules_for_products(client, admin_headers, demo_data):
    plata_cat = create_category(client, admin_headers, "Plata", customer_id=demo_data["plata"])
    assert_error(
        client.post(
            f"{API}/products",
            json={
                "customer_id": str(demo_data["andina"]),
                "sku": "X",
                "name": "X",
                "unit_of_measure": "UNIT",
                "category_id": plata_cat["id"],
            },
            headers=admin_headers,
        ),
        422,
        "category_scope_mismatch",
    )
    general = create_category(client, admin_headers, "General")
    ok(client.post(f"{API}/categories/{general['id']}/disable", headers=admin_headers))
    assert_error(
        client.post(
            f"{API}/products",
            json={
                "customer_id": str(demo_data["andina"]),
                "sku": "X",
                "name": "X",
                "unit_of_measure": "UNIT",
                "category_id": general["id"],
            },
            headers=admin_headers,
        ),
        409,
        "category_inactive",
    )


def test_inactive_product_blocks_new_operations(client, admin_headers, demo_data):
    product = create_product(client, admin_headers, demo_data["andina"], tracking_type="LOT")
    disabled = ok(client.post(f"{API}/products/{product['id']}/disable", headers=admin_headers))
    assert disabled["is_active"] is False
    assert_error(
        add_identifier(client, admin_headers, product["id"], identifier_type="QR"),
        409,
        "product_inactive",
    )
    assert_error(
        client.post(
            f"{API}/lots",
            json={"product_id": product["id"], "lot_code": "L1"},
            headers=admin_headers,
        ),
        409,
        "product_inactive",
    )
    ok(client.post(f"{API}/products/{product['id']}/enable", headers=admin_headers))
    create_lot(client, admin_headers, product["id"])
    assert mongo_events("product.disabled") and mongo_events("product.enabled")


def test_tracking_type_locked_after_lots(client, admin_headers, demo_data):
    product = create_product(client, admin_headers, demo_data["andina"], tracking_type="LOT")
    ok(
        client.patch(
            f"{API}/products/{product['id']}",
            json={"tracking_type": "SERIAL"},
            headers=admin_headers,
        )
    )
    ok(
        client.patch(
            f"{API}/products/{product['id']}", json={"tracking_type": "LOT"}, headers=admin_headers
        )
    )
    create_lot(client, admin_headers, product["id"])
    assert_error(
        client.patch(
            f"{API}/products/{product['id']}", json={"tracking_type": "NONE"}, headers=admin_headers
        ),
        409,
        "tracking_type_locked",
    )


def test_transfer_owner_controlled_procedure(app, client, admin_headers, auth_headers, demo_data):
    andina_cat = create_category(client, admin_headers, "Andina", customer_id=demo_data["andina"])
    product = create_product(
        client,
        admin_headers,
        demo_data["andina"],
        sku="TR-1",
        tracking_type="LOT",
        category_id=andina_cat["id"],
    )
    lot = create_lot(client, admin_headers, product["id"])
    identifier = ok(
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
    url = f"{API}/products/{product['id']}/transfer-owner"
    body = {"target_customer_id": str(demo_data["plata"]), "reason": "Cambio de titularidad"}

    # Requires the permission (SUPERVISOR lacks it) and a reason.
    assert_error(client.post(url, json=body, headers=auth_headers(SUPERVISOR)), 403)
    assert_error(client.post(url, json={**body, "reason": "corto"}, headers=admin_headers), 422)
    assert_error(
        client.post(
            url,
            json={**body, "target_customer_id": str(demo_data["andina"])},
            headers=admin_headers,
        ),
        409,
        "same_owner",
    )
    create_product(client, admin_headers, demo_data["plata"], sku="tr-1")
    assert_error(client.post(url, json=body, headers=admin_headers), 409, "sku_already_exists")
    with app.app_context():
        db.session.execute(
            sa.text("DELETE FROM products WHERE upper(sku) = 'TR-1' AND customer_id = :c"),
            {"c": str(demo_data["plata"])},
        )
        db.session.commit()
        db.session.remove()

    moved = ok(client.post(url, json=body, headers=admin_headers))
    assert moved["customer_id"] == str(demo_data["plata"])
    assert moved["category_id"] is None  # Andina-specific category cleared
    # Lots and identifiers followed the product (ON UPDATE CASCADE).
    assert ok(client.get(f"{API}/lots/{lot['id']}", headers=admin_headers))["customer_id"] == str(
        demo_data["plata"]
    )
    identifiers = ok(
        client.get(f"{API}/products/{product['id']}/identifiers", headers=admin_headers)
    )
    assert identifiers[0]["id"] == identifier["id"]
    assert identifiers[0]["customer_id"] == str(demo_data["plata"])
    # Andina no longer sees it; Plata does.
    assert_error(
        client.get(f"{API}/products/{product['id']}", headers=auth_headers(ANDINA_USER)), 404
    )
    ok(client.get(f"{API}/products/{product['id']}", headers=auth_headers(PLATA_USER)))
    events = mongo_events("product.owner_transferred")
    assert len(events) == 2 and events[0]["payload"]["reason"] == "Cambio de titularidad"


def test_database_blocks_uncontrolled_changes(app, client, admin_headers, demo_data):
    product = create_product(client, admin_headers, demo_data["andina"])
    with app.app_context():
        for sql, params, constraint in (
            (
                "UPDATE products SET customer_id = :c WHERE id = :id",
                {"c": str(demo_data["plata"]), "id": product["id"]},
                "trg_products_owner_locked",
            ),
            (
                "UPDATE products SET sku = 'OTRO' WHERE id = :id",
                {"id": product["id"]},
                "trg_products_sku_immutable",
            ),
            (
                "INSERT INTO product_identifiers "
                "(id, product_id, customer_id, identifier_type, value) "
                "VALUES (gen_random_uuid(), :id, :c, 'INTERNAL', 'X1')",
                {"id": product["id"], "c": str(demo_data["plata"])},
                "fk_product_identifiers_product_owner",
            ),
        ):
            with pytest.raises(IntegrityError) as info:
                db.session.execute(sa.text(sql), params)
            assert info.value.orig.diag.constraint_name == constraint
            db.session.rollback()
        with pytest.raises(IntegrityError):
            db.session.execute(
                sa.text("DELETE FROM customers WHERE id = :c"), {"c": str(demo_data["andina"])}
            )
        db.session.rollback()
        db.session.remove()


def test_products_isolation_a_b(client, admin_headers, auth_headers, demo_data):
    a = create_product(client, admin_headers, demo_data["andina"], sku="A-1")
    b = create_product(client, admin_headers, demo_data["plata"], sku="B-1")
    andina, plata = auth_headers(ANDINA_USER), auth_headers(PLATA_USER)

    assert [p["id"] for p in ok(client.get(f"{API}/products", headers=andina))["items"]] == [
        a["id"]
    ]
    assert [p["id"] for p in ok(client.get(f"{API}/products", headers=plata))["items"]] == [b["id"]]
    assert_error(client.get(f"{API}/products/{b['id']}", headers=andina), 404)
    assert_error(client.get(f"{API}/products/{b['id']}/identifiers", headers=andina), 404)
    assert_error(
        client.get(f"{API}/products?customer_id={demo_data['plata']}", headers=andina),
        403,
        "customer_scope_violation",
    )
    # Customer users cannot create or modify products.
    assert_error(
        client.post(
            f"{API}/products",
            json={"sku": "Z", "name": "Z", "unit_of_measure": "UNIT"},
            headers=andina,
        ),
        403,
    )
    assert_error(client.patch(f"{API}/products/{a['id']}", json={"name": "Z"}, headers=andina), 403)

    # The warehouse operator (scoped to Andina) manages Andina identifiers only.
    operator = auth_headers(OPERATOR)
    ok(add_identifier(client, operator, a["id"], identifier_type="QR"), 201)
    assert_error(add_identifier(client, operator, b["id"], identifier_type="QR"), 404)
    assert_error(client.post(f"{API}/products/{a['id']}/disable", headers=operator), 403)


def test_scoped_creator_and_external_creation(client, admin_headers, make_user, demo_data):
    _, scoped = make_user(
        "prod.andina@trace.local",
        ["products.read", "products.create"],
        role_scope=demo_data["andina"],
    )
    created = create_product(client, scoped, demo_data["andina"], sku="S-1")
    assert created["customer_id"] == str(demo_data["andina"])
    assert_error(
        client.post(
            f"{API}/products",
            json={
                "customer_id": str(demo_data["plata"]),
                "sku": "S-2",
                "name": "X",
                "unit_of_measure": "UNIT",
            },
            headers=scoped,
        ),
        403,
        "customer_scope_violation",
    )
    # An external user with products.create is forced to their own customer.
    _, external = make_user(
        "ext.creator@trace.local",
        ["products.read", "products.create"],
        customer_id=demo_data["plata"],
        role_scope=demo_data["plata"],
    )
    own = create_product(client, external, sku="E-1")
    assert own["customer_id"] == str(demo_data["plata"])
    assert_error(
        client.post(
            f"{API}/products",
            json={
                "customer_id": str(demo_data["andina"]),
                "sku": "E-2",
                "name": "X",
                "unit_of_measure": "UNIT",
            },
            headers=external,
        ),
        403,
        "customer_scope_violation",
    )
    # Inactive customers accept no new products.
    ok(client.post(f"{API}/customers/{demo_data['andina']}/disable", headers=admin_headers))
    assert_error(
        client.post(
            f"{API}/products",
            json={
                "customer_id": str(demo_data["andina"]),
                "sku": "S-3",
                "name": "X",
                "unit_of_measure": "UNIT",
            },
            headers=admin_headers,
        ),
        409,
        "customer_inactive",
    )
