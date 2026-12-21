"""notifications and outbound integrations; permissions notifications.read, integrations.manage

Etapa 11 (see ``docs/etapa11-integraciones-contrato.md`` section 1). Creates:

- ``notification_outbox`` (transactional outbox; ``dedupe_key`` UNIQUE = idempotent emission),
  ``notifications`` (in-app inbox), ``notification_preferences`` (UNIQUE user/event/channel),
  ``notification_deliveries`` (UNIQUE notification/channel), ``integration_endpoints`` (per-customer
  webhooks; ``secret_env`` is only the NAME of an env var) and ``integration_deliveries``
  (UNIQUE endpoint/outbox; composite FK keeps ``customer_id`` equal to the endpoint's).
  All FKs are RESTRICT; status / channel enums, ``attempts >= 0`` and the http(s) URL are CHECKs
  ("https only in production" is validated by the backend).
- Partial indexes: unread notifications per user, unprocessed outbox, PENDING deliveries by
  ``next_attempt_at`` (both delivery tables).

Audit (Etapa 9 generic trigger ``trace_audit_row()``):
- AUDITED (configuration, low volume, changes matter): ``integration_endpoints`` and
  ``notification_preferences``.
- NOT audited (high volume / technical state; auditing them would flood the hash-chained
  ``audit_log`` and each row is already a record of itself with timestamps): ``notification_outbox``,
  ``notifications``, ``notification_deliveries``, ``integration_deliveries``.

Permissions (catalog 57 -> 59), seeded BEFORE the audit triggers exist and with the audit trigger of
``role_permissions`` paused, so the migration does not audit itself:
- ``notifications.read`` (own notifications and preferences): SUPER_ADMIN, LOGISTICS_ADMIN, SUPERVISOR,
  AUDITOR, WAREHOUSE_OPERATOR, RECEIVING_OPERATOR, PICKER, DISPATCH_OPERATOR, CUSTOMER_USER.
  CARRIER is excluded: it is a restricted external role (tracking only) that is never a recipient of
  the supported events; notifying it risks leaking data of other parties.
- ``integrations.manage``: SUPER_ADMIN and LOGISTICS_ADMIN only.

Downgrade removes triggers, tables and permissions (grants cascade).

Revision ID: b3c7d1e9f402
Revises: ae6f8a4b1c35
Create Date: 2026-12-21 14:00:00.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "b3c7d1e9f402"
down_revision = "ae6f8a4b1c35"
branch_labels = None
depends_on = None

PERMISSIONS = {
    "notifications.read": (
        "Ver las propias notificaciones y preferencias",
        (
            "SUPER_ADMIN",
            "LOGISTICS_ADMIN",
            "SUPERVISOR",
            "AUDITOR",
            "WAREHOUSE_OPERATOR",
            "RECEIVING_OPERATOR",
            "PICKER",
            "DISPATCH_OPERATOR",
            "CUSTOMER_USER",
        ),
    ),
    "integrations.manage": (
        "Gestionar integraciones salientes (endpoints y reintentos)",
        ("SUPER_ADMIN", "LOGISTICS_ADMIN"),
    ),
}
AUDITED_TABLES = ("integration_endpoints", "notification_preferences")
STATUSES = "'PENDING', 'SENT', 'FAILED', 'SKIPPED'"


def _created_at():
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False)


def _updated_at():
    return sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False)


def upgrade():
    op.create_table(
        "notification_outbox",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=60), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("entity_type", sa.String(length=60), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("dedupe_key", sa.String(length=200), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.CheckConstraint("length(trim(event_type)) > 0", name=op.f("ck_notification_outbox_event_type_not_blank")),
        sa.CheckConstraint("length(trim(dedupe_key)) > 0", name=op.f("ck_notification_outbox_dedupe_key_not_blank")),
        sa.CheckConstraint("jsonb_typeof(payload) = 'object'", name=op.f("ck_notification_outbox_payload_is_object")),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], name=op.f("fk_notification_outbox_customer_id_customers"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_outbox")),
        sa.UniqueConstraint("dedupe_key", name="uq_notification_outbox_dedupe_key"),
    )
    with op.batch_alter_table("notification_outbox", schema=None) as b:
        b.create_index(b.f("ix_notification_outbox_customer_id"), ["customer_id"], unique=False)
        b.create_index(
            "ix_notification_outbox_unprocessed", ["created_at"], unique=False,
            postgresql_where=sa.text("processed_at IS NULL"),
        )

    op.create_table(
        "notifications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("event_type", sa.String(length=60), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), server_default="", nullable=False),
        sa.Column("entity_type", sa.String(length=60), nullable=True),
        sa.Column("entity_id", sa.Uuid(), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.CheckConstraint("length(trim(event_type)) > 0", name=op.f("ck_notifications_event_type_not_blank")),
        sa.CheckConstraint("length(trim(title)) > 0", name=op.f("ck_notifications_title_not_blank")),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], name=op.f("fk_notifications_customer_id_customers"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_notifications_user_id_users"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notifications")),
    )
    with op.batch_alter_table("notifications", schema=None) as b:
        b.create_index(b.f("ix_notifications_customer_id"), ["customer_id"], unique=False)
        b.create_index("ix_notifications_user_created", ["user_id", "created_at"], unique=False)
        b.create_index(
            "ix_notifications_user_unread", ["user_id", "created_at"], unique=False,
            postgresql_where=sa.text("read_at IS NULL"),
        )

    op.create_table(
        "notification_preferences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=60), nullable=False),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        _created_at(),
        _updated_at(),
        sa.CheckConstraint("channel IN ('in_app', 'email')", name=op.f("ck_notification_preferences_channel_valid")),
        sa.CheckConstraint("length(trim(event_type)) > 0", name=op.f("ck_notification_preferences_event_type_not_blank")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_notification_preferences_user_id_users"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_preferences")),
        sa.UniqueConstraint("user_id", "event_type", "channel", name="uq_notification_preferences_user_event_channel"),
    )

    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("notification_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="PENDING", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.CheckConstraint("channel IN ('in_app', 'email')", name=op.f("ck_notification_deliveries_channel_valid")),
        sa.CheckConstraint(f"status IN ({STATUSES})", name=op.f("ck_notification_deliveries_status_valid")),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_notification_deliveries_attempts_not_negative")),
        sa.ForeignKeyConstraint(["notification_id"], ["notifications.id"], name=op.f("fk_notification_deliveries_notification_id_notifications"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_deliveries")),
        sa.UniqueConstraint("notification_id", "channel", name="uq_notification_deliveries_notification_channel"),
    )
    with op.batch_alter_table("notification_deliveries", schema=None) as b:
        b.create_index(
            "ix_notification_deliveries_pending", ["next_attempt_at"], unique=False,
            postgresql_where=sa.text("status = 'PENDING'"),
        )

    op.create_table(
        "integration_endpoints",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("url", sa.String(length=500), nullable=False),
        sa.Column("event_types", postgresql.ARRAY(sa.String(length=60)), server_default=sa.text("'{}'::varchar[]"), nullable=False),
        sa.Column("secret_env", sa.String(length=100), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        _created_at(),
        _updated_at(),
        sa.CheckConstraint("length(trim(name)) > 0", name=op.f("ck_integration_endpoints_name_not_blank")),
        sa.CheckConstraint("url ~ '^https?://[^[:space:]]+$'", name=op.f("ck_integration_endpoints_url_http_scheme")),
        sa.CheckConstraint(
            "secret_env IS NULL OR secret_env ~ '^[A-Z][A-Z0-9_]{0,99}$'",
            name=op.f("ck_integration_endpoints_secret_env_format"),
        ),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], name=op.f("fk_integration_endpoints_customer_id_customers"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integration_endpoints")),
        sa.UniqueConstraint("customer_id", "name", name="uq_integration_endpoints_customer_name"),
        sa.UniqueConstraint("id", "customer_id", name="uq_integration_endpoints_id_customer"),
    )
    with op.batch_alter_table("integration_endpoints", schema=None) as b:
        b.create_index(b.f("ix_integration_endpoints_customer_id"), ["customer_id"], unique=False)

    op.create_table(
        "integration_deliveries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("endpoint_id", sa.Uuid(), nullable=False),
        sa.Column("outbox_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="PENDING", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.Column("last_status_code", sa.Integer(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        _created_at(),
        sa.CheckConstraint(f"status IN ({STATUSES})", name=op.f("ck_integration_deliveries_status_valid")),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_integration_deliveries_attempts_not_negative")),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], name=op.f("fk_integration_deliveries_customer_id_customers"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["endpoint_id", "customer_id"],
            ["integration_endpoints.id", "integration_endpoints.customer_id"],
            name="fk_integration_deliveries_endpoint_customer",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["outbox_id"], ["notification_outbox.id"], name=op.f("fk_integration_deliveries_outbox_id_notification_outbox"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integration_deliveries")),
        sa.UniqueConstraint("endpoint_id", "outbox_id", name="uq_integration_deliveries_endpoint_outbox"),
    )
    with op.batch_alter_table("integration_deliveries", schema=None) as b:
        b.create_index(b.f("ix_integration_deliveries_customer_id"), ["customer_id"], unique=False)
        b.create_index("ix_integration_deliveries_outbox_id", ["outbox_id"], unique=False)
        b.create_index(
            "ix_integration_deliveries_pending", ["next_attempt_at"], unique=False,
            postgresql_where=sa.text("status = 'PENDING'"),
        )

    # Permissions + grants BEFORE the audit triggers (role_permissions is audited).
    bind = op.get_bind()
    op.execute("ALTER TABLE role_permissions DISABLE TRIGGER trg_audit_role_permissions")
    for code, (description, roles) in PERMISSIONS.items():
        exists = bind.execute(sa.text("SELECT 1 FROM permissions WHERE code = :c"), {"c": code}).first()
        if exists is None:
            bind.execute(
                sa.text("INSERT INTO permissions (code, description) VALUES (:c, :d)"),
                {"c": code, "d": description},
            )
        bind.execute(
            sa.text(
                "INSERT INTO role_permissions (role_id, permission_id) "
                "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = :c "
                "WHERE r.name = ANY(:roles) ON CONFLICT DO NOTHING"
            ).bindparams(sa.bindparam("roles", type_=postgresql.ARRAY(sa.String))),
            {"c": code, "roles": list(roles)},
        )
    op.execute("ALTER TABLE role_permissions ENABLE TRIGGER trg_audit_role_permissions")

    for table in AUDITED_TABLES:
        op.execute(
            f"CREATE TRIGGER trg_audit_{table} AFTER INSERT OR UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION trace_audit_row()"
        )


def downgrade():
    for table in AUDITED_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS trg_audit_{table} ON {table}")
    # role_permissions rows go away with ON DELETE CASCADE.
    for code in PERMISSIONS:
        op.get_bind().execute(sa.text("DELETE FROM permissions WHERE code = :c"), {"c": code})

    with op.batch_alter_table("integration_deliveries", schema=None) as b:
        b.drop_index("ix_integration_deliveries_pending", postgresql_where=sa.text("status = 'PENDING'"))
        b.drop_index("ix_integration_deliveries_outbox_id")
        b.drop_index(b.f("ix_integration_deliveries_customer_id"))
    op.drop_table("integration_deliveries")
    with op.batch_alter_table("integration_endpoints", schema=None) as b:
        b.drop_index(b.f("ix_integration_endpoints_customer_id"))
    op.drop_table("integration_endpoints")
    with op.batch_alter_table("notification_deliveries", schema=None) as b:
        b.drop_index("ix_notification_deliveries_pending", postgresql_where=sa.text("status = 'PENDING'"))
    op.drop_table("notification_deliveries")
    op.drop_table("notification_preferences")
    with op.batch_alter_table("notifications", schema=None) as b:
        b.drop_index("ix_notifications_user_unread", postgresql_where=sa.text("read_at IS NULL"))
        b.drop_index("ix_notifications_user_created")
        b.drop_index(b.f("ix_notifications_customer_id"))
    op.drop_table("notifications")
    with op.batch_alter_table("notification_outbox", schema=None) as b:
        b.drop_index("ix_notification_outbox_unprocessed", postgresql_where=sa.text("processed_at IS NULL"))
        b.drop_index(b.f("ix_notification_outbox_customer_id"))
    op.drop_table("notification_outbox")
