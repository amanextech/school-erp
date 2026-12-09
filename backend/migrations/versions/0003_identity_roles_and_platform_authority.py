"""Identity, membership, roles, platform authority and support grants.

Also seeds the permission catalogue and gives any existing organization its
protected administrator role. The seed is written out here on purpose: a migration
must not change when the application's catalogue does.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-07 18:06:44.367289
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import mysql

revision: str = '0003'
down_revision: str | Sequence[str] | None = '0002'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


PERMISSIONS = (
    ("organization.view", "View the organization"),
    ("organization.manage", "Change organization details"),
    ("school.view", "View schools"),
    ("school.create", "Add a school"),
    ("school.manage", "Change a school's names"),
    ("school.administer", "Change a school's code or status"),
    ("campus.view", "View campuses and school-campus history"),
    ("campus.manage", "Add and change campuses"),
    ("campus_assignment.manage", "Assign, end and cancel school-campus use"),
    ("membership.view", "View members"),
    ("membership.manage", "Add, suspend and remove members"),
    ("role.view", "View roles and who holds them"),
    ("role.manage", "Define roles and their permissions"),
    ("role.assign", "Give and withdraw roles, within one's own permissions"),
    ("support_grant.view", "View support access granted to the vendor"),
    ("support_grant.authorize", "Grant and revoke vendor support access"),
)

# Children first.
TABLES = (
    "support_access_grant_action",
    "support_access_grant",
    "role_assignment",
    "role_permission",
    "role",
    "platform_bootstrap",
    "platform_role_assignment",
    "platform_operator",
    "organization_membership",
    "user_account",
    "permission",
)
# Filled by this migration itself, so their rows do not block a downgrade.
SEEDED = {"permission", "role", "role_permission"}


def _seed() -> None:
    permission = sa.table(
        "permission",
        sa.column("code", sa.String),
        sa.column("resource", sa.String),
        sa.column("action", sa.String),
        sa.column("description", sa.String),
    )
    op.bulk_insert(
        permission,
        [
            {
                "code": code,
                "resource": code.split(".")[0],
                "action": code.split(".")[1],
                "description": description,
            }
            for code, description in PERMISSIONS
        ],
    )
    op.execute(
        "INSERT INTO role (organization_id, role_code, display_name, is_system_role,"
        " status, template_code, row_version)"
        " SELECT id, 'TENANT_SUPER_ADMIN', 'Tenant Super Admin', 1, 'ACTIVE',"
        " 'TENANT_SUPER_ADMIN', 1 FROM organization"
    )
    op.execute(
        "INSERT INTO role_permission (organization_id, role_id, permission_id,"
        " grant_status, row_version)"
        " SELECT role.organization_id, role.id, permission.id, 'ACTIVE', 1"
        " FROM role CROSS JOIN permission WHERE role.is_system_role = 1"
    )


def upgrade() -> None:
    op.create_table('permission',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('code', sa.String(length=120), nullable=False),
    sa.Column('resource', sa.String(length=80), nullable=False),
    sa.Column('action', sa.String(length=60), nullable=False),
    sa.Column('description', sa.String(length=240), nullable=False),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_permission')),
    sa.UniqueConstraint('code', name=op.f('uq_permission_code')),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_table('user_account',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('login_email', sa.String(length=254), nullable=True),
    sa.Column('email_verified_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('account_status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('verified_email', sa.String(length=254), sa.Computed('IF(email_verified_at IS NULL, NULL, login_email)', persisted=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("account_status IN ('ACTIVE', 'INACTIVE')", name=op.f('ck_user_account_status')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_user_account')),
    sa.UniqueConstraint('verified_email', name='uq_user_account_verified_email'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_table('organization_membership',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('user_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('membership_status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('joined_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('revoked_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('created_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('live_marker', mysql.TINYINT(), sa.Computed("IF(membership_status = 'REVOKED', NULL, 1)", persisted=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("(membership_status = 'REVOKED') = (revoked_at IS NOT NULL)", name=op.f('ck_organization_membership_revoked')),
    sa.CheckConstraint("membership_status IN ('ACTIVE', 'SUSPENDED', 'REVOKED')", name=op.f('ck_organization_membership_status')),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['user_account.id'], name=op.f('fk_organization_membership_created_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_organization_membership_organization_id_organization')),
    sa.ForeignKeyConstraint(['user_id'], ['user_account.id'], name=op.f('fk_organization_membership_user_id_user_account')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_organization_membership')),
    sa.UniqueConstraint('organization_id', 'id', name=op.f('uq_organization_membership_organization_id_id')),
    sa.UniqueConstraint('organization_id', 'user_id', 'live_marker', name='uq_organization_membership_live'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_organization_membership_user', 'organization_membership', ['user_id'], unique=False)
    op.create_table('platform_operator',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('user_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f('ck_platform_operator_status')),
    sa.ForeignKeyConstraint(['user_id'], ['user_account.id'], name=op.f('fk_platform_operator_user_id_user_account')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_operator')),
    sa.UniqueConstraint('user_id', name=op.f('uq_platform_operator_user_id')),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_table('role',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('role_code', sa.String(length=64), nullable=False),
    sa.Column('display_name', sa.String(length=120), nullable=False),
    sa.Column('is_system_role', sa.Boolean(), nullable=False),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('template_code', sa.String(length=64), nullable=True),
    sa.Column('created_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("is_system_role = 0 OR status = 'ACTIVE'", name=op.f('ck_role_system_active')),
    sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f('ck_role_status')),
    sa.CheckConstraint('CHAR_LENGTH(TRIM(role_code)) > 0 AND CHAR_LENGTH(TRIM(display_name)) > 0', name=op.f('ck_role_not_blank')),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['user_account.id'], name=op.f('fk_role_created_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_role_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_role')),
    sa.UniqueConstraint('organization_id', 'id', name=op.f('uq_role_organization_id_id')),
    sa.UniqueConstraint('organization_id', 'role_code', name=op.f('uq_role_organization_id_role_code')),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_table('platform_bootstrap',
    sa.Column('id', mysql.TINYINT(), autoincrement=False, nullable=False),
    sa.Column('operator_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('completed_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.CheckConstraint('id = 1', name=op.f('ck_platform_bootstrap_single')),
    sa.ForeignKeyConstraint(['operator_id'], ['platform_operator.id'], name=op.f('fk_platform_bootstrap_operator_id_platform_operator')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_bootstrap')),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_table('platform_role_assignment',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('operator_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('role_code', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('live_marker', mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("role_code IN ('PLATFORM_OWNER', 'PLATFORM_SUPPORT')", name=op.f('ck_platform_role_assignment_role')),
    sa.CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name=op.f('ck_platform_role_assignment_status')),
    sa.ForeignKeyConstraint(['operator_id'], ['platform_operator.id'], name=op.f('fk_platform_role_assignment_operator_id_platform_operator')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_role_assignment')),
    sa.UniqueConstraint('operator_id', 'role_code', 'live_marker', name='uq_platform_role_assignment_live'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_table('role_assignment',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('membership_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('role_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('scope_type', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('starts_at', mysql.DATETIME(fsp=6), nullable=False),
    sa.Column('ends_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('created_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('live_key', mysql.BIGINT(unsigned=True), sa.Computed("IF(status = 'ACTIVE', IFNULL(school_id, 0), NULL)", persisted=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)", name=op.f('ck_role_assignment_scope')),
    sa.CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name=op.f('ck_role_assignment_status')),
    sa.CheckConstraint('ends_at IS NULL OR ends_at > starts_at', name=op.f('ck_role_assignment_period')),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['user_account.id'], name=op.f('fk_role_assignment_created_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id', 'membership_id'], ['organization_membership.organization_id', 'organization_membership.id'], name='fk_role_assignment_membership'),
    sa.ForeignKeyConstraint(['organization_id', 'role_id'], ['role.organization_id', 'role.id'], name=op.f('fk_role_assignment_organization_id_role_id_role')),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name=op.f('fk_role_assignment_organization_id_school_id_school')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_role_assignment')),
    sa.UniqueConstraint('organization_id', 'membership_id', 'role_id', 'live_key', name='uq_role_assignment_live'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_role_assignment_role', 'role_assignment', ['organization_id', 'role_id'], unique=False)
    op.create_index('ix_role_assignment_school', 'role_assignment', ['organization_id', 'school_id'], unique=False)
    op.create_table('role_permission',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('role_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('permission_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('grant_status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('created_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("grant_status IN ('ACTIVE', 'REVOKED')", name=op.f('ck_role_permission_status')),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['user_account.id'], name=op.f('fk_role_permission_created_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id', 'role_id'], ['role.organization_id', 'role.id'], name=op.f('fk_role_permission_organization_id_role_id_role')),
    sa.ForeignKeyConstraint(['permission_id'], ['permission.id'], name=op.f('fk_role_permission_permission_id_permission')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_role_permission')),
    sa.UniqueConstraint('organization_id', 'role_id', 'permission_id', name=op.f('uq_role_permission_organization_id_role_id_permission_id')),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_table('support_access_grant',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('scope_type', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('operator_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('authorized_by_membership_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('reason', sa.String(length=500), nullable=False),
    sa.Column('starts_at', mysql.DATETIME(fsp=6), nullable=False),
    sa.Column('expires_at', mysql.DATETIME(fsp=6), nullable=False),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('revoked_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('revoked_by_membership_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('correlation_id', mysql.CHAR(length=36), nullable=False),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)", name=op.f('ck_support_access_grant_scope')),
    sa.CheckConstraint("(status = 'REVOKED') = (revoked_at IS NOT NULL)", name=op.f('ck_support_access_grant_revoked')),
    sa.CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name=op.f('ck_support_access_grant_status')),
    sa.CheckConstraint('CHAR_LENGTH(TRIM(reason)) > 0', name=op.f('ck_support_access_grant_reason')),
    sa.CheckConstraint('expires_at > starts_at AND expires_at <= starts_at + INTERVAL 7 DAY', name=op.f('ck_support_access_grant_period')),
    sa.ForeignKeyConstraint(['operator_id'], ['platform_operator.id'], name=op.f('fk_support_access_grant_operator_id_platform_operator')),
    sa.ForeignKeyConstraint(['organization_id', 'authorized_by_membership_id'], ['organization_membership.organization_id', 'organization_membership.id'], name='fk_support_access_grant_authorizer'),
    sa.ForeignKeyConstraint(['organization_id', 'revoked_by_membership_id'], ['organization_membership.organization_id', 'organization_membership.id'], name='fk_support_access_grant_revoker'),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name=op.f('fk_support_access_grant_organization_id_school_id_school')),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_support_access_grant_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_support_access_grant')),
    sa.UniqueConstraint('organization_id', 'correlation_id', name=op.f('uq_support_access_grant_organization_id_correlation_id')),
    sa.UniqueConstraint('organization_id', 'id', name=op.f('uq_support_access_grant_organization_id_id')),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_support_access_grant_operator', 'support_access_grant', ['operator_id'], unique=False)
    op.create_table('support_access_grant_action',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('grant_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('permission_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'grant_id'], ['support_access_grant.organization_id', 'support_access_grant.id'], name='fk_support_access_grant_action_grant'),
    sa.ForeignKeyConstraint(['permission_id'], ['permission.id'], name=op.f('fk_support_access_grant_action_permission_id_permission')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_support_access_grant_action')),
    sa.UniqueConstraint('organization_id', 'grant_id', 'permission_id', name='uq_support_access_grant_action'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    _seed()


def downgrade() -> None:
    """For disposable databases. Refuses to destroy identities or access history."""
    if not context.is_offline_mode():
        for table in TABLES:
            if table in SEEDED:
                continue
            if op.get_bind().scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
                raise RuntimeError(f"Refusing to drop {table}: it contains rows.")
    for table in TABLES:
        op.drop_table(table)
