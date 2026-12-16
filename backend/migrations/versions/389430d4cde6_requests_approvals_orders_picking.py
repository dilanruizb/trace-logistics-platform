"""operation requests, approvals, orders, order history and picking

Etapa 5. Besides the tables, this revision installs:

- One sequence per document type, owned by the ``number`` column: ``SOL-`` (operation
  requests), ``PED-`` (orders), ``PICK-`` (picking orders), ``DPK-`` (picking differences).
- Append-only tables ``request_approvals`` and ``order_events`` (triggers
  ``trg_request_approvals_immutable`` / ``trg_order_events_immutable``).
- Tracking type (lot / serial) coherent with the product on ``picking_lines`` and
  ``picking_differences`` (``inventory_tracking_check`` from c33d2ddfd479).
- ``products_integrity_check`` now also locks the tracking type once the product appears in request,
  order or picking lines.
- The default global approval policy (requires 1 approval, no self-approval).
- New permissions and their system-role grants; ``orders.create`` gets a new description.

Every trigger error is ``check_violation`` (SQLSTATE 23514) with ``CONSTRAINT = 'trg_...'``.

Revision ID: 389430d4cde6
Revises: c33d2ddfd479
Create Date: 2026-12-16 16:13:20.887415

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "389430d4cde6"
down_revision = "c33d2ddfd479"
branch_labels = None
depends_on = None

NEW_PERMISSIONS = [
    ("requests.read", "Consultar solicitudes y sus adjuntos"),
    ("approvals.decide", "Aprobar o rechazar solicitudes"),
    ("approvals.manage", "Configurar políticas de aprobación"),
    ("orders.read", "Consultar pedidos, su historial y disponibilidad"),
    ("orders.manage", "Reasignar stock, cerrar faltantes y cancelar pedidos"),
    ("picking.read", "Consultar órdenes de preparación"),
    ("picking.manage", "Crear, asignar y cancelar órdenes de preparación"),
    ("picking.execute", "Iniciar y confirmar la preparación"),
]
ALL_NEW = [code for code, _ in NEW_PERMISSIONS]
ROLE_GRANTS = {
    "SUPER_ADMIN": ALL_NEW,
    "LOGISTICS_ADMIN": ALL_NEW,
    # Everything except approvals.manage.
    "SUPERVISOR": [code for code in ALL_NEW if code != "approvals.manage"],
    "RECEIVING_OPERATOR": ["requests.read"],
    "WAREHOUSE_OPERATOR": ["orders.read", "picking.read", "picking.execute"],
    "PICKER": ["orders.read", "picking.read", "picking.execute"],
    "DISPATCH_OPERATOR": ["orders.read", "picking.read"],
    "AUDITOR": ["requests.read", "orders.read", "picking.read"],
    "CUSTOMER_USER": ["requests.read", "orders.read"],
}

ORDERS_CREATE_DESCRIPTION = ("Crear pedidos", "Crear y gestionar solicitudes de pedidos")

# (sequence, owning table) — the column is always ``number``.
SEQUENCES = [
    ("operation_request_number_seq", "operation_requests"),
    ("order_number_seq", "orders"),
    ("picking_order_number_seq", "picking_orders"),
    ("picking_difference_number_seq", "picking_differences"),
]


def _raise(constraint: str, message: str) -> str:
    return (
        f"RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = '{constraint}', "
        f"MESSAGE = '{message}'"
    )


APPEND_ONLY_FUNCTION = """
CREATE FUNCTION trace_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION USING ERRCODE = 'check_violation',
        CONSTRAINT = 'trg_' || TG_TABLE_NAME || '_immutable',
        MESSAGE = TG_TABLE_NAME || ' rows are immutable';
END;
$$
"""

# products_integrity_check (c33d2ddfd479) with the tracking lock extended to request, order and
# picking lines. V2 is restored on downgrade.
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
_V2_TABLES = (
    "receipt_order_lines",
    "receipt_lines",
    "inventory_balances",
    "inventory_movements",
    "inventory_reservations",
)
_V3_TABLES = (*_V2_TABLES, "operation_request_lines", "order_lines", "picking_lines")


def _products_function(tables: tuple[str, ...], message: str) -> str:
    return _PRODUCTS_FUNCTION_TEMPLATE.format(
        extra="".join(
            f"\n            OR EXISTS (SELECT 1 FROM {t} WHERE product_id = NEW.id)" for t in tables
        ),
        tracking_locked=_raise("trg_products_tracking_locked", message),
        **_PRODUCTS_RAISES,
    )


PRODUCTS_FUNCTION_V3 = _products_function(
    _V3_TABLES, "tracking type locked: lots, serials, receipts, stock, requests or orders exist"
)
PRODUCTS_FUNCTION_V2 = _products_function(
    _V2_TABLES, "tracking type locked: lots, serials, receipts or stock exist"
)

TRIGGERS = [
    (
        "trg_request_approvals_immutable",
        "request_approvals",
        "BEFORE UPDATE OR DELETE",
        "trace_append_only",
    ),
    (
        "trg_order_events_immutable",
        "order_events",
        "BEFORE UPDATE OR DELETE",
        "trace_append_only",
    ),
    (
        "trg_picking_lines_tracking",
        "picking_lines",
        "BEFORE INSERT OR UPDATE OF product_id, lot_id, serial_id",
        "inventory_tracking_check",
    ),
    (
        "trg_picking_differences_tracking",
        "picking_differences",
        "BEFORE INSERT OR UPDATE OF product_id, lot_id, serial_id",
        "inventory_tracking_check",
    ),
]

DEFAULT_POLICY = """
INSERT INTO approval_policies
    (id, customer_id, request_type, requires_approval, required_approvals, allow_self_approval,
     is_active)
