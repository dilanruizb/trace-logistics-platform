"""incidents: types, incidents, events, comments, resolutions, evidences

Etapa 8. Besides the tables (incident_types, incidents, incident_events, incident_comments,
incident_resolutions, incident_evidences), this revision:

- creates the sequence ``incident_number_seq`` (INC-), owned by ``incidents.number``;
- adds ``uq_picking_orders_id_customer_id`` and ``uq_receipt_discrepancies_id_customer_id``
  (targets of the ownership FKs of ``incidents``);
- seeds (idempotently, ``ON CONFLICT (code) DO NOTHING``) the 11 system incident types;
- triggers (all ``check_violation`` with ``CONSTRAINT = 'trg_...'``):

  * ``trg_incidents_integrity`` (insert / update / delete). INSERT: type active, initial status
    OPEN (no assignee) or ASSIGNED (with assignee), ``reopened_count`` 0, ``occurred_at`` not
    later than now + 30 s, a related dispatch contains a shipment of the incident customer.
    UPDATE: identity columns and the related operation / product / lot / serial / quantity
    are immutable; status graph of the contract; ``reopened_count`` + 1 exactly when entering
    REOPENED; RESOLVED only when ``count(resolutions) = reopened_count + 1``; CLOSED of a type
    with ``requires_closure_approval`` needs ``closed_by_id`` different from the user that
    resolved; assignee / priority / resolved_at frozen while RESOLVED / CLOSED. DELETE: never.
  * ``trg_incident_types_integrity``: never deleted, ``code`` / ``is_system`` immutable.
  * ``trg_incident_events_immutable`` / ``trg_incident_comments_immutable``: append-only
    (``trace_append_only``).
  * ``trg_incident_resolutions_integrity``: INSERT only while the incident is IN_RESOLUTION and
    when ``count(resolutions) = reopened_count`` (one per cycle), closure_* NULL, the compensation
    reference (if any) exists and belongs to the customer; UPDATE only the ``closure_*`` trio,
    once, while the incident is CLOSED, equal to ``closed_by_id`` / ``closed_at`` of the incident
    and on the latest resolution; never deleted.
  * ``trg_incident_evidences_integrity``: no DELETE, no insert on a CLOSED incident nor already
    voided, only the voiding trio may change and only once.

  Write order a service must respect: the resolution row is INSERTED (incident IN_RESOLUTION)
  BEFORE the incident goes to RESOLVED; the incident is UPDATED to CLOSED BEFORE the
  ``closure_*`` of the resolution is set; on reopen ``reopened_count`` is incremented in the same
  UPDATE that sets REOPENED and clears ``resolved_at`` / ``closed_at`` / ``closed_by_id``;
  events / comments can be inserted at any time.
- permissions incidents.read / create / manage / approve_closure / reopen / configure
  (48 -> 54) and their grants.

Downgrade: permissions (and their grants), the six tables (with their triggers, indexes and the
seeded types), the trigger functions, the two unique constraints and the sequence are removed.
Other modules are not affected (incidents only reference them).

Revision ID: 8c4d6e2f9a13
Revises: 7b3e5a1c8d02
Create Date: 2026-12-17 15:54:30.168644

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "8c4d6e2f9a13"
down_revision = "7b3e5a1c8d02"
branch_labels = None
depends_on = None

SEQUENCE = ("incident_number_seq", "incidents")

NEW_PERMISSIONS = [
    ("incidents.read", "Consultar incidencias, su historial, comentarios y evidencias"),
    ("incidents.create", "Reportar incidencias, comentar y adjuntar evidencias"),
    ("incidents.manage", "Asignar, analizar, resolver y cerrar incidencias; anular evidencias"),
    ("incidents.approve_closure", "Cerrar incidencias de tipos que requieren aprobación de cierre"),
    ("incidents.reopen", "Reabrir incidencias resueltas o cerradas"),
    ("incidents.configure", "Administrar los tipos de incidencia"),
]
ALL_NEW = [code for code, _ in NEW_PERMISSIONS]
ROLE_GRANTS = {
    "SUPER_ADMIN": ALL_NEW,
    "LOGISTICS_ADMIN": ALL_NEW,
    "SUPERVISOR": [c for c in ALL_NEW if c != "incidents.configure"],
    "DISPATCH_OPERATOR": ["incidents.read", "incidents.create", "incidents.manage"],
    "AUDITOR": ["incidents.read"],
    "CUSTOMER_USER": ["incidents.read", "incidents.create"],
}

# (code, name, default_priority, requires_closure_approval, description)
SYSTEM_TYPES = [
    ("SHORTAGE", "Faltantes", "HIGH", False, "Cantidad recibida o entregada menor a la esperada."),
    ("OVERAGE", "Sobrantes", "NORMAL", False, "Cantidad recibida o entregada mayor a la esperada."),
    ("DAMAGED_GOODS", "Mercadería dañada", "HIGH", False, "Mercadería con daños o roturas."),
    (
        "INVENTORY_DIFFERENCE",
        "Diferencias de inventario",
        "NORMAL",
        False,
        "Diferencia entre el stock físico y el registrado.",
    ),
    (
        "PICKING_ERROR",
        "Error de preparación",
        "NORMAL",
        False,
        "Error al preparar un pedido (producto, lote o cantidad incorrectos).",
    ),
    (
        "DISPATCH_ERROR",
        "Error de despacho",
        "HIGH",
        False,
        "Error al despachar (envío, transportista o documentación incorrectos).",
    ),
    ("FAILED_DELIVERY", "Entrega fallida", "NORMAL", False, "Entrega que no pudo completarse."),
    ("DELAY", "Demora", "NORMAL", False, "Demora en una operación respecto de lo comprometido."),
    (
        "LOSS",
        "Pérdida",
        "CRITICAL",
        True,
        "Pérdida de mercadería. El cierre requiere aprobación de otro usuario.",
    ),
    ("DOCUMENT_ISSUE", "Problemas documentales", "LOW", False, "Documentación faltante, errónea o ilegible."),
    (
        "TRANSPORT_ISSUE",
        "Problemas de transporte",
        "NORMAL",
        False,
        "Inconvenientes durante el transporte.",
    ),
]


def _raise(constraint: str, message: str) -> str:
    return (
        f"RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = '{constraint}', "
        f"MESSAGE = '{message}'"
    )


TYPES_FUNCTION = f"""
CREATE FUNCTION incident_types_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        {_raise("trg_incident_types_no_delete", "incident types are never deleted: deactivate them")};
    END IF;
    IF NEW.code IS DISTINCT FROM OLD.code THEN
        {_raise("trg_incident_types_code_immutable", "the code of an incident type cannot change")};
    END IF;
    IF NEW.is_system IS DISTINCT FROM OLD.is_system THEN
        {_raise("trg_incident_types_system_immutable", "is_system of an incident type cannot change")};
    END IF;
    RETURN NEW;
