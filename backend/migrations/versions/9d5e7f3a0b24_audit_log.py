"""audit: audit_log (append-only, trigger-written, hash chain), audit_publication, permissions

Etapa 9 (see ``docs/etapa9-auditoria-contrato.md``). This revision creates:

- ``audit_log``: immutable (``trg_audit_log_immutable`` -> ``trace_append_only``: no UPDATE / DELETE).
  Written ONLY by the generic AFTER INSERT OR UPDATE (OR DELETE) row trigger function ``trace_audit_row()``, in
  the same transaction as the audited change. No foreign keys on purpose (the registry must
  outlive referenced rows and never block them); ``customer_id`` is nullable (global entities).
- ``audit_publication``: single row (``id = 1``, ``CHECK (id = 1)``) with the publication watermark
  ``last_audit_id`` to MongoDB. ``trg_audit_publication_guard``: never deleted, ``last_audit_id``
  never decreases. Only UPDATE is allowed (seeded here with ``last_audit_id = 0``).
- ``trace_audit_row_hash(audit_log)`` and ``trace_audit_row()``.
- one trigger ``trg_audit_<table>`` per audited table (list ``AUDITED_TABLES`` below).
- permissions ``audit.verify`` and ``traceability.read`` (``audit.read`` already existed from the
  first auth revision, so the catalog grows by 2, not 3) and the grants of the three codes.

What ``trace_audit_row()`` records (``entity_type = TG_TABLE_NAME``):

- INSERT: ``changes = {col: new}`` of every column (except ``updated_at`` / ``row_version``),
  ``event_type = '<table>.created'``, ``status_to`` = initial ``status`` (``status_from`` NULL).
- UPDATE: ``changes = {col: {"old": .., "new": ..}}`` only of the columns that changed (ignoring
  ``updated_at`` / ``row_version``). If nothing relevant changed no row is written.
  ``event_type = '<table>.status_changed'`` when ``status`` changed (``status_from`` / ``status_to``)
  or ``'<table>.updated'``.
- redaction: columns matching ``password_hash|token_hash|secret|api_key|private_key`` never appear
  in ``changes``; their names go to ``redacted_columns`` (on UPDATE only if they changed, on INSERT
  only if not NULL). A change that only touches redacted columns still writes a row.
- ``customer_id``: ``customer_id`` of the row (for ``customers``, its own ``id``), else NULL.
- actor: ``current_setting('trace.actor_id', true)`` (must be a uuid), else the row's
  ``updated_by_id`` / ``created_by_id`` (INSERT: created first), else NULL. ``actor_type``:
  ``trace.actor_type`` in (USER, CARRIER_API, SYSTEM) (USER without actor -> SYSTEM), else USER if
  there is an actor, else SYSTEM. ``source``: ``trace.source`` in (API, CLI, WEBHOOK, MIGRATION),
  else ``UNKNOWN``. ``request_id`` (64) / ``ip_address`` (45) from ``trace.request_id`` /
  ``trace.ip`` (truncated, never validated: the trigger must not abort a business transaction).
- entity id: ``id`` when it is a uuid; ``roles`` / ``user_roles`` (integer ids) use
  ``md5('<table>:<id>')::uuid`` and ``role_permissions`` (composite key, no ``id``) uses
  ``md5('role_permissions:<role_id>:<permission_id>')::uuid``.
- hash chain per entity: ``pg_advisory_xact_lock(hashtextextended('<table>:<entity_id>', 0))`` is
  taken, then ``prev_hash`` = ``row_hash`` of the latest ``audit_log`` row of the same entity
  (NULL if none) and ``row_hash = trace_audit_row_hash(row)`` = hex sha256 (native ``sha256()``,
  no extension) of the UTF-8 string made of the following fields joined with ``chr(31)``, NULL as
  empty string: ``audit_id, occurred_at (UTC 'YYYY-MM-DD"T"HH24:MI:SS.US'), entity_type,
  entity_id, operation, event_type, customer_id, actor_user_id, actor_type, source, request_id,
  ip_address, status_from, status_to, array_to_string(redacted_columns, ','), changes::text,
  prev_hash``. ``changes::text`` is the PostgreSQL jsonb text output (verify in SQL with
  ``row_hash = trace_audit_row_hash(audit_log)`` or fetch ``changes::text``).

- DELETE (tables in ``DELETE_AUDITED_TABLES``, trigger ``AFTER INSERT OR UPDATE OR DELETE``): uses
  ``OLD``; ``changes = {col: old}`` of every column of the deleted row (except ``updated_at`` /
  ``row_version``; redacted columns as in INSERT), ``event_type = '<table>.deleted'``,
  ``status_from`` = last ``status`` (``status_to`` NULL), ``operation = 'DELETE'``. Actor, redaction,
  derived entity ids and hash chain work exactly as above. It also fires for rows removed by
  ``ON DELETE CASCADE`` (a deleted role leaves one ``role_permissions.deleted`` row per grant and
  one ``user_roles.deleted`` per assignment). It does NOT fire for TRUNCATE (statement level, not
  covered) and never for ``audit_log`` itself. The hash format is unchanged
  (``trace_audit_row_hash`` already includes ``operation`` and ``changes``).

Audited tables (``AUDITED_TABLES``) exclude ``inventory_balances`` (derived balances), the
append-only histories (``order_events``, ``shipment_tracking_events``, ``incident_events``,
``incident_comments``), ``permissions`` (catalog), auth tables (sessions / refresh tokens / login
attempts) and ``audit_*``.

The permission seed is executed BEFORE the audit triggers are created (``role_permissions`` is
audited), so this migration does not audit itself. Downgrade removes the triggers first, then the
permissions (and grants), tables and functions.

Revision ID: 9d5e7f3a0b24
Revises: 8c4d6e2f9a13
Create Date: 2026-12-17 17:10:00.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "9d5e7f3a0b24"
down_revision = "8c4d6e2f9a13"
branch_labels = None
depends_on = None

AUDITED_TABLES = [
    # users and roles
    "users",
    "user_roles",
    "roles",
    "role_permissions",
    # master data
    "customers",
    "customer_contacts",
    "product_categories",
    "products",
    "product_identifiers",
    "product_lots",
    "product_serials",
    # warehouses
    "warehouses",
    "locations",
    # receipts
    "receipt_orders",
    "receipt_order_lines",
    "receipts",
    "receipt_lines",
    "receipt_line_serials",
    "receipt_evidences",
    "receipt_discrepancies",
    # inventory (not inventory_balances)
    "inventory_movements",
    "inventory_reservations",
    "inventory_reservation_allocations",
    "inventory_transfers",
    "inventory_transfer_lines",
    # requests and approvals
    "approval_policies",
    "operation_requests",
    "operation_request_lines",
    "request_attachments",
    "request_approvals",
    # orders
    "orders",
    "order_lines",
    # picking
    "picking_orders",
    "picking_lines",
    "picking_differences",
    # carriers
    "carriers",
    "carrier_services",
    "carrier_contacts",
    "carrier_coverage",
    # shipments and dispatches
    "shipments",
    "shipment_packages",
    "shipment_items",
    "dispatches",
    "dispatch_documents",
    # deliveries
    "delivery_attempts",
    "delivery_attempt_items",
    "delivery_evidences",
    "delivery_reschedules",
    # incidents
    "incident_types",
    "incidents",
    "incident_resolutions",
    "incident_evidences",
]

# Tables whose physical DELETE is audited as well (``AFTER INSERT OR UPDATE OR DELETE``): the
# permission tables (revocations, cascades from ``roles``) and every table the services delete
# physically (``db.session.delete``): ``user_roles`` (users.services), ``carrier_coverage``
# (carriers.services), ``shipment_packages`` / ``shipment_items`` (shipments.services) and
# ``inventory_reservation_allocations`` (inventory.services). Every other audited table is
# append-only, immutable on DELETE, or deactivated (``is_active``) instead of deleted.
DELETE_AUDITED_TABLES = {
    "user_roles",
    "role_permissions",
    "roles",
    "carrier_coverage",
    "shipment_packages",
    "shipment_items",
    "inventory_reservation_allocations",
}

# ``audit.read`` already exists since the first auth revision (5ab9847c197f: SUPER_ADMIN,
# LOGISTICS_ADMIN, AUDITOR); only ``audit.verify`` and ``traceability.read`` are new (the grants
# below are idempotent and re-assert the contract's ``audit.read`` assignment).
NEW_PERMISSIONS = [
    ("audit.verify", "Verificar la integridad de la cadena de hashes de auditoría"),
    ("traceability.read", "Consultar la trazabilidad de pedidos, recepciones, envíos y productos"),
]
ALL_NEW = [code for code, _ in NEW_PERMISSIONS]
ROLE_GRANTS = {
    "SUPER_ADMIN": ["audit.read", "audit.verify", "traceability.read"],
    "LOGISTICS_ADMIN": ["audit.read", "traceability.read"],
    "SUPERVISOR": ["traceability.read"],
    "RECEIVING_OPERATOR": ["traceability.read"],
    "WAREHOUSE_OPERATOR": ["traceability.read"],
    "PICKER": ["traceability.read"],
    "DISPATCH_OPERATOR": ["traceability.read"],
    "AUDITOR": ["audit.read", "audit.verify", "traceability.read"],
    "CUSTOMER_USER": ["traceability.read"],
}

UUID_RE = "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"

HASH_FUNCTION = """
CREATE FUNCTION trace_audit_row_hash(a audit_log) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT encode(sha256(convert_to(concat_ws(chr(31),
        coalesce(a.audit_id::text, ''),
        coalesce(to_char(a.occurred_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US'), ''),
        coalesce(a.entity_type, ''),
        coalesce(a.entity_id::text, ''),
        coalesce(a.operation, ''),
        coalesce(a.event_type, ''),
        coalesce(a.customer_id::text, ''),
        coalesce(a.actor_user_id::text, ''),
        coalesce(a.actor_type, ''),
        coalesce(a.source, ''),
        coalesce(a.request_id, ''),
        coalesce(a.ip_address, ''),
        coalesce(a.status_from, ''),
        coalesce(a.status_to, ''),
        coalesce(array_to_string(a.redacted_columns, ','), ''),
        coalesce(a.changes::text, ''),
        coalesce(a.prev_hash, '')
    ), 'UTF8')), 'hex')
$$
"""

AUDIT_FUNCTION = f"""
CREATE FUNCTION trace_audit_row() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    c_sensitive constant text := 'password_hash|token_hash|secret|api_key|private_key';
    c_uuid constant text := '{UUID_RE}';
    j_new jsonb;  -- NEW row, or OLD row on DELETE
    j_old jsonb;
    v_entity uuid;
    v_customer uuid;
    v_actor_text text;
    v_actor uuid;
    v_actor_type text;
    v_source text;
    v_changes jsonb;
    v_redacted text[];
    v_status_from text;
    v_status_to text;
    v_event text;
    v_prev text;
    v_row audit_log;
BEGIN
    IF TG_OP = 'DELETE' THEN
        j_new := to_jsonb(OLD);
    ELSE
        j_new := to_jsonb(NEW);
    END IF;
    IF TG_OP = 'UPDATE' THEN
        j_old := to_jsonb(OLD);
        IF j_new = j_old THEN
            RETURN NULL;
        END IF;
        SELECT coalesce(jsonb_object_agg(n.key, jsonb_build_object('old', o.value, 'new', n.value))
                        FILTER (WHERE n.key !~ c_sensitive), '{{}}'::jsonb),
               coalesce(array_agg(n.key ORDER BY n.key) FILTER (WHERE n.key ~ c_sensitive),
                        '{{}}'::text[])
          INTO v_changes, v_redacted
          FROM jsonb_each(j_new) n
          LEFT JOIN jsonb_each(j_old) o ON o.key = n.key
         WHERE n.key NOT IN ('updated_at', 'row_version')
           AND n.value IS DISTINCT FROM o.value;
        IF v_changes = '{{}}'::jsonb AND cardinality(v_redacted) = 0 THEN
            RETURN NULL;
        END IF;
        IF j_new->>'status' IS DISTINCT FROM j_old->>'status' THEN
            v_status_from := left(j_old->>'status', 40);
            v_status_to := left(j_new->>'status', 40);
            v_event := TG_TABLE_NAME || '.status_changed';
        ELSE
            v_event := TG_TABLE_NAME || '.updated';
        END IF;
    ELSE
        -- INSERT (new values) and DELETE (old values of the removed row): {{col: value}}.
        SELECT coalesce(jsonb_object_agg(key, value) FILTER (WHERE key !~ c_sensitive),
                        '{{}}'::jsonb),
               coalesce(array_agg(key ORDER BY key)
                        FILTER (WHERE key ~ c_sensitive AND value <> 'null'::jsonb),
                        '{{}}'::text[])
          INTO v_changes, v_redacted
          FROM jsonb_each(j_new)
         WHERE key NOT IN ('updated_at', 'row_version');
        IF TG_OP = 'DELETE' THEN
            v_status_from := left(j_new->>'status', 40);
            v_event := TG_TABLE_NAME || '.deleted';
        ELSE
            v_status_to := left(j_new->>'status', 40);
            v_event := TG_TABLE_NAME || '.created';
        END IF;
    END IF;

    -- Entity id: uuid ``id``; otherwise a deterministic uuid derived from the key.
    IF TG_TABLE_NAME = 'role_permissions' THEN
        v_entity := md5('role_permissions:' || (j_new->>'role_id') || ':' || (j_new->>'permission_id'))::uuid;
    ELSIF j_new->>'id' ~* c_uuid THEN
        v_entity := (j_new->>'id')::uuid;
    ELSE
        v_entity := md5(TG_TABLE_NAME || ':' || coalesce(j_new->>'id', ''))::uuid;
    END IF;

    IF TG_TABLE_NAME = 'customers' THEN
        v_customer := v_entity;
    ELSIF j_new->>'customer_id' ~* c_uuid THEN
        v_customer := (j_new->>'customer_id')::uuid;
    END IF;

    -- Actor: session setting, then the row's own audit columns, then none (SYSTEM).
    v_actor_text := nullif(current_setting('trace.actor_id', true), '');
    IF (v_actor_text IS NULL OR v_actor_text !~* c_uuid)
       AND coalesce(current_setting('trace.actor_type', true), '') NOT IN ('CARRIER_API', 'SYSTEM') THEN
        IF TG_OP = 'INSERT' THEN
            v_actor_text := coalesce(j_new->>'created_by_id', j_new->>'updated_by_id');
        ELSE
            v_actor_text := coalesce(j_new->>'updated_by_id', j_new->>'created_by_id');
        END IF;
    END IF;
    IF v_actor_text IS NOT NULL AND v_actor_text ~* c_uuid THEN
        v_actor := v_actor_text::uuid;
    END IF;
    v_actor_type := current_setting('trace.actor_type', true);
    IF v_actor_type NOT IN ('USER', 'CARRIER_API', 'SYSTEM') OR v_actor_type IS NULL THEN
        v_actor_type := CASE WHEN v_actor IS NOT NULL THEN 'USER' ELSE 'SYSTEM' END;
    ELSIF v_actor_type = 'USER' AND v_actor IS NULL THEN
        v_actor_type := 'SYSTEM';
    END IF;
    v_source := current_setting('trace.source', true);
    IF v_source IS NULL OR v_source NOT IN ('API', 'CLI', 'WEBHOOK', 'MIGRATION') THEN
        v_source := 'UNKNOWN';
    END IF;

    -- Per-entity hash chain, serialised per entity.
    PERFORM pg_advisory_xact_lock(hashtextextended(TG_TABLE_NAME || ':' || v_entity::text, 0));
    SELECT row_hash INTO v_prev
      FROM audit_log
     WHERE entity_type = TG_TABLE_NAME AND entity_id = v_entity
     ORDER BY id DESC
     LIMIT 1;

    v_row.audit_id := gen_random_uuid();
    v_row.occurred_at := clock_timestamp();
    v_row.entity_type := TG_TABLE_NAME;
    v_row.entity_id := v_entity;
    v_row.operation := TG_OP;
    v_row.event_type := v_event;
    v_row.customer_id := v_customer;
    v_row.actor_user_id := v_actor;
    v_row.actor_type := v_actor_type;
    v_row.source := v_source;
    v_row.request_id := left(nullif(current_setting('trace.request_id', true), ''), 64);
    v_row.ip_address := left(nullif(current_setting('trace.ip', true), ''), 45);
    v_row.status_from := v_status_from;
    v_row.status_to := v_status_to;
    v_row.changes := v_changes;
    v_row.redacted_columns := v_redacted;
    v_row.prev_hash := v_prev;
    v_row.row_hash := trace_audit_row_hash(v_row);

    INSERT INTO audit_log (audit_id, occurred_at, entity_type, entity_id, operation, event_type,
                           customer_id, actor_user_id, actor_type, source, request_id, ip_address,
                           status_from, status_to, changes, redacted_columns, prev_hash, row_hash)
    VALUES (v_row.audit_id, v_row.occurred_at, v_row.entity_type, v_row.entity_id, v_row.operation,
            v_row.event_type, v_row.customer_id, v_row.actor_user_id, v_row.actor_type, v_row.source,
            v_row.request_id, v_row.ip_address, v_row.status_from, v_row.status_to, v_row.changes,
            v_row.redacted_columns, v_row.prev_hash, v_row.row_hash);
    RETURN NULL;
END;
$$
"""

PUBLICATION_FUNCTION = """
CREATE FUNCTION audit_publication_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION USING ERRCODE = 'check_violation',
            CONSTRAINT = 'trg_audit_publication_no_delete',
            MESSAGE = 'audit_publication is never deleted';
    END IF;
    IF NEW.last_audit_id < OLD.last_audit_id THEN
        RAISE EXCEPTION USING ERRCODE = 'check_violation',
            CONSTRAINT = 'trg_audit_publication_monotonic',
            MESSAGE = 'the audit publication watermark never decreases';
    END IF;
    RETURN NEW;
END;
$$
"""


def upgrade():
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column(
            "audit_id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("entity_type", sa.String(length=63), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("operation", sa.String(length=6), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("actor_type", sa.String(length=12), server_default=sa.text("'SYSTEM'"), nullable=False),
        sa.Column("source", sa.String(length=10), server_default=sa.text("'UNKNOWN'"), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("status_from", sa.String(length=40), nullable=True),
        sa.Column("status_to", sa.String(length=40), nullable=True),
        sa.Column(
            "changes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "redacted_columns",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("prev_hash", sa.String(length=64), nullable=True),
        sa.Column("row_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint("operation IN ('INSERT', 'UPDATE', 'DELETE')", name=op.f("ck_audit_log_operation_valid")),
        sa.CheckConstraint(
            "actor_type IN ('USER', 'CARRIER_API', 'SYSTEM')", name=op.f("ck_audit_log_actor_type_valid")
        ),
        sa.CheckConstraint(
            "source IN ('API', 'CLI', 'WEBHOOK', 'MIGRATION', 'UNKNOWN')",
            name=op.f("ck_audit_log_source_valid"),
        ),
        sa.CheckConstraint("jsonb_typeof(changes) = 'object'", name=op.f("ck_audit_log_changes_is_object")),
        sa.CheckConstraint("row_hash ~ '^[0-9a-f]{64}$'", name=op.f("ck_audit_log_row_hash_format")),
        sa.CheckConstraint(
            "prev_hash IS NULL OR prev_hash ~ '^[0-9a-f]{64}$'", name=op.f("ck_audit_log_prev_hash_format")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_log")),
        sa.UniqueConstraint("audit_id", name=op.f("uq_audit_log_audit_id")),
    )
    with op.batch_alter_table("audit_log", schema=None) as batch_op:
        batch_op.create_index("ix_audit_log_actor_occurred", ["actor_user_id", "occurred_at"], unique=False)
        batch_op.create_index("ix_audit_log_customer_occurred", ["customer_id", "occurred_at"], unique=False)
        batch_op.create_index("ix_audit_log_entity", ["entity_type", "entity_id", "id"], unique=False)
        batch_op.create_index("ix_audit_log_event_type_occurred", ["event_type", "occurred_at"], unique=False)
        batch_op.create_index("ix_audit_log_occurred_at", ["occurred_at"], unique=False)

    op.create_table(
        "audit_publication",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("last_audit_id", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_audit_publication_single_row")),
        sa.CheckConstraint("last_audit_id >= 0", name=op.f("ck_audit_publication_last_audit_id_not_negative")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_publication")),
    )
    op.execute("INSERT INTO audit_publication (id, last_audit_id) VALUES (1, 0)")

    # --- Functions and structural triggers ---------------------------------------------------------
    op.execute(HASH_FUNCTION)
    op.execute(AUDIT_FUNCTION)
    op.execute(PUBLICATION_FUNCTION)
    op.execute(
        "CREATE TRIGGER trg_audit_log_immutable BEFORE UPDATE OR DELETE ON audit_log "
        "FOR EACH ROW EXECUTE FUNCTION trace_append_only()"
    )
    op.execute(
        "CREATE TRIGGER trg_audit_publication_guard BEFORE UPDATE OR DELETE ON audit_publication "
        "FOR EACH ROW EXECUTE FUNCTION audit_publication_guard()"
    )

    # --- Permissions (BEFORE the audit triggers: role_permissions is audited) -----------------------
    bind = op.get_bind()
    permissions = sa.table(
        "permissions", sa.column("code", sa.String), sa.column("description", sa.String)
    )
    op.bulk_insert(permissions, [{"code": c, "description": d} for c, d in NEW_PERMISSIONS])
    grant = sa.text(
        "INSERT INTO role_permissions (role_id, permission_id) "
        "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = ANY(:codes) "
        "WHERE r.name = :role_name ON CONFLICT DO NOTHING"
    ).bindparams(sa.bindparam("codes", type_=sa.ARRAY(sa.String())))
    for role_name, codes in ROLE_GRANTS.items():
        bind.execute(grant, {"role_name": role_name, "codes": codes})

    # --- Audit triggers -----------------------------------------------------------------------------
    for table in AUDITED_TABLES:
        events = "INSERT OR UPDATE OR DELETE" if table in DELETE_AUDITED_TABLES else "INSERT OR UPDATE"
        op.execute(
            f"CREATE TRIGGER trg_audit_{table} AFTER {events} ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION trace_audit_row()"
        )


def downgrade():
    for table in reversed(AUDITED_TABLES):
        op.execute(f"DROP TRIGGER IF EXISTS trg_audit_{table} ON {table}")

    # role_permissions rows go away with ON DELETE CASCADE.
    op.get_bind().execute(
        sa.text("DELETE FROM permissions WHERE code = ANY(:codes)").bindparams(
            sa.bindparam("codes", type_=sa.ARRAY(sa.String()))
        ),
        {"codes": ALL_NEW},
    )

    op.execute("DROP TRIGGER IF EXISTS trg_audit_publication_guard ON audit_publication")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_log_immutable ON audit_log")
    op.execute("DROP FUNCTION IF EXISTS trace_audit_row()")
    op.execute("DROP FUNCTION IF EXISTS trace_audit_row_hash(audit_log)")
    op.execute("DROP FUNCTION IF EXISTS audit_publication_guard()")

    op.drop_table("audit_publication")
    with op.batch_alter_table("audit_log", schema=None) as batch_op:
        batch_op.drop_index("ix_audit_log_occurred_at")
        batch_op.drop_index("ix_audit_log_event_type_occurred")
        batch_op.drop_index("ix_audit_log_entity")
        batch_op.drop_index("ix_audit_log_customer_occurred")
        batch_op.drop_index("ix_audit_log_actor_occurred")
    op.drop_table("audit_log")
