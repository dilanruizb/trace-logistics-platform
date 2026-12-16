"""catalog: customers extension, contacts, categories, products, identifiers, lots, serials

Etapa 3. Besides the tables, this revision installs the triggers that enforce the catalogue rules
inside PostgreSQL (category hierarchy without cycles and within scope, product ownership changes only
through the controlled transfer procedure, immutable SKU, tracking type locked once lots/serials
exist, no new identifiers/lots/serials for inactive products) and the new permissions.

Revision ID: 298de03d897b
Revises: 5ab9847c197f
Create Date: 2026-12-16 08:19:25.321239

"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "298de03d897b"
down_revision = "5ab9847c197f"
branch_labels = None
depends_on = None

MAX_CATEGORY_DEPTH = 6

NEW_PERMISSIONS = [
    ("products.create", "Crear productos"),
    ("products.update", "Modificar productos"),
    ("products.disable", "Desactivar y reactivar productos"),
    ("products.transfer_owner", "Transferir productos a otro cliente (procedimiento controlado)"),
    ("categories.manage", "Crear, modificar y desactivar categorías"),
    (
        "identifiers.manage",
        "Administrar identificadores de productos (códigos de barras, internos, QR)",
    ),
    ("lots.manage", "Administrar lotes y números de serie"),
]
ALL_NEW = [code for code, _ in NEW_PERMISSIONS]
ROLE_GRANTS = {
    "SUPER_ADMIN": ALL_NEW,
    "LOGISTICS_ADMIN": ALL_NEW,
    "SUPERVISOR": [c for c in ALL_NEW if c != "products.transfer_owner"],
    "RECEIVING_OPERATOR": ["identifiers.manage", "lots.manage"],
    "WAREHOUSE_OPERATOR": ["identifiers.manage"],
}


def _raise(constraint: str, message: str) -> str:
    return (
        f"RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = '{constraint}', "
        f"MESSAGE = '{message}'"
    )


CATEGORY_HIERARCHY_FUNCTION = f"""
CREATE FUNCTION product_categories_hierarchy_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    parent_customer uuid;
    parent_depth integer := 0;
    subtree_height integer := 1;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.customer_id IS DISTINCT FROM OLD.customer_id THEN
        {_raise("trg_product_categories_scope_immutable", "the scope of a category cannot change")};
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.parent_id IS NOT DISTINCT FROM OLD.parent_id THEN
        RETURN NEW;
    END IF;
    -- Serialize hierarchy changes so two concurrent moves cannot build a cycle together.
    PERFORM pg_advisory_xact_lock(hashtext('product_categories_hierarchy'));
    IF NEW.parent_id IS NOT NULL THEN
        SELECT customer_id INTO parent_customer FROM product_categories WHERE id = NEW.parent_id;
        IF parent_customer IS NOT NULL AND parent_customer IS DISTINCT FROM NEW.customer_id THEN
            {_raise("trg_product_categories_scope", "parent category belongs to another scope")};
        END IF;
        WITH RECURSIVE ancestors AS (
            SELECT id, parent_id, 1 AS lvl FROM product_categories WHERE id = NEW.parent_id
            UNION ALL
            SELECT c.id, c.parent_id, a.lvl + 1
            FROM product_categories c JOIN ancestors a ON c.id = a.parent_id
            WHERE a.lvl < 100
        )
        SELECT CASE WHEN bool_or(id = NEW.id) THEN -1 ELSE max(lvl) END
        INTO parent_depth FROM ancestors;
        IF parent_depth = -1 THEN
            {_raise("trg_product_categories_cycle", "category hierarchy cycle")};
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        WITH RECURSIVE subtree AS (
            SELECT id, 1 AS lvl FROM product_categories WHERE id = NEW.id
            UNION ALL
            SELECT c.id, s.lvl + 1 FROM product_categories c JOIN subtree s ON c.parent_id = s.id
            WHERE s.lvl < 100
        )
        SELECT max(lvl) INTO subtree_height FROM subtree;
    END IF;
    IF parent_depth + subtree_height > {MAX_CATEGORY_DEPTH} THEN
        {_raise("trg_product_categories_depth", "category hierarchy too deep")};
    END IF;
    RETURN NEW;
