"""carriers, shipments, packages, tracking, dispatches

Etapa 6. Besides the tables (carriers, carrier_services, carrier_contacts, carrier_coverage,
dispatches, dispatch_documents, shipments, shipment_packages, shipment_items,
shipment_tracking_events), this revision:

- creates the sequences ``shipment_number_seq`` (ENV-), ``package_number_seq`` (BUL-) and
  ``dispatch_number_seq`` (DSP-), owned by their ``number`` column;
- widens ``ck_inventory_movements_movement_type_valid`` with SHIPMENT_OUT and RETURN_IN and adds
  ``ck_inventory_movements_shipment_sides`` (SHIPMENT_OUT only from-side, RETURN_IN only to-side);
- widens ``ck_orders_status_valid`` and ``ck_order_events_{from,to}_status_valid`` with
  PARTIALLY_SHIPPED and SHIPPED; ``order_lines`` gets ``shipped_quantity`` / ``returned_quantity``
  with CHECKs ``returned <= shipped <= picked``;
- ``users.carrier_id`` (FK carriers), ``ck_users_scope_exclusive`` (customer_id and carrier_id are
  mutually exclusive) and trigger ``trg_users_carrier_immutable``;
- triggers (all ``check_violation`` with ``CONSTRAINT = 'trg_...'``): ``trg_carriers_code_immutable``,
  ``trg_shipments_integrity`` (initial status, identity immutability, status transition graph,
  dispatch state), ``trg_dispatches_integrity`` (initial status, OPEN -> CONFIRMED | CANCELLED,
  no cancel with shipments, no confirm without shipments), ``trg_shipment_items_tracking``
  (lot / serial vs product tracking type), ``trg_shipment_tracking_events_immutable`` (append-only);
- ``products_integrity_check`` V4: the tracking type is also locked once the product is in a
  shipment item (V3 is restored on downgrade);
- permissions carriers.read, carriers.manage, shipments.track (42 -> 45), their grants and new
  descriptions of shipments.read / shipments.manage.

Downgrade (data conversions, documented because the removed values cannot exist in the old schema):
orders SHIPPED / PARTIALLY_SHIPPED go back to PICKED (also in ``order_events``, with the immutability
trigger disabled for the statement); inventory movements SHIPMENT_OUT become ISSUE and RETURN_IN become
RECEIPT (same trick); users with ``carrier_id`` are DEACTIVATED (otherwise they would turn into
internal users when the column disappears); shipped / returned quantities and every shipment,
dispatch and carrier row are dropped with their tables.

Revision ID: 6a1f0c9d2e47
Revises: 389430d4cde6
Create Date: 2026-12-16 23:45:49.002270

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "6a1f0c9d2e47"
down_revision = "389430d4cde6"
branch_labels = None
depends_on = None

NEW_PERMISSIONS = [
    ("carriers.read", "Consultar transportistas"),
    ("carriers.manage", "Crear y modificar transportistas, servicios, cobertura y contactos"),
    ("shipments.track", "Registrar eventos de seguimiento"),
]
ALL_NEW = [code for code, _ in NEW_PERMISSIONS]
ROLE_GRANTS = {
    "SUPER_ADMIN": ALL_NEW,
    "LOGISTICS_ADMIN": ALL_NEW,
    "SUPERVISOR": ["carriers.read", "shipments.track"],
    "DISPATCH_OPERATOR": ["carriers.read", "shipments.track"],
    "AUDITOR": ["carriers.read"],
    "CARRIER": ["shipments.track"],
}
# (code, new description, old description)
DESCRIPTION_CHANGES = [
    (
        "shipments.read",
        "Consultar envíos, paquetes, despachos y seguimiento",
        "Consultar despachos y entregas",
    ),
    (
        "shipments.manage",
        "Crear envíos, paquetes y despachos; confirmar, cancelar y devolver",
        "Gestionar despachos y entregas",
    ),
]

# (sequence, owning table) - the column is always ``number``.
SEQUENCES = [
    ("shipment_number_seq", "shipments"),
    ("package_number_seq", "shipment_packages"),
    ("dispatch_number_seq", "dispatches"),
]

ORDER_STATUSES_V2 = (
    "BACKORDERED",
    "PARTIALLY_RESERVED",
    "RESERVED",
    "IN_PICKING",
    "PARTIALLY_PICKED",
    "PICKED",
    "CANCELLED",
)
ORDER_STATUSES_V3 = (*ORDER_STATUSES_V2[:-1], "PARTIALLY_SHIPPED", "SHIPPED", "CANCELLED")
MOVEMENT_TYPES_V1 = (
    "RECEIPT",
    "ISSUE",
    "ADJUSTMENT",
    "RELOCATION",
    "STATUS_CHANGE",
    "TRANSFER_OUT",
    "TRANSFER_IN",
    "REVERSAL",
)
MOVEMENT_TYPES_V2 = (*MOVEMENT_TYPES_V1, "SHIPMENT_OUT", "RETURN_IN")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _raise(constraint: str, message: str) -> str:
    return (
        f"RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = '{constraint}', "
        f"MESSAGE = '{message}'"
    )


CARRIERS_FUNCTION = f"""
CREATE FUNCTION carriers_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.code IS DISTINCT FROM OLD.code THEN
        {_raise("trg_carriers_code_immutable", "the code of a carrier cannot change")};
    END IF;
    RETURN NEW;
END;
$$
"""

USERS_FUNCTION = f"""
CREATE FUNCTION users_carrier_immutable() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.carrier_id IS DISTINCT FROM OLD.carrier_id THEN
        {_raise("trg_users_carrier_immutable", "users.carrier_id cannot change once created")};
    END IF;
    RETURN NEW;
