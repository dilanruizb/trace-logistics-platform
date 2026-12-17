"""deliveries: attempts, attempt items, evidences, reschedules

Etapa 7. Besides the tables (delivery_attempts, delivery_attempt_items, delivery_evidences,
delivery_reschedules), this revision:

- creates the sequence ``delivery_attempt_number_seq`` (INT-), owned by
  ``delivery_attempts.number``;
- adds ``shipment_items.delivered_quantity`` / ``returned_quantity`` (CHECKs ``>= 0`` and
  ``delivered + returned <= quantity``), ``uq_shipment_items_id_customer_id`` (target of the
  ownership FK of attempt items) and ``order_lines.delivered_quantity`` (CHECKs ``>= 0`` and
  ``<= shipped_quantity``);
- triggers (all ``check_violation`` with ``CONSTRAINT = 'trg_...'``):
  ``trg_delivery_attempts_integrity`` (insert only: shipment already dispatched, carrier = the
  shipment's carrier, ``attempt_number`` = previous + 1, ``attempted_at`` between the dispatch and
  now + 30 s), ``trg_delivery_attempts_immutable`` / ``trg_delivery_attempt_items_immutable`` /
  ``trg_delivery_reschedules_immutable`` (append-only, ``trace_append_only``),
  ``trg_delivery_attempt_items_integrity`` (the item belongs to the shipment of the attempt and
  the delivered quantities of all attempts never exceed the item quantity),
  ``trg_delivery_reschedules_integrity`` (the origin attempt is FAILED / PARTIAL and the date is
  not in the past; one day of tolerance because the date is the operator's local date),
  ``trg_delivery_evidences_integrity`` (no DELETE, only the voiding trio may change and only
  once, a DELIVERED / PARTIAL attempt keeps at least one valid SIGNATURE / PHOTO),
  ``trg_shipment_items_delivery`` and ``trg_order_lines_delivery``
  (delivered / returned quantities never decrease; the items of a DELIVERED shipment are locked),
  ``trg_shipments_delivery`` (a shipment becomes DELIVERED only when every item has
  ``delivered + returned = quantity`` and something was delivered);
- permissions deliveries.read, deliveries.record, deliveries.manage (45 -> 48) and their grants.

Downgrade: permissions (and their role grants), triggers, functions, checks, tables, columns and
the sequence are removed. Shipments already in DELIVERED / FAILED_DELIVERY are KEPT as they are:
both states existed in the Etapa 6 schema (its status graph and CHECKs allow them), so nothing has
to be converted; only the delivery quantities, attempts, evidences and reschedules are lost with
their tables / columns (evidence FILES stay on disk, outside the database).

Revision ID: 7b3e5a1c8d02
Revises: 6a1f0c9d2e47
Create Date: 2026-12-17 11:35:55.588535

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "7b3e5a1c8d02"
down_revision = "6a1f0c9d2e47"
branch_labels = None
depends_on = None

SEQUENCE = ("delivery_attempt_number_seq", "delivery_attempts")

NEW_PERMISSIONS = [
    ("deliveries.read", "Consultar entregas, intentos y evidencias"),
    ("deliveries.record", "Registrar intentos de entrega, evidencias y reprogramaciones"),
    ("deliveries.manage", "Anular evidencias de entrega y administrar entregas"),
]
ALL_NEW = [code for code, _ in NEW_PERMISSIONS]
ROLE_GRANTS = {
    "SUPER_ADMIN": ALL_NEW,
    "LOGISTICS_ADMIN": ALL_NEW,
    "SUPERVISOR": ALL_NEW,
    "DISPATCH_OPERATOR": ALL_NEW,
    "AUDITOR": ["deliveries.read"],
    "CARRIER": ["deliveries.read", "deliveries.record"],
    "CUSTOMER_USER": ["deliveries.read"],
}

_DISPATCHED = (
    "'DISPATCHED', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED', 'FAILED_DELIVERY', 'RETURNED'"
)


def _raise(constraint: str, message: str) -> str:
    return (
        f"RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = '{constraint}', "
        f"MESSAGE = '{message}'"
    )


ATTEMPTS_FUNCTION = f"""
CREATE FUNCTION delivery_attempts_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    s record;
    last_number integer;