END;
$$
"""

INCIDENTS_FUNCTION = f"""
CREATE FUNCTION incidents_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    type_active boolean;
    type_needs_approval boolean;
    resolution_count integer;
    last_resolver uuid;
BEGIN
    IF TG_OP = 'DELETE' THEN
        {_raise("trg_incidents_no_delete", "incidents are never deleted")};
    END IF;

    IF TG_OP = 'INSERT' THEN
        SELECT is_active INTO type_active FROM incident_types WHERE id = NEW.type_id;
        IF FOUND AND NOT type_active THEN
            {_raise("trg_incidents_type_inactive", "an inactive incident type cannot be used for new incidents")};
        END IF;
        IF NOT ((NEW.status = 'OPEN' AND NEW.assignee_id IS NULL)
                OR (NEW.status = 'ASSIGNED' AND NEW.assignee_id IS NOT NULL))
           OR NEW.reopened_count <> 0 THEN
            {_raise("trg_incidents_initial_status", "a new incident is OPEN, or ASSIGNED when it has an assignee")};
        END IF;
        IF NEW.occurred_at > now() + interval '30 seconds' THEN
            {_raise("trg_incidents_future", "occurred_at cannot be in the future")};
        END IF;
        IF NEW.dispatch_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM shipments
            WHERE dispatch_id = NEW.dispatch_id AND customer_id = NEW.customer_id
        ) THEN
            {_raise("trg_incidents_dispatch_customer", "the dispatch has no shipment of the customer of the incident")};
        END IF;
        RETURN NEW;
    END IF;

    -- UPDATE
    IF NEW.number IS DISTINCT FROM OLD.number
       OR NEW.type_id IS DISTINCT FROM OLD.type_id
       OR NEW.customer_id IS DISTINCT FROM OLD.customer_id
       OR NEW.reporter_id IS DISTINCT FROM OLD.reporter_id
       OR NEW.reporter_is_customer IS DISTINCT FROM OLD.reporter_is_customer
       OR NEW.occurred_at IS DISTINCT FROM OLD.occurred_at
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.receipt_order_id IS DISTINCT FROM OLD.receipt_order_id
       OR NEW.receipt_id IS DISTINCT FROM OLD.receipt_id
       OR NEW.receipt_discrepancy_id IS DISTINCT FROM OLD.receipt_discrepancy_id
       OR NEW.order_id IS DISTINCT FROM OLD.order_id
       OR NEW.picking_order_id IS DISTINCT FROM OLD.picking_order_id
       OR NEW.shipment_id IS DISTINCT FROM OLD.shipment_id
       OR NEW.delivery_attempt_id IS DISTINCT FROM OLD.delivery_attempt_id
       OR NEW.dispatch_id IS DISTINCT FROM OLD.dispatch_id
       OR NEW.product_id IS DISTINCT FROM OLD.product_id
       OR NEW.lot_id IS DISTINCT FROM OLD.lot_id
       OR NEW.serial_id IS DISTINCT FROM OLD.serial_id
       OR NEW.quantity IS DISTINCT FROM OLD.quantity THEN
        {_raise("trg_incidents_identity_immutable", "type, customer, reporter, dates, related operation, product and quantity of an incident cannot change")};
    END IF;

    IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
        (OLD.status = 'OPEN' AND NEW.status IN ('IN_ANALYSIS', 'ASSIGNED'))
        OR (OLD.status = 'ASSIGNED' AND NEW.status IN ('IN_ANALYSIS', 'IN_RESOLUTION'))
        OR (OLD.status = 'IN_ANALYSIS' AND NEW.status IN ('ASSIGNED', 'IN_RESOLUTION'))
        OR (OLD.status = 'IN_RESOLUTION' AND NEW.status IN ('IN_ANALYSIS', 'RESOLVED'))
        OR (OLD.status = 'RESOLVED' AND NEW.status IN ('CLOSED', 'REOPENED'))
        OR (OLD.status = 'CLOSED' AND NEW.status = 'REOPENED')
        OR (OLD.status = 'REOPENED' AND NEW.status IN ('IN_ANALYSIS', 'ASSIGNED', 'IN_RESOLUTION'))
    ) THEN
        {_raise("trg_incidents_transition", "invalid incident status transition")};
    END IF;

    IF NEW.status = 'REOPENED' AND OLD.status <> 'REOPENED' THEN
        IF NEW.reopened_count <> OLD.reopened_count + 1 THEN
            {_raise("trg_incidents_reopened_count", "reopened_count must increase by 1 when the incident is reopened")};
        END IF;
    ELSIF NEW.reopened_count <> OLD.reopened_count THEN
        {_raise("trg_incidents_reopened_count", "reopened_count only changes when the incident is reopened")};
    END IF;

    IF NEW.status = 'RESOLVED' AND OLD.status <> 'RESOLVED' THEN
        SELECT count(*) INTO resolution_count FROM incident_resolutions WHERE incident_id = NEW.id;
        IF resolution_count <> NEW.reopened_count + 1 THEN
            {_raise("trg_incidents_resolution_required", "an incident cannot be RESOLVED without its resolution")};
        END IF;
    END IF;

    IF NEW.status = 'CLOSED' AND OLD.status <> 'CLOSED' THEN
        SELECT requires_closure_approval INTO type_needs_approval
            FROM incident_types WHERE id = NEW.type_id;
        IF type_needs_approval THEN
            SELECT resolved_by_id INTO last_resolver FROM incident_resolutions
                WHERE incident_id = NEW.id ORDER BY resolved_at DESC, created_at DESC LIMIT 1;
            IF NEW.closed_by_id IS NOT DISTINCT FROM last_resolver THEN
                {_raise("trg_incidents_closure_segregation", "this incident type must be closed by a user other than the one who resolved it")};
            END IF;
        END IF;
    END IF;

    IF OLD.status IN ('RESOLVED', 'CLOSED') AND NEW.status IN ('RESOLVED', 'CLOSED') THEN
        IF NEW.assignee_id IS DISTINCT FROM OLD.assignee_id
           OR NEW.priority IS DISTINCT FROM OLD.priority
           OR NEW.resolved_at IS DISTINCT FROM OLD.resolved_at
           OR (OLD.status = 'CLOSED'
               AND (NEW.closed_at IS DISTINCT FROM OLD.closed_at
                    OR NEW.closed_by_id IS DISTINCT FROM OLD.closed_by_id)) THEN
            {_raise("trg_incidents_resolved_frozen", "a resolved or closed incident cannot change assignee, priority or resolution dates")};
        END IF;
    END IF;
    RETURN NEW;