END;
$$
"""

PRODUCTS_FUNCTION = f"""
CREATE FUNCTION products_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    category_customer uuid;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.sku IS DISTINCT FROM OLD.sku THEN
            {_raise("trg_products_sku_immutable", "the SKU of a product cannot change")};
        END IF;
        IF NEW.customer_id IS DISTINCT FROM OLD.customer_id
           AND coalesce(current_setting('trace.allow_owner_transfer', true), '') <> 'on' THEN
            {_raise("trg_products_owner_locked", "product ownership only changes through a transfer")};
        END IF;
        IF NEW.tracking_type IS DISTINCT FROM OLD.tracking_type AND (
            EXISTS (SELECT 1 FROM product_lots WHERE product_id = NEW.id)
            OR EXISTS (SELECT 1 FROM product_serials WHERE product_id = NEW.id)
        ) THEN
            {_raise("trg_products_tracking_locked", "tracking type locked: lots or serials exist")};
        END IF;
    END IF;
    IF NEW.category_id IS NOT NULL THEN
        SELECT customer_id INTO category_customer FROM product_categories WHERE id = NEW.category_id;
        IF category_customer IS NOT NULL AND category_customer IS DISTINCT FROM NEW.customer_id THEN
            {_raise("trg_products_category_scope", "category belongs to another customer")};
        END IF;
    END IF;
    RETURN NEW;
END;
$$
"""

CHILDREN_FUNCTION = f"""
CREATE FUNCTION catalog_product_children_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    product_active boolean;
    product_tracking text;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.product_id IS DISTINCT FROM OLD.product_id THEN
            {_raise("trg_catalog_product_immutable", "the product of a record cannot change")};
        END IF;
        RETURN NEW;
    END IF;
    SELECT is_active, tracking_type INTO product_active, product_tracking
    FROM products WHERE id = NEW.product_id FOR SHARE;
    IF NOT product_active THEN
        {_raise("trg_catalog_product_inactive", "inactive products accept no new records")};
    END IF;
    IF TG_TABLE_NAME = 'product_lots' AND product_tracking <> 'LOT' THEN
        {_raise("trg_product_lots_tracking", "product is not lot tracked")};
    END IF;
    IF TG_TABLE_NAME = 'product_serials' AND product_tracking <> 'SERIAL' THEN
        {_raise("trg_product_serials_tracking", "product is not serial tracked")};
    END IF;
    RETURN NEW;
