"""users, roles, permissions, customers and auth tables + RBAC reference data

Revision ID: 5ab9847c197f
Revises: 3f5268430d0d
Create Date: 2026-12-16 06:52:00.000000

Generated with ``flask db migrate`` and reviewed by hand:
- tables ordered by FK dependency, plain ``op.create_index`` (no batch mode on PostgreSQL);
- trigger ``trg_user_roles_customer_scope``: an external user (users.customer_id NOT NULL) can only
  hold roles scoped to its own customer (SQLSTATE 23514 check_violation);
- reference data: permission catalogue, system roles and their permissions (frozen here on purpose:
  later catalogue changes must go in new migrations).
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '5ab9847c197f'
down_revision = '3f5268430d0d'
branch_labels = None
depends_on = None


PERMISSIONS = [
    ("users.read", "Consultar usuarios"),
    ("users.create", "Crear usuarios"),
    ("users.update", "Modificar datos de usuarios"),
    ("users.disable", "Desactivar y reactivar usuarios"),
    ("roles.read", "Consultar roles y permisos"),
    ("roles.manage", "Crear roles y editar sus permisos"),
    ("roles.assign", "Asignar y quitar roles a usuarios"),
    ("customers.read", "Consultar clientes"),
    ("customers.create", "Crear clientes"),
    ("customers.update", "Modificar datos de clientes"),
    ("customers.disable", "Desactivar y reactivar clientes"),
    ("products.read", "Consultar productos"),
    ("inventory.read", "Consultar inventario"),
    ("inventory.move", "Registrar movimientos de inventario"),
    ("receipts.create", "Registrar recepciones"),
    ("orders.create", "Crear pedidos"),
    ("shipments.read", "Consultar despachos y entregas"),
    ("shipments.manage", "Gestionar despachos y entregas"),
    ("reports.read", "Consultar reportes"),
    ("audit.read", "Consultar auditoría"),
]

ALL_CODES = [code for code, _ in PERMISSIONS]

SYSTEM_ROLES = [
    ("SUPER_ADMIN", "Administración total de la plataforma", ALL_CODES),
    (
        "LOGISTICS_ADMIN",
        "Administrador del operador logístico",
        [code for code in ALL_CODES if code != "roles.manage"],
    ),
    (
        "SUPERVISOR",
        "Supervisor de operaciones",
        [
            "users.read", "customers.read", "products.read", "inventory.read", "inventory.move",
            "receipts.create", "orders.create", "shipments.read", "shipments.manage", "reports.read",
        ],
    ),
    (
        "RECEIVING_OPERATOR",
        "Operador de recepción",
        ["customers.read", "products.read", "inventory.read", "receipts.create"],
    ),
    (
        "WAREHOUSE_OPERATOR",
        "Operador de depósito",
        ["customers.read", "products.read", "inventory.read", "inventory.move"],
    ),
    ("PICKER", "Preparador de pedidos", ["products.read", "inventory.read"]),
    (
        "DISPATCH_OPERATOR",
        "Operador de despacho",
        ["customers.read", "products.read", "inventory.read", "shipments.read", "shipments.manage"],
    ),
    ("CARRIER", "Transportista", ["shipments.read"]),
    (
        "AUDITOR",
        "Auditor (solo lectura)",
        [
            "users.read", "roles.read", "customers.read", "products.read", "inventory.read",
            "shipments.read", "reports.read", "audit.read",
        ],
    ),
    (
        "CUSTOMER_USER",
        "Usuario de cliente comercial (portal)",
        [
            "customers.read", "products.read", "inventory.read", "orders.create",
            "shipments.read", "reports.read",
        ],
    ),
]

USER_ROLES_SCOPE_FUNCTION = """
CREATE FUNCTION user_roles_customer_scope() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    owner_customer_id uuid;
BEGIN
    SELECT u.customer_id INTO owner_customer_id FROM users u WHERE u.id = NEW.user_id;
    IF owner_customer_id IS NOT NULL
       AND NEW.customer_id IS DISTINCT FROM owner_customer_id THEN
        RAISE EXCEPTION USING
            ERRCODE = 'check_violation',
            CONSTRAINT = 'trg_user_roles_customer_scope',
            MESSAGE = 'user_roles.customer_id must match the customer of an external user',
            DETAIL = format('user_id=%s customer_id=%s owner_customer_id=%s',
                            NEW.user_id, NEW.customer_id, owner_customer_id);
    END IF;
    RETURN NEW;