END;
$$
"""

RESOLUTIONS_FUNCTION = f"""
CREATE FUNCTION incident_resolutions_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    inc record;
    existing integer;
    reference_ok boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        {_raise("trg_incident_resolutions_no_delete", "incident resolutions are never deleted")};
    END IF;

    SELECT status, reopened_count, closed_at, closed_by_id INTO inc
        FROM incidents WHERE id = NEW.incident_id;
    IF NOT FOUND THEN
        RETURN NEW; -- the composite FK reports the missing incident
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF inc.status <> 'IN_RESOLUTION' THEN
            {_raise("trg_incident_resolutions_state", "a resolution can only be recorded while the incident is IN_RESOLUTION")};
        END IF;
        SELECT count(*) INTO existing FROM incident_resolutions WHERE incident_id = NEW.incident_id;
        IF existing <> inc.reopened_count THEN
            {_raise("trg_incident_resolutions_one_per_cycle", "the incident already has a resolution for this cycle")};
        END IF;
        IF NEW.closure_approved_by_id IS NOT NULL OR NEW.closure_closed_at IS NOT NULL
           OR NEW.closure_notes IS NOT NULL THEN
            {_raise("trg_incident_resolutions_closure_on_insert", "a resolution is created without closure data")};
        END IF;
        IF NEW.compensation_reference_type IS NOT NULL THEN
            reference_ok := CASE NEW.compensation_reference_type
                WHEN 'INVENTORY_MOVEMENT' THEN EXISTS (
                    SELECT 1 FROM inventory_movements
                    WHERE id = NEW.compensation_reference_id AND customer_id = NEW.customer_id)
                WHEN 'RECEIPT' THEN EXISTS (
                    SELECT 1 FROM receipts
                    WHERE id = NEW.compensation_reference_id AND customer_id = NEW.customer_id)
                WHEN 'SHIPMENT' THEN EXISTS (
                    SELECT 1 FROM shipments
                    WHERE id = NEW.compensation_reference_id AND customer_id = NEW.customer_id)
                WHEN 'DELIVERY_ATTEMPT' THEN EXISTS (
                    SELECT 1 FROM delivery_attempts
                    WHERE id = NEW.compensation_reference_id AND customer_id = NEW.customer_id)
                WHEN 'ORDER' THEN EXISTS (
                    SELECT 1 FROM orders
                    WHERE id = NEW.compensation_reference_id AND customer_id = NEW.customer_id)
                ELSE false END;
            IF NOT reference_ok THEN
                {_raise("trg_incident_resolutions_compensation_reference", "the compensation reference does not exist for the customer of the incident")};
            END IF;
        END IF;
        RETURN NEW;
    END IF;

    -- UPDATE: only the closure trio, once, with the data of the closed incident.
    IF (to_jsonb(NEW) - 'closure_approved_by_id' - 'closure_closed_at' - 'closure_notes')
       IS DISTINCT FROM (to_jsonb(OLD) - 'closure_approved_by_id' - 'closure_closed_at' - 'closure_notes') THEN
        {_raise("trg_incident_resolutions_immutable", "only the closure fields of a resolution can change")};
    END IF;
    IF OLD.closure_closed_at IS NOT NULL THEN
        {_raise("trg_incident_resolutions_already_closed", "the closure of the resolution is already recorded")};
    END IF;
    IF NEW.closure_closed_at IS NULL THEN
        RETURN NEW;
    END IF;
    IF inc.status <> 'CLOSED'
       OR NEW.closure_approved_by_id IS DISTINCT FROM inc.closed_by_id
       OR NEW.closure_closed_at IS DISTINCT FROM inc.closed_at THEN
        {_raise("trg_incident_resolutions_closure_state", "the closure must match the closed incident (close the incident first)")};
    END IF;
    IF EXISTS (
        SELECT 1 FROM incident_resolutions
        WHERE incident_id = NEW.incident_id AND id <> NEW.id
          AND (resolved_at, created_at) > (NEW.resolved_at, NEW.created_at)
    ) THEN
        {_raise("trg_incident_resolutions_closure_latest", "only the latest resolution can be closed")};
    END IF;
    RETURN NEW;