BEGIN
    SELECT status, carrier_id, dispatched_at INTO s FROM shipments WHERE id = NEW.shipment_id;
    IF NOT FOUND THEN
        RETURN NEW; -- the composite FK reports the missing shipment
    END IF;
    IF s.status NOT IN ({_DISPATCHED}) THEN
        {_raise("trg_delivery_attempts_shipment_state", "a delivery attempt needs a dispatched shipment")};
    END IF;
    IF s.carrier_id IS DISTINCT FROM NEW.carrier_id THEN
        {_raise("trg_delivery_attempts_carrier", "the carrier of the attempt must be the carrier of the shipment")};
    END IF;
    IF NEW.attempted_at > now() + interval '30 seconds' THEN
        {_raise("trg_delivery_attempts_future", "attempted_at cannot be in the future")};
    END IF;
    IF NEW.attempted_at < s.dispatched_at THEN
        {_raise("trg_delivery_attempts_before_dispatch", "attempted_at cannot precede the dispatch of the shipment")};
    END IF;
    SELECT coalesce(max(attempt_number), 0) INTO last_number
        FROM delivery_attempts WHERE shipment_id = NEW.shipment_id;
    IF NEW.attempt_number <> last_number + 1 THEN
        {_raise("trg_delivery_attempts_sequence", "attempt_number must be the previous one plus 1")};
    END IF;
    RETURN NEW;
END;
$$
"""

ATTEMPT_ITEMS_FUNCTION = f"""
CREATE FUNCTION delivery_attempt_items_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    attempt_shipment uuid;
    item record;
    already numeric;
BEGIN
    SELECT shipment_id INTO attempt_shipment FROM delivery_attempts WHERE id = NEW.attempt_id;
    SELECT shipment_id, quantity INTO item FROM shipment_items WHERE id = NEW.shipment_item_id;
    IF attempt_shipment IS NULL OR item.shipment_id IS NULL THEN
        RETURN NEW; -- the composite FKs report the missing parent
    END IF;
    IF attempt_shipment <> item.shipment_id THEN
        {_raise("trg_delivery_attempt_items_same_shipment", "the item does not belong to the shipment of the attempt")};
    END IF;
    SELECT coalesce(sum(delivered_quantity), 0) INTO already
        FROM delivery_attempt_items WHERE shipment_item_id = NEW.shipment_item_id;
    IF already + NEW.delivered_quantity > item.quantity THEN
        {_raise("trg_delivery_attempt_items_within_quantity", "delivered quantities exceed the shipped quantity of the item")};
    END IF;
    RETURN NEW;
END;
$$
"""

RESCHEDULES_FUNCTION = f"""
CREATE FUNCTION delivery_reschedules_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    attempt_result text;
BEGIN
    SELECT result INTO attempt_result FROM delivery_attempts WHERE id = NEW.from_attempt_id;
    IF attempt_result IS NOT NULL AND attempt_result NOT IN ('FAILED', 'PARTIAL') THEN
        {_raise("trg_delivery_reschedules_from_attempt", "only a failed or partial attempt can be rescheduled")};
    END IF;
    -- scheduled_for is the operator's local date: one day of tolerance against the UTC date.
    IF NEW.scheduled_for < current_date - 1 THEN
        {_raise("trg_delivery_reschedules_past_date", "scheduled_for cannot be in the past")};
    END IF;
    RETURN NEW;
