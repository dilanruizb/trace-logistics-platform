"""warehouses, locations, receipts, discrepancies, inventory balances/movements/transfers/reservations

Etapa 4. Besides the tables, this revision installs:

- ``trace_format_number(prefix, n)`` and one sequence per document type (owned by the ``number``
  column, so ``TRUNCATE ... RESTART IDENTITY`` restarts them): ``REC-``, ``RCP-``, ``DIF-``,
  ``MOV-``, ``TRF-``, ``RES-`` followed by at least six digits.
- Triggers: warehouse code immutable; location hierarchy, ``full_code`` derivation and immutable
  structure; append-only ``inventory_movements``; tracking type (lot / serial) coherent with the
  product on balances, movements, transfer lines and receipt lines; balances only on storable
  locations.
- ``products_integrity_check`` now also locks the tracking type once the product has receipts,
  stock, movements or reservations.
- ``UNIQUE (id, product_id)`` on lots and serials (targets of composite FKs).
- ``receipts.idempotency_key`` + ``request_hash`` with ``UNIQUE (customer_id, idempotency_key)``.
- New permissions (including ``lots.release``) and their system-role grants.

Every trigger error is ``check_violation`` (SQLSTATE 23514) with ``CONSTRAINT = 'trg_...'``.

Revision ID: c33d2ddfd479
Revises: 298de03d897b
Create Date: 2026-12-16 12:51:50.675409

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "c33d2ddfd479"
down_revision = "298de03d897b"
branch_labels = None
depends_on = None

NEW_PERMISSIONS = [
    ("warehouses.read", "Consultar depósitos y ubicaciones"),
    ("warehouses.manage", "Crear y modificar depósitos y ubicaciones"),
    ("receipts.read", "Consultar órdenes de recepción, recepciones y discrepancias"),
    ("discrepancies.resolve", "Resolver discrepancias de recepción"),
    ("inventory.adjust", "Registrar ajustes de inventario"),
    ("inventory.reserve", "Crear, liberar y consumir reservas"),
    ("lots.release", "Reactivar lotes y series bloqueados o en cuarentena"),
]
ALL_NEW = [code for code, _ in NEW_PERMISSIONS]
ROLE_GRANTS = {
    "SUPER_ADMIN": ALL_NEW,
    "LOGISTICS_ADMIN": ALL_NEW,
    "SUPERVISOR": ALL_NEW,
    "RECEIVING_OPERATOR": ["warehouses.read", "receipts.read"],
    "WAREHOUSE_OPERATOR": ["warehouses.read", "receipts.read"],
    "PICKER": ["warehouses.read"],
    "DISPATCH_OPERATOR": ["warehouses.read"],
    "AUDITOR": ["warehouses.read", "receipts.read"],
    "CUSTOMER_USER": ["receipts.read"],
}

# (sequence, owning table) — the column is always ``number``.
SEQUENCES = [
    ("receipt_order_number_seq", "receipt_orders"),
    ("receipt_number_seq", "receipts"),
    ("discrepancy_number_seq", "receipt_discrepancies"),
    ("inventory_movement_number_seq", "inventory_movements"),
    ("inventory_transfer_number_seq", "inventory_transfers"),
    ("inventory_reservation_number_seq", "inventory_reservations"),
]

FORMAT_NUMBER_FUNCTION = """
CREATE FUNCTION trace_format_number(prefix text, n bigint) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT prefix || CASE WHEN n < 1000000 THEN lpad(n::text, 6, '0') ELSE n::text END
$$
"""


def _raise(constraint: str, message: str) -> str:
    return (
        f"RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = '{constraint}', "
        f"MESSAGE = '{message}'"
    )


WAREHOUSES_FUNCTION = f"""
CREATE FUNCTION warehouses_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.code IS DISTINCT FROM OLD.code THEN
        {_raise("trg_warehouses_code_immutable", "the code of a warehouse cannot change")};
    END IF;
    RETURN NEW;
END;
$$
"""

LOCATION_RANK = (
    "CASE {col} WHEN 'ZONE' THEN 1 WHEN 'AISLE' THEN 2 WHEN 'SHELF' THEN 3 WHEN 'RACK' THEN 3 "
    "WHEN 'LEVEL' THEN 4 WHEN 'POSITION' THEN 5 END"
)

LOCATIONS_FUNCTION = f"""
CREATE FUNCTION locations_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    parent_type text;
    parent_full_code text;
    warehouse_code text;
    expected_full_code text;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.warehouse_id IS DISTINCT FROM OLD.warehouse_id
           OR NEW.parent_id IS DISTINCT FROM OLD.parent_id
           OR NEW.location_type IS DISTINCT FROM OLD.location_type
           OR NEW.special_purpose IS DISTINCT FROM OLD.special_purpose
           OR NEW.code IS DISTINCT FROM OLD.code
           OR NEW.full_code IS DISTINCT FROM OLD.full_code THEN
            {_raise("trg_locations_structure_immutable", "the structure of a location cannot change")};
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.parent_id IS NULL THEN
        SELECT code INTO warehouse_code FROM warehouses WHERE id = NEW.warehouse_id;
        expected_full_code := warehouse_code || '/' || NEW.code;
    ELSE
        -- A missing parent (or one of another warehouse) is reported by the composite FK.
        SELECT location_type, full_code INTO parent_type, parent_full_code
        FROM locations WHERE id = NEW.parent_id AND warehouse_id = NEW.warehouse_id;
        IF FOUND THEN
            IF parent_type IN ('POSITION', 'SPECIAL') THEN
                {_raise("trg_locations_hierarchy", "POSITION and SPECIAL locations have no children")};
            END IF;
            IF NEW.location_type = 'SPECIAL' THEN
                IF parent_type <> 'ZONE' THEN
                    {_raise("trg_locations_hierarchy", "a SPECIAL location hangs from the warehouse or a ZONE")};
                END IF;
            ELSIF ({LOCATION_RANK.format(col="NEW.location_type")})
                  <= ({LOCATION_RANK.format(col="parent_type")}) THEN
                {_raise("trg_locations_hierarchy", "a child location must be of a lower level type")};
            END IF;
            expected_full_code := parent_full_code || '/' || NEW.code;
        END IF;
    END IF;
    IF expected_full_code IS NOT NULL AND NEW.full_code IS DISTINCT FROM expected_full_code THEN
        {_raise("trg_locations_full_code", "full_code must be the parent full_code (or warehouse code) plus the code")};
    END IF;
    RETURN NEW;
END;
$$
"""

MOVEMENTS_IMMUTABLE_FUNCTION = f"""
CREATE FUNCTION inventory_movements_immutable() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    {_raise("trg_inventory_movements_immutable", "inventory movements are immutable: register a compensating movement")};
END;
$$
"""

TRACKING_FUNCTION = """
CREATE FUNCTION inventory_tracking_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    product_tracking text;
    location_storable boolean;
    ok boolean;