END;
$$
"""

EVIDENCES_FUNCTION = f"""
CREATE FUNCTION incident_evidences_integrity_check() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    incident_status text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        {_raise("trg_incident_evidences_no_delete", "incident evidences are never deleted: void them")};
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.voided_at IS NOT NULL THEN
            {_raise("trg_incident_evidences_void_on_insert", "an evidence cannot be created voided")};
        END IF;
        SELECT status INTO incident_status FROM incidents WHERE id = NEW.incident_id;
        IF incident_status = 'CLOSED' THEN
            {_raise("trg_incident_evidences_incident_closed", "evidences cannot be attached to a closed incident")};
        END IF;
        RETURN NEW;
    END IF;
    IF (to_jsonb(NEW) - 'voided_at' - 'voided_by_id' - 'void_reason')
       IS DISTINCT FROM (to_jsonb(OLD) - 'voided_at' - 'voided_by_id' - 'void_reason') THEN
        {_raise("trg_incident_evidences_immutable", "only the voiding fields of an evidence can change")};
    END IF;
    IF OLD.voided_at IS NOT NULL
       AND (NEW.voided_at IS DISTINCT FROM OLD.voided_at
            OR NEW.voided_by_id IS DISTINCT FROM OLD.voided_by_id
            OR NEW.void_reason IS DISTINCT FROM OLD.void_reason) THEN
        {_raise("trg_incident_evidences_already_voided", "the evidence is already voided")};
    END IF;
    RETURN NEW;
