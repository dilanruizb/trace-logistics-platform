"""Idempotent demo catalogue (Etapa 3): categories, products, internal identifiers, lots, serials.

Master data only: it never creates stock or inventory movements (that belongs to Etapa 4).
No commercial barcodes (EAN/UPC/GTIN) are invented: products get INTERNAL identifiers only.
Requires the demo customers (``seed_demo``) to exist. Rows are matched by natural keys and never
overwritten.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import sqlalchemy as sa

from app.extensions import db
from app.modules.categories.models import Category
from app.modules.customers.models import Customer
from app.modules.lots.models import Lot, Serial
from app.modules.products.models import Product, ProductIdentifier
from app.seeds.demo import ANDINA_TAX_ID, PLATA_TAX_ID

# (name, parent name, customer tax id or None for general)
CATEGORIES: tuple[tuple[str, str | None, str | None], ...] = (
    ("Alimentos y bebidas", None, None),
    ("Bebidas", "Alimentos y bebidas", None),
    ("Electrónica", None, None),
    ("Línea institucional Andina", "Bebidas", ANDINA_TAX_ID),
    ("Repuestos Plata", None, PLATA_TAX_ID),
)

PRODUCTS: tuple[dict[str, Any], ...] = (
    {
        "customer": ANDINA_TAX_ID,
        "sku": "AND-AGUA-500",
        "name": "Agua mineral 500 ml",
        "brand": "Andina",
        "category": "Línea institucional Andina",
        "unit_of_measure": "UNIT",
        "weight_kg": "0.520",
        "length_cm": "6.50",
        "width_cm": "6.50",
        "height_cm": "21.00",
        "tracking_type": "LOT",
        "requires_expiration": True,
        "internal_code": "AND-0001",
        "lots": (("L-2026-001", date(2026, 1, 10), date(2027, 1, 10)),),
    },
    {
        "customer": ANDINA_TAX_ID,
        "sku": "AND-JUGO-1L",
        "name": "Jugo de naranja 1 L",
        "brand": "Andina",
        "category": "Bebidas",
        "unit_of_measure": "UNIT",
        "tracking_type": "LOT",
        "requires_expiration": True,
        "internal_code": "AND-0002",
        "lots": (("L-2026-014", date(2026, 3, 2), date(2026, 9, 2)),),
    },
    {
        "customer": ANDINA_TAX_ID,
        "sku": "AND-CAJA-24",
        "name": "Caja de embalaje x24",
        "category": None,
        "unit_of_measure": "BOX",
        "tracking_type": "NONE",
    },
    {
        "customer": PLATA_TAX_ID,
        "sku": "PLA-ROUTER-AX",
        "name": "Router Wi-Fi AX3000",
        "brand": "Plata Net",
        "model": "AX3000",
        "category": "Electrónica",
        "unit_of_measure": "UNIT",
        "weight_kg": "0.850",
        "tracking_type": "SERIAL",
        "serials": ("PN-AX3000-0001", "PN-AX3000-0002"),
    },
    {
        "customer": PLATA_TAX_ID,
        "sku": "PLA-FILTRO-01",
        "name": "Filtro de aceite",
        "category": "Repuestos Plata",
        "unit_of_measure": "UNIT",
        "tracking_type": "NONE",
    },
)


def seed_catalog_demo() -> dict[str, int]:
    created = {"categories": 0, "products": 0, "identifiers": 0, "lots": 0, "serials": 0}
    session = db.session
    try:
        customers = {
            c.tax_identifier: c
            for c in session.scalars(
                sa.select(Customer).where(
                    Customer.tax_identifier.in_([ANDINA_TAX_ID, PLATA_TAX_ID])
                )
            )
        }
        if len(customers) != 2:
            raise RuntimeError("Faltan los clientes de demo: ejecute primero el seed de usuarios.")

        categories: dict[str, Category] = {}
        for name, parent_name, tax_id in CATEGORIES:
            customer_id = customers[tax_id].id if tax_id else None
            parent = categories[parent_name] if parent_name else None
            category = session.scalar(
                sa.select(Category).where(
                    Category.name == name,
                    Category.customer_id.is_not_distinct_from(customer_id),
                    Category.parent_id.is_not_distinct_from(parent.id if parent else None),
                )
            )
            if category is None:
                category = Category(
                    name=name, customer_id=customer_id, parent_id=parent.id if parent else None
                )
                session.add(category)
                session.flush()
                created["categories"] += 1
            categories[name] = category

        for spec in PRODUCTS:
            customer = customers[spec["customer"]]
            product = session.scalar(
                sa.select(Product).where(
                    Product.customer_id == customer.id, Product.sku == spec["sku"]
                )
            )
            if product is None:
                fields = {
                    k: v
                    for k, v in spec.items()
                    if k not in {"customer", "category", "lots", "serials"}
                }
                product = Product(
                    customer_id=customer.id,
                    category_id=categories[spec["category"]].id if spec.get("category") else None,
                    **fields,
                )
                dims = [spec.get(d) for d in ("length_cm", "width_cm", "height_cm")]
                if all(dims):
                    product.volume_m3 = (
                        Decimal(dims[0]) * Decimal(dims[1]) * Decimal(dims[2]) / Decimal(1_000_000)
                    ).quantize(Decimal("0.000001"))
                session.add(product)
                session.flush()
                created["products"] += 1
            if spec.get("internal_code"):
                value = f"INT-{spec['sku']}"
                exists = session.scalar(
                    sa.select(ProductIdentifier.id).where(
                        ProductIdentifier.customer_id == customer.id,
                        ProductIdentifier.value == value,
                    )
                )
                if exists is None:
                    session.add(
                        ProductIdentifier(
                            product_id=product.id,
                            customer_id=customer.id,
                            identifier_type="INTERNAL",
                            value=value,
                            is_primary=True,
                        )
                    )
                    created["identifiers"] += 1
            for code, manufactured_on, expires_on in spec.get("lots", ()):
                if (
                    session.scalar(
                        sa.select(Lot.id).where(Lot.product_id == product.id, Lot.lot_code == code)
                    )
                    is None
                ):
                    session.add(
                        Lot(
                            product_id=product.id,
                            customer_id=customer.id,
                            lot_code=code,
                            manufactured_on=manufactured_on,
                            expires_on=expires_on,
                        )
                    )
                    created["lots"] += 1
            for number in spec.get("serials", ()):
                if (
                    session.scalar(
                        sa.select(Serial.id).where(
                            Serial.product_id == product.id, Serial.serial_number == number
                        )
                    )
                    is None
                ):
                    session.add(
                        Serial(product_id=product.id, customer_id=customer.id, serial_number=number)
                    )
                    created["serials"] += 1
        session.commit()
    except Exception:
        session.rollback()
        raise
    return created