BEGIN
    -- FOR SHARE serializes with a concurrent change of the product's tracking type.
    SELECT tracking_type INTO product_tracking FROM products WHERE id = NEW.product_id FOR SHARE;
    IF NOT FOUND THEN
        RETURN NEW;  -- reported by the product FK
    END IF;
    IF TG_TABLE_NAME = 'receipt_lines' THEN
        ok := (product_tracking = 'LOT') = (NEW.lot_id IS NOT NULL);
    ELSE
        ok := CASE product_tracking
            WHEN 'LOT' THEN NEW.lot_id IS NOT NULL AND NEW.serial_id IS NULL
            WHEN 'SERIAL' THEN NEW.serial_id IS NOT NULL AND NEW.lot_id IS NULL
            ELSE NEW.lot_id IS NULL AND NEW.serial_id IS NULL
        END;
    END IF;
    IF NOT ok THEN
        RAISE EXCEPTION USING ERRCODE = 'check_violation',
            CONSTRAINT = 'trg_' || TG_TABLE_NAME || '_tracking',
            MESSAGE = 'lot / serial do not match the tracking type of the product';
    END IF;
    IF TG_TABLE_NAME = 'inventory_balances' THEN
        SELECT is_storable INTO location_storable FROM locations WHERE id = NEW.location_id;
        IF location_storable IS FALSE THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation',
                CONSTRAINT = 'trg_inventory_balances_location_not_storable',
                MESSAGE = 'stock can only be held in POSITION or SPECIAL locations';
        END IF;
    END IF;
    RETURN NEW;
END;
$$
"""

# products_integrity_check (298de03d897b) with the tracking lock extended to operational rows.
_PRODUCTS_FUNCTION_TEMPLATE = """
CREATE OR REPLACE FUNCTION products_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    category_customer uuid;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.sku IS DISTINCT FROM OLD.sku THEN
            {sku_immutable};
        END IF;
        IF NEW.customer_id IS DISTINCT FROM OLD.customer_id
           AND coalesce(current_setting('trace.allow_owner_transfer', true), '') <> 'on' THEN
            {owner_locked};
        END IF;
        IF NEW.tracking_type IS DISTINCT FROM OLD.tracking_type AND (
            EXISTS (SELECT 1 FROM product_lots WHERE product_id = NEW.id)
            OR EXISTS (SELECT 1 FROM product_serials WHERE product_id = NEW.id){extra}
        ) THEN
            {tracking_locked};
        END IF;
    END IF;
    IF NEW.category_id IS NOT NULL THEN
        SELECT customer_id INTO category_customer FROM product_categories WHERE id = NEW.category_id;
        IF category_customer IS NOT NULL AND category_customer IS DISTINCT FROM NEW.customer_id THEN
            {category_scope};
        END IF;
    END IF;
    RETURN NEW;