END;
$$
"""

EVIDENCES_FUNCTION = f"""
CREATE FUNCTION delivery_evidences_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    attempt_result text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        {_raise("trg_delivery_evidences_no_delete", "delivery evidences are never deleted: void them")};
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.voided_at IS NOT NULL THEN
            {_raise("trg_delivery_evidences_void_on_insert", "an evidence cannot be created voided")};
        END IF;
        RETURN NEW;
    END IF;
    IF (to_jsonb(NEW) - 'voided_at' - 'voided_by_id' - 'void_reason')
       IS DISTINCT FROM (to_jsonb(OLD) - 'voided_at' - 'voided_by_id' - 'void_reason') THEN
        {_raise("trg_delivery_evidences_immutable", "only the voiding fields of an evidence can change")};
    END IF;
    IF OLD.voided_at IS NOT NULL
       AND (NEW.voided_at IS DISTINCT FROM OLD.voided_at
            OR NEW.voided_by_id IS DISTINCT FROM OLD.voided_by_id
            OR NEW.void_reason IS DISTINCT FROM OLD.void_reason) THEN
        {_raise("trg_delivery_evidences_already_voided", "the evidence is already voided")};
    END IF;
    IF OLD.voided_at IS NULL AND NEW.voided_at IS NOT NULL
       AND OLD.evidence_type IN ('SIGNATURE', 'PHOTO') THEN
        -- Lock the (immutable) attempt row to serialize concurrent voids of its evidences.
        SELECT result INTO attempt_result FROM delivery_attempts WHERE id = NEW.attempt_id FOR UPDATE;
        IF attempt_result IN ('DELIVERED', 'PARTIAL') AND NOT EXISTS (
            SELECT 1 FROM delivery_evidences
            WHERE attempt_id = NEW.attempt_id AND id <> NEW.id AND voided_at IS NULL
              AND evidence_type IN ('SIGNATURE', 'PHOTO')
        ) THEN
            {_raise("trg_delivery_evidences_last_valid", "a delivered / partial attempt needs at least one valid signature or photo")};
        END IF;
    END IF;
    RETURN NEW;
END;
$$
"""

SHIPMENT_ITEMS_FUNCTION = f"""
CREATE FUNCTION shipment_items_delivery_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    shipment_status text;
BEGIN
    IF NEW.delivered_quantity < OLD.delivered_quantity
       OR NEW.returned_quantity < OLD.returned_quantity THEN
        {_raise("trg_shipment_items_delivery_monotonic", "delivered and returned quantities never decrease")};
    END IF;
    IF NEW.delivered_quantity <> OLD.delivered_quantity
       OR NEW.returned_quantity <> OLD.returned_quantity THEN
        SELECT status INTO shipment_status FROM shipments WHERE id = NEW.shipment_id;
        IF shipment_status = 'DELIVERED' THEN
            {_raise("trg_shipment_items_delivered_locked", "the items of a delivered shipment cannot change")};
        END IF;
    END IF;
    RETURN NEW;
END;
$$
"""

ORDER_LINES_FUNCTION = f"""
CREATE FUNCTION order_lines_delivery_check() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.delivered_quantity < OLD.delivered_quantity THEN
        {_raise("trg_order_lines_delivered_monotonic", "the delivered quantity of an order line never decreases")};
    END IF;
    RETURN NEW;
END;
$$
"""

SHIPMENTS_DELIVERY_FUNCTION = f"""
CREATE FUNCTION shipments_delivery_check() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'DELIVERED' AND OLD.status IS DISTINCT FROM 'DELIVERED' THEN
        IF EXISTS (
            SELECT 1 FROM shipment_items
            WHERE shipment_id = NEW.id AND delivered_quantity + returned_quantity <> quantity
        ) OR NOT EXISTS (
            SELECT 1 FROM shipment_items WHERE shipment_id = NEW.id AND delivered_quantity > 0
        ) THEN
            {_raise("trg_shipments_delivered_coherent", "a delivered shipment needs every item fully delivered or returned, and something delivered")};
        END IF;
    END IF;
    RETURN NEW;