END;
$$
"""

USER_ROLES_SCOPE_TRIGGER = """
CREATE TRIGGER trg_user_roles_customer_scope
BEFORE INSERT OR UPDATE ON user_roles
FOR EACH ROW EXECUTE FUNCTION user_roles_customer_scope()
"""


def upgrade():
    op.create_table('customers',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('business_name', sa.String(length=200), nullable=False),
    sa.Column('tax_identifier', sa.String(length=32), nullable=False),
    sa.Column('email', sa.String(length=254), nullable=True),
    sa.Column('phone', sa.String(length=40), nullable=True),
    sa.Column('address', sa.String(length=300), nullable=True),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('length(trim(business_name)) > 0', name=op.f('ck_customers_business_name_not_blank')),
    sa.CheckConstraint('length(trim(tax_identifier)) > 0', name=op.f('ck_customers_tax_identifier_not_blank')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_customers')),
    sa.UniqueConstraint('tax_identifier', name=op.f('uq_customers_tax_identifier'))
    )
    op.create_index(op.f('ix_customers_business_name'), 'customers', ['business_name'], unique=False)

    permissions_table = op.create_table('permissions',
    sa.Column('id', sa.Integer(), sa.Identity(always=False), nullable=False),
    sa.Column('code', sa.String(length=80), nullable=False),
    sa.Column('description', sa.String(length=255), nullable=False),
    sa.CheckConstraint("code ~ '^[a-z_]+\\.[a-z_]+$'", name=op.f('ck_permissions_code_format')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_permissions')),
    sa.UniqueConstraint('code', name=op.f('uq_permissions_code'))
    )

    roles_table = op.create_table('roles',
    sa.Column('id', sa.Integer(), sa.Identity(always=False), nullable=False),
    sa.Column('name', sa.String(length=50), nullable=False),
    sa.Column('description', sa.String(length=255), nullable=True),
    sa.Column('is_system_role', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("name ~ '^[A-Z][A-Z0-9_]*$'", name=op.f('ck_roles_name_format')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_roles')),
    sa.UniqueConstraint('name', name=op.f('uq_roles_name'))
    )

    op.create_table('role_permissions',
    sa.Column('role_id', sa.Integer(), nullable=False),
    sa.Column('permission_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['permission_id'], ['permissions.id'], name=op.f('fk_role_permissions_permission_id_permissions'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['role_id'], ['roles.id'], name=op.f('fk_role_permissions_role_id_roles'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('role_id', 'permission_id', name=op.f('pk_role_permissions'))
    )
    op.create_index(op.f('ix_role_permissions_permission_id'), 'role_permissions', ['permission_id'], unique=False)

    op.create_table('users',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('email', sa.String(length=254), nullable=False),
    sa.Column('password_hash', sa.String(length=255), nullable=False),
    sa.Column('first_name', sa.String(length=100), nullable=False),
    sa.Column('last_name', sa.String(length=100), nullable=False),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('is_verified', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('customer_id', sa.Uuid(), nullable=True),
    sa.Column('last_login_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('email = lower(email)', name=op.f('ck_users_email_lowercase')),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_users_customer_id_customers'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('email', name=op.f('uq_users_email'))
    )
    op.create_index(op.f('ix_users_customer_id'), 'users', ['customer_id'], unique=False)

    op.create_table('user_roles',
    sa.Column('id', sa.Integer(), sa.Identity(always=False), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('role_id', sa.Integer(), nullable=False),
    sa.Column('customer_id', sa.Uuid(), nullable=True),
    sa.Column('assigned_by_id', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['assigned_by_id'], ['users.id'], name=op.f('fk_user_roles_assigned_by_id_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_user_roles_customer_id_customers'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['role_id'], ['roles.id'], name=op.f('fk_user_roles_role_id_roles'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_user_roles_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_user_roles')),
    sa.UniqueConstraint('user_id', 'role_id', 'customer_id', name='uq_user_roles_user_id_role_id_customer_id', postgresql_nulls_not_distinct=True)
    )
    op.create_index(op.f('ix_user_roles_customer_id'), 'user_roles', ['customer_id'], unique=False)
    op.create_index(op.f('ix_user_roles_user_id'), 'user_roles', ['user_id'], unique=False)
    op.execute(USER_ROLES_SCOPE_FUNCTION)
    op.execute(USER_ROLES_SCOPE_TRIGGER)

    op.create_table('auth_sessions',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('revoke_reason', sa.String(length=40), nullable=True),
    sa.Column('user_agent', sa.String(length=255), nullable=True),
    sa.Column('ip_address', sa.String(length=45), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('expires_at > created_at', name=op.f('ck_auth_sessions_expires_after_created')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_auth_sessions_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_auth_sessions'))
    )
    op.create_index(op.f('ix_auth_sessions_user_id'), 'auth_sessions', ['user_id'], unique=False)

    op.create_table('auth_refresh_tokens',
    sa.Column('jti', sa.Uuid(), nullable=False),
    sa.Column('session_id', sa.Uuid(), nullable=False),
    sa.Column('issued_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['session_id'], ['auth_sessions.id'], name=op.f('fk_auth_refresh_tokens_session_id_auth_sessions'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('jti', name=op.f('pk_auth_refresh_tokens'))
    )
    op.create_index(op.f('ix_auth_refresh_tokens_session_id'), 'auth_refresh_tokens', ['session_id'], unique=False)

    op.create_table('auth_login_attempts',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('email', sa.String(length=254), nullable=False),
    sa.Column('ip_address', sa.String(length=45), nullable=True),
    sa.Column('succeeded', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_auth_login_attempts'))
    )
    op.create_index('ix_auth_login_attempts_email_created_at', 'auth_login_attempts', ['email', 'created_at'], unique=False)
    op.create_index('ix_auth_login_attempts_ip_address_created_at', 'auth_login_attempts', ['ip_address', 'created_at'], unique=False)

    # --- Reference data: permission catalogue + system roles + role_permissions -----------------
    op.bulk_insert(
        permissions_table,
        [{'code': code, 'description': description} for code, description in PERMISSIONS],
    )
    op.bulk_insert(
        roles_table,
        [
            {'name': name, 'description': description, 'is_system_role': True, 'is_active': True}
            for name, description, _ in SYSTEM_ROLES
        ],
    )
    link_role_permissions = sa.text(
        "INSERT INTO role_permissions (role_id, permission_id) "
        "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = ANY(:codes) "
        "WHERE r.name = :role_name"
    ).bindparams(sa.bindparam('codes', type_=sa.ARRAY(sa.String())))
    bind = op.get_bind()
    for name, _, codes in SYSTEM_ROLES:
        bind.execute(link_role_permissions, {'role_name': name, 'codes': list(codes)})


def downgrade():
    op.drop_index('ix_auth_login_attempts_ip_address_created_at', table_name='auth_login_attempts')
    op.drop_index('ix_auth_login_attempts_email_created_at', table_name='auth_login_attempts')
    op.drop_table('auth_login_attempts')

    op.drop_index(op.f('ix_auth_refresh_tokens_session_id'), table_name='auth_refresh_tokens')
    op.drop_table('auth_refresh_tokens')

    op.drop_index(op.f('ix_auth_sessions_user_id'), table_name='auth_sessions')
    op.drop_table('auth_sessions')

    op.execute('DROP TRIGGER IF EXISTS trg_user_roles_customer_scope ON user_roles')
    op.execute('DROP FUNCTION IF EXISTS user_roles_customer_scope()')
    op.drop_index(op.f('ix_user_roles_user_id'), table_name='user_roles')
    op.drop_index(op.f('ix_user_roles_customer_id'), table_name='user_roles')
    op.drop_table('user_roles')

    op.drop_index(op.f('ix_users_customer_id'), table_name='users')
    op.drop_table('users')

    op.drop_index(op.f('ix_role_permissions_permission_id'), table_name='role_permissions')
    op.drop_table('role_permissions')
    op.drop_table('roles')
    op.drop_table('permissions')

    op.drop_index(op.f('ix_customers_business_name'), table_name='customers')
    op.drop_table('customers')