END;
$$
"""

_DISPATCHED = (
    "'DISPATCHED', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED', 'FAILED_DELIVERY', 'RETURNED'"
)
SHIPMENTS_FUNCTION = f"""
CREATE FUNCTION shipments_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    dispatch_status text;
    allowed boolean;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'PENDING' THEN
            {_raise("trg_shipments_initial_status", "a shipment is created PENDING")};
        END IF;
    ELSE
        IF NEW.order_id IS DISTINCT FROM OLD.order_id
           OR NEW.customer_id IS DISTINCT FROM OLD.customer_id
           OR NEW.warehouse_id IS DISTINCT FROM OLD.warehouse_id
           OR NEW.tracking_code IS DISTINCT FROM OLD.tracking_code
           OR NEW.number IS DISTINCT FROM OLD.number THEN
            {_raise("trg_shipments_identity_immutable", "order, customer, warehouse, number and tracking code of a shipment cannot change")};
        END IF;
        IF NEW.status IS DISTINCT FROM OLD.status THEN
            allowed := CASE OLD.status
                WHEN 'PENDING' THEN NEW.status IN ('READY', 'CANCELLED')
                WHEN 'READY' THEN NEW.status IN ('PENDING', 'CANCELLED', 'DISPATCHED')
                WHEN 'DISPATCHED' THEN NEW.status IN ('IN_TRANSIT', 'RETURNED')
                WHEN 'IN_TRANSIT' THEN NEW.status IN ('OUT_FOR_DELIVERY', 'RETURNED')
                WHEN 'OUT_FOR_DELIVERY' THEN
                    NEW.status IN ('IN_TRANSIT', 'DELIVERED', 'FAILED_DELIVERY', 'RETURNED')
                WHEN 'FAILED_DELIVERY' THEN NEW.status IN ('OUT_FOR_DELIVERY', 'RETURNED')
                ELSE false
            END;
            IF NOT allowed THEN
                {_raise("trg_shipments_status_transition", "invalid shipment status transition")};
            END IF;
        END IF;
    END IF;
    IF NEW.dispatch_id IS NOT NULL THEN
        -- FOR SHARE serializes with a concurrent confirmation / cancellation of the dispatch.
        SELECT status INTO dispatch_status FROM dispatches WHERE id = NEW.dispatch_id FOR SHARE;
        IF (NEW.status = 'READY' AND dispatch_status IS DISTINCT FROM 'OPEN')
           OR (NEW.status IN ({_DISPATCHED}) AND dispatch_status IS DISTINCT FROM 'CONFIRMED') THEN
            {_raise("trg_shipments_dispatch_state", "dispatch status does not match the shipment status")};
        END IF;
    END IF;
    RETURN NEW;
END;
$$
"""

DISPATCHES_FUNCTION = f"""
CREATE FUNCTION dispatches_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'OPEN' THEN
            {_raise("trg_dispatches_initial_status", "a dispatch is created OPEN")};
        END IF;
    ELSIF NEW.status IS DISTINCT FROM OLD.status THEN
        IF OLD.status <> 'OPEN' THEN
            {_raise("trg_dispatches_status_transition", "only an OPEN dispatch can change status")};
        END IF;
        IF NEW.status = 'CANCELLED'
           AND EXISTS (SELECT 1 FROM shipments WHERE dispatch_id = NEW.id) THEN
            {_raise("trg_dispatches_cancel_empty", "release the shipments before cancelling the dispatch")};
        END IF;
        IF NEW.status = 'CONFIRMED'
           AND NOT EXISTS (SELECT 1 FROM shipments WHERE dispatch_id = NEW.id) THEN
            {_raise("trg_dispatches_confirm_empty", "a dispatch needs at least one shipment to be confirmed")};
        END IF;
    END IF;
    RETURN NEW;