END;
$$
"""

# (name, table, timing, function)
TRIGGERS = [
    (
        "trg_incident_types_integrity",
        "incident_types",
        "BEFORE UPDATE OR DELETE",
        "incident_types_integrity_check",
    ),
    (
        "trg_incidents_integrity",
        "incidents",
        "BEFORE INSERT OR UPDATE OR DELETE",
        "incidents_integrity_check",
    ),
    ("trg_incident_events_immutable", "incident_events", "BEFORE UPDATE OR DELETE", "trace_append_only"),
    (
        "trg_incident_comments_immutable",
        "incident_comments",
        "BEFORE UPDATE OR DELETE",
        "trace_append_only",
    ),
    (
        "trg_incident_resolutions_integrity",
        "incident_resolutions",
        "BEFORE INSERT OR UPDATE OR DELETE",
        "incident_resolutions_integrity_check",
    ),
    (
        "trg_incident_evidences_integrity",
        "incident_evidences",
        "BEFORE INSERT OR UPDATE OR DELETE",
        "incident_evidences_integrity_check",
    ),
]
FUNCTIONS = [TYPES_FUNCTION, INCIDENTS_FUNCTION, RESOLUTIONS_FUNCTION, EVIDENCES_FUNCTION]
# Functions created by this revision (trace_append_only already exists).
NEW_FUNCTIONS = [
    "incident_types_integrity_check",
    "incidents_integrity_check",
    "incident_resolutions_integrity_check",
    "incident_evidences_integrity_check",
]


def upgrade():
    op.execute(f"CREATE SEQUENCE {SEQUENCE[0]} AS bigint")

    # Targets of the ownership FKs of incidents.
    with op.batch_alter_table("picking_orders", schema=None) as batch_op:
        batch_op.create_unique_constraint("uq_picking_orders_id_customer_id", ["id", "customer_id"])

    with op.batch_alter_table("receipt_discrepancies", schema=None) as batch_op:
        batch_op.create_unique_constraint(
            "uq_receipt_discrepancies_id_customer_id", ["id", "customer_id"]
        )

    op.create_table('incident_types',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('code', sa.String(length=40), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('description', sa.String(length=500), nullable=True),
    sa.Column('default_priority', sa.String(length=10), server_default='NORMAL', nullable=False),
    sa.Column('requires_closure_approval', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('is_system', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_by_id', sa.Uuid(), nullable=True),
    sa.Column('updated_by_id', sa.Uuid(), nullable=True),
    sa.CheckConstraint("code ~ '^[A-Z][A-Z0-9_]{2,39}$'", name=op.f('ck_incident_types_code_format')),
    sa.CheckConstraint("default_priority IN ('LOW', 'NORMAL', 'HIGH', 'CRITICAL')", name=op.f('ck_incident_types_default_priority_valid')),
    sa.CheckConstraint('length(trim(name)) > 0', name=op.f('ck_incident_types_name_not_blank')),
    sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], name=op.f('fk_incident_types_created_by_id_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['updated_by_id'], ['users.id'], name=op.f('fk_incident_types_updated_by_id_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_incident_types')),
    sa.UniqueConstraint('code', name=op.f('uq_incident_types_code'))
    )
    with op.batch_alter_table('incident_types', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_incident_types_is_active'), ['is_active'], unique=False)

    op.create_table('incidents',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('number', sa.String(length=20), server_default=sa.text("trace_format_number('INC-'::text, nextval('incident_number_seq'::regclass))"), nullable=False),
    sa.Column('type_id', sa.Uuid(), nullable=False),
    sa.Column('customer_id', sa.Uuid(), nullable=False),
    sa.Column('warehouse_id', sa.Uuid(), nullable=True),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('priority', sa.String(length=10), server_default='NORMAL', nullable=False),
    sa.Column('status', sa.String(length=13), server_default='OPEN', nullable=False),
    sa.Column('occurred_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('reporter_id', sa.Uuid(), nullable=False),
    sa.Column('reporter_is_customer', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('assignee_id', sa.Uuid(), nullable=True),
    sa.Column('receipt_order_id', sa.Uuid(), nullable=True),
    sa.Column('receipt_id', sa.Uuid(), nullable=True),
    sa.Column('receipt_discrepancy_id', sa.Uuid(), nullable=True),
    sa.Column('order_id', sa.Uuid(), nullable=True),
    sa.Column('picking_order_id', sa.Uuid(), nullable=True),
    sa.Column('shipment_id', sa.Uuid(), nullable=True),
    sa.Column('delivery_attempt_id', sa.Uuid(), nullable=True),
    sa.Column('dispatch_id', sa.Uuid(), nullable=True),
    sa.Column('product_id', sa.Uuid(), nullable=True),
    sa.Column('lot_id', sa.Uuid(), nullable=True),
    sa.Column('serial_id', sa.Uuid(), nullable=True),
    sa.Column('quantity', sa.Numeric(precision=18, scale=3), nullable=True),
    sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('closed_by_id', sa.Uuid(), nullable=True),
    sa.Column('reopened_count', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('version', sa.Integer(), server_default=sa.text('1'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_by_id', sa.Uuid(), nullable=True),
    sa.Column('updated_by_id', sa.Uuid(), nullable=True),
    sa.CheckConstraint("(status = 'CLOSED') = (closed_at IS NOT NULL) AND (closed_at IS NULL) = (closed_by_id IS NULL)", name=op.f('ck_incidents_closed_coherent')),
    sa.CheckConstraint("(status IN ('RESOLVED', 'CLOSED')) = (resolved_at IS NOT NULL)", name=op.f('ck_incidents_resolved_coherent')),
    sa.CheckConstraint("priority IN ('LOW', 'NORMAL', 'HIGH', 'CRITICAL')", name=op.f('ck_incidents_priority_valid')),
    sa.CheckConstraint("status IN ('OPEN', 'IN_ANALYSIS', 'ASSIGNED', 'IN_RESOLUTION', 'RESOLVED', 'CLOSED', 'REOPENED')", name=op.f('ck_incidents_status_valid')),
    sa.CheckConstraint("status NOT IN ('ASSIGNED', 'IN_RESOLUTION') OR assignee_id IS NOT NULL", name=op.f('ck_incidents_assignee_required_by_status')),
    sa.CheckConstraint('length(trim(description)) > 0', name=op.f('ck_incidents_description_not_blank')),
    sa.CheckConstraint('length(trim(title)) > 0', name=op.f('ck_incidents_title_not_blank')),
    sa.CheckConstraint('lot_id IS NULL OR product_id IS NOT NULL', name=op.f('ck_incidents_lot_requires_product')),
    sa.CheckConstraint('num_nonnulls(receipt_order_id, receipt_id, receipt_discrepancy_id, order_id, picking_order_id, shipment_id, delivery_attempt_id, dispatch_id) <= 1', name=op.f('ck_incidents_single_related')),
    sa.CheckConstraint('quantity IS NULL OR (quantity > 0 AND product_id IS NOT NULL)', name=op.f('ck_incidents_quantity_positive_with_product')),
    sa.CheckConstraint('reopened_count >= 0', name=op.f('ck_incidents_reopened_count_not_negative')),
    sa.CheckConstraint('serial_id IS NULL OR product_id IS NOT NULL', name=op.f('ck_incidents_serial_requires_product')),
    sa.CheckConstraint('version >= 1', name=op.f('ck_incidents_version_positive')),
    sa.ForeignKeyConstraint(['assignee_id'], ['users.id'], name=op.f('fk_incidents_assignee_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['closed_by_id'], ['users.id'], name=op.f('fk_incidents_closed_by_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], name=op.f('fk_incidents_created_by_id_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_incidents_customer_id_customers'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['delivery_attempt_id', 'customer_id'], ['delivery_attempts.id', 'delivery_attempts.customer_id'], name='fk_incidents_delivery_attempt_owner', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['dispatch_id'], ['dispatches.id'], name=op.f('fk_incidents_dispatch_id_dispatches'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['lot_id', 'product_id'], ['product_lots.id', 'product_lots.product_id'], name='fk_incidents_lot_product', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['order_id', 'customer_id'], ['orders.id', 'orders.customer_id'], name='fk_incidents_order_owner', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['picking_order_id', 'customer_id'], ['picking_orders.id', 'picking_orders.customer_id'], name='fk_incidents_picking_order_owner', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['product_id', 'customer_id'], ['products.id', 'products.customer_id'], name='fk_incidents_product_owner', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['receipt_discrepancy_id', 'customer_id'], ['receipt_discrepancies.id', 'receipt_discrepancies.customer_id'], name='fk_incidents_receipt_discrepancy_owner', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['receipt_id', 'customer_id'], ['receipts.id', 'receipts.customer_id'], name='fk_incidents_receipt_owner', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['receipt_order_id', 'customer_id'], ['receipt_orders.id', 'receipt_orders.customer_id'], name='fk_incidents_receipt_order_owner', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['reporter_id'], ['users.id'], name=op.f('fk_incidents_reporter_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['serial_id', 'product_id'], ['product_serials.id', 'product_serials.product_id'], name='fk_incidents_serial_product', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['shipment_id', 'customer_id'], ['shipments.id', 'shipments.customer_id'], name='fk_incidents_shipment_owner', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['type_id'], ['incident_types.id'], name=op.f('fk_incidents_type_id_incident_types'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['updated_by_id'], ['users.id'], name=op.f('fk_incidents_updated_by_id_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['warehouse_id'], ['warehouses.id'], name=op.f('fk_incidents_warehouse_id_warehouses'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_incidents')),
    sa.UniqueConstraint('id', 'customer_id', name='uq_incidents_id_customer_id'),
    sa.UniqueConstraint('number', name='uq_incidents_number')
    )
    with op.batch_alter_table('incidents', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_incidents_assignee_id'), ['assignee_id'], unique=False)
        batch_op.create_index('ix_incidents_assignee_status', ['assignee_id', 'status'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_closed_by_id'), ['closed_by_id'], unique=False)
        batch_op.create_index('ix_incidents_customer_created', ['customer_id', 'created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index('ix_incidents_customer_status', ['customer_id', 'status'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_delivery_attempt_id'), ['delivery_attempt_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_dispatch_id'), ['dispatch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_lot_id'), ['lot_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_order_id'), ['order_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_picking_order_id'), ['picking_order_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_product_id'), ['product_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_receipt_discrepancy_id'), ['receipt_discrepancy_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_receipt_id'), ['receipt_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_receipt_order_id'), ['receipt_order_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_reporter_id'), ['reporter_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_serial_id'), ['serial_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_shipment_id'), ['shipment_id'], unique=False)
        batch_op.create_index('ix_incidents_status_created', ['status', 'created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_type_id'), ['type_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_warehouse_id'), ['warehouse_id'], unique=False)

    op.create_table('incident_comments',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('incident_id', sa.Uuid(), nullable=False),
    sa.Column('customer_id', sa.Uuid(), nullable=False),
    sa.Column('author_id', sa.Uuid(), nullable=False),
    sa.Column('body', sa.String(length=4000), nullable=False),
    sa.Column('is_internal', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('length(trim(body)) > 0', name=op.f('ck_incident_comments_body_not_blank')),
    sa.ForeignKeyConstraint(['author_id'], ['users.id'], name=op.f('fk_incident_comments_author_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_incident_comments_customer_id_customers'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['incident_id', 'customer_id'], ['incidents.id', 'incidents.customer_id'], name='fk_incident_comments_incident_owner', ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_incident_comments'))
    )
    with op.batch_alter_table('incident_comments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_incident_comments_author_id'), ['author_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incident_comments_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index('ix_incident_comments_incident_created', ['incident_id', 'created_at'], unique=False)

    op.create_table('incident_events',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('incident_id', sa.Uuid(), nullable=False),
    sa.Column('customer_id', sa.Uuid(), nullable=False),
    sa.Column('event_type', sa.String(length=20), nullable=False),
    sa.Column('from_status', sa.String(length=13), nullable=True),
    sa.Column('to_status', sa.String(length=13), nullable=True),
    sa.Column('actor_id', sa.Uuid(), nullable=False),
    sa.Column('is_internal', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("event_type IN ('CREATED', 'STATUS_CHANGED', 'ASSIGNED', 'REASSIGNED', 'PRIORITY_CHANGED', 'COMMENT_ADDED', 'EVIDENCE_ADDED', 'EVIDENCE_VOIDED', 'RESOLVED', 'CLOSED', 'REOPENED')", name=op.f('ck_incident_events_event_type_valid')),
    sa.CheckConstraint("from_status IS NULL OR from_status IN ('OPEN', 'IN_ANALYSIS', 'ASSIGNED', 'IN_RESOLUTION', 'RESOLVED', 'CLOSED', 'REOPENED')", name=op.f('ck_incident_events_from_status_valid')),
    sa.CheckConstraint("jsonb_typeof(data) = 'object'", name=op.f('ck_incident_events_data_is_object')),
    sa.CheckConstraint("to_status IS NULL OR to_status IN ('OPEN', 'IN_ANALYSIS', 'ASSIGNED', 'IN_RESOLUTION', 'RESOLVED', 'CLOSED', 'REOPENED')", name=op.f('ck_incident_events_to_status_valid')),
    sa.ForeignKeyConstraint(['actor_id'], ['users.id'], name=op.f('fk_incident_events_actor_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_incident_events_customer_id_customers'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['incident_id', 'customer_id'], ['incidents.id', 'incidents.customer_id'], name='fk_incident_events_incident_owner', ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_incident_events'))
    )
    with op.batch_alter_table('incident_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_incident_events_actor_id'), ['actor_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incident_events_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index('ix_incident_events_incident_created', ['incident_id', 'created_at'], unique=False)

    op.create_table('incident_evidences',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('incident_id', sa.Uuid(), nullable=False),
    sa.Column('customer_id', sa.Uuid(), nullable=False),
    sa.Column('evidence_type', sa.String(length=10), nullable=False),
    sa.Column('file_name', sa.String(length=255), nullable=False),
    sa.Column('stored_name', sa.String(length=255), nullable=False),
    sa.Column('content_type', sa.String(length=100), nullable=False),
    sa.Column('size_bytes', sa.BigInteger(), nullable=False),
    sa.Column('sha256', sa.CHAR(length=64), nullable=False),
    sa.Column('description', sa.String(length=500), nullable=True),
    sa.Column('uploaded_by_id', sa.Uuid(), nullable=False),
    sa.Column('uploaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('voided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('voided_by_id', sa.Uuid(), nullable=True),
    sa.Column('void_reason', sa.String(length=500), nullable=True),
    sa.CheckConstraint("content_type IN ('image/jpeg', 'image/png', 'image/webp') OR (evidence_type = 'DOCUMENT' AND content_type = 'application/pdf')", name=op.f('ck_incident_evidences_content_type_valid')),
    sa.CheckConstraint("evidence_type IN ('PHOTO', 'DOCUMENT')", name=op.f('ck_incident_evidences_evidence_type_valid')),
    sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name=op.f('ck_incident_evidences_sha256_format')),
    sa.CheckConstraint('(voided_at IS NULL) = (voided_by_id IS NULL) AND (voided_at IS NULL) = (void_reason IS NULL) AND (void_reason IS NULL OR length(trim(void_reason)) > 0)', name=op.f('ck_incident_evidences_void_coherent')),
    sa.CheckConstraint('length(trim(file_name)) > 0', name=op.f('ck_incident_evidences_file_name_not_blank')),
    sa.CheckConstraint('size_bytes > 0 AND size_bytes <= 10485760', name=op.f('ck_incident_evidences_size_valid')),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_incident_evidences_customer_id_customers'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['incident_id', 'customer_id'], ['incidents.id', 'incidents.customer_id'], name='fk_incident_evidences_incident_owner', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['uploaded_by_id'], ['users.id'], name=op.f('fk_incident_evidences_uploaded_by_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['voided_by_id'], ['users.id'], name=op.f('fk_incident_evidences_voided_by_id_users'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_incident_evidences')),
    sa.UniqueConstraint('stored_name', name='uq_incident_evidences_stored_name')
    )
    with op.batch_alter_table('incident_evidences', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_incident_evidences_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incident_evidences_incident_id'), ['incident_id'], unique=False)
        batch_op.create_index('ix_incident_evidences_incident_uploaded', ['incident_id', 'uploaded_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_incident_evidences_uploaded_by_id'), ['uploaded_by_id'], unique=False)

    op.create_table('incident_resolutions',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('incident_id', sa.Uuid(), nullable=False),
    sa.Column('customer_id', sa.Uuid(), nullable=False),
    sa.Column('cause', sa.String(length=2000), nullable=False),
    sa.Column('corrective_action', sa.String(length=2000), nullable=False),
    sa.Column('result', sa.String(length=20), nullable=False),
    sa.Column('notes', sa.String(length=2000), nullable=True),
    sa.Column('compensation_reference_type', sa.String(length=20), nullable=True),
    sa.Column('compensation_reference_id', sa.Uuid(), nullable=True),
    sa.Column('resolved_by_id', sa.Uuid(), nullable=False),
    sa.Column('resolved_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('closure_approved_by_id', sa.Uuid(), nullable=True),
    sa.Column('closure_closed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('closure_notes', sa.String(length=2000), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("compensation_reference_type IS NULL OR compensation_reference_type IN ('INVENTORY_MOVEMENT', 'RECEIPT', 'SHIPMENT', 'DELIVERY_ATTEMPT', 'ORDER')", name=op.f('ck_incident_resolutions_compensation_type_valid')),
    sa.CheckConstraint("result IN ('CORRECTED', 'COMPENSATED', 'NO_ACTION_REQUIRED', 'CLIENT_NOTIFIED', 'CLAIM_FILED', 'OTHER')", name=op.f('ck_incident_resolutions_result_valid')),
    sa.CheckConstraint('(closure_approved_by_id IS NULL) = (closure_closed_at IS NULL) AND (closure_notes IS NULL OR closure_closed_at IS NOT NULL)', name=op.f('ck_incident_resolutions_closure_coherent')),
    sa.CheckConstraint('(compensation_reference_type IS NULL) = (compensation_reference_id IS NULL)', name=op.f('ck_incident_resolutions_compensation_reference_pair')),
    sa.CheckConstraint('length(trim(cause)) > 0', name=op.f('ck_incident_resolutions_cause_not_blank')),
    sa.CheckConstraint('length(trim(corrective_action)) > 0', name=op.f('ck_incident_resolutions_corrective_action_not_blank')),
    sa.ForeignKeyConstraint(['closure_approved_by_id'], ['users.id'], name=op.f('fk_incident_resolutions_closure_approved_by_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_incident_resolutions_customer_id_customers'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['incident_id', 'customer_id'], ['incidents.id', 'incidents.customer_id'], name='fk_incident_resolutions_incident_owner', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['resolved_by_id'], ['users.id'], name=op.f('fk_incident_resolutions_resolved_by_id_users'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_incident_resolutions'))
    )
    with op.batch_alter_table('incident_resolutions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_incident_resolutions_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index('ix_incident_resolutions_incident_resolved', ['incident_id', 'resolved_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_incident_resolutions_resolved_by_id'), ['resolved_by_id'], unique=False)

    op.execute(f"ALTER SEQUENCE {SEQUENCE[0]} OWNED BY {SEQUENCE[1]}.number")

    # --- Triggers ------------------------------------------------------------------------------------
    for function in FUNCTIONS:
        op.execute(function)
    for name, table, timing, function in TRIGGERS:
        op.execute(
            f"CREATE TRIGGER {name} {timing} ON {table} FOR EACH ROW EXECUTE FUNCTION {function}()"
        )

    # --- Reference data -------------------------------------------------------------------------------
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "INSERT INTO incident_types "
            "(id, code, name, description, default_priority, requires_closure_approval, "
            "is_system, is_active) "
            "VALUES (gen_random_uuid(), :code, :name, :description, :priority, :approval, "
            "true, true) ON CONFLICT (code) DO NOTHING"
        ),
        [
            {
                "code": code,
                "name": name,
                "description": description,
                "priority": priority,
                "approval": approval,
            }
            for code, name, priority, approval, description in SYSTEM_TYPES
        ],
    )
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


def downgrade():
    # role_permissions rows go away with ON DELETE CASCADE.
    op.get_bind().execute(
        sa.text("DELETE FROM permissions WHERE code = ANY(:codes)").bindparams(
            sa.bindparam("codes", type_=sa.ARRAY(sa.String()))
        ),
        {"codes": ALL_NEW},
    )

    with op.batch_alter_table('incident_resolutions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_incident_resolutions_resolved_by_id'))
        batch_op.drop_index('ix_incident_resolutions_incident_resolved')
        batch_op.drop_index(batch_op.f('ix_incident_resolutions_customer_id'))

    op.drop_table('incident_resolutions')
    with op.batch_alter_table('incident_evidences', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_incident_evidences_uploaded_by_id'))
        batch_op.drop_index('ix_incident_evidences_incident_uploaded')
        batch_op.drop_index(batch_op.f('ix_incident_evidences_incident_id'))
        batch_op.drop_index(batch_op.f('ix_incident_evidences_customer_id'))

    op.drop_table('incident_evidences')
    with op.batch_alter_table('incident_events', schema=None) as batch_op:
        batch_op.drop_index('ix_incident_events_incident_created')
        batch_op.drop_index(batch_op.f('ix_incident_events_customer_id'))
        batch_op.drop_index(batch_op.f('ix_incident_events_actor_id'))

    op.drop_table('incident_events')
    with op.batch_alter_table('incident_comments', schema=None) as batch_op:
        batch_op.drop_index('ix_incident_comments_incident_created')
        batch_op.drop_index(batch_op.f('ix_incident_comments_customer_id'))
        batch_op.drop_index(batch_op.f('ix_incident_comments_author_id'))

    op.drop_table('incident_comments')
    with op.batch_alter_table('incidents', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_incidents_warehouse_id'))
        batch_op.drop_index(batch_op.f('ix_incidents_type_id'))
        batch_op.drop_index('ix_incidents_status_created')
        batch_op.drop_index(batch_op.f('ix_incidents_shipment_id'))
        batch_op.drop_index(batch_op.f('ix_incidents_serial_id'))
        batch_op.drop_index(batch_op.f('ix_incidents_reporter_id'))
        batch_op.drop_index(batch_op.f('ix_incidents_receipt_order_id'))
        batch_op.drop_index(batch_op.f('ix_incidents_receipt_id'))
        batch_op.drop_index(batch_op.f('ix_incidents_receipt_discrepancy_id'))
        batch_op.drop_index(batch_op.f('ix_incidents_product_id'))
        batch_op.drop_index(batch_op.f('ix_incidents_picking_order_id'))
        batch_op.drop_index(batch_op.f('ix_incidents_order_id'))
        batch_op.drop_index(batch_op.f('ix_incidents_lot_id'))
        batch_op.drop_index(batch_op.f('ix_incidents_dispatch_id'))
        batch_op.drop_index(batch_op.f('ix_incidents_delivery_attempt_id'))
        batch_op.drop_index('ix_incidents_customer_status')
        batch_op.drop_index(batch_op.f('ix_incidents_customer_id'))
        batch_op.drop_index('ix_incidents_customer_created')
        batch_op.drop_index(batch_op.f('ix_incidents_closed_by_id'))
        batch_op.drop_index('ix_incidents_assignee_status')
        batch_op.drop_index(batch_op.f('ix_incidents_assignee_id'))

    op.drop_table('incidents')
    with op.batch_alter_table('incident_types', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_incident_types_is_active'))

    op.drop_table('incident_types')
    for function in NEW_FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {function}()")

    with op.batch_alter_table("receipt_discrepancies", schema=None) as batch_op:
        batch_op.drop_constraint("uq_receipt_discrepancies_id_customer_id", type_="unique")

    with op.batch_alter_table("picking_orders", schema=None) as batch_op:
        batch_op.drop_constraint("uq_picking_orders_id_customer_id", type_="unique")

    op.execute(f"DROP SEQUENCE IF EXISTS {SEQUENCE[0]}")