VALUES (gen_random_uuid(), NULL, NULL, true, 1, false, true)
"""


def upgrade():
    for sequence, _ in SEQUENCES:
        op.execute(f"CREATE SEQUENCE {sequence} AS bigint")
    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table(
        "approval_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("request_type", sa.String(length=10), nullable=True),
        sa.Column(
            "requires_approval", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "required_approvals", sa.SmallInteger(), server_default=sa.text("1"), nullable=False
        ),
        sa.Column(
            "allow_self_approval", sa.Boolean(), server_default=sa.text("false"), nullable=False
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
            "request_type IS NULL OR request_type IN ('DISPATCH', 'PICKUP', 'INBOUND')",
            name=op.f("ck_approval_policies_request_type_valid"),
        ),
        sa.CheckConstraint(
            "required_approvals BETWEEN 1 AND 3",
            name=op.f("ck_approval_policies_required_approvals_range"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_approval_policies_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_approval_policies_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_approval_policies_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_policies")),
    )
    with op.batch_alter_table("approval_policies", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_approval_policies_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            "uq_approval_policies_active_scope",
            ["customer_id", "request_type"],
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=sa.text("is_active"),
        )

    op.create_table(
        "operation_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('SOL-'::text, nextval('operation_request_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("request_type", sa.String(length=10), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("priority", sa.String(length=10), server_default="NORMAL", nullable=False),
        sa.Column("required_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=12), server_default="DRAFT", nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("requested_by_id", sa.Uuid(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("destination", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("supplier_name", sa.String(length=200), nullable=True),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("required_approvals", sa.SmallInteger(), nullable=True),
        sa.Column("self_approval_allowed", sa.Boolean(), nullable=True),
        sa.Column("rejection_reason", sa.String(length=500), nullable=True),
        sa.Column("cancelled_reason", sa.String(length=500), nullable=True),
        sa.Column("withdrawn_reason", sa.String(length=500), nullable=True),
        sa.Column("receipt_order_id", sa.Uuid(), nullable=True),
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
            "(receipt_order_id IS NOT NULL) = (request_type = 'INBOUND' AND status = 'CONVERTED')",
            name=op.f("ck_operation_requests_receipt_order_matches_type"),
        ),
        sa.CheckConstraint(
            "(request_type <> 'DISPATCH' OR destination IS NOT NULL) AND (request_type <> 'INBOUND' OR destination IS NULL)",
            name=op.f("ck_operation_requests_destination_matches_type"),
        ),
        sa.CheckConstraint(
            "(request_type = 'INBOUND') = (supplier_name IS NOT NULL) AND (supplier_name IS NULL OR length(trim(supplier_name)) > 0)",
            name=op.f("ck_operation_requests_supplier_name_matches_type"),
        ),
        sa.CheckConstraint(
            "(required_approvals IS NULL) = (self_approval_allowed IS NULL) AND (required_approvals IS NULL OR required_approvals BETWEEN 0 AND 3) AND (status <> 'DRAFT' OR required_approvals IS NULL) AND (status NOT IN ('SUBMITTED', 'APPROVED', 'CONVERTED', 'REJECTED') OR (required_approvals IS NOT NULL AND submitted_at IS NOT NULL))",
            name=op.f("ck_operation_requests_frozen_policy_coherent"),
        ),
        sa.CheckConstraint(
            "(status = 'CANCELLED') = (cancelled_reason IS NOT NULL)",
            name=op.f("ck_operation_requests_cancelled_coherent"),
        ),
        sa.CheckConstraint(
            "(status = 'REJECTED') = (rejection_reason IS NOT NULL)",
            name=op.f("ck_operation_requests_rejection_coherent"),
        ),
        sa.CheckConstraint(
            "destination IS NULL OR jsonb_typeof(destination) = 'object'",
            name=op.f("ck_operation_requests_destination_is_object"),
        ),
        sa.CheckConstraint(
            "priority IN ('LOW', 'NORMAL', 'HIGH', 'URGENT')",
            name=op.f("ck_operation_requests_priority_valid"),
        ),
        sa.CheckConstraint(
            "request_type IN ('DISPATCH', 'PICKUP', 'INBOUND')",
            name=op.f("ck_operation_requests_request_type_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED', 'APPROVED', 'CONVERTED', 'REJECTED', 'CANCELLED')",
            name=op.f("ck_operation_requests_status_valid"),
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_operation_requests_version_positive")),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_operation_requests_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_operation_requests_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["receipt_order_id", "customer_id", "warehouse_id"],
            ["receipt_orders.id", "receipt_orders.customer_id", "receipt_orders.warehouse_id"],
            name="fk_operation_requests_receipt_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_id"],
            ["users.id"],
            name=op.f("fk_operation_requests_requested_by_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_operation_requests_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"],
            ["warehouses.id"],
            name=op.f("fk_operation_requests_warehouse_id_warehouses"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operation_requests")),
        sa.UniqueConstraint(
            "id", "customer_id", "warehouse_id", name="uq_operation_requests_id_customer_warehouse"
        ),
        sa.UniqueConstraint("id", "customer_id", name="uq_operation_requests_id_customer_id"),
        sa.UniqueConstraint("number", name=op.f("uq_operation_requests_number")),
        sa.UniqueConstraint(
            "receipt_order_id", name=op.f("uq_operation_requests_receipt_order_id")
        ),
    )
    with op.batch_alter_table("operation_requests", schema=None) as batch_op:
        batch_op.create_index(
            "ix_operation_requests_customer_created", ["customer_id", "created_at"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_operation_requests_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            "ix_operation_requests_customer_status", ["customer_id", "status"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_operation_requests_requested_by_id"), ["requested_by_id"], unique=False
        )
        batch_op.create_index(
            "ix_operation_requests_status_created", ["status", "created_at"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_operation_requests_warehouse_id"), ["warehouse_id"], unique=False
        )

    op.create_table(
        "orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('PED-'::text, nextval('order_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("order_type", sa.String(length=10), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("priority", sa.String(length=10), server_default="NORMAL", nullable=False),
        sa.Column("required_date", sa.Date(), nullable=True),
        sa.Column("destination", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="BACKORDERED", nullable=False),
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
            "(status = 'CANCELLED') = (cancelled_at IS NOT NULL) AND (status <> 'CANCELLED' OR cancelled_reason IS NOT NULL)",
            name=op.f("ck_orders_cancelled_coherent"),
        ),
        sa.CheckConstraint(
            "destination IS NULL OR jsonb_typeof(destination) = 'object'",
            name=op.f("ck_orders_destination_is_object"),
        ),
        sa.CheckConstraint(
            "order_type <> 'DISPATCH' OR destination IS NOT NULL",
            name=op.f("ck_orders_destination_matches_type"),
        ),
        sa.CheckConstraint(
            "order_type IN ('DISPATCH', 'PICKUP')", name=op.f("ck_orders_order_type_valid")
        ),
        sa.CheckConstraint(
            "priority IN ('LOW', 'NORMAL', 'HIGH', 'URGENT')", name=op.f("ck_orders_priority_valid")
        ),
        sa.CheckConstraint(
            "status IN ('BACKORDERED', 'PARTIALLY_RESERVED', 'RESERVED', 'IN_PICKING', 'PARTIALLY_PICKED', 'PICKED', 'CANCELLED')",
            name=op.f("ck_orders_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_orders_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_orders_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["request_id", "customer_id", "warehouse_id"],
            [
                "operation_requests.id",
                "operation_requests.customer_id",
                "operation_requests.warehouse_id",
            ],
            name="fk_orders_request_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_orders_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"],
            ["warehouses.id"],
            name=op.f("fk_orders_warehouse_id_warehouses"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
        sa.UniqueConstraint(
            "id", "customer_id", "warehouse_id", name="uq_orders_id_customer_warehouse"
        ),
        sa.UniqueConstraint("id", "customer_id", name="uq_orders_id_customer_id"),
        sa.UniqueConstraint("number", name=op.f("uq_orders_number")),
        sa.UniqueConstraint("request_id", name=op.f("uq_orders_request_id")),
    )
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.create_index(
            "ix_orders_customer_created", ["customer_id", "created_at"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_orders_customer_id"), ["customer_id"], unique=False)
        batch_op.create_index("ix_orders_customer_status", ["customer_id", "status"], unique=False)
        batch_op.create_index("ix_orders_status_created", ["status", "created_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_orders_warehouse_id"), ["warehouse_id"], unique=False)

    op.create_table(
        "request_approvals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("request_version", sa.Integer(), nullable=False),
        sa.Column("approver_id", sa.Uuid(), nullable=True),
        sa.Column("decision", sa.String(length=15), nullable=False),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("rejection_reason", sa.String(length=500), nullable=True),
        sa.Column("approved_lines", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(decision = 'AUTO_APPROVED') = (approver_id IS NULL)",
            name=op.f("ck_request_approvals_system_auto_approval"),
        ),
        sa.CheckConstraint(
            "(decision = 'REJECTED') = (rejection_reason IS NOT NULL)",
            name=op.f("ck_request_approvals_rejection_reason_coherent"),
        ),
        sa.CheckConstraint(
            "approved_lines IS NULL OR (decision <> 'REJECTED' AND jsonb_typeof(approved_lines) = 'array')",
            name=op.f("ck_request_approvals_approved_lines_valid"),
        ),
        sa.CheckConstraint(
            "decision IN ('APPROVED', 'REJECTED', 'AUTO_APPROVED')",
            name=op.f("ck_request_approvals_decision_valid"),
        ),
        sa.CheckConstraint(
            "rejection_reason IS NULL OR length(trim(rejection_reason)) > 0",
            name=op.f("ck_request_approvals_rejection_reason_not_blank"),
        ),
        sa.CheckConstraint(
            "request_version >= 1", name=op.f("ck_request_approvals_request_version_positive")
        ),
        sa.ForeignKeyConstraint(
            ["approver_id"],
            ["users.id"],
            name=op.f("fk_request_approvals_approver_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_request_approvals_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["request_id", "customer_id"],
            ["operation_requests.id", "operation_requests.customer_id"],
            name="fk_request_approvals_request_owner",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_request_approvals")),
    )
    with op.batch_alter_table("request_approvals", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_request_approvals_approver_id"), ["approver_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_request_approvals_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            "uq_request_approvals_once_per_version",
            ["request_id", "request_version", "approver_id"],
            unique=True,
            postgresql_nulls_not_distinct=True,
        )

    op.create_table(
        "request_attachments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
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
            name=op.f("ck_request_attachments_content_type_valid"),
        ),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_request_attachments_sha256_format")
        ),
        sa.CheckConstraint(
            "length(trim(file_name)) > 0", name=op.f("ck_request_attachments_file_name_not_blank")
        ),
        sa.CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760",
            name=op.f("ck_request_attachments_size_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_request_attachments_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["request_id", "customer_id"],
            ["operation_requests.id", "operation_requests.customer_id"],
            name="fk_request_attachments_request_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by_id"],
            ["users.id"],
            name=op.f("fk_request_attachments_uploaded_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_request_attachments")),
        sa.UniqueConstraint("stored_name", name=op.f("uq_request_attachments_stored_name")),
    )
    with op.batch_alter_table("request_attachments", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_request_attachments_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_request_attachments_request_id"), ["request_id"], unique=False
        )

    op.create_table(
        "operation_request_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=18, scale=3), nullable=False),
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
            "quantity > 0", name=op.f("ck_operation_request_lines_quantity_positive")
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_operation_request_lines_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["lot_id", "product_id"],
            ["product_lots.id", "product_lots.product_id"],
            name="fk_operation_request_lines_lot_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_operation_request_lines_product_owner",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["request_id", "customer_id"],
            ["operation_requests.id", "operation_requests.customer_id"],
            name="fk_operation_request_lines_request_owner",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operation_request_lines")),
        sa.UniqueConstraint("id", "product_id", name="uq_operation_request_lines_id_product_id"),
    )
    with op.batch_alter_table("operation_request_lines", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_operation_request_lines_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_operation_request_lines_lot_id"), ["lot_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_operation_request_lines_product_id"), ["product_id"], unique=False
        )
        batch_op.create_index(
            "uq_operation_request_lines_request_product_lot",
            ["request_id", "product_id", "lot_id"],
            unique=True,
            postgresql_nulls_not_distinct=True,
        )

    op.create_table(
        "order_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=True),
        sa.Column("to_status", sa.String(length=20), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column(
            "data",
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
        sa.CheckConstraint(
            "from_status IS NULL OR from_status IN ('BACKORDERED', 'PARTIALLY_RESERVED', 'RESERVED', 'IN_PICKING', 'PARTIALLY_PICKED', 'PICKED', 'CANCELLED')",
            name=op.f("ck_order_events_from_status_valid"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(data) = 'object'", name=op.f("ck_order_events_data_is_object")
        ),
        sa.CheckConstraint(
            "to_status IS NULL OR to_status IN ('BACKORDERED', 'PARTIALLY_RESERVED', 'RESERVED', 'IN_PICKING', 'PARTIALLY_PICKED', 'PICKED', 'CANCELLED')",
            name=op.f("ck_order_events_to_status_valid"),
        ),
        sa.CheckConstraint(
            "length(trim(event_type)) > 0", name=op.f("ck_order_events_event_type_not_blank")
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            name=op.f("fk_order_events_actor_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_order_events_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_id", "customer_id"],
            ["orders.id", "orders.customer_id"],
            name="fk_order_events_order_owner",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_events")),
    )
    with op.batch_alter_table("order_events", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_order_events_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            "ix_order_events_order_created", ["order_id", "created_at"], unique=False
        )

    op.create_table(
        "picking_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('PICK-'::text, nextval('picking_order_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("staging_location_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=12), server_default="PENDING", nullable=False),
        sa.Column("assigned_to_id", sa.Uuid(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_reason", sa.String(length=500), nullable=True),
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
            "(status <> 'PENDING' OR started_at IS NULL) AND (status NOT IN ('IN_PROGRESS', 'COMPLETED') OR started_at IS NOT NULL)",
            name=op.f("ck_picking_orders_started_coherent"),
        ),
        sa.CheckConstraint(
            "(status = 'CANCELLED') = (cancelled_at IS NOT NULL) AND (status = 'CANCELLED') = (cancelled_reason IS NOT NULL)",
            name=op.f("ck_picking_orders_cancelled_coherent"),
        ),
        sa.CheckConstraint(
            "(status = 'COMPLETED') = (completed_at IS NOT NULL)",
            name=op.f("ck_picking_orders_completed_coherent"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED')",
            name=op.f("ck_picking_orders_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["assigned_to_id"],
            ["users.id"],
            name=op.f("fk_picking_orders_assigned_to_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_picking_orders_created_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_picking_orders_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_id", "customer_id", "warehouse_id"],
            ["orders.id", "orders.customer_id", "orders.warehouse_id"],
            name="fk_picking_orders_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["staging_location_id", "warehouse_id"],
            ["locations.id", "locations.warehouse_id"],
            name="fk_picking_orders_staging_location_warehouse",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_picking_orders_updated_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"],
            ["warehouses.id"],
            name=op.f("fk_picking_orders_warehouse_id_warehouses"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_picking_orders")),
        sa.UniqueConstraint(
            "id", "customer_id", "order_id", name="uq_picking_orders_id_customer_order"
        ),
        sa.UniqueConstraint("number", name=op.f("uq_picking_orders_number")),
    )
    with op.batch_alter_table("picking_orders", schema=None) as batch_op:
        batch_op.create_index(
            "ix_picking_orders_assigned_status", ["assigned_to_id", "status"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_picking_orders_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            "ix_picking_orders_customer_status", ["customer_id", "status"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_picking_orders_order_id"), ["order_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_picking_orders_staging_location_id"),
            ["staging_location_id"],
            unique=False,
        )
        batch_op.create_index(
            "ix_picking_orders_warehouse_status", ["warehouse_id", "status"], unique=False
        )

    op.create_table(
        "order_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("request_line_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("requested_quantity", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("approved_quantity", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column(
            "picked_quantity",
            sa.Numeric(precision=18, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "short_quantity",
            sa.Numeric(precision=18, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("reservation_id", sa.Uuid(), nullable=True),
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
        sa.CheckConstraint(
            "approved_quantity <= requested_quantity",
            name=op.f("ck_order_lines_approved_within_requested"),
        ),
        sa.CheckConstraint(
            "approved_quantity >= 0", name=op.f("ck_order_lines_approved_not_negative")
        ),
        sa.CheckConstraint(
            "picked_quantity + short_quantity <= approved_quantity",
            name=op.f("ck_order_lines_picked_short_within_approved"),
        ),
        sa.CheckConstraint("picked_quantity >= 0", name=op.f("ck_order_lines_picked_not_negative")),
        sa.CheckConstraint(
            "requested_quantity > 0", name=op.f("ck_order_lines_requested_positive")
        ),
        sa.CheckConstraint("short_quantity >= 0", name=op.f("ck_order_lines_short_not_negative")),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_order_lines_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["lot_id", "product_id"],
            ["product_lots.id", "product_lots.product_id"],
            name="fk_order_lines_lot_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_id", "customer_id"],
            ["orders.id", "orders.customer_id"],
            name="fk_order_lines_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_order_lines_product_owner",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["request_line_id", "product_id"],
            ["operation_request_lines.id", "operation_request_lines.product_id"],
            name="fk_order_lines_request_line_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reservation_id", "customer_id"],
            ["inventory_reservations.id", "inventory_reservations.customer_id"],
            name="fk_order_lines_reservation_owner",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_lines")),
        sa.UniqueConstraint("id", "order_id", "product_id", name="uq_order_lines_id_order_product"),
        sa.UniqueConstraint("request_line_id", name=op.f("uq_order_lines_request_line_id")),
        sa.UniqueConstraint("reservation_id", name=op.f("uq_order_lines_reservation_id")),
    )
    with op.batch_alter_table("order_lines", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_order_lines_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_order_lines_lot_id"), ["lot_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_order_lines_order_id"), ["order_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_order_lines_product_id"), ["product_id"], unique=False)

    op.create_table(
        "picking_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("picking_order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("order_line_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("serial_id", sa.Uuid(), nullable=True),
        sa.Column("reservation_allocation_id", sa.Uuid(), nullable=True),
        sa.Column("from_location_id", sa.Uuid(), nullable=False),
        sa.Column("quantity_to_pick", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column(
            "picked_quantity",
            sa.Numeric(precision=18, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "short_quantity",
            sa.Numeric(precision=18, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=10), server_default="PENDING", nullable=False),
        sa.Column("difference_reason", sa.String(length=20), nullable=True),
        sa.Column("difference_notes", sa.String(length=500), nullable=True),
        sa.Column("picked_by_id", sa.Uuid(), nullable=True),
        sa.Column("picked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sequence", sa.Integer(), nullable=False),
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
        sa.CheckConstraint(
            "(status IN ('PENDING', 'CANCELLED') AND picked_quantity = 0 AND short_quantity = 0) OR (status = 'PICKED' AND picked_quantity = quantity_to_pick AND short_quantity = 0) OR (status = 'SHORT' AND picked_quantity = 0 AND short_quantity = quantity_to_pick) OR (status = 'PARTIAL' AND picked_quantity > 0 AND short_quantity > 0 AND picked_quantity + short_quantity = quantity_to_pick)",
            name=op.f("ck_picking_lines_status_matches_quantities"),
        ),
        sa.CheckConstraint(
            "(status IN ('PICKED', 'SHORT', 'PARTIAL')) = (picked_at IS NOT NULL)",
            name=op.f("ck_picking_lines_picked_at_coherent"),
        ),
        sa.CheckConstraint(
            "difference_reason IS NULL OR difference_reason IN ('NOT_FOUND', 'DAMAGED', 'WRONG_QUANTITY', 'OTHER')",
            name=op.f("ck_picking_lines_difference_reason_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'PICKED', 'SHORT', 'PARTIAL', 'CANCELLED')",
            name=op.f("ck_picking_lines_status_valid"),
        ),
        sa.CheckConstraint(
            "(short_quantity > 0) = (difference_reason IS NOT NULL)",
            name=op.f("ck_picking_lines_difference_reason_required"),
        ),
        sa.CheckConstraint(
            "picked_quantity + short_quantity <= quantity_to_pick",
            name=op.f("ck_picking_lines_picked_short_within_to_pick"),
        ),
        sa.CheckConstraint(
            "picked_quantity >= 0", name=op.f("ck_picking_lines_picked_not_negative")
        ),
        sa.CheckConstraint("quantity_to_pick > 0", name=op.f("ck_picking_lines_to_pick_positive")),
        sa.CheckConstraint("sequence >= 1", name=op.f("ck_picking_lines_sequence_positive")),
        sa.CheckConstraint(
            "serial_id IS NULL OR quantity_to_pick = 1",
            name=op.f("ck_picking_lines_serial_single_unit"),
        ),
        sa.CheckConstraint("short_quantity >= 0", name=op.f("ck_picking_lines_short_not_negative")),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_picking_lines_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["from_location_id"],
            ["locations.id"],
            name=op.f("fk_picking_lines_from_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["lot_id", "product_id"],
            ["product_lots.id", "product_lots.product_id"],
            name="fk_picking_lines_lot_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_line_id", "order_id", "product_id"],
            ["order_lines.id", "order_lines.order_id", "order_lines.product_id"],
            name="fk_picking_lines_order_line_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["picked_by_id"],
            ["users.id"],
            name=op.f("fk_picking_lines_picked_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["picking_order_id", "customer_id", "order_id"],
            ["picking_orders.id", "picking_orders.customer_id", "picking_orders.order_id"],
            name="fk_picking_lines_picking_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_picking_lines_product_owner",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reservation_allocation_id"],
            ["inventory_reservation_allocations.id"],
            name="fk_picking_lines_reservation_allocation",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["serial_id", "product_id"],
            ["product_serials.id", "product_serials.product_id"],
            name="fk_picking_lines_serial_product",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_picking_lines")),
        sa.UniqueConstraint(
            "id", "picking_order_id", "product_id", name="uq_picking_lines_id_picking_product"
        ),
        sa.UniqueConstraint(
            "picking_order_id", "sequence", name="uq_picking_lines_picking_sequence"
        ),
    )
    with op.batch_alter_table("picking_lines", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_picking_lines_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_picking_lines_from_location_id"), ["from_location_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_picking_lines_lot_id"), ["lot_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_picking_lines_order_id"), ["order_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_picking_lines_order_line_id"), ["order_line_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_picking_lines_product_id"), ["product_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_picking_lines_serial_id"), ["serial_id"], unique=False)
        batch_op.create_index(
            "uq_picking_lines_allocation_pending",
            ["reservation_allocation_id"],
            unique=True,
            postgresql_where=sa.text(
                "status = 'PENDING' AND reservation_allocation_id IS NOT NULL"
            ),
        )

    op.create_table(
        "picking_differences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('DPK-'::text, nextval('picking_difference_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("picking_line_id", sa.Uuid(), nullable=False),
        sa.Column("picking_order_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("serial_id", sa.Uuid(), nullable=True),
        sa.Column("location_id", sa.Uuid(), nullable=False),
        sa.Column("expected_quantity", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("picked_quantity", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("missing_quantity", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("reason", sa.String(length=20), nullable=False),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column("reported_by_id", sa.Uuid(), nullable=True),
        sa.Column(
            "reported_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("reviewed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("reviewed_by_id", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "reason IN ('NOT_FOUND', 'DAMAGED', 'WRONG_QUANTITY', 'OTHER')",
            name=op.f("ck_picking_differences_reason_valid"),
        ),
        sa.CheckConstraint(
            "expected_quantity > 0", name=op.f("ck_picking_differences_expected_positive")
        ),
        sa.CheckConstraint(
            "missing_quantity > 0", name=op.f("ck_picking_differences_missing_positive")
        ),
        sa.CheckConstraint(
            "picked_quantity + missing_quantity = expected_quantity",
            name=op.f("ck_picking_differences_quantities_add_up"),
        ),
        sa.CheckConstraint(
            "picked_quantity >= 0", name=op.f("ck_picking_differences_picked_not_negative")
        ),
        sa.CheckConstraint(
            "reviewed = (reviewed_at IS NOT NULL) AND reviewed = (review_notes IS NOT NULL)",
            name=op.f("ck_picking_differences_review_coherent"),
        ),
        sa.CheckConstraint(
            "serial_id IS NULL OR expected_quantity = 1",
            name=op.f("ck_picking_differences_serial_single_unit"),
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_picking_differences_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_picking_differences_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["lot_id", "product_id"],
            ["product_lots.id", "product_lots.product_id"],
            name="fk_picking_differences_lot_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["picking_line_id", "picking_order_id", "product_id"],
            ["picking_lines.id", "picking_lines.picking_order_id", "picking_lines.product_id"],
            name="fk_picking_differences_picking_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["picking_order_id", "customer_id", "order_id"],
            ["picking_orders.id", "picking_orders.customer_id", "picking_orders.order_id"],
            name="fk_picking_differences_picking_order_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "customer_id"],
            ["products.id", "products.customer_id"],
            name="fk_picking_differences_product_owner",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reported_by_id"],
            ["users.id"],
            name=op.f("fk_picking_differences_reported_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_id"],
            ["users.id"],
            name=op.f("fk_picking_differences_reviewed_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["serial_id", "product_id"],
            ["product_serials.id", "product_serials.product_id"],
            name="fk_picking_differences_serial_product",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_picking_differences")),
        sa.UniqueConstraint("number", name=op.f("uq_picking_differences_number")),
        sa.UniqueConstraint("picking_line_id", name=op.f("uq_picking_differences_picking_line_id")),
    )
    with op.batch_alter_table("picking_differences", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_picking_differences_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            "ix_picking_differences_customer_reviewed", ["customer_id", "reviewed"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_picking_differences_location_id"), ["location_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_picking_differences_order_id"), ["order_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_picking_differences_picking_order_id"),
            ["picking_order_id"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_picking_differences_product_id"), ["product_id"], unique=False
        )

    # ### end Alembic commands ###

    for sequence, table in SEQUENCES:
        op.execute(f"ALTER SEQUENCE {sequence} OWNED BY {table}.number")

    op.execute(APPEND_ONLY_FUNCTION)
    for name, table, timing, function in TRIGGERS:
        op.execute(
            f"CREATE TRIGGER {name} {timing} ON {table} FOR EACH ROW EXECUTE FUNCTION {function}()"
        )
    op.execute(PRODUCTS_FUNCTION_V3)

    # --- Reference data -------------------------------------------------------------------------
    op.execute(DEFAULT_POLICY)

    permissions = sa.table(
        "permissions", sa.column("code", sa.String), sa.column("description", sa.String)
    )
    op.bulk_insert(permissions, [{"code": c, "description": d} for c, d in NEW_PERMISSIONS])
    op.execute(
        permissions.update()
        .where(permissions.c.code == "orders.create")
        .values(description=ORDERS_CREATE_DESCRIPTION[1])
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
    op.execute(
        permissions.update()
        .where(permissions.c.code == "orders.create")
        .values(description=ORDERS_CREATE_DESCRIPTION[0])
    )
    op.execute(PRODUCTS_FUNCTION_V2)
    for name, table, _, _ in TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {name} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS trace_append_only()")
    # ### commands auto generated by Alembic - please adjust! ###
    with op.batch_alter_table("picking_differences", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_picking_differences_product_id"))
        batch_op.drop_index(batch_op.f("ix_picking_differences_picking_order_id"))
        batch_op.drop_index(batch_op.f("ix_picking_differences_order_id"))
        batch_op.drop_index(batch_op.f("ix_picking_differences_location_id"))
        batch_op.drop_index("ix_picking_differences_customer_reviewed")
        batch_op.drop_index(batch_op.f("ix_picking_differences_customer_id"))

    op.drop_table("picking_differences")
    with op.batch_alter_table("picking_lines", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_picking_lines_allocation_pending",
            postgresql_where=sa.text(
                "status = 'PENDING' AND reservation_allocation_id IS NOT NULL"
            ),
        )
        batch_op.drop_index(batch_op.f("ix_picking_lines_serial_id"))
        batch_op.drop_index(batch_op.f("ix_picking_lines_product_id"))
        batch_op.drop_index(batch_op.f("ix_picking_lines_order_line_id"))
        batch_op.drop_index(batch_op.f("ix_picking_lines_order_id"))
        batch_op.drop_index(batch_op.f("ix_picking_lines_lot_id"))
        batch_op.drop_index(batch_op.f("ix_picking_lines_from_location_id"))
        batch_op.drop_index(batch_op.f("ix_picking_lines_customer_id"))

    op.drop_table("picking_lines")
    with op.batch_alter_table("order_lines", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_order_lines_product_id"))
        batch_op.drop_index(batch_op.f("ix_order_lines_order_id"))
        batch_op.drop_index(batch_op.f("ix_order_lines_lot_id"))
        batch_op.drop_index(batch_op.f("ix_order_lines_customer_id"))

    op.drop_table("order_lines")
    with op.batch_alter_table("picking_orders", schema=None) as batch_op:
        batch_op.drop_index("ix_picking_orders_warehouse_status")
        batch_op.drop_index(batch_op.f("ix_picking_orders_staging_location_id"))
        batch_op.drop_index(batch_op.f("ix_picking_orders_order_id"))
        batch_op.drop_index("ix_picking_orders_customer_status")
        batch_op.drop_index(batch_op.f("ix_picking_orders_customer_id"))
        batch_op.drop_index("ix_picking_orders_assigned_status")

    op.drop_table("picking_orders")
    with op.batch_alter_table("order_events", schema=None) as batch_op:
        batch_op.drop_index("ix_order_events_order_created")
        batch_op.drop_index(batch_op.f("ix_order_events_customer_id"))

    op.drop_table("order_events")
    with op.batch_alter_table("operation_request_lines", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_operation_request_lines_request_product_lot", postgresql_nulls_not_distinct=True
        )
        batch_op.drop_index(batch_op.f("ix_operation_request_lines_product_id"))
        batch_op.drop_index(batch_op.f("ix_operation_request_lines_lot_id"))
        batch_op.drop_index(batch_op.f("ix_operation_request_lines_customer_id"))

    op.drop_table("operation_request_lines")
    with op.batch_alter_table("request_attachments", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_request_attachments_request_id"))
        batch_op.drop_index(batch_op.f("ix_request_attachments_customer_id"))

    op.drop_table("request_attachments")
    with op.batch_alter_table("request_approvals", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_request_approvals_once_per_version", postgresql_nulls_not_distinct=True
        )
        batch_op.drop_index(batch_op.f("ix_request_approvals_customer_id"))
        batch_op.drop_index(batch_op.f("ix_request_approvals_approver_id"))

    op.drop_table("request_approvals")
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_orders_warehouse_id"))
        batch_op.drop_index("ix_orders_status_created")
        batch_op.drop_index("ix_orders_customer_status")
        batch_op.drop_index(batch_op.f("ix_orders_customer_id"))
        batch_op.drop_index("ix_orders_customer_created")

    op.drop_table("orders")
    with op.batch_alter_table("operation_requests", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_operation_requests_warehouse_id"))
        batch_op.drop_index("ix_operation_requests_status_created")
        batch_op.drop_index(batch_op.f("ix_operation_requests_requested_by_id"))
        batch_op.drop_index("ix_operation_requests_customer_status")
        batch_op.drop_index(batch_op.f("ix_operation_requests_customer_id"))
        batch_op.drop_index("ix_operation_requests_customer_created")

    op.drop_table("operation_requests")
    with op.batch_alter_table("approval_policies", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_approval_policies_active_scope",
            postgresql_nulls_not_distinct=True,
            postgresql_where=sa.text("is_active"),
        )
        batch_op.drop_index(batch_op.f("ix_approval_policies_customer_id"))

    op.drop_table("approval_policies")
    # ### end Alembic commands ###

    # Owned sequences are dropped with their tables; IF EXISTS keeps this idempotent.
    for sequence, _ in SEQUENCES:
        op.execute(f"DROP SEQUENCE IF EXISTS {sequence}")