END;
$$
"""
_PRODUCTS_RAISES = {
    "sku_immutable": _raise("trg_products_sku_immutable", "the SKU of a product cannot change"),
    "owner_locked": _raise(
        "trg_products_owner_locked", "product ownership only changes through a transfer"
    ),
    "tracking_locked": _raise(
        "trg_products_tracking_locked", "tracking type locked: lots or serials exist"
    ),
    "category_scope": _raise("trg_products_category_scope", "category belongs to another customer"),
}
_OPERATIONAL_TABLES = (
    "receipt_order_lines",
    "receipt_lines",
    "inventory_balances",
    "inventory_movements",
    "inventory_reservations",
)
PRODUCTS_FUNCTION_V2 = _PRODUCTS_FUNCTION_TEMPLATE.format(
    extra="".join(
        f"\n            OR EXISTS (SELECT 1 FROM {t} WHERE product_id = NEW.id)"
        for t in _OPERATIONAL_TABLES
    ),
    **{
        **_PRODUCTS_RAISES,
        "tracking_locked": _raise(
            "trg_products_tracking_locked",
            "tracking type locked: lots, serials, receipts or stock exist",
        ),
    },
)
PRODUCTS_FUNCTION_V1 = _PRODUCTS_FUNCTION_TEMPLATE.format(extra="", **_PRODUCTS_RAISES)

TRIGGERS = [
    (
        "trg_warehouses_integrity",
        "warehouses",
        "BEFORE UPDATE OF code",
        "warehouses_integrity_check",
    ),
    (
        "trg_locations_integrity",
        "locations",
        "BEFORE INSERT OR UPDATE",
        "locations_integrity_check",
    ),
    (
        "trg_inventory_movements_immutable",
        "inventory_movements",
        "BEFORE UPDATE OR DELETE",
        "inventory_movements_immutable",
    ),
    (
        "trg_inventory_movements_tracking",
        "inventory_movements",
        "BEFORE INSERT",
        "inventory_tracking_check",
    ),
    (
        "trg_inventory_balances_tracking",
        "inventory_balances",
        "BEFORE INSERT OR UPDATE OF product_id, lot_id, serial_id, location_id",
        "inventory_tracking_check",
    ),
    (
        "trg_inventory_transfer_lines_tracking",
        "inventory_transfer_lines",
        "BEFORE INSERT OR UPDATE OF product_id, lot_id, serial_id",
        "inventory_tracking_check",
    ),
    (
        "trg_receipt_lines_tracking",
        "receipt_lines",
        "BEFORE INSERT OR UPDATE OF product_id, lot_id",
        "inventory_tracking_check",
    ),
]
FUNCTIONS = [
    "warehouses_integrity_check",
    "locations_integrity_check",
    "inventory_movements_immutable",
    "inventory_tracking_check",
]


def upgrade():
    op.execute(FORMAT_NUMBER_FUNCTION)
    for sequence, _ in SEQUENCES:
        op.execute(f"CREATE SEQUENCE {sequence} AS bigint")
    # Targets of the (lot_id, product_id) / (serial_id, product_id) composite FKs below.
    with op.batch_alter_table("product_lots", schema=None) as batch_op:
        batch_op.create_unique_constraint("uq_product_lots_id_product_id", ["id", "product_id"])

    with op.batch_alter_table("product_serials", schema=None) as batch_op:
        batch_op.create_unique_constraint("uq_product_serials_id_product_id", ["id", "product_id"])

    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table(
        "warehouses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("address", sa.String(length=300), nullable=True),
        sa.Column("city", sa.String(length=120), nullable=True),
        sa.Column("province", sa.String(length=120), nullable=True),
        sa.Column("country_code", sa.String(length=2), server_default="AR", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "settings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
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
            "code ~ '^[A-Z0-9][A-Z0-9_-]{1,19}$'", name=op.f("ck_warehouses_code_format")
        ),
        sa.CheckConstraint(
            "country_code ~ '^[A-Z]{2}$'", name=op.f("ck_warehouses_country_code_format")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(settings) = 'object'", name=op.f("ck_warehouses_settings_is_object")
        ),
        sa.CheckConstraint("length(trim(name)) > 0", name=op.f("ck_warehouses_name_not_blank")),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_warehouses_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_warehouses_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_warehouses")),
        sa.UniqueConstraint("code", name=op.f("uq_warehouses_code")),
    )
    with op.batch_alter_table("warehouses", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_warehouses_name"), ["name"], unique=False)

    op.create_table(
        "locations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("location_type", sa.String(length=10), nullable=False),
        sa.Column("special_purpose", sa.String(length=12), nullable=True),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("full_code", sa.String(length=200), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=True),
        sa.Column("is_storable", sa.Boolean(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("max_units", sa.Numeric(precision=18, scale=3), nullable=True),
        sa.Column("max_weight_kg", sa.Numeric(precision=14, scale=3), nullable=True),
        sa.Column("max_volume_m3", sa.Numeric(precision=14, scale=6), nullable=True),
        sa.Column(
            "inbound_blocked", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "outbound_blocked", sa.Boolean(), server_default=sa.text("false"), nullable=False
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
            "(special_purpose IS NOT NULL) = (location_type = 'SPECIAL')",
            name=op.f("ck_locations_special_purpose_only_special"),
        ),
        sa.CheckConstraint(
            "code ~ '^[A-Z0-9][A-Z0-9_-]{0,19}$'", name=op.f("ck_locations_code_format")
        ),
        sa.CheckConstraint(
            "is_storable = (location_type IN ('POSITION', 'SPECIAL'))",
            name=op.f("ck_locations_storable_matches_type"),
        ),
        sa.CheckConstraint(
            "location_type IN ('ZONE', 'AISLE', 'SHELF', 'RACK', 'LEVEL', 'POSITION', 'SPECIAL')",
            name=op.f("ck_locations_location_type_valid"),
        ),
        sa.CheckConstraint(
            "special_purpose IS NULL OR special_purpose IN ('RECEIVING', 'INSPECTION', 'QUARANTINE', 'DAMAGED', 'DISPATCH', 'RETURNS')",
            name=op.f("ck_locations_special_purpose_valid"),
        ),
        sa.CheckConstraint(
            "max_units IS NULL OR max_units > 0", name=op.f("ck_locations_max_units_positive")
        ),
        sa.CheckConstraint(
            "max_volume_m3 IS NULL OR max_volume_m3 > 0",
            name=op.f("ck_locations_max_volume_positive"),
        ),
        sa.CheckConstraint(
            "max_weight_kg IS NULL OR max_weight_kg > 0",
            name=op.f("ck_locations_max_weight_positive"),
        ),
        sa.CheckConstraint(
            "name IS NULL OR length(trim(name)) > 0", name=op.f("ck_locations_name_not_blank")
        ),
        sa.CheckConstraint(
            "parent_id IS NULL OR parent_id <> id", name=op.f("ck_locations_not_own_parent")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_locations_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_locations_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["parent_id", "warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_locations_parent_same_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_locations_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"],
            ["warehouses.id"],
            name=op.f("fk_locations_warehouse_id_warehouses"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_locations")),
        sa.UniqueConstraint("id", "warehouse_id", name="uq_locations_id_warehouse_id"),
        sa.UniqueConstraint("warehouse_id", "full_code", name="uq_locations_warehouse_full_code"),
    )
    with op.batch_alter_table("locations", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_locations_customer_id"), ["customer_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_locations_parent_id"), ["parent_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_locations_warehouse_id"), ["warehouse_id"], unique=False
        )
        batch_op.create_index(
            "uq_locations_root_code",
            ["warehouse_id", "code"],
            unique=True,
            postgresql_where=sa.text("parent_id IS NULL"),
        )
        batch_op.create_index(
            "uq_locations_sibling_code",
            ["warehouse_id", "parent_id", "code"],
            unique=True,
            postgresql_where=sa.text("parent_id IS NOT NULL"),
        )

    op.create_table(
        "receipt_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('REC-'::text, nextval('receipt_order_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_name", sa.String(length=200), nullable=False),
        sa.Column("supplier_reference", sa.String(length=100), nullable=True),
        sa.Column("expected_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="OPEN", nullable=False),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("closed_reason", sa.String(length=500), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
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
            "(status = 'CANCELLED') = (cancelled_at IS NOT NULL)",
            name=op.f("ck_receipt_orders_cancelled_coherent"),
        ),
        sa.CheckConstraint(
            "(status = 'CLOSED') = (closed_at IS NOT NULL) AND (status <> 'CLOSED' OR closed_reason IS NOT NULL)",
            name=op.f("ck_receipt_orders_closed_coherent"),
        ),
        sa.CheckConstraint(
            "status IN ('OPEN', 'PARTIALLY_RECEIVED', 'RECEIVED', 'CLOSED', 'CANCELLED')",
            name=op.f("ck_receipt_orders_status_valid"),
        ),
        sa.CheckConstraint(
            "length(trim(supplier_name)) > 0",
            name=op.f("ck_receipt_orders_supplier_name_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_receipt_orders_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_receipt_orders_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_receipt_orders_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"],
            ["warehouses.id"],
            name=op.f("fk_receipt_orders_warehouse_id_warehouses"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_receipt_orders")),
        sa.UniqueConstraint(
            "id", "customer_id", "warehouse_id", name="uq_receipt_orders_id_customer_warehouse"
        ),
        sa.UniqueConstraint("id", "customer_id", name="uq_receipt_orders_id_customer_id"),
        sa.UniqueConstraint("number", name=op.f("uq_receipt_orders_number")),
    )
    with op.batch_alter_table("receipt_orders", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_receipt_orders_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            "ix_receipt_orders_customer_status", ["customer_id", "status"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_receipt_orders_warehouse_id"), ["warehouse_id"], unique=False
        )

    op.create_table(
        "inventory_transfers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('TRF-'::text, nextval('inventory_transfer_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("from_warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("to_warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("to_location_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=12), server_default="IN_TRANSIT", nullable=False),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column(
            "dispatched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("dispatched_by_id", sa.Uuid(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_by_id", sa.Uuid(), nullable=True),
        sa.Column("received_location_id", sa.Uuid(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_reason", sa.String(length=500), nullable=True),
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
            "(status = 'CANCELLED') = (cancelled_at IS NOT NULL) AND (status <> 'CANCELLED' OR cancelled_reason IS NOT NULL)",
            name=op.f("ck_inventory_transfers_cancelled_coherent"),
        ),
        sa.CheckConstraint(
            "(status = 'RECEIVED') = (received_at IS NOT NULL) AND (status = 'RECEIVED') = (received_location_id IS NOT NULL)",
            name=op.f("ck_inventory_transfers_received_coherent"),
        ),
        sa.CheckConstraint(
            "status IN ('IN_TRANSIT', 'RECEIVED', 'CANCELLED')",
            name=op.f("ck_inventory_transfers_status_valid"),
        ),
        sa.CheckConstraint(
            "from_warehouse_id <> to_warehouse_id",
            name=op.f("ck_inventory_transfers_different_warehouses"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_inventory_transfers_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_inventory_transfers_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["dispatched_by_id"],
            ["users.id"],
            name=op.f("fk_inventory_transfers_dispatched_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["from_warehouse_id"],
            ["warehouses.id"],
            name=op.f("fk_inventory_transfers_from_warehouse_id_warehouses"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["received_by_id"],
            ["users.id"],
            name=op.f("fk_inventory_transfers_received_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["received_location_id", "to_warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_inventory_transfers_received_location_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["to_location_id", "to_warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_inventory_transfers_to_location_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["to_warehouse_id"],
            ["warehouses.id"],
            name=op.f("fk_inventory_transfers_to_warehouse_id_warehouses"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_inventory_transfers_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_transfers")),
        sa.UniqueConstraint("id", "customer_id", name="uq_inventory_transfers_id_customer_id"),
        sa.UniqueConstraint("number", name=op.f("uq_inventory_transfers_number")),
    )
    with op.batch_alter_table("inventory_transfers", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_inventory_transfers_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            "ix_inventory_transfers_customer_status", ["customer_id", "status"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_inventory_transfers_from_warehouse_id"),
            ["from_warehouse_id"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_inventory_transfers_to_warehouse_id"), ["to_warehouse_id"], unique=False
        )

    op.create_table(
        "receipts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('RCP-'::text, nextval('receipt_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("receipt_order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("location_id", sa.Uuid(), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("received_by_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("request_hash", sa.CHAR(length=64), nullable=False),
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
            "idempotency_key ~ '^[A-Za-z0-9_-]{8,64}$'",
            name=op.f("ck_receipts_idempotency_key_format"),
        ),
        sa.CheckConstraint(
            "request_hash ~ '^[0-9a-f]{64}$'", name=op.f("ck_receipts_request_hash_format")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_receipts_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_receipts_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["location_id", "warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_receipts_location_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["receipt_order_id", "customer_id", "warehouse_id"],
            ["receipt_orders.id", "receipt_orders.customer_id", "receipt_orders.warehouse_id"],
            name="fk_receipts_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["received_by_id"],
            ["users.id"],
            name=op.f("fk_receipts_received_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_receipts_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"],
            ["warehouses.id"],
            name=op.f("fk_receipts_warehouse_id_warehouses"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_receipts")),
        sa.UniqueConstraint(
            "customer_id", "idempotency_key", name="uq_receipts_customer_idempotency_key"
        ),
        sa.UniqueConstraint("id", "customer_id", name="uq_receipts_id_customer_id"),
        sa.UniqueConstraint("number", name=op.f("uq_receipts_number")),
    )
    with op.batch_alter_table("receipts", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_receipts_customer_id"), ["customer_id"], unique=False)
        batch_op.create_index(
            "ix_receipts_customer_received_at", ["customer_id", "received_at"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_receipts_location_id"), ["location_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_receipts_receipt_order_id"), ["receipt_order_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_receipts_warehouse_id"), ["warehouse_id"], unique=False
        )

    op.create_table(
        "receipt_evidences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("receipt_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("stored_name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("uploaded_by_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "content_type IN ('image/jpeg', 'image/png', 'image/webp', 'application/pdf')",
            name=op.f("ck_receipt_evidences_content_type_valid"),
        ),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_receipt_evidences_sha256_format")
        ),
        sa.CheckConstraint(
            "length(trim(file_name)) > 0", name=op.f("ck_receipt_evidences_file_name_not_blank")
        ),
        sa.CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760",
            name=op.f("ck_receipt_evidences_size_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_receipt_evidences_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["receipt_id", "customer_id"],
            ["receipts.id", "receipts.customer_id"],
            name="fk_receipt_evidences_receipt_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by_id"],
            ["users.id"],
            name=op.f("fk_receipt_evidences_uploaded_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_receipt_evidences")),
        sa.UniqueConstraint("stored_name", name=op.f("uq_receipt_evidences_stored_name")),
    )
    with op.batch_alter_table("receipt_evidences", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_receipt_evidences_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_receipt_evidences_receipt_id"), ["receipt_id"], unique=False
        )

    op.create_table(
        "receipt_order_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("receipt_order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("expected_quantity", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column(
            "accepted_quantity",
            sa.Numeric(precision=18, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "damaged_quantity",
            sa.Numeric(precision=18, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "overage_quantity",
            sa.Numeric(precision=18, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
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
        sa.CheckConstraint(
            "accepted_quantity >= 0", name=op.f("ck_receipt_order_lines_accepted_not_negative")
        ),
        sa.CheckConstraint(
            "damaged_quantity >= 0", name=op.f("ck_receipt_order_lines_damaged_not_negative")
        ),
        sa.CheckConstraint(
            "expected_quantity > 0", name=op.f("ck_receipt_order_lines_expected_positive")
        ),
        sa.CheckConstraint(
            "overage_quantity >= 0", name=op.f("ck_receipt_order_lines_overage_not_negative")
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_receipt_order_lines_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_receipt_order_lines_product_owner",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["receipt_order_id", "customer_id"],
            ["receipt_orders.id", "receipt_orders.customer_id"],
            name="fk_receipt_order_lines_order_owner",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_receipt_order_lines")),
        sa.UniqueConstraint("id", "product_id", name="uq_receipt_order_lines_id_product_id"),
        sa.UniqueConstraint(
            "receipt_order_id", "product_id", name="uq_receipt_order_lines_order_product"
        ),
    )
    with op.batch_alter_table("receipt_order_lines", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_receipt_order_lines_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_receipt_order_lines_product_id"), ["product_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_receipt_order_lines_receipt_order_id"),
            ["receipt_order_id"],
            unique=False,
        )

    op.create_table(
        "inventory_balances",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("location_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("serial_id", sa.Uuid(), nullable=True),
        sa.Column("stock_status", sa.String(length=12), nullable=False),
        sa.Column(
            "quantity",
            sa.Numeric(precision=18, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "reserved_quantity",
            sa.Numeric(precision=18, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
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
        sa.CheckConstraint(
            "reserved_quantity = 0 OR stock_status = 'AVAILABLE'",
            name=op.f("ck_inventory_balances_reserved_only_available"),
        ),
        sa.CheckConstraint(
            "stock_status IN ('AVAILABLE', 'BLOCKED', 'INSPECTION', 'IN_TRANSIT')",
            name=op.f("ck_inventory_balances_stock_status_valid"),
        ),
        sa.CheckConstraint(
            "quantity >= 0", name=op.f("ck_inventory_balances_quantity_not_negative")
        ),
        sa.CheckConstraint(
            "reserved_quantity <= quantity",
            name=op.f("ck_inventory_balances_reserved_within_quantity"),
        ),
        sa.CheckConstraint(
            "reserved_quantity >= 0", name=op.f("ck_inventory_balances_reserved_not_negative")
        ),
        sa.CheckConstraint(
            "serial_id IS NULL OR quantity <= 1",
            name=op.f("ck_inventory_balances_serial_single_unit"),
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_inventory_balances_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["location_id", "warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_inventory_balances_location_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["lot_id", "product_id"],
            ["product_lots.id", "product_lots.product_id"],
            name="fk_inventory_balances_lot_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_inventory_balances_product_owner",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["serial_id", "product_id"],
            ["product_serials.id", "product_serials.product_id"],
            name="fk_inventory_balances_serial_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"],
            ["warehouses.id"],
            name=op.f("fk_inventory_balances_warehouse_id_warehouses"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_balances")),
        sa.UniqueConstraint("id", "customer_id", name="uq_inventory_balances_id_customer_id"),
    )
    with op.batch_alter_table("inventory_balances", schema=None) as batch_op:
        batch_op.create_index(
            "ix_inventory_balances_customer_product_warehouse",
            ["customer_id", "product_id", "warehouse_id"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_inventory_balances_location_id"), ["location_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_inventory_balances_lot_id"), ["lot_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_inventory_balances_product_id"), ["product_id"], unique=False
        )
        batch_op.create_index(
            "ix_inventory_balances_warehouse_product", ["warehouse_id", "product_id"], unique=False
        )
        batch_op.create_index(
            "uq_inventory_balances_key",
            ["customer_id", "product_id", "location_id", "lot_id", "serial_id", "stock_status"],
            unique=True,
            postgresql_nulls_not_distinct=True,
        )
        batch_op.create_index(
            "uq_inventory_balances_serial_in_stock",
            ["serial_id"],
            unique=True,
            postgresql_where=sa.text("serial_id IS NOT NULL AND quantity > 0"),
        )

    op.create_table(
        "inventory_movements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('MOV-'::text, nextval('inventory_movement_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("movement_type", sa.String(length=15), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("serial_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("from_location_id", sa.Uuid(), nullable=True),
        sa.Column("from_status", sa.String(length=12), nullable=True),
        sa.Column("to_location_id", sa.Uuid(), nullable=True),
        sa.Column("to_status", sa.String(length=12), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("reference_type", sa.String(length=30), nullable=True),
        sa.Column("reference_id", sa.String(length=64), nullable=True),
        sa.Column("reference_number", sa.String(length=30), nullable=True),
        sa.Column("reverses_movement_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "(movement_type = 'REVERSAL') = (reverses_movement_id IS NOT NULL)",
            name=op.f("ck_inventory_movements_reversal_reference"),
        ),
        sa.CheckConstraint(
            "from_status IS NULL OR from_status IN ('AVAILABLE', 'BLOCKED', 'INSPECTION', 'IN_TRANSIT')",
            name=op.f("ck_inventory_movements_from_status_valid"),
        ),
        sa.CheckConstraint(
            "movement_type IN ('RECEIPT', 'ISSUE', 'ADJUSTMENT', 'RELOCATION', 'STATUS_CHANGE', 'TRANSFER_OUT', 'TRANSFER_IN', 'REVERSAL')",
            name=op.f("ck_inventory_movements_movement_type_valid"),
        ),
        sa.CheckConstraint(
            "to_status IS NULL OR to_status IN ('AVAILABLE', 'BLOCKED', 'INSPECTION', 'IN_TRANSIT')",
            name=op.f("ck_inventory_movements_to_status_valid"),
        ),
        sa.CheckConstraint(
            "(from_location_id IS NULL) = (from_status IS NULL)",
            name=op.f("ck_inventory_movements_from_side_complete"),
        ),
        sa.CheckConstraint(
            "(to_location_id IS NULL) = (to_status IS NULL)",
            name=op.f("ck_inventory_movements_to_side_complete"),
        ),
        sa.CheckConstraint(
            "from_location_id IS NOT NULL OR to_location_id IS NOT NULL",
            name=op.f("ck_inventory_movements_has_side"),
        ),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_inventory_movements_quantity_positive")),
        sa.CheckConstraint(
            "serial_id IS NULL OR quantity = 1",
            name=op.f("ck_inventory_movements_serial_single_unit"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_inventory_movements_created_by_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_inventory_movements_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["from_location_id"],
            ["locations.id"],
            name=op.f("fk_inventory_movements_from_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["lot_id", "product_id"],
            ["product_lots.id", "product_lots.product_id"],
            name="fk_inventory_movements_lot_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_inventory_movements_product_owner",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reverses_movement_id"],
            ["inventory_movements.id"],
            name=op.f("fk_inventory_movements_reverses_movement_id_inventory_movements"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["serial_id", "product_id"],
            ["product_serials.id", "product_serials.product_id"],
            name="fk_inventory_movements_serial_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["to_location_id"],
            ["locations.id"],
            name=op.f("fk_inventory_movements_to_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_movements")),
        sa.UniqueConstraint("number", name=op.f("uq_inventory_movements_number")),
    )
    with op.batch_alter_table("inventory_movements", schema=None) as batch_op:
        batch_op.create_index(
            "ix_inventory_movements_customer_created", ["customer_id", "created_at"], unique=False
        )
        batch_op.create_index(
            "ix_inventory_movements_customer_product_created",
            ["customer_id", "product_id", "created_at"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_inventory_movements_from_location_id"),
            ["from_location_id"],
            unique=False,
        )
        batch_op.create_index(batch_op.f("ix_inventory_movements_lot_id"), ["lot_id"], unique=False)
        batch_op.create_index(
            "ix_inventory_movements_product_created", ["product_id", "created_at"], unique=False
        )
        batch_op.create_index(
            "ix_inventory_movements_reference", ["reference_type", "reference_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_inventory_movements_serial_id"), ["serial_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_inventory_movements_to_location_id"), ["to_location_id"], unique=False
        )
        batch_op.create_index(
            "uq_inventory_movements_single_reversal",
            ["reverses_movement_id"],
            unique=True,
            postgresql_where=sa.text("reverses_movement_id IS NOT NULL"),
        )

    op.create_table(
        "inventory_reservations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('RES-'::text, nextval('inventory_reservation_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="ACTIVE", nullable=False),
        sa.Column("reference_type", sa.String(length=30), nullable=False),
        sa.Column("reference_id", sa.String(length=64), nullable=False),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_reason", sa.String(length=500), nullable=True),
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
            "(status = 'CONSUMED') = (consumed_at IS NOT NULL)",
            name=op.f("ck_inventory_reservations_consumed_coherent"),
        ),
        sa.CheckConstraint(
            "(status = 'RELEASED') = (released_at IS NOT NULL)",
            name=op.f("ck_inventory_reservations_released_coherent"),
        ),
        sa.CheckConstraint(
            "reference_type ~ '^[a-z_]{2,30}$'",
            name=op.f("ck_inventory_reservations_reference_type_format"),
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'RELEASED', 'CONSUMED')",
            name=op.f("ck_inventory_reservations_status_valid"),
        ),
        sa.CheckConstraint(
            "length(trim(reference_id)) > 0",
            name=op.f("ck_inventory_reservations_reference_id_not_blank"),
        ),
        sa.CheckConstraint(
            "quantity > 0", name=op.f("ck_inventory_reservations_quantity_positive")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_inventory_reservations_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_inventory_reservations_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["lot_id", "product_id"],
            ["product_lots.id", "product_lots.product_id"],
            name="fk_inventory_reservations_lot_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_inventory_reservations_product_owner",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_inventory_reservations_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"],
            ["warehouses.id"],
            name=op.f("fk_inventory_reservations_warehouse_id_warehouses"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_reservations")),
        sa.UniqueConstraint("id", "customer_id", name="uq_inventory_reservations_id_customer_id"),
        sa.UniqueConstraint("number", name=op.f("uq_inventory_reservations_number")),
    )
    with op.batch_alter_table("inventory_reservations", schema=None) as batch_op:
        batch_op.create_index(
            "ix_inventory_reservations_customer_status", ["customer_id", "status"], unique=False
        )
        batch_op.create_index(
            "ix_inventory_reservations_product_warehouse",
            ["product_id", "warehouse_id"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_inventory_reservations_warehouse_id"), ["warehouse_id"], unique=False
        )
        batch_op.create_index(
            "uq_inventory_reservations_active_reference",
            ["reference_type", "reference_id", "product_id", "warehouse_id"],
            unique=True,
            postgresql_where=sa.text("status = 'ACTIVE'"),
        )

    op.create_table(
        "inventory_transfer_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("transfer_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("serial_id", sa.Uuid(), nullable=True),
        sa.Column("from_location_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "quantity > 0", name=op.f("ck_inventory_transfer_lines_quantity_positive")
        ),
        sa.CheckConstraint(
            "serial_id IS NULL OR quantity = 1",
            name=op.f("ck_inventory_transfer_lines_serial_single_unit"),
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_inventory_transfer_lines_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["from_location_id"],
            ["locations.id"],
            name=op.f("fk_inventory_transfer_lines_from_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["lot_id", "product_id"],
            ["product_lots.id", "product_lots.product_id"],
            name="fk_inventory_transfer_lines_lot_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_inventory_transfer_lines_product_owner",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["serial_id", "product_id"],
            ["product_serials.id", "product_serials.product_id"],
            name="fk_inventory_transfer_lines_serial_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["transfer_id", "customer_id"],
            ["inventory_transfers.id", "inventory_transfers.customer_id"],
            name="fk_inventory_transfer_lines_transfer_owner",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_transfer_lines")),
    )
    with op.batch_alter_table("inventory_transfer_lines", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_inventory_transfer_lines_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_inventory_transfer_lines_from_location_id"),
            ["from_location_id"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_inventory_transfer_lines_product_id"), ["product_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_inventory_transfer_lines_transfer_id"), ["transfer_id"], unique=False
        )

    op.create_table(
        "receipt_discrepancies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('DIF-'::text, nextval('discrepancy_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("receipt_order_id", sa.Uuid(), nullable=False),
        sa.Column("receipt_id", sa.Uuid(), nullable=True),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("serial_id", sa.Uuid(), nullable=True),
        sa.Column("discrepancy_type", sa.String(length=20), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("held_status", sa.String(length=12), nullable=True),
        sa.Column("location_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=10), server_default="OPEN", nullable=False),
        sa.Column("resolution", sa.String(length=25), nullable=True),
        sa.Column("resolution_notes", sa.String(length=500), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(discrepancy_type = 'SHORTAGE') = (held_status IS NULL)",
            name=op.f("ck_receipt_discrepancies_held_status_matches_type"),
        ),
        sa.CheckConstraint(
            "(status = 'RESOLVED') = (resolution IS NOT NULL) AND (status = 'RESOLVED') = (resolved_at IS NOT NULL)",
            name=op.f("ck_receipt_discrepancies_resolution_coherent"),
        ),
        sa.CheckConstraint(
            "discrepancy_type IN ('SHORTAGE', 'OVERAGE', 'DAMAGED', 'UNEXPECTED_PRODUCT')",
            name=op.f("ck_receipt_discrepancies_type_valid"),
        ),
        sa.CheckConstraint(
            "held_status IS NULL OR held_status IN ('INSPECTION', 'BLOCKED')",
            name=op.f("ck_receipt_discrepancies_held_status_valid"),
        ),
        sa.CheckConstraint(
            "resolution IS NULL OR (discrepancy_type = 'SHORTAGE') = (resolution = 'ACCEPT_SHORTAGE')",
            name=op.f("ck_receipt_discrepancies_resolution_matches_type"),
        ),
        sa.CheckConstraint(
            "resolution IS NULL OR resolution IN ('RELEASE_TO_AVAILABLE', 'KEEP_BLOCKED', 'RETURN_TO_SUPPLIER', 'WRITE_OFF', 'ACCEPT_SHORTAGE')",
            name=op.f("ck_receipt_discrepancies_resolution_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('OPEN', 'RESOLVED')", name=op.f("ck_receipt_discrepancies_status_valid")
        ),
        sa.CheckConstraint(
            "(held_status IS NULL) = (location_id IS NULL)",
            name=op.f("ck_receipt_discrepancies_held_location_coherent"),
        ),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_receipt_discrepancies_quantity_positive")),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_receipt_discrepancies_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["location_id", "warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_receipt_discrepancies_location_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["lot_id", "product_id"],
            ["product_lots.id", "product_lots.product_id"],
            name="fk_receipt_discrepancies_lot_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_receipt_discrepancies_product_owner",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["receipt_id", "customer_id"],
            ["receipts.id", "receipts.customer_id"],
            name="fk_receipt_discrepancies_receipt_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["receipt_order_id", "customer_id", "warehouse_id"],
            ["receipt_orders.id", "receipt_orders.customer_id", "receipt_orders.warehouse_id"],
            name="fk_receipt_discrepancies_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by_id"],
            ["users.id"],
            name=op.f("fk_receipt_discrepancies_resolved_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["serial_id", "product_id"],
            ["product_serials.id", "product_serials.product_id"],
            name="fk_receipt_discrepancies_serial_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"],
            ["warehouses.id"],
            name=op.f("fk_receipt_discrepancies_warehouse_id_warehouses"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_receipt_discrepancies")),
        sa.UniqueConstraint("number", name=op.f("uq_receipt_discrepancies_number")),
    )
    with op.batch_alter_table("receipt_discrepancies", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_receipt_discrepancies_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            "ix_receipt_discrepancies_customer_status", ["customer_id", "status"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_receipt_discrepancies_product_id"), ["product_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_receipt_discrepancies_receipt_id"), ["receipt_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_receipt_discrepancies_receipt_order_id"),
            ["receipt_order_id"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_receipt_discrepancies_warehouse_id"), ["warehouse_id"], unique=False
        )

    op.create_table(
        "receipt_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("receipt_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("order_line_id", sa.Uuid(), nullable=True),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column(
            "damaged_quantity",
            sa.Numeric(precision=18, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "accepted_quantity",
            sa.Numeric(precision=18, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "overage_quantity",
            sa.Numeric(precision=18, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("location_id", sa.Uuid(), nullable=False),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "accepted_quantity + overage_quantity <= quantity",
            name=op.f("ck_receipt_lines_split_within_quantity"),
        ),
        sa.CheckConstraint(
            "accepted_quantity >= 0", name=op.f("ck_receipt_lines_accepted_not_negative")
        ),
        sa.CheckConstraint(
            "damaged_quantity >= 0", name=op.f("ck_receipt_lines_damaged_not_negative")
        ),
        sa.CheckConstraint(
            "overage_quantity >= 0", name=op.f("ck_receipt_lines_overage_not_negative")
        ),
        sa.CheckConstraint(
            "quantity + damaged_quantity > 0", name=op.f("ck_receipt_lines_something_received")
        ),
        sa.CheckConstraint("quantity >= 0", name=op.f("ck_receipt_lines_quantity_not_negative")),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_receipt_lines_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_receipt_lines_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["lot_id", "product_id"],
            ["product_lots.id", "product_lots.product_id"],
            name="fk_receipt_lines_lot_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_line_id", "product_id"],
            ["receipt_order_lines.id", "receipt_order_lines.product_id"],
            name="fk_receipt_lines_order_line_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_receipt_lines_product_owner",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["receipt_id", "customer_id"],
            ["receipts.id", "receipts.customer_id"],
            name="fk_receipt_lines_receipt_owner",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_receipt_lines")),
        sa.UniqueConstraint("id", "customer_id", name="uq_receipt_lines_id_customer_id"),
    )
    with op.batch_alter_table("receipt_lines", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_receipt_lines_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_receipt_lines_location_id"), ["location_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_receipt_lines_lot_id"), ["lot_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_receipt_lines_order_line_id"), ["order_line_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_receipt_lines_product_id"), ["product_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_receipt_lines_receipt_id"), ["receipt_id"], unique=False
        )

    op.create_table(
        "inventory_reservation_allocations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("reservation_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("balance_id", sa.Uuid(), nullable=False),
        sa.Column("location_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("serial_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "quantity > 0", name=op.f("ck_inventory_reservation_allocations_quantity_positive")
        ),
        sa.ForeignKeyConstraint(
            ["balance_id", "customer_id"],
            ["inventory_balances.id", "inventory_balances.customer_id"],
            name="fk_inventory_reservation_allocations_balance_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_inventory_reservation_allocations_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_inventory_reservation_allocations_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["lot_id"],
            ["product_lots.id"],
            name=op.f("fk_inventory_reservation_allocations_lot_id_product_lots"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reservation_id", "customer_id"],
            ["inventory_reservations.id", "inventory_reservations.customer_id"],
            name="fk_inventory_reservation_allocations_reservation_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["serial_id"],
            ["product_serials.id"],
            name=op.f("fk_inventory_reservation_allocations_serial_id_product_serials"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_reservation_allocations")),
        sa.UniqueConstraint(
            "reservation_id", "balance_id", name="uq_inventory_reservation_allocations_balance"
        ),
    )
    with op.batch_alter_table("inventory_reservation_allocations", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_inventory_reservation_allocations_balance_id"),
            ["balance_id"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_inventory_reservation_allocations_customer_id"),
            ["customer_id"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_inventory_reservation_allocations_location_id"),
            ["location_id"],
            unique=False,
        )

    op.create_table(
        "receipt_line_serials",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("receipt_line_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("serial_id", sa.Uuid(), nullable=False),
        sa.Column("is_damaged", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_receipt_line_serials_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["receipt_line_id", "customer_id"],
            ["receipt_lines.id", "receipt_lines.customer_id"],
            name="fk_receipt_line_serials_line_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["serial_id"],
            ["product_serials.id"],
            name=op.f("fk_receipt_line_serials_serial_id_product_serials"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_receipt_line_serials")),
        sa.UniqueConstraint(
            "receipt_line_id", "serial_id", name="uq_receipt_line_serials_line_serial"
        ),
    )
    with op.batch_alter_table("receipt_line_serials", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_receipt_line_serials_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_receipt_line_serials_serial_id"), ["serial_id"], unique=False
        )

    # ### end Alembic commands ###

    for sequence, table in SEQUENCES:
        op.execute(f"ALTER SEQUENCE {sequence} OWNED BY {table}.number")

    op.execute(WAREHOUSES_FUNCTION)
    op.execute(LOCATIONS_FUNCTION)
    op.execute(MOVEMENTS_IMMUTABLE_FUNCTION)
    op.execute(TRACKING_FUNCTION)
    for name, table, timing, function in TRIGGERS:
        op.execute(
            f"CREATE TRIGGER {name} {timing} ON {table} FOR EACH ROW EXECUTE FUNCTION {function}()"
        )
    op.execute(PRODUCTS_FUNCTION_V2)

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


def downgrade():
    # role_permissions rows go away with ON DELETE CASCADE.
    op.get_bind().execute(
        sa.text("DELETE FROM permissions WHERE code = ANY(:codes)").bindparams(
            sa.bindparam("codes", type_=sa.ARRAY(sa.String()))
        ),
        {"codes": ALL_NEW},
    )
    op.execute(PRODUCTS_FUNCTION_V1)
    for name, table, _, _ in TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {name} ON {table}")
    for function in FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {function}()")

    # ### commands auto generated by Alembic - please adjust! ###
    with op.batch_alter_table("receipt_line_serials", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_receipt_line_serials_serial_id"))
        batch_op.drop_index(batch_op.f("ix_receipt_line_serials_customer_id"))

    op.drop_table("receipt_line_serials")
    with op.batch_alter_table("inventory_reservation_allocations", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_inventory_reservation_allocations_location_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_reservation_allocations_customer_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_reservation_allocations_balance_id"))

    op.drop_table("inventory_reservation_allocations")
    with op.batch_alter_table("receipt_lines", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_receipt_lines_receipt_id"))
        batch_op.drop_index(batch_op.f("ix_receipt_lines_product_id"))
        batch_op.drop_index(batch_op.f("ix_receipt_lines_order_line_id"))
        batch_op.drop_index(batch_op.f("ix_receipt_lines_lot_id"))
        batch_op.drop_index(batch_op.f("ix_receipt_lines_location_id"))
        batch_op.drop_index(batch_op.f("ix_receipt_lines_customer_id"))

    op.drop_table("receipt_lines")
    with op.batch_alter_table("receipt_discrepancies", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_receipt_discrepancies_warehouse_id"))
        batch_op.drop_index(batch_op.f("ix_receipt_discrepancies_receipt_order_id"))
        batch_op.drop_index(batch_op.f("ix_receipt_discrepancies_receipt_id"))
        batch_op.drop_index(batch_op.f("ix_receipt_discrepancies_product_id"))
        batch_op.drop_index("ix_receipt_discrepancies_customer_status")
        batch_op.drop_index(batch_op.f("ix_receipt_discrepancies_customer_id"))

    op.drop_table("receipt_discrepancies")
    with op.batch_alter_table("inventory_transfer_lines", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_inventory_transfer_lines_transfer_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_transfer_lines_product_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_transfer_lines_from_location_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_transfer_lines_customer_id"))

    op.drop_table("inventory_transfer_lines")
    with op.batch_alter_table("inventory_reservations", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_inventory_reservations_active_reference",
            postgresql_where=sa.text("status = 'ACTIVE'"),
        )
        batch_op.drop_index(batch_op.f("ix_inventory_reservations_warehouse_id"))
        batch_op.drop_index("ix_inventory_reservations_product_warehouse")
        batch_op.drop_index("ix_inventory_reservations_customer_status")

    op.drop_table("inventory_reservations")
    with op.batch_alter_table("inventory_movements", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_inventory_movements_single_reversal",
            postgresql_where=sa.text("reverses_movement_id IS NOT NULL"),
        )
        batch_op.drop_index(batch_op.f("ix_inventory_movements_to_location_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_movements_serial_id"))
        batch_op.drop_index("ix_inventory_movements_reference")
        batch_op.drop_index("ix_inventory_movements_product_created")
        batch_op.drop_index(batch_op.f("ix_inventory_movements_lot_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_movements_from_location_id"))
        batch_op.drop_index("ix_inventory_movements_customer_product_created")
        batch_op.drop_index("ix_inventory_movements_customer_created")

    op.drop_table("inventory_movements")
    with op.batch_alter_table("inventory_balances", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_inventory_balances_serial_in_stock",
            postgresql_where=sa.text("serial_id IS NOT NULL AND quantity > 0"),
        )
        batch_op.drop_index("uq_inventory_balances_key", postgresql_nulls_not_distinct=True)
        batch_op.drop_index("ix_inventory_balances_warehouse_product")
        batch_op.drop_index(batch_op.f("ix_inventory_balances_product_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_balances_lot_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_balances_location_id"))
        batch_op.drop_index("ix_inventory_balances_customer_product_warehouse")

    op.drop_table("inventory_balances")
    with op.batch_alter_table("receipt_order_lines", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_receipt_order_lines_receipt_order_id"))
        batch_op.drop_index(batch_op.f("ix_receipt_order_lines_product_id"))
        batch_op.drop_index(batch_op.f("ix_receipt_order_lines_customer_id"))

    op.drop_table("receipt_order_lines")
    with op.batch_alter_table("receipt_evidences", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_receipt_evidences_receipt_id"))
        batch_op.drop_index(batch_op.f("ix_receipt_evidences_customer_id"))

    op.drop_table("receipt_evidences")
    with op.batch_alter_table("receipts", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_receipts_warehouse_id"))
        batch_op.drop_index(batch_op.f("ix_receipts_receipt_order_id"))
        batch_op.drop_index(batch_op.f("ix_receipts_location_id"))
        batch_op.drop_index("ix_receipts_customer_received_at")
        batch_op.drop_index(batch_op.f("ix_receipts_customer_id"))

    op.drop_table("receipts")
    with op.batch_alter_table("inventory_transfers", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_inventory_transfers_to_warehouse_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_transfers_from_warehouse_id"))
        batch_op.drop_index("ix_inventory_transfers_customer_status")
        batch_op.drop_index(batch_op.f("ix_inventory_transfers_customer_id"))

    op.drop_table("inventory_transfers")
    with op.batch_alter_table("receipt_orders", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_receipt_orders_warehouse_id"))
        batch_op.drop_index("ix_receipt_orders_customer_status")
        batch_op.drop_index(batch_op.f("ix_receipt_orders_customer_id"))

    op.drop_table("receipt_orders")
    with op.batch_alter_table("locations", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_locations_sibling_code", postgresql_where=sa.text("parent_id IS NOT NULL")
        )
        batch_op.drop_index("uq_locations_root_code", postgresql_where=sa.text("parent_id IS NULL"))
        batch_op.drop_index(batch_op.f("ix_locations_warehouse_id"))
        batch_op.drop_index(batch_op.f("ix_locations_parent_id"))
        batch_op.drop_index(batch_op.f("ix_locations_customer_id"))

    op.drop_table("locations")
    with op.batch_alter_table("warehouses", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_warehouses_name"))

    op.drop_table("warehouses")
    # ### end Alembic commands ###

    with op.batch_alter_table("product_serials", schema=None) as batch_op:
        batch_op.drop_constraint("uq_product_serials_id_product_id", type_="unique")

    with op.batch_alter_table("product_lots", schema=None) as batch_op:
        batch_op.drop_constraint("uq_product_lots_id_product_id", type_="unique")

    # Owned sequences are dropped with their tables; IF EXISTS keeps this idempotent.
    for sequence, _ in SEQUENCES:
        op.execute(f"DROP SEQUENCE IF EXISTS {sequence}")
    op.execute("DROP FUNCTION IF EXISTS trace_format_number(text, bigint)")