END;
$$
"""

TRIGGERS = [
    (
        "trg_product_categories_hierarchy",
        "product_categories",
        "BEFORE INSERT OR UPDATE OF parent_id, customer_id",
        "product_categories_hierarchy_check",
    ),
    ("trg_products_integrity", "products", "BEFORE INSERT OR UPDATE", "products_integrity_check"),
    (
        "trg_product_identifiers_product",
        "product_identifiers",
        "BEFORE INSERT OR UPDATE OF product_id",
        "catalog_product_children_check",
    ),
    (
        "trg_product_lots_product",
        "product_lots",
        "BEFORE INSERT OR UPDATE OF product_id",
        "catalog_product_children_check",
    ),
    (
        "trg_product_serials_product",
        "product_serials",
        "BEFORE INSERT OR UPDATE OF product_id",
        "catalog_product_children_check",
    ),
]
FUNCTIONS = [
    "product_categories_hierarchy_check",
    "products_integrity_check",
    "catalog_product_children_check",
]


def upgrade():
    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table(
        "customer_contacts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("full_name", sa.String(length=200), nullable=False),
        sa.Column("position", sa.String(length=120), nullable=True),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("phone", sa.String(length=40), nullable=True),
        sa.Column("is_primary", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "NOT is_primary OR is_active", name=op.f("ck_customer_contacts_primary_must_be_active")
        ),
        sa.CheckConstraint(
            "length(trim(full_name)) > 0", name=op.f("ck_customer_contacts_full_name_not_blank")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_customer_contacts_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_customer_contacts_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_customer_contacts_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customer_contacts")),
    )
    with op.batch_alter_table("customer_contacts", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_customer_contacts_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            "uq_customer_contacts_primary",
            ["customer_id"],
            unique=True,
            postgresql_where=sa.text("is_primary"),
        )

    op.create_table(
        "product_categories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "length(trim(name)) > 0", name=op.f("ck_product_categories_name_not_blank")
        ),
        sa.CheckConstraint(
            "parent_id IS NULL OR parent_id <> id",
            name=op.f("ck_product_categories_not_own_parent"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_product_categories_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_product_categories_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["product_categories.id"],
            name=op.f("fk_product_categories_parent_id_product_categories"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_product_categories_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_product_categories")),
    )
    with op.batch_alter_table("product_categories", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_product_categories_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_product_categories_parent_id"), ["parent_id"], unique=False
        )
        batch_op.create_index(
            "uq_product_categories_scope_parent_name",
            ["customer_id", "parent_id", sa.literal_column("lower(name)")],
            unique=True,
            postgresql_nulls_not_distinct=True,
        )

    op.create_table(
        "products",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=True),
        sa.Column("brand", sa.String(length=120), nullable=True),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("category_id", sa.Uuid(), nullable=True),
        sa.Column("internal_code", sa.String(length=64), nullable=True),
        sa.Column("unit_of_measure", sa.String(length=10), nullable=False),
        sa.Column("weight_kg", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("length_cm", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("width_cm", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("height_cm", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("volume_m3", sa.Numeric(precision=14, scale=6), nullable=True),
        sa.Column("tracking_type", sa.String(length=10), server_default="NONE", nullable=False),
        sa.Column(
            "requires_expiration", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "NOT requires_expiration OR tracking_type = 'LOT'",
            name=op.f("ck_products_expiration_requires_lot"),
        ),
        sa.CheckConstraint(
            "sku ~ '^[A-Za-z0-9][A-Za-z0-9._/-]*$'", name=op.f("ck_products_sku_format")
        ),
        sa.CheckConstraint(
            "tracking_type IN ('NONE', 'LOT', 'SERIAL')",
            name=op.f("ck_products_tracking_type_valid"),
        ),
        sa.CheckConstraint(
            "unit_of_measure IN ('UNIT', 'BOX', 'PACK', 'PALLET', 'KG', 'G', 'L', 'ML', 'M', 'M2', 'M3')",
            name=op.f("ck_products_unit_of_measure_valid"),
        ),
        sa.CheckConstraint(
            "height_cm IS NULL OR height_cm > 0", name=op.f("ck_products_height_positive")
        ),
        sa.CheckConstraint(
            "internal_code IS NULL OR length(trim(internal_code)) > 0",
            name=op.f("ck_products_internal_code_not_blank"),
        ),
        sa.CheckConstraint("length(trim(name)) > 0", name=op.f("ck_products_name_not_blank")),
        sa.CheckConstraint(
            "length_cm IS NULL OR length_cm > 0", name=op.f("ck_products_length_positive")
        ),
        sa.CheckConstraint(
            "length_cm IS NULL OR width_cm IS NULL OR height_cm IS NULL OR volume_m3 = round(length_cm * width_cm * height_cm / 1000000.0, 6)",
            name=op.f("ck_products_volume_matches_dimensions"),
        ),
        sa.CheckConstraint(
            "volume_m3 IS NULL OR volume_m3 > 0", name=op.f("ck_products_volume_positive")
        ),
        sa.CheckConstraint(
            "weight_kg IS NULL OR weight_kg > 0", name=op.f("ck_products_weight_positive")
        ),
        sa.CheckConstraint(
            "width_cm IS NULL OR width_cm > 0", name=op.f("ck_products_width_positive")
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["product_categories.id"],
            name=op.f("fk_products_category_id_product_categories"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_products_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_products_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_products_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_products")),
        sa.UniqueConstraint("id", "customer_id", name="uq_products_id_customer_id"),
    )
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_products_category_id"), ["category_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_products_customer_id"), ["customer_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_products_name"), ["name"], unique=False)
        batch_op.create_index(
            "uq_products_customer_internal_code",
            ["customer_id", sa.literal_column("upper(internal_code)")],
            unique=True,
            postgresql_where=sa.text("internal_code IS NOT NULL"),
        )
        batch_op.create_index(
            "uq_products_customer_sku",
            ["customer_id", sa.literal_column("upper(sku)")],
            unique=True,
        )

    op.create_table(
        "product_identifiers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("identifier_type", sa.String(length=10), nullable=False),
        sa.Column("barcode_format", sa.String(length=10), nullable=True),
        sa.Column("value", sa.String(length=64), nullable=False),
        sa.Column("is_primary", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "(identifier_type = 'BARCODE' AND barcode_format IS NOT NULL AND barcode_format IN ('EAN_13', 'EAN_8', 'UPC_A', 'GTIN_14', 'CODE_128', 'CODE_39', 'OTHER')) OR (identifier_type <> 'BARCODE' AND barcode_format IS NULL)",
            name=op.f("ck_product_identifiers_barcode_format_valid"),
        ),
        sa.CheckConstraint(
            "identifier_type IN ('BARCODE', 'INTERNAL', 'QR')",
            name=op.f("ck_product_identifiers_type_valid"),
        ),
        sa.CheckConstraint("value ~ '^[!-~]+$'", name=op.f("ck_product_identifiers_value_format")),
        sa.CheckConstraint(
            "NOT is_primary OR is_active",
            name=op.f("ck_product_identifiers_primary_must_be_active"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_product_identifiers_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_product_identifiers_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_product_identifiers_product_owner",
            onupdate="CASCADE",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_product_identifiers_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_product_identifiers")),
        sa.UniqueConstraint("customer_id", "value", name="uq_product_identifiers_customer_value"),
    )
    with op.batch_alter_table("product_identifiers", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_product_identifiers_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_product_identifiers_product_id"), ["product_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_product_identifiers_value"), ["value"], unique=False)
        batch_op.create_index(
            "uq_product_identifiers_primary",
            ["product_id"],
            unique=True,
            postgresql_where=sa.text("is_primary"),
        )

    op.create_table(
        "product_lots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("lot_code", sa.String(length=64), nullable=False),
        sa.Column("manufactured_on", sa.Date(), nullable=True),
        sa.Column("expires_on", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=12), server_default="ACTIVE", nullable=False),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint("lot_code ~ '^[!-~]+$'", name=op.f("ck_product_lots_lot_code_format")),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'QUARANTINE', 'BLOCKED', 'INACTIVE')",
            name=op.f("ck_product_lots_status_valid"),
        ),
        sa.CheckConstraint(
            "manufactured_on IS NULL OR expires_on IS NULL OR expires_on >= manufactured_on",
            name=op.f("ck_product_lots_expires_after_manufactured"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_product_lots_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_product_lots_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_product_lots_product_owner",
            onupdate="CASCADE",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_product_lots_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_product_lots")),
    )
    with op.batch_alter_table("product_lots", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_product_lots_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_product_lots_expires_on"), ["expires_on"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_product_lots_product_id"), ["product_id"], unique=False
        )
        batch_op.create_index(
            "uq_product_lots_product_code",
            ["product_id", sa.literal_column("upper(lot_code)")],
            unique=True,
        )

    op.create_table(
        "product_serials",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("serial_number", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=12), server_default="ACTIVE", nullable=False),
        sa.Column(
            "registered_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "serial_number ~ '^[!-~]+$'", name=op.f("ck_product_serials_serial_number_format")
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'BLOCKED', 'INACTIVE')",
            name=op.f("ck_product_serials_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_product_serials_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_product_serials_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_product_serials_product_owner",
            onupdate="CASCADE",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_product_serials_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_product_serials")),
    )
    with op.batch_alter_table("product_serials", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_product_serials_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_product_serials_product_id"), ["product_id"], unique=False
        )
        batch_op.create_index(
            "uq_product_serials_product_number",
            ["product_id", sa.literal_column("upper(serial_number)")],
            unique=True,
        )

    with op.batch_alter_table("customers", schema=None) as batch_op:
        batch_op.add_column(sa.Column("trade_name", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("city", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("province", sa.String(length=120), nullable=True))
        batch_op.add_column(
            sa.Column("country_code", sa.String(length=2), server_default="AR", nullable=False)
        )
        batch_op.add_column(sa.Column("notes", sa.String(length=1000), nullable=True))
        batch_op.add_column(sa.Column("created_by_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("updated_by_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            batch_op.f("fk_customers_updated_by_id_users"),
            "users",
            ["updated_by_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_foreign_key(
            batch_op.f("fk_customers_created_by_id_users"),
            "users",
            ["created_by_id"],
            ["id"],
            ondelete="SET NULL",
        )

        batch_op.create_check_constraint(
            batch_op.f("ck_customers_country_code_format"), "country_code ~ '^[A-Z]{2}$'"
        )

    op.execute(CATEGORY_HIERARCHY_FUNCTION)
    op.execute(PRODUCTS_FUNCTION)
    op.execute(CHILDREN_FUNCTION)
    for name, table, timing, function in TRIGGERS:
        op.execute(
            f"CREATE TRIGGER {name} {timing} ON {table} FOR EACH ROW EXECUTE FUNCTION {function}()"
        )

    # --- Reference data: new permissions and their system-role grants --------------------------
    permissions = sa.table(
        "permissions", sa.column("code", sa.String), sa.column("description", sa.String)
    )
    op.bulk_insert(permissions, [{"code": c, "description": d} for c, d in NEW_PERMISSIONS])
    grant = sa.text(
        "INSERT INTO role_permissions (role_id, permission_id) "
        "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = ANY(:codes) "
        "WHERE r.name = :role_name ON CONFLICT DO NOTHING"
    ).bindparams(sa.bindparam("codes", type_=sa.ARRAY(sa.String())))
    bind = op.get_bind()
    for role_name, codes in ROLE_GRANTS.items():
        bind.execute(grant, {"role_name": role_name, "codes": codes})

    # ### end Alembic commands ###


def downgrade():
    # role_permissions rows go away with ON DELETE CASCADE.
    op.get_bind().execute(
        sa.text("DELETE FROM permissions WHERE code = ANY(:codes)").bindparams(
            sa.bindparam("codes", type_=sa.ARRAY(sa.String()))
        ),
        {"codes": ALL_NEW},
    )
    for name, table, _, _ in TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {name} ON {table}")
    for function in FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {function}()")
    # ### commands auto generated by Alembic - please adjust! ###
    with op.batch_alter_table("customers", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("ck_customers_country_code_format"), type_="check")
        batch_op.drop_constraint(batch_op.f("fk_customers_created_by_id_users"), type_="foreignkey")
        batch_op.drop_constraint(batch_op.f("fk_customers_updated_by_id_users"), type_="foreignkey")
        batch_op.drop_column("updated_by_id")
        batch_op.drop_column("created_by_id")
        batch_op.drop_column("notes")
        batch_op.drop_column("country_code")
        batch_op.drop_column("province")
        batch_op.drop_column("city")
        batch_op.drop_column("trade_name")

    with op.batch_alter_table("product_serials", schema=None) as batch_op:
        batch_op.drop_index("uq_product_serials_product_number")
        batch_op.drop_index(batch_op.f("ix_product_serials_product_id"))
        batch_op.drop_index(batch_op.f("ix_product_serials_customer_id"))

    op.drop_table("product_serials")
    with op.batch_alter_table("product_lots", schema=None) as batch_op:
        batch_op.drop_index("uq_product_lots_product_code")
        batch_op.drop_index(batch_op.f("ix_product_lots_product_id"))
        batch_op.drop_index(batch_op.f("ix_product_lots_expires_on"))
        batch_op.drop_index(batch_op.f("ix_product_lots_customer_id"))

    op.drop_table("product_lots")
    with op.batch_alter_table("product_identifiers", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_product_identifiers_primary", postgresql_where=sa.text("is_primary")
        )
        batch_op.drop_index(batch_op.f("ix_product_identifiers_value"))
        batch_op.drop_index(batch_op.f("ix_product_identifiers_product_id"))
        batch_op.drop_index(batch_op.f("ix_product_identifiers_customer_id"))

    op.drop_table("product_identifiers")
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.drop_index("uq_products_customer_sku")
        batch_op.drop_index(
            "uq_products_customer_internal_code",
            postgresql_where=sa.text("internal_code IS NOT NULL"),
        )
        batch_op.drop_index(batch_op.f("ix_products_name"))
        batch_op.drop_index(batch_op.f("ix_products_customer_id"))
        batch_op.drop_index(batch_op.f("ix_products_category_id"))

    op.drop_table("products")
    with op.batch_alter_table("product_categories", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_product_categories_scope_parent_name", postgresql_nulls_not_distinct=True
        )
        batch_op.drop_index(batch_op.f("ix_product_categories_parent_id"))
        batch_op.drop_index(batch_op.f("ix_product_categories_customer_id"))

    op.drop_table("product_categories")
    with op.batch_alter_table("customer_contacts", schema=None) as batch_op:
        batch_op.drop_index("uq_customer_contacts_primary", postgresql_where=sa.text("is_primary"))
        batch_op.drop_index(batch_op.f("ix_customer_contacts_customer_id"))

    op.drop_table("customer_contacts")
    # ### end Alembic commands ###
