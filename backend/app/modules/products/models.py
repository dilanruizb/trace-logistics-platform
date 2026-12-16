"""Products and their identifiers (barcodes, internal codes, QR).

Every product belongs to exactly one customer (no "general" products): the SKU is unique per
customer, case-insensitive. Children (identifiers, lots, serials) carry ``customer_id`` and
reference ``(product_id, customer_id)`` with ``ON UPDATE CASCADE``, so the owner of a product and
of everything attached to it can never diverge (a controlled ownership transfer cascades).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models_base import AuditUserMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.extensions import db

UNITS_OF_MEASURE = ("UNIT", "BOX", "PACK", "PALLET", "KG", "G", "L", "ML", "M", "M2", "M3")
TRACKING_TYPES = ("NONE", "LOT", "SERIAL")
IDENTIFIER_TYPES = ("BARCODE", "INTERNAL", "QR")
BARCODE_FORMATS = ("EAN_13", "EAN_8", "UPC_A", "GTIN_14", "CODE_128", "CODE_39", "OTHER")

SKU_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._/-]*$"
IDENTIFIER_VALUE_PATTERN = r"^[!-~]+$"  # printable ASCII, no spaces


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Product(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    __tablename__ = "products"
    __table_args__ = (
        sa.UniqueConstraint("id", "customer_id", name="uq_products_id_customer_id"),
        sa.Index("uq_products_customer_sku", "customer_id", sa.text("upper(sku)"), unique=True),
        sa.Index(
            "uq_products_customer_internal_code",
            "customer_id",
            sa.text("upper(internal_code)"),
            unique=True,
            postgresql_where=sa.text("internal_code IS NOT NULL"),
        ),
        sa.CheckConstraint(f"sku ~ '{SKU_PATTERN}'", name="sku_format"),
        sa.CheckConstraint("length(trim(name)) > 0", name="name_not_blank"),
        sa.CheckConstraint(
            "internal_code IS NULL OR length(trim(internal_code)) > 0",
            name="internal_code_not_blank",
        ),
        sa.CheckConstraint(_in("unit_of_measure", UNITS_OF_MEASURE), name="unit_of_measure_valid"),
        sa.CheckConstraint(_in("tracking_type", TRACKING_TYPES), name="tracking_type_valid"),
        sa.CheckConstraint(
            "NOT requires_expiration OR tracking_type = 'LOT'", name="expiration_requires_lot"
        ),
        sa.CheckConstraint("weight_kg IS NULL OR weight_kg > 0", name="weight_positive"),
        sa.CheckConstraint("length_cm IS NULL OR length_cm > 0", name="length_positive"),
        sa.CheckConstraint("width_cm IS NULL OR width_cm > 0", name="width_positive"),
        sa.CheckConstraint("height_cm IS NULL OR height_cm > 0", name="height_positive"),
        sa.CheckConstraint("volume_m3 IS NULL OR volume_m3 > 0", name="volume_positive"),
        sa.CheckConstraint(
            "length_cm IS NULL OR width_cm IS NULL OR height_cm IS NULL "
            "OR volume_m3 = round(length_cm * width_cm * height_cm / 1000000.0, 6)",
            name="volume_matches_dimensions",
        ),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    sku: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    name: Mapped[str] = mapped_column(sa.String(200), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(sa.String(2000), nullable=True)
    brand: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    model: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid,
        sa.ForeignKey("product_categories.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    internal_code: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    unit_of_measure: Mapped[str] = mapped_column(sa.String(10), nullable=False)
    weight_kg: Mapped[Decimal | None] = mapped_column(sa.Numeric(12, 3), nullable=True)
    length_cm: Mapped[Decimal | None] = mapped_column(sa.Numeric(10, 2), nullable=True)
    width_cm: Mapped[Decimal | None] = mapped_column(sa.Numeric(10, 2), nullable=True)
    height_cm: Mapped[Decimal | None] = mapped_column(sa.Numeric(10, 2), nullable=True)
    volume_m3: Mapped[Decimal | None] = mapped_column(sa.Numeric(14, 6), nullable=True)
    tracking_type: Mapped[str] = mapped_column(
        sa.String(10), nullable=False, default="NONE", server_default="NONE"
    )
    requires_expiration: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.text("false")
    )
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )

    customer = relationship("Customer", lazy="selectin")
    category = relationship("Category", lazy="selectin")


class ProductIdentifier(UUIDPrimaryKeyMixin, TimestampMixin, AuditUserMixin, db.Model):
    """Barcode / internal code / QR of a product. Values are unique per customer."""

    __tablename__ = "product_identifiers"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_product_identifiers_product_owner",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        sa.UniqueConstraint("customer_id", "value", name="uq_product_identifiers_customer_value"),
        sa.Index(
            "uq_product_identifiers_primary",
            "product_id",
            unique=True,
            postgresql_where=sa.text("is_primary"),
        ),
        sa.CheckConstraint(_in("identifier_type", IDENTIFIER_TYPES), name="type_valid"),
        sa.CheckConstraint(
            "(identifier_type = 'BARCODE' AND barcode_format IS NOT NULL AND "
            + _in("barcode_format", BARCODE_FORMATS)
            + ") OR (identifier_type <> 'BARCODE' AND barcode_format IS NULL)",
            name="barcode_format_valid",
        ),
        sa.CheckConstraint(f"value ~ '{IDENTIFIER_VALUE_PATTERN}'", name="value_format"),
        sa.CheckConstraint("NOT is_primary OR is_active", name="primary_must_be_active"),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    identifier_type: Mapped[str] = mapped_column(sa.String(10), nullable=False)
    barcode_format: Mapped[str | None] = mapped_column(sa.String(10), nullable=True)
    value: Mapped[str] = mapped_column(sa.String(64), nullable=False, index=True)
    is_primary: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=False, server_default=sa.text("false")
    )
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, default=True, server_default=sa.text("true")
    )
    notes: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)

    product = relationship(
        "Product",
        foreign_keys=[product_id],
        lazy="selectin",
        viewonly=True,
        primaryjoin="ProductIdentifier.product_id == Product.id",
    )
