"""reports: report_exports (append-only, audited) and permission reports.export

Etapa 10 (see ``docs/etapa10-reportes-contrato.md``). This revision creates:

- ``report_exports``: one row per served CSV / XLSX export. ``user_id`` FK (RESTRICT), ``customer_id``
  nullable FK (RESTRICT, NULL = internal export without customer), ``format IN ('csv','xlsx')``,
  ``row_count >= 0``, ``filters`` jsonb object. Immutable: ``trg_report_exports_immutable`` ->
  ``trace_append_only()`` (no UPDATE / DELETE). Indexes: ``customer_id`` (tenant filter, standard),
  ``(user_id, created_at)`` and ``(report_code, created_at)`` (the two documented lookups).
- ``trg_audit_report_exports``: generic Etapa 9 audit trigger (``trace_audit_row()``, INSERT only
  matters since the table is immutable).
- permission ``reports.export`` (NEW: verified absent; catalog 56 -> 57), granted to every role that
  holds ``reports.read`` at migration time: SUPER_ADMIN, LOGISTICS_ADMIN, SUPERVISOR, AUDITOR and
  CUSTOMER_USER. No role is excluded: the AUDITOR needs extracts as evidence and CUSTOMER_USER
  exports only its own data (scope is enforced by the service); every export is registered.

The permission and grants are written BEFORE the audit trigger is created, so the migration does not
audit itself. Downgrade removes the trigger, the table and the permission (grants cascade).

Revision ID: ae6f8a4b1c35
Revises: 9d5e7f3a0b24
Create Date: 2026-12-21 10:00:00.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "ae6f8a4b1c35"
down_revision = "9d5e7f3a0b24"
branch_labels = None
depends_on = None

PERMISSION = ("reports.export", "Exportar reportes a CSV o XLSX")


def upgrade():
    op.create_table(
        "report_exports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("report_code", sa.String(length=50), nullable=False),
        sa.Column("format", sa.String(length=4), nullable=False),
        sa.Column(
            "filters",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("format IN ('csv', 'xlsx')", name=op.f("ck_report_exports_format_valid")),
        sa.CheckConstraint("row_count >= 0", name=op.f("ck_report_exports_row_count_not_negative")),
        sa.CheckConstraint("jsonb_typeof(filters) = 'object'", name=op.f("ck_report_exports_filters_is_object")),
        sa.CheckConstraint(
            "length(trim(report_code)) > 0", name=op.f("ck_report_exports_report_code_not_blank")
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["customers.id"], name=op.f("fk_report_exports_customer_id_customers"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_report_exports_user_id_users"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_exports")),
    )
    with op.batch_alter_table("report_exports", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_report_exports_customer_id"), ["customer_id"], unique=False)
        batch_op.create_index("ix_report_exports_user_created", ["user_id", "created_at"], unique=False)
        batch_op.create_index("ix_report_exports_code_created", ["report_code", "created_at"], unique=False)

    op.execute(
        "CREATE TRIGGER trg_report_exports_immutable BEFORE UPDATE OR DELETE ON report_exports "
        "FOR EACH ROW EXECUTE FUNCTION trace_append_only()"
    )

    # Permission + grants BEFORE the audit trigger (role_permissions is audited).
    bind = op.get_bind()
    exists = bind.execute(
        sa.text("SELECT 1 FROM permissions WHERE code = :c"), {"c": PERMISSION[0]}
    ).first()
    if exists is None:
        bind.execute(
            sa.text("INSERT INTO permissions (code, description) VALUES (:c, :d)"),
            {"c": PERMISSION[0], "d": PERMISSION[1]},
        )
    # Seed grants must not be recorded as user actions: pause the audit trigger meanwhile.
    op.execute("ALTER TABLE role_permissions DISABLE TRIGGER trg_audit_role_permissions")
    bind.execute(
        sa.text(
            "INSERT INTO role_permissions (role_id, permission_id) "
            "SELECT rp.role_id, new_p.id FROM role_permissions rp "
            "JOIN permissions read_p ON read_p.id = rp.permission_id AND read_p.code = 'reports.read' "
            "JOIN permissions new_p ON new_p.code = :c "
            "ON CONFLICT DO NOTHING"
        ),
        {"c": PERMISSION[0]},
    )
    op.execute("ALTER TABLE role_permissions ENABLE TRIGGER trg_audit_role_permissions")

    op.execute(
        "CREATE TRIGGER trg_audit_report_exports AFTER INSERT OR UPDATE ON report_exports "
        "FOR EACH ROW EXECUTE FUNCTION trace_audit_row()"
    )


def downgrade():
    op.execute("DROP TRIGGER IF EXISTS trg_audit_report_exports ON report_exports")
    op.execute("DROP TRIGGER IF EXISTS trg_report_exports_immutable ON report_exports")
    # role_permissions rows go away with ON DELETE CASCADE.
    op.get_bind().execute(
        sa.text("DELETE FROM permissions WHERE code = :c"), {"c": PERMISSION[0]}
    )
    with op.batch_alter_table("report_exports", schema=None) as batch_op:
        batch_op.drop_index("ix_report_exports_code_created")
        batch_op.drop_index("ix_report_exports_user_created")
        batch_op.drop_index(batch_op.f("ix_report_exports_customer_id"))
    op.drop_table("report_exports")