END;
$$
"""

# products_integrity_check V3 (389430d4cde6) and V4 (tracking lock also on shipment items).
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
    "category_scope": _raise("trg_products_category_scope", "category belongs to another customer"),
}
_V3_TABLES = (
    "receipt_order_lines",
    "receipt_lines",
    "inventory_balances",
    "inventory_movements",
    "inventory_reservations",
    "operation_request_lines",
    "order_lines",
    "picking_lines",
)
_V4_TABLES = (*_V3_TABLES, "shipment_items")


def _products_function(tables: tuple[str, ...], message: str) -> str:
    return _PRODUCTS_FUNCTION_TEMPLATE.format(
        extra="".join(
            f"\n            OR EXISTS (SELECT 1 FROM {t} WHERE product_id = NEW.id)" for t in tables
        ),
        tracking_locked=_raise("trg_products_tracking_locked", message),
        **_PRODUCTS_RAISES,
    )


PRODUCTS_FUNCTION_V4 = _products_function(
    _V4_TABLES, "tracking type locked: lots, serials, receipts, stock, orders or shipments exist"
)
PRODUCTS_FUNCTION_V3 = _products_function(
    _V3_TABLES, "tracking type locked: lots, serials, receipts, stock, requests or orders exist"
)

# (name, table, timing, function)
TRIGGERS = [
    (
        "trg_carriers_code_immutable",
        "carriers",
        "BEFORE UPDATE OF code",
        "carriers_integrity_check",
    ),
    (
        "trg_users_carrier_immutable",
        "users",
        "BEFORE UPDATE OF carrier_id",
        "users_carrier_immutable",
    ),
    (
        "trg_dispatches_integrity",
        "dispatches",
        "BEFORE INSERT OR UPDATE OF status",
        "dispatches_integrity_check",
    ),
    (
        "trg_shipments_integrity",
        "shipments",
        "BEFORE INSERT OR UPDATE OF status, dispatch_id, order_id, customer_id, warehouse_id, "
        "tracking_code, number",
        "shipments_integrity_check",
    ),
    (
        "trg_shipment_items_tracking",
        "shipment_items",
        "BEFORE INSERT OR UPDATE OF product_id, lot_id, serial_id",
        "inventory_tracking_check",
    ),
    (
        "trg_shipment_tracking_events_immutable",
        "shipment_tracking_events",
        "BEFORE UPDATE OR DELETE",
        "trace_append_only",
    ),
]
# Functions created by this revision (inventory_tracking_check / trace_append_only already exist).
NEW_FUNCTIONS = [
    "carriers_integrity_check",
    "users_carrier_immutable",
    "shipments_integrity_check",
    "dispatches_integrity_check",
]


def _recreate_check(table: str, name: str, expression: str) -> None:
    op.drop_constraint(op.f(name), table, type_="check")
    op.create_check_constraint(op.f(name), table, expression)


def upgrade():
    for sequence, _ in SEQUENCES:
        op.execute(f"CREATE SEQUENCE {sequence} AS bigint")
    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table(
        "carriers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("trade_name", sa.String(length=200), nullable=True),
        sa.Column("tax_id", sa.String(length=30), nullable=True),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("phone", sa.String(length=40), nullable=True),
        sa.Column("address", sa.String(length=300), nullable=True),
        sa.Column("city", sa.String(length=120), nullable=True),
        sa.Column("province", sa.String(length=120), nullable=True),
        sa.Column("country_code", sa.String(length=2), server_default="AR", nullable=False),
        sa.Column("website", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column(
            "integration_type", sa.String(length=10), server_default="MANUAL", nullable=False
        ),
        sa.Column("tracking_url_template", sa.String(length=500), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("row_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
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
            "code ~ '^[A-Z0-9][A-Z0-9_-]{1,19}$'", name=op.f("ck_carriers_code_format")
        ),
        sa.CheckConstraint(
            "country_code ~ '^[A-Z]{2}$'", name=op.f("ck_carriers_country_code_format")
        ),
        sa.CheckConstraint(
            "integration_type IN ('MANUAL', 'API')", name=op.f("ck_carriers_integration_type_valid")
        ),
        sa.CheckConstraint(
            "tracking_url_template IS NULL OR position('{tracking}' IN tracking_url_template) > 0",
            name=op.f("ck_carriers_tracking_url_placeholder"),
        ),
        sa.CheckConstraint("length(trim(name)) > 0", name=op.f("ck_carriers_name_not_blank")),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_carriers_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_carriers_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_carriers")),
        sa.UniqueConstraint("code", name=op.f("uq_carriers_code")),
    )
    with op.batch_alter_table("carriers", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_carriers_is_active"), ["is_active"], unique=False)

    op.create_table(
        "carrier_contacts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("carrier_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("role", sa.String(length=120), nullable=True),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("phone", sa.String(length=40), nullable=True),
        sa.Column("is_primary", sa.Boolean(), server_default=sa.text("false"), nullable=False),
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
        sa.CheckConstraint(
            "NOT is_primary OR is_active", name=op.f("ck_carrier_contacts_primary_must_be_active")
        ),
        sa.CheckConstraint(
            "length(trim(name)) > 0", name=op.f("ck_carrier_contacts_name_not_blank")
        ),
        sa.ForeignKeyConstraint(
            ["carrier_id"],
            ["carriers.id"],
            name=op.f("fk_carrier_contacts_carrier_id_carriers"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_carrier_contacts")),
    )
    with op.batch_alter_table("carrier_contacts", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_carrier_contacts_carrier_id"), ["carrier_id"], unique=False
        )
        batch_op.create_index(
            "uq_carrier_contacts_primary",
            ["carrier_id"],
            unique=True,
            postgresql_where=sa.text("is_primary"),
        )

    op.create_table(
        "carrier_services",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("carrier_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("service_type", sa.String(length=12), server_default="STANDARD", nullable=False),
        sa.Column("max_weight_kg", sa.Numeric(precision=10, scale=3), nullable=True),
        sa.Column("max_packages", sa.Integer(), nullable=True),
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
        sa.CheckConstraint(
            "service_type IN ('STANDARD', 'EXPRESS', 'SAME_DAY', 'FREIGHT', 'PICKUP_POINT')",
            name=op.f("ck_carrier_services_service_type_valid"),
        ),
        sa.CheckConstraint(
            "length(trim(code)) > 0", name=op.f("ck_carrier_services_code_not_blank")
        ),
        sa.CheckConstraint(
            "length(trim(name)) > 0", name=op.f("ck_carrier_services_name_not_blank")
        ),
        sa.CheckConstraint(
            "max_packages IS NULL OR max_packages > 0",
            name=op.f("ck_carrier_services_max_packages_positive"),
        ),
        sa.CheckConstraint(
            "max_weight_kg IS NULL OR max_weight_kg > 0",
            name=op.f("ck_carrier_services_max_weight_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["carrier_id"],
            ["carriers.id"],
            name=op.f("fk_carrier_services_carrier_id_carriers"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_carrier_services")),
        sa.UniqueConstraint("carrier_id", "code", name="uq_carrier_services_carrier_code"),
        sa.UniqueConstraint("id", "carrier_id", name="uq_carrier_services_id_carrier_id"),
    )
    with op.batch_alter_table("carrier_services", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_carrier_services_carrier_id"), ["carrier_id"], unique=False
        )

    op.create_table(
        "carrier_coverage",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("carrier_id", sa.Uuid(), nullable=False),
        sa.Column("country_code", sa.String(length=2), server_default="AR", nullable=False),
        sa.Column("province", sa.String(length=120), nullable=True),
        sa.Column("postal_code_from", sa.String(length=12), nullable=True),
        sa.Column("postal_code_to", sa.String(length=12), nullable=True),
        sa.Column("service_id", sa.Uuid(), nullable=True),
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
            "country_code ~ '^[A-Z]{2}$'", name=op.f("ck_carrier_coverage_country_code_format")
        ),
        sa.CheckConstraint(
            "(postal_code_from IS NULL) = (postal_code_to IS NULL) AND (postal_code_from IS NULL OR CASE WHEN postal_code_from ~ '^[0-9]+$' AND postal_code_to ~ '^[0-9]+$' THEN postal_code_from::numeric <= postal_code_to::numeric ELSE postal_code_from <= postal_code_to END)",
            name=op.f("ck_carrier_coverage_postal_range_coherent"),
        ),
        sa.CheckConstraint(
            "postal_code_from IS NULL OR (length(trim(postal_code_from)) > 0 AND length(trim(postal_code_to)) > 0)",
            name=op.f("ck_carrier_coverage_postal_codes_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["carrier_id"],
            ["carriers.id"],
            name=op.f("fk_carrier_coverage_carrier_id_carriers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["service_id", "carrier_id"],
            ["carrier_services.id", "carrier_services.carrier_id"],
            name="fk_carrier_coverage_service_carrier",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_carrier_coverage")),
    )
    with op.batch_alter_table("carrier_coverage", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_carrier_coverage_carrier_id"), ["carrier_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_carrier_coverage_service_id"), ["service_id"], unique=False
        )

    op.create_table(
        "dispatches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('DSP-'::text, nextval('dispatch_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("carrier_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="OPEN", nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("responsible_id", sa.Uuid(), nullable=True),
        sa.Column("vehicle_plate", sa.String(length=20), nullable=True),
        sa.Column("driver_name", sa.String(length=120), nullable=True),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("cancelled_reason", sa.String(length=500), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("row_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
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
            "(status = 'CANCELLED') = (cancelled_at IS NOT NULL) AND (status <> 'CANCELLED' OR cancelled_reason IS NOT NULL) AND (status = 'CANCELLED' OR cancelled_reason IS NULL)",
            name=op.f("ck_dispatches_cancelled_coherent"),
        ),
        sa.CheckConstraint(
            "(status = 'CONFIRMED') = (dispatched_at IS NOT NULL) AND (status = 'CONFIRMED') = (responsible_id IS NOT NULL)",
            name=op.f("ck_dispatches_confirmed_coherent"),
        ),
        sa.CheckConstraint(
            "status IN ('OPEN', 'CONFIRMED', 'CANCELLED')", name=op.f("ck_dispatches_status_valid")
        ),
        sa.CheckConstraint(
            "driver_name IS NULL OR length(trim(driver_name)) > 0",
            name=op.f("ck_dispatches_driver_name_not_blank"),
        ),
        sa.CheckConstraint(
            "vehicle_plate IS NULL OR length(trim(vehicle_plate)) > 0",
            name=op.f("ck_dispatches_vehicle_plate_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["carrier_id"],
            ["carriers.id"],
            name=op.f("fk_dispatches_carrier_id_carriers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_dispatches_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["responsible_id"],
            ["users.id"],
            name=op.f("fk_dispatches_responsible_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_dispatches_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"],
            ["warehouses.id"],
            name=op.f("fk_dispatches_warehouse_id_warehouses"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dispatches")),
        sa.UniqueConstraint(
            "id", "warehouse_id", "carrier_id", name="uq_dispatches_id_warehouse_carrier"
        ),
        sa.UniqueConstraint("number", name=op.f("uq_dispatches_number")),
    )
    with op.batch_alter_table("dispatches", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_dispatches_carrier_id"), ["carrier_id"], unique=False)
        batch_op.create_index(
            "ix_dispatches_carrier_status", ["carrier_id", "status"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_dispatches_responsible_id"), ["responsible_id"], unique=False
        )
        batch_op.create_index(
            "ix_dispatches_status_created", ["status", "created_at"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_dispatches_warehouse_id"), ["warehouse_id"], unique=False
        )
        batch_op.create_index(
            "ix_dispatches_warehouse_status", ["warehouse_id", "status"], unique=False
        )

    op.create_table(
        "dispatch_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("dispatch_id", sa.Uuid(), nullable=False),
        sa.Column("document_type", sa.String(length=12), server_default="OTRO", nullable=False),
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
            name=op.f("ck_dispatch_documents_content_type_valid"),
        ),
        sa.CheckConstraint(
            "document_type IN ('REMITO', 'GUIA', 'MANIFIESTO', 'OTRO')",
            name=op.f("ck_dispatch_documents_document_type_valid"),
        ),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_dispatch_documents_sha256_format")
        ),
        sa.CheckConstraint(
            "length(trim(file_name)) > 0", name=op.f("ck_dispatch_documents_file_name_not_blank")
        ),
        sa.CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760",
            name=op.f("ck_dispatch_documents_size_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["dispatch_id"],
            ["dispatches.id"],
            name=op.f("fk_dispatch_documents_dispatch_id_dispatches"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by_id"],
            ["users.id"],
            name=op.f("fk_dispatch_documents_uploaded_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dispatch_documents")),
        sa.UniqueConstraint("stored_name", name=op.f("uq_dispatch_documents_stored_name")),
    )
    with op.batch_alter_table("dispatch_documents", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_dispatch_documents_dispatch_id"), ["dispatch_id"], unique=False
        )

    op.create_table(
        "shipments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('ENV-'::text, nextval('shipment_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("tracking_code", sa.String(length=12), nullable=False),
        sa.Column("external_reference", sa.String(length=100), nullable=True),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("carrier_id", sa.Uuid(), nullable=True),
        sa.Column("carrier_service_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="PENDING", nullable=False),
        sa.Column("destination", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("dispatch_id", sa.Uuid(), nullable=True),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "total_weight_kg",
            sa.Numeric(precision=12, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("packages_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("cancelled_reason", sa.String(length=500), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("returned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("returned_reason", sa.String(length=500), nullable=True),
        sa.Column("returned_location_id", sa.Uuid(), nullable=True),
        sa.Column("row_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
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
            "(status = 'CANCELLED') = (cancelled_at IS NOT NULL) AND (status <> 'CANCELLED' OR cancelled_reason IS NOT NULL) AND (status = 'CANCELLED' OR cancelled_reason IS NULL)",
            name=op.f("ck_shipments_cancelled_coherent"),
        ),
        sa.CheckConstraint(
            "(status = 'RETURNED') = (returned_at IS NOT NULL) AND (returned_at IS NULL) = (returned_reason IS NULL) AND (returned_at IS NULL) = (returned_location_id IS NULL)",
            name=op.f("ck_shipments_returned_coherent"),
        ),
        sa.CheckConstraint(
            "(status IN ('PENDING', 'CANCELLED') AND dispatch_id IS NULL AND dispatched_at IS NULL) OR (status = 'READY' AND dispatched_at IS NULL) OR (status IN ('DISPATCHED', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED', 'FAILED_DELIVERY', 'RETURNED') AND dispatch_id IS NOT NULL AND dispatched_at IS NOT NULL)",
            name=op.f("ck_shipments_status_dispatch_coherent"),
        ),
        sa.CheckConstraint(
            "destination IS NULL OR jsonb_typeof(destination) = 'object'",
            name=op.f("ck_shipments_destination_is_object"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'READY', 'DISPATCHED', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED', 'FAILED_DELIVERY', 'RETURNED', 'CANCELLED')",
            name=op.f("ck_shipments_status_valid"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('READY', 'DISPATCHED', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED', 'FAILED_DELIVERY', 'RETURNED') OR carrier_id IS NOT NULL",
            name=op.f("ck_shipments_carrier_required_from_ready"),
        ),
        sa.CheckConstraint(
            "tracking_code ~ '^TRC[A-Z0-9]{9}$'", name=op.f("ck_shipments_tracking_code_format")
        ),
        sa.CheckConstraint(
            "carrier_service_id IS NULL OR carrier_id IS NOT NULL",
            name=op.f("ck_shipments_service_requires_carrier"),
        ),
        sa.CheckConstraint(
            "dispatch_id IS NULL OR carrier_id IS NOT NULL",
            name=op.f("ck_shipments_dispatch_requires_carrier"),
        ),
        sa.CheckConstraint(
            "external_reference IS NULL OR length(trim(external_reference)) > 0",
            name=op.f("ck_shipments_external_reference_not_blank"),
        ),
        sa.CheckConstraint(
            "packages_count >= 0", name=op.f("ck_shipments_packages_count_not_negative")
        ),
        sa.CheckConstraint("total_weight_kg >= 0", name=op.f("ck_shipments_weight_not_negative")),
        sa.ForeignKeyConstraint(
            ["carrier_id"],
            ["carriers.id"],
            name=op.f("fk_shipments_carrier_id_carriers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["carrier_service_id", "carrier_id"],
            ["carrier_services.id", "carrier_services.carrier_id"],
            name="fk_shipments_service_carrier",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_shipments_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_shipments_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["dispatch_id", "warehouse_id", "carrier_id"],
            ["dispatches.id", "dispatches.warehouse_id", "dispatches.carrier_id"],
            name="fk_shipments_dispatch_scope",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_id", "customer_id", "warehouse_id"],
            ["orders.id", "orders.customer_id", "orders.warehouse_id"],
            name="fk_shipments_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["returned_location_id", "warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_shipments_returned_location_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_shipments_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"],
            ["warehouses.id"],
            name=op.f("fk_shipments_warehouse_id_warehouses"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shipments")),
        sa.UniqueConstraint("id", "customer_id", "order_id", name="uq_shipments_id_customer_order"),
        sa.UniqueConstraint("id", "customer_id", name="uq_shipments_id_customer_id"),
        sa.UniqueConstraint("number", name=op.f("uq_shipments_number")),
        sa.UniqueConstraint("tracking_code", name=op.f("uq_shipments_tracking_code")),
    )
    with op.batch_alter_table("shipments", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_shipments_carrier_id"), ["carrier_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_shipments_carrier_service_id"), ["carrier_service_id"], unique=False
        )
        batch_op.create_index("ix_shipments_carrier_status", ["carrier_id", "status"], unique=False)
        batch_op.create_index(
            "ix_shipments_customer_created", ["customer_id", "created_at"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_shipments_customer_id"), ["customer_id"], unique=False)
        batch_op.create_index(
            "ix_shipments_customer_status", ["customer_id", "status"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_shipments_dispatch_id"), ["dispatch_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_shipments_order_id"), ["order_id"], unique=False)
        batch_op.create_index("ix_shipments_status_created", ["status", "created_at"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_shipments_warehouse_id"), ["warehouse_id"], unique=False
        )
        batch_op.create_index(
            "ix_shipments_warehouse_status", ["warehouse_id", "status"], unique=False
        )

    op.create_table(
        "shipment_packages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('BUL-'::text, nextval('package_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("package_type", sa.String(length=10), server_default="BOX", nullable=False),
        sa.Column("weight_kg", sa.Numeric(precision=10, scale=3), nullable=False),
        sa.Column("length_cm", sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column("width_cm", sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column("height_cm", sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column("volume_m3", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column("label", sa.String(length=100), nullable=True),
        sa.Column("row_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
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
            "package_type IN ('BOX', 'PALLET', 'ENVELOPE', 'BAG', 'OTHER')",
            name=op.f("ck_shipment_packages_package_type_valid"),
        ),
        sa.CheckConstraint(
            "height_cm IS NULL OR height_cm > 0", name=op.f("ck_shipment_packages_height_positive")
        ),
        sa.CheckConstraint(
            "label IS NULL OR length(trim(label)) > 0",
            name=op.f("ck_shipment_packages_label_not_blank"),
        ),
        sa.CheckConstraint(
            "length_cm IS NULL OR length_cm > 0", name=op.f("ck_shipment_packages_length_positive")
        ),
        sa.CheckConstraint(
            "volume_m3 IS NULL OR (volume_m3 > 0 AND length_cm IS NOT NULL AND width_cm IS NOT NULL AND height_cm IS NOT NULL)",
            name=op.f("ck_shipment_packages_volume_coherent"),
        ),
        sa.CheckConstraint("weight_kg > 0", name=op.f("ck_shipment_packages_weight_positive")),
        sa.CheckConstraint(
            "width_cm IS NULL OR width_cm > 0", name=op.f("ck_shipment_packages_width_positive")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_shipment_packages_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_shipment_packages_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["shipment_id", "customer_id"],
            ["shipments.id", "shipments.customer_id"],
            name="fk_shipment_packages_shipment_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_shipment_packages_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shipment_packages")),
        sa.UniqueConstraint("id", "shipment_id", name="uq_shipment_packages_id_shipment_id"),
        sa.UniqueConstraint("number", name=op.f("uq_shipment_packages_number")),
    )
    with op.batch_alter_table("shipment_packages", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_shipment_packages_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_shipment_packages_shipment_id"), ["shipment_id"], unique=False
        )

    op.create_table(
        "shipment_tracking_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "event_type", sa.String(length=15), server_default="STATUS_CHANGE", nullable=False
        ),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("location_text", sa.String(length=200), nullable=True),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("source", sa.String(length=12), server_default="SYSTEM", nullable=False),
        sa.Column("recorded_by_id", sa.Uuid(), nullable=True),
        sa.Column("external_event_id", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "event_type IN ('STATUS_CHANGE', 'NOTE', 'EXTERNAL_UPDATE')",
            name=op.f("ck_shipment_tracking_events_event_type_valid"),
        ),
        sa.CheckConstraint(
            "external_event_id IS NULL OR (source = 'CARRIER_API' AND length(trim(external_event_id)) > 0)",
            name=op.f("ck_shipment_tracking_events_external_requires_api"),
        ),
        sa.CheckConstraint(
            "source IN ('MANUAL', 'CARRIER_USER', 'CARRIER_API', 'SYSTEM')",
            name=op.f("ck_shipment_tracking_events_source_valid"),
        ),
        sa.CheckConstraint(
            "source NOT IN ('MANUAL', 'CARRIER_USER') OR recorded_by_id IS NOT NULL",
            name=op.f("ck_shipment_tracking_events_recorded_by_required"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'READY', 'DISPATCHED', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED', 'FAILED_DELIVERY', 'RETURNED', 'CANCELLED')",
            name=op.f("ck_shipment_tracking_events_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_shipment_tracking_events_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_id"],
            ["users.id"],
            name=op.f("fk_shipment_tracking_events_recorded_by_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["shipment_id", "customer_id"],
            ["shipments.id", "shipments.customer_id"],
            name="fk_shipment_tracking_events_shipment_owner",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shipment_tracking_events")),
        sa.UniqueConstraint(
            "shipment_id", "external_event_id", name="uq_shipment_tracking_events_shipment_external"
        ),
    )
    with op.batch_alter_table("shipment_tracking_events", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_shipment_tracking_events_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            "ix_shipment_tracking_events_shipment_occurred",
            ["shipment_id", "occurred_at"],
            unique=False,
        )

    op.create_table(
        "shipment_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("package_id", sa.Uuid(), nullable=False),
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("order_line_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("serial_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=18, scale=3), nullable=False),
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
        sa.CheckConstraint("quantity > 0", name=op.f("ck_shipment_items_quantity_positive")),
        sa.CheckConstraint(
            "serial_id IS NULL OR quantity = 1", name=op.f("ck_shipment_items_serial_single_unit")
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_shipment_items_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["lot_id", "product_id"],
            ["product_lots.id", "product_lots.product_id"],
            name="fk_shipment_items_lot_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_line_id", "order_id", "product_id"],
            ["order_lines.id", "order_lines.order_id", "order_lines.product_id"],
            name="fk_shipment_items_order_line_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["package_id", "shipment_id"],
            ["shipment_packages.id", "shipment_packages.shipment_id"],
            name="fk_shipment_items_package_shipment",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_shipment_items_product_owner",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["serial_id", "product_id"],
            ["product_serials.id", "product_serials.product_id"],
            name="fk_shipment_items_serial_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["shipment_id", "customer_id", "order_id"],
            ["shipments.id", "shipments.customer_id", "shipments.order_id"],
            name="fk_shipment_items_shipment_owner",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shipment_items")),
    )
    with op.batch_alter_table("shipment_items", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_shipment_items_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_shipment_items_lot_id"), ["lot_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_shipment_items_order_id"), ["order_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_shipment_items_order_line_id"), ["order_line_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_shipment_items_package_id"), ["package_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_shipment_items_product_id"), ["product_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_shipment_items_serial_id"), ["serial_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_shipment_items_shipment_id"), ["shipment_id"], unique=False
        )
        batch_op.create_index(
            "uq_shipment_items_package_line_lot_serial",
            ["package_id", "order_line_id", "lot_id", "serial_id"],
            unique=True,
            postgresql_nulls_not_distinct=True,
        )
        batch_op.create_index(
            "uq_shipment_items_shipment_serial",
            ["shipment_id", "serial_id"],
            unique=True,
            postgresql_where=sa.text("serial_id IS NOT NULL"),
        )

    with op.batch_alter_table("order_lines", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "shipped_quantity",
                sa.Numeric(precision=18, scale=3),
                server_default=sa.text("0"),
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column(
                "returned_quantity",
                sa.Numeric(precision=18, scale=3),
                server_default=sa.text("0"),
                nullable=False,
            )
        )

    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("carrier_id", sa.Uuid(), nullable=True))
        batch_op.create_index(batch_op.f("ix_users_carrier_id"), ["carrier_id"], unique=False)
        batch_op.create_foreign_key(
            batch_op.f("fk_users_carrier_id_carriers"),
            "carriers",
            ["carrier_id"],
            ["id"],
            ondelete="RESTRICT",
        )

    # ### end Alembic commands ###

    for sequence, table in SEQUENCES:
        op.execute(f"ALTER SEQUENCE {sequence} OWNED BY {table}.number")

    # --- CHECK constraints of existing tables -----------------------------------------------------
    op.create_check_constraint(
        op.f("ck_users_scope_exclusive"), "users", "customer_id IS NULL OR carrier_id IS NULL"
    )
    op.create_check_constraint(
        op.f("ck_order_lines_shipped_not_negative"), "order_lines", "shipped_quantity >= 0"
    )
    op.create_check_constraint(
        op.f("ck_order_lines_returned_not_negative"), "order_lines", "returned_quantity >= 0"
    )
    op.create_check_constraint(
        op.f("ck_order_lines_shipped_within_picked"),
        "order_lines",
        "shipped_quantity <= picked_quantity",
    )
    op.create_check_constraint(
        op.f("ck_order_lines_returned_within_shipped"),
        "order_lines",
        "returned_quantity <= shipped_quantity",
    )
    _recreate_check("orders", "ck_orders_status_valid", _in("status", ORDER_STATUSES_V3))
    _recreate_check(
        "order_events",
        "ck_order_events_from_status_valid",
        "from_status IS NULL OR " + _in("from_status", ORDER_STATUSES_V3),
    )
    _recreate_check(
        "order_events",
        "ck_order_events_to_status_valid",
        "to_status IS NULL OR " + _in("to_status", ORDER_STATUSES_V3),
    )
    _recreate_check(
        "inventory_movements",
        "ck_inventory_movements_movement_type_valid",
        _in("movement_type", MOVEMENT_TYPES_V2),
    )
    op.create_check_constraint(
        op.f("ck_inventory_movements_shipment_sides"),
        "inventory_movements",
        "movement_type NOT IN ('SHIPMENT_OUT', 'RETURN_IN') "
        "OR (movement_type = 'SHIPMENT_OUT' "
        "AND from_location_id IS NOT NULL AND to_location_id IS NULL) "
        "OR (movement_type = 'RETURN_IN' "
        "AND to_location_id IS NOT NULL AND from_location_id IS NULL)",
    )

    # --- Triggers ------------------------------------------------------------------------------------
    for function in (CARRIERS_FUNCTION, USERS_FUNCTION, SHIPMENTS_FUNCTION, DISPATCHES_FUNCTION):
        op.execute(function)
    for name, table, timing, function in TRIGGERS:
        op.execute(
            f"CREATE TRIGGER {name} {timing} ON {table} FOR EACH ROW EXECUTE FUNCTION {function}()"
        )
    op.execute(PRODUCTS_FUNCTION_V4)

    # --- Reference data -------------------------------------------------------------------------------
    permissions = sa.table(
        "permissions", sa.column("code", sa.String), sa.column("description", sa.String)
    )
    op.bulk_insert(permissions, [{"code": c, "description": d} for c, d in NEW_PERMISSIONS])
    for code, new_description, _ in DESCRIPTION_CHANGES:
        op.execute(
            permissions.update()
            .where(permissions.c.code == code)
            .values(description=new_description)
        )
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
    permissions = sa.table(
        "permissions", sa.column("code", sa.String), sa.column("description", sa.String)
    )
    for code, _, old_description in DESCRIPTION_CHANGES:
        op.execute(
            permissions.update()
            .where(permissions.c.code == code)
            .values(description=old_description)
        )

    op.execute(PRODUCTS_FUNCTION_V3)
    for name, table, _, _ in TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {name} ON {table}")
    for function in NEW_FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {function}()")

    # Data that the previous schema cannot represent (documented in the module docstring).
    op.execute("UPDATE users SET is_active = false WHERE carrier_id IS NOT NULL")
    op.drop_constraint(
        op.f("ck_inventory_movements_shipment_sides"), "inventory_movements", type_="check"
    )
    op.execute("ALTER TABLE inventory_movements DISABLE TRIGGER trg_inventory_movements_immutable")
    op.execute(
        "UPDATE inventory_movements SET movement_type = 'ISSUE' WHERE movement_type = 'SHIPMENT_OUT'"
    )
    op.execute(
        "UPDATE inventory_movements SET movement_type = 'RECEIPT' WHERE movement_type = 'RETURN_IN'"
    )
    op.execute("ALTER TABLE inventory_movements ENABLE TRIGGER trg_inventory_movements_immutable")
    _recreate_check(
        "inventory_movements",
        "ck_inventory_movements_movement_type_valid",
        _in("movement_type", MOVEMENT_TYPES_V1),
    )
    op.execute(
        "UPDATE orders SET status = 'PICKED' WHERE status IN ('PARTIALLY_SHIPPED', 'SHIPPED')"
    )
    op.execute("ALTER TABLE order_events DISABLE TRIGGER trg_order_events_immutable")
    for column in ("from_status", "to_status"):
        op.execute(
            f"UPDATE order_events SET {column} = 'PICKED' "
            f"WHERE {column} IN ('PARTIALLY_SHIPPED', 'SHIPPED')"
        )
    op.execute("ALTER TABLE order_events ENABLE TRIGGER trg_order_events_immutable")
    _recreate_check("orders", "ck_orders_status_valid", _in("status", ORDER_STATUSES_V2))
    _recreate_check(
        "order_events",
        "ck_order_events_from_status_valid",
        "from_status IS NULL OR " + _in("from_status", ORDER_STATUSES_V2),
    )
    _recreate_check(
        "order_events",
        "ck_order_events_to_status_valid",
        "to_status IS NULL OR " + _in("to_status", ORDER_STATUSES_V2),
    )
    for name in (
        "shipped_within_picked",
        "returned_within_shipped",
        "returned_not_negative",
        "shipped_not_negative",
    ):
        op.drop_constraint(op.f(f"ck_order_lines_{name}"), "order_lines", type_="check")
    op.drop_constraint(op.f("ck_users_scope_exclusive"), "users", type_="check")

    # ### commands auto generated by Alembic - please adjust! ###
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_users_carrier_id_carriers"), type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_users_carrier_id"))
        batch_op.drop_column("carrier_id")

    with op.batch_alter_table("order_lines", schema=None) as batch_op:
        batch_op.drop_column("returned_quantity")
        batch_op.drop_column("shipped_quantity")

    with op.batch_alter_table("shipment_items", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_shipment_items_shipment_serial", postgresql_where=sa.text("serial_id IS NOT NULL")
        )
        batch_op.drop_index(
            "uq_shipment_items_package_line_lot_serial", postgresql_nulls_not_distinct=True
        )
        batch_op.drop_index(batch_op.f("ix_shipment_items_shipment_id"))
        batch_op.drop_index(batch_op.f("ix_shipment_items_serial_id"))
        batch_op.drop_index(batch_op.f("ix_shipment_items_product_id"))
        batch_op.drop_index(batch_op.f("ix_shipment_items_package_id"))
        batch_op.drop_index(batch_op.f("ix_shipment_items_order_line_id"))
        batch_op.drop_index(batch_op.f("ix_shipment_items_order_id"))
        batch_op.drop_index(batch_op.f("ix_shipment_items_lot_id"))
        batch_op.drop_index(batch_op.f("ix_shipment_items_customer_id"))

    op.drop_table("shipment_items")
    with op.batch_alter_table("shipment_tracking_events", schema=None) as batch_op:
        batch_op.drop_index("ix_shipment_tracking_events_shipment_occurred")
        batch_op.drop_index(batch_op.f("ix_shipment_tracking_events_customer_id"))

    op.drop_table("shipment_tracking_events")
    with op.batch_alter_table("shipment_packages", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_shipment_packages_shipment_id"))
        batch_op.drop_index(batch_op.f("ix_shipment_packages_customer_id"))

    op.drop_table("shipment_packages")
    with op.batch_alter_table("shipments", schema=None) as batch_op:
        batch_op.drop_index("ix_shipments_warehouse_status")
        batch_op.drop_index(batch_op.f("ix_shipments_warehouse_id"))
        batch_op.drop_index("ix_shipments_status_created")
        batch_op.drop_index(batch_op.f("ix_shipments_order_id"))
        batch_op.drop_index(batch_op.f("ix_shipments_dispatch_id"))
        batch_op.drop_index("ix_shipments_customer_status")
        batch_op.drop_index(batch_op.f("ix_shipments_customer_id"))
        batch_op.drop_index("ix_shipments_customer_created")
        batch_op.drop_index("ix_shipments_carrier_status")
        batch_op.drop_index(batch_op.f("ix_shipments_carrier_service_id"))
        batch_op.drop_index(batch_op.f("ix_shipments_carrier_id"))

    op.drop_table("shipments")
    with op.batch_alter_table("dispatch_documents", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_dispatch_documents_dispatch_id"))

    op.drop_table("dispatch_documents")
    with op.batch_alter_table("dispatches", schema=None) as batch_op:
        batch_op.drop_index("ix_dispatches_warehouse_status")
        batch_op.drop_index(batch_op.f("ix_dispatches_warehouse_id"))
        batch_op.drop_index("ix_dispatches_status_created")
        batch_op.drop_index(batch_op.f("ix_dispatches_responsible_id"))
        batch_op.drop_index("ix_dispatches_carrier_status")
        batch_op.drop_index(batch_op.f("ix_dispatches_carrier_id"))

    op.drop_table("dispatches")
    with op.batch_alter_table("carrier_coverage", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_carrier_coverage_service_id"))
        batch_op.drop_index(batch_op.f("ix_carrier_coverage_carrier_id"))

    op.drop_table("carrier_coverage")
    with op.batch_alter_table("carrier_services", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_carrier_services_carrier_id"))

    op.drop_table("carrier_services")
    with op.batch_alter_table("carrier_contacts", schema=None) as batch_op:
        batch_op.drop_index("uq_carrier_contacts_primary", postgresql_where=sa.text("is_primary"))
        batch_op.drop_index(batch_op.f("ix_carrier_contacts_carrier_id"))

    op.drop_table("carrier_contacts")
    with op.batch_alter_table("carriers", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_carriers_is_active"))

    op.drop_table("carriers")
    # ### end Alembic commands ###
    for sequence, _ in SEQUENCES:
        op.execute(f"DROP SEQUENCE IF EXISTS {sequence}")