END;
$$
"""

# (name, table, timing, function)
TRIGGERS = [
    (
        "trg_delivery_attempts_integrity",
        "delivery_attempts",
        "BEFORE INSERT",
        "delivery_attempts_integrity_check",
    ),
    (
        "trg_delivery_attempts_immutable",
        "delivery_attempts",
        "BEFORE UPDATE OR DELETE",
        "trace_append_only",
    ),
    (
        "trg_delivery_attempt_items_integrity",
        "delivery_attempt_items",
        "BEFORE INSERT",
        "delivery_attempt_items_integrity_check",
    ),
    (
        "trg_delivery_attempt_items_immutable",
        "delivery_attempt_items",
        "BEFORE UPDATE OR DELETE",
        "trace_append_only",
    ),
    (
        "trg_delivery_reschedules_integrity",
        "delivery_reschedules",
        "BEFORE INSERT",
        "delivery_reschedules_integrity_check",
    ),
    (
        "trg_delivery_reschedules_immutable",
        "delivery_reschedules",
        "BEFORE UPDATE OR DELETE",
        "trace_append_only",
    ),
    (
        "trg_delivery_evidences_integrity",
        "delivery_evidences",
        "BEFORE INSERT OR UPDATE OR DELETE",
        "delivery_evidences_integrity_check",
    ),
    (
        "trg_shipment_items_delivery",
        "shipment_items",
        "BEFORE UPDATE OF delivered_quantity, returned_quantity",
        "shipment_items_delivery_check",
    ),
    (
        "trg_order_lines_delivery",
        "order_lines",
        "BEFORE UPDATE OF delivered_quantity",
        "order_lines_delivery_check",
    ),
    (
        "trg_shipments_delivery",
        "shipments",
        "BEFORE UPDATE OF status",
        "shipments_delivery_check",
    ),
]
FUNCTIONS = [
    ATTEMPTS_FUNCTION,
    ATTEMPT_ITEMS_FUNCTION,
    RESCHEDULES_FUNCTION,
    EVIDENCES_FUNCTION,
    SHIPMENT_ITEMS_FUNCTION,
    ORDER_LINES_FUNCTION,
    SHIPMENTS_DELIVERY_FUNCTION,
]
# Functions created by this revision (trace_append_only already exists).
NEW_FUNCTIONS = [
    "delivery_attempts_integrity_check",
    "delivery_attempt_items_integrity_check",
    "delivery_reschedules_integrity_check",
    "delivery_evidences_integrity_check",
    "shipment_items_delivery_check",
    "order_lines_delivery_check",
    "shipments_delivery_check",
]


def upgrade():
    op.execute(f"CREATE SEQUENCE {SEQUENCE[0]} AS bigint")

    with op.batch_alter_table("order_lines", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "delivered_quantity",
                sa.Numeric(precision=18, scale=3),
                server_default=sa.text("0"),
                nullable=False,
            )
        )

    with op.batch_alter_table("shipment_items", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "delivered_quantity",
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
        batch_op.create_unique_constraint("uq_shipment_items_id_customer_id", ["id", "customer_id"])

    op.create_table(
        "delivery_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "number",
            sa.String(length=20),
            server_default=sa.text(
                "trace_format_number('INT-'::text, nextval('delivery_attempt_number_seq'::regclass))"
            ),
            nullable=False,
        ),
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("carrier_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result", sa.String(length=10), nullable=False),
        sa.Column("receiver_name", sa.String(length=200), nullable=True),
        sa.Column("receiver_document", sa.String(length=50), nullable=True),
        sa.Column("receiver_relationship", sa.String(length=100), nullable=True),
        sa.Column("failure_reason", sa.String(length=20), nullable=True),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("delivery_address", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("declared_latitude", sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column("declared_longitude", sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column("declared_location_text", sa.String(length=300), nullable=True),
        sa.Column(
            "location_source", sa.String(length=10), server_default="DECLARED", nullable=False
        ),
        sa.Column("recorded_by_id", sa.Uuid(), nullable=False),
        sa.Column(
            "recorded_by_carrier_user",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(result = 'DELIVERED' AND failure_reason IS NULL) OR (result IN ('PARTIAL', 'FAILED') AND failure_reason IS NOT NULL)",
            name=op.f("ck_delivery_attempts_failure_reason_coherent"),
        ),
        sa.CheckConstraint(
            "failure_reason IS NULL OR failure_reason IN ('ABSENT', 'WRONG_ADDRESS', 'REFUSED', 'ADDRESS_INACCESSIBLE', 'CLOSED', 'OTHER')",
            name=op.f("ck_delivery_attempts_failure_reason_valid"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(delivery_address) = 'object'",
            name=op.f("ck_delivery_attempts_address_is_object"),
        ),
        sa.CheckConstraint(
            "location_source = 'DECLARED'",
            name=op.f("ck_delivery_attempts_location_source_declared"),
        ),
        sa.CheckConstraint(
            "result IN ('DELIVERED', 'PARTIAL', 'FAILED')",
            name=op.f("ck_delivery_attempts_result_valid"),
        ),
        sa.CheckConstraint(
            "result NOT IN ('DELIVERED', 'PARTIAL') OR (receiver_name IS NOT NULL AND length(trim(receiver_name)) > 0)",
            name=op.f("ck_delivery_attempts_receiver_required"),
        ),
        sa.CheckConstraint(
            "(declared_latitude IS NULL OR (declared_latitude BETWEEN -90 AND 90)) AND (declared_longitude IS NULL OR (declared_longitude BETWEEN -180 AND 180))",
            name=op.f("ck_delivery_attempts_coordinates_range"),
        ),
        sa.CheckConstraint(
            "(declared_latitude IS NULL) = (declared_longitude IS NULL)",
            name=op.f("ck_delivery_attempts_coordinates_pair"),
        ),
        sa.CheckConstraint(
            "attempt_number > 0", name=op.f("ck_delivery_attempts_attempt_number_positive")
        ),
        sa.CheckConstraint(
            "length(idempotency_key) BETWEEN 8 AND 64",
            name=op.f("ck_delivery_attempts_idempotency_key_length"),
        ),
        sa.CheckConstraint(
            "receiver_name IS NULL OR length(trim(receiver_name)) > 0",
            name=op.f("ck_delivery_attempts_receiver_name_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["carrier_id"],
            ["carriers.id"],
            name=op.f("fk_delivery_attempts_carrier_id_carriers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_delivery_attempts_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_id"],
            ["users.id"],
            name=op.f("fk_delivery_attempts_recorded_by_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["shipment_id", "customer_id"],
            ["shipments.id", "shipments.customer_id"],
            name="fk_delivery_attempts_shipment_owner",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_delivery_attempts")),
        sa.UniqueConstraint(
            "customer_id", "idempotency_key", name="uq_delivery_attempts_customer_idempotency"
        ),
        sa.UniqueConstraint("id", "customer_id", name="uq_delivery_attempts_id_customer_id"),
        sa.UniqueConstraint(
            "id", "shipment_id", "customer_id", name="uq_delivery_attempts_id_shipment_customer"
        ),
        sa.UniqueConstraint("number", name="uq_delivery_attempts_number"),
        sa.UniqueConstraint(
            "shipment_id", "attempt_number", name="uq_delivery_attempts_shipment_attempt"
        ),
    )
    with op.batch_alter_table("delivery_attempts", schema=None) as batch_op:
        batch_op.create_index(
            "ix_delivery_attempts_carrier_attempted", ["carrier_id", "attempted_at"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_delivery_attempts_carrier_id"), ["carrier_id"], unique=False
        )
        batch_op.create_index(
            "ix_delivery_attempts_customer_attempted", ["customer_id", "attempted_at"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_delivery_attempts_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_delivery_attempts_recorded_by_id"), ["recorded_by_id"], unique=False
        )
        batch_op.create_index(
            "ix_delivery_attempts_shipment_attempted", ["shipment_id", "attempted_at"], unique=False
        )

    op.create_table(
        "delivery_evidences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_type", sa.String(length=10), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("stored_name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("declared_latitude", sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column("declared_longitude", sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column(
            "location_source", sa.String(length=10), server_default="DECLARED", nullable=False
        ),
        sa.Column("uploaded_by_id", sa.Uuid(), nullable=False),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_by_id", sa.Uuid(), nullable=True),
        sa.Column("void_reason", sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "content_type IN ('image/jpeg', 'image/png', 'image/webp') OR (evidence_type = 'DOCUMENT' AND content_type = 'application/pdf')",
            name=op.f("ck_delivery_evidences_content_type_valid"),
        ),
        sa.CheckConstraint(
            "evidence_type IN ('SIGNATURE', 'PHOTO', 'DOCUMENT')",
            name=op.f("ck_delivery_evidences_evidence_type_valid"),
        ),
        sa.CheckConstraint(
            "location_source = 'DECLARED'",
            name=op.f("ck_delivery_evidences_location_source_declared"),
        ),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_delivery_evidences_sha256_format")
        ),
        sa.CheckConstraint(
            "(declared_latitude IS NULL OR (declared_latitude BETWEEN -90 AND 90)) AND (declared_longitude IS NULL OR (declared_longitude BETWEEN -180 AND 180))",
            name=op.f("ck_delivery_evidences_coordinates_range"),
        ),
        sa.CheckConstraint(
            "(declared_latitude IS NULL) = (declared_longitude IS NULL)",
            name=op.f("ck_delivery_evidences_coordinates_pair"),
        ),
        sa.CheckConstraint(
            "(voided_at IS NULL) = (voided_by_id IS NULL) AND (voided_at IS NULL) = (void_reason IS NULL) AND (void_reason IS NULL OR length(trim(void_reason)) > 0)",
            name=op.f("ck_delivery_evidences_void_coherent"),
        ),
        sa.CheckConstraint(
            "length(trim(file_name)) > 0", name=op.f("ck_delivery_evidences_file_name_not_blank")
        ),
        sa.CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760",
            name=op.f("ck_delivery_evidences_size_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["attempt_id", "shipment_id", "customer_id"],
            [
                "delivery_attempts.id",
                "delivery_attempts.shipment_id",
                "delivery_attempts.customer_id",
            ],
            name="fk_delivery_evidences_attempt_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_delivery_evidences_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by_id"],
            ["users.id"],
            name=op.f("fk_delivery_evidences_uploaded_by_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["voided_by_id"],
            ["users.id"],
            name=op.f("fk_delivery_evidences_voided_by_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_delivery_evidences")),
        sa.UniqueConstraint("stored_name", name="uq_delivery_evidences_stored_name"),
    )
    with op.batch_alter_table("delivery_evidences", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_delivery_evidences_attempt_id"), ["attempt_id"], unique=False
        )
        batch_op.create_index(
            "ix_delivery_evidences_attempt_uploaded", ["attempt_id", "uploaded_at"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_delivery_evidences_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_delivery_evidences_shipment_id"), ["shipment_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_delivery_evidences_uploaded_by_id"), ["uploaded_by_id"], unique=False
        )

    op.create_table(
        "delivery_reschedules",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("from_attempt_id", sa.Uuid(), nullable=False),
        sa.Column("scheduled_for", sa.Date(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("recorded_by_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "reason IS NULL OR length(trim(reason)) > 0",
            name=op.f("ck_delivery_reschedules_reason_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_delivery_reschedules_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["from_attempt_id", "shipment_id", "customer_id"],
            [
                "delivery_attempts.id",
                "delivery_attempts.shipment_id",
                "delivery_attempts.customer_id",
            ],
            name="fk_delivery_reschedules_attempt_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_id"],
            ["users.id"],
            name=op.f("fk_delivery_reschedules_recorded_by_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_delivery_reschedules")),
    )
    with op.batch_alter_table("delivery_reschedules", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_delivery_reschedules_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_delivery_reschedules_from_attempt_id"), ["from_attempt_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_delivery_reschedules_recorded_by_id"), ["recorded_by_id"], unique=False
        )
        batch_op.create_index(
            "ix_delivery_reschedules_shipment_created", ["shipment_id", "created_at"], unique=False
        )

    op.create_table(
        "delivery_attempt_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("shipment_item_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("delivered_quantity", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.CheckConstraint(
            "delivered_quantity > 0",
            name=op.f("ck_delivery_attempt_items_delivered_quantity_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["attempt_id", "customer_id"],
            ["delivery_attempts.id", "delivery_attempts.customer_id"],
            name="fk_delivery_attempt_items_attempt_owner",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_delivery_attempt_items_customer_id_customers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["shipment_item_id", "customer_id"],
            ["shipment_items.id", "shipment_items.customer_id"],
            name="fk_delivery_attempt_items_shipment_item_owner",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_delivery_attempt_items")),
        sa.UniqueConstraint(
            "attempt_id", "shipment_item_id", name="uq_delivery_attempt_items_attempt_item"
        ),
    )
    with op.batch_alter_table("delivery_attempt_items", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_delivery_attempt_items_attempt_id"), ["attempt_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_delivery_attempt_items_customer_id"), ["customer_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_delivery_attempt_items_shipment_item_id"),
            ["shipment_item_id"],
            unique=False,
        )

    op.execute(f"ALTER SEQUENCE {SEQUENCE[0]} OWNED BY {SEQUENCE[1]}.number")

    # --- CHECK constraints of existing tables -----------------------------------------------------
    op.create_check_constraint(
        op.f("ck_shipment_items_delivered_not_negative"),
        "shipment_items",
        "delivered_quantity >= 0",
    )
    op.create_check_constraint(
        op.f("ck_shipment_items_returned_not_negative"), "shipment_items", "returned_quantity >= 0"
    )
    op.create_check_constraint(
        op.f("ck_shipment_items_delivery_within_quantity"),
        "shipment_items",
        "delivered_quantity + returned_quantity <= quantity",
    )
    op.create_check_constraint(
        op.f("ck_order_lines_delivered_not_negative"), "order_lines", "delivered_quantity >= 0"
    )
    op.create_check_constraint(
        op.f("ck_order_lines_delivered_within_shipped"),
        "order_lines",
        "delivered_quantity <= shipped_quantity",
    )

    # --- Backfill: envíos ya RETURNED en la Etapa 6 devolvieron todo lo despachado ---------------------
    op.execute(
        "UPDATE shipment_items SET returned_quantity = quantity "
        "WHERE shipment_id IN (SELECT id FROM shipments WHERE status = 'RETURNED')"
    )

    # --- Triggers ------------------------------------------------------------------------------------
    for function in FUNCTIONS:
        op.execute(function)
    for name, table, timing, function in TRIGGERS:
        op.execute(
            f"CREATE TRIGGER {name} {timing} ON {table} FOR EACH ROW EXECUTE FUNCTION {function}()"
        )

    # --- Reference data -------------------------------------------------------------------------------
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

    # Triggers on tables that stay (the ones of the dropped tables go with them).
    for name, table, _, _ in TRIGGERS:
        if table in ("shipment_items", "order_lines", "shipments"):
            op.execute(f"DROP TRIGGER IF EXISTS {name} ON {table}")
    for name in (
        "ck_shipment_items_delivery_within_quantity",
        "ck_shipment_items_returned_not_negative",
        "ck_shipment_items_delivered_not_negative",
    ):
        op.drop_constraint(op.f(name), "shipment_items", type_="check")
    for name in (
        "ck_order_lines_delivered_within_shipped",
        "ck_order_lines_delivered_not_negative",
    ):
        op.drop_constraint(op.f(name), "order_lines", type_="check")

    with op.batch_alter_table("delivery_attempt_items", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_delivery_attempt_items_shipment_item_id"))
        batch_op.drop_index(batch_op.f("ix_delivery_attempt_items_customer_id"))
        batch_op.drop_index(batch_op.f("ix_delivery_attempt_items_attempt_id"))

    op.drop_table("delivery_attempt_items")
    with op.batch_alter_table("delivery_reschedules", schema=None) as batch_op:
        batch_op.drop_index("ix_delivery_reschedules_shipment_created")
        batch_op.drop_index(batch_op.f("ix_delivery_reschedules_recorded_by_id"))
        batch_op.drop_index(batch_op.f("ix_delivery_reschedules_from_attempt_id"))
        batch_op.drop_index(batch_op.f("ix_delivery_reschedules_customer_id"))

    op.drop_table("delivery_reschedules")
    with op.batch_alter_table("delivery_evidences", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_delivery_evidences_uploaded_by_id"))
        batch_op.drop_index(batch_op.f("ix_delivery_evidences_shipment_id"))
        batch_op.drop_index(batch_op.f("ix_delivery_evidences_customer_id"))
        batch_op.drop_index("ix_delivery_evidences_attempt_uploaded")
        batch_op.drop_index(batch_op.f("ix_delivery_evidences_attempt_id"))

    op.drop_table("delivery_evidences")
    with op.batch_alter_table("delivery_attempts", schema=None) as batch_op:
        batch_op.drop_index("ix_delivery_attempts_shipment_attempted")
        batch_op.drop_index(batch_op.f("ix_delivery_attempts_recorded_by_id"))
        batch_op.drop_index(batch_op.f("ix_delivery_attempts_customer_id"))
        batch_op.drop_index("ix_delivery_attempts_customer_attempted")
        batch_op.drop_index(batch_op.f("ix_delivery_attempts_carrier_id"))
        batch_op.drop_index("ix_delivery_attempts_carrier_attempted")

    op.drop_table("delivery_attempts")
    with op.batch_alter_table("shipment_items", schema=None) as batch_op:
        batch_op.drop_constraint("uq_shipment_items_id_customer_id", type_="unique")
        batch_op.drop_column("returned_quantity")
        batch_op.drop_column("delivered_quantity")

    with op.batch_alter_table("order_lines", schema=None) as batch_op:
        batch_op.drop_column("delivered_quantity")

    for function in NEW_FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {function}()")
    op.execute(f"DROP SEQUENCE IF EXISTS {SEQUENCE[0]}")
