"""Audit and security events, delegated authority and emergency suspension.

Also adds school contact fields, the PLATFORM_SECURITY role and the audit.view
permission (given to every existing protected administrator role, and recorded).

Support grants made before this revision have no recorded source authority, so they
give no access: the customer authorizes again.

Additive only. Seeded values are written out on purpose: a migration must not change
when the application's catalogue does.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import mysql

revision: str = '0004'
down_revision: str | Sequence[str] | None = '0003'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Children first.
TABLES = (
    "notification_obligation",
    "emergency_suspension",
    "delegation_source",
    "audit_event",
    "security_event",
    "platform_audit_event",
    "platform_security_event",
)
PLATFORM_ROLE_CHECK = "ck_platform_role_assignment_role"


def _platform_roles(*roles: str) -> None:
    op.drop_constraint(op.f(PLATFORM_ROLE_CHECK), "platform_role_assignment", type_="check")
    allowed = ", ".join(f"'{role}'" for role in roles)
    op.create_check_constraint(
        op.f(PLATFORM_ROLE_CHECK), "platform_role_assignment", f"role_code IN ({allowed})"
    )


def _seed() -> None:
    op.execute(
        "INSERT INTO permission (code, resource, action, description)"
        " VALUES ('audit.view', 'audit', 'view', 'View the audit and security history')"
    )
    op.execute(
        "UPDATE permission SET description = 'Change a school''s names and contact details'"
        " WHERE code = 'school.manage'"
    )
    op.execute(
        "INSERT INTO role_permission (organization_id, role_id, permission_id,"
        " grant_status, row_version)"
        " SELECT role.organization_id, role.id, permission.id, 'ACTIVE', 1"
        " FROM role CROSS JOIN permission"
        " WHERE role.is_system_role = 1 AND permission.code = 'audit.view'"
    )
    op.execute(
        "INSERT INTO audit_event (organization_id, actor_type, action_code, subject_kind,"
        " subject_id, outcome, changes_json, correlation_id)"
        " SELECT organization_id, 'SYSTEM', 'role.permissions_changed', 'role', id,"
        " 'SUCCESS', JSON_OBJECT('added', JSON_ARRAY('audit.view'), 'migration', '0004'),"
        " UUID() FROM role WHERE is_system_role = 1"
    )


def upgrade() -> None:
    op.create_unique_constraint(op.f('uq_role_assignment_organization_id_id'), 'role_assignment', ['organization_id', 'id'])
    op.create_table('platform_security_event',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('requested_organization_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('category', sa.String(length=40), nullable=False),
    sa.Column('reason_code', sa.String(length=40), nullable=False),
    sa.Column('actor_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('support_grant_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('suppressed_before', mysql.INTEGER(unsigned=True), nullable=False),
    sa.Column('actor_type', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('action_code', sa.String(length=100), nullable=False),
    sa.Column('outcome', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('correlation_id', mysql.CHAR(length=36), nullable=False),
    sa.Column('occurred_at', mysql.DATETIME(fsp=6), server_default=sa.text('(utc_timestamp(6))'), nullable=False),
    sa.CheckConstraint("actor_type IN ('USER', 'PLATFORM_OPERATOR', 'SUPPORT', 'SYSTEM', 'UNKNOWN')", name=op.f('ck_platform_security_event_actor_type')),
    sa.CheckConstraint("outcome IN ('SUCCESS', 'DENIED')", name=op.f('ck_platform_security_event_outcome')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_security_event')),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_platform_security_event_actor', 'platform_security_event', ['actor_id', 'id'], unique=False)
    op.create_table('platform_audit_event',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('actor_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('subject_kind', sa.String(length=50), nullable=False),
    sa.Column('subject_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('changes_json', sa.JSON(none_as_null=True), nullable=True),
    sa.Column('actor_type', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('action_code', sa.String(length=100), nullable=False),
    sa.Column('outcome', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('correlation_id', mysql.CHAR(length=36), nullable=False),
    sa.Column('occurred_at', mysql.DATETIME(fsp=6), server_default=sa.text('(utc_timestamp(6))'), nullable=False),
    sa.CheckConstraint("(actor_type = 'SYSTEM') = (actor_id IS NULL)", name=op.f('ck_platform_audit_event_actor')),
    sa.CheckConstraint("actor_type IN ('USER', 'PLATFORM_OPERATOR', 'SUPPORT', 'SYSTEM')", name=op.f('ck_platform_audit_event_actor_type')),
    sa.CheckConstraint("outcome IN ('SUCCESS', 'DENIED')", name=op.f('ck_platform_audit_event_outcome')),
    sa.ForeignKeyConstraint(['actor_id'], ['user_account.id'], name=op.f('fk_platform_audit_event_actor_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_platform_audit_event_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_audit_event')),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_platform_audit_event_correlation', 'platform_audit_event', ['correlation_id'], unique=False)
    op.create_index('ix_platform_audit_event_organization', 'platform_audit_event', ['organization_id', 'id'], unique=False)
    op.create_table('emergency_suspension',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('user_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('incident_reference', sa.String(length=80), nullable=False),
    sa.Column('reason', sa.String(length=500), nullable=False),
    sa.Column('confidential', sa.Boolean(), nullable=False),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('suspended_by_operator_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('released_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('released_by_operator_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('review_note', sa.String(length=500), nullable=True),
    sa.Column('live_marker', mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("(status = 'RELEASED') = (released_at IS NOT NULL) AND (status = 'RELEASED') = (released_by_operator_id IS NOT NULL) AND (status = 'RELEASED') = (review_note IS NOT NULL)", name=op.f('ck_emergency_suspension_released')),
    sa.CheckConstraint("status IN ('ACTIVE', 'RELEASED')", name=op.f('ck_emergency_suspension_status')),
    sa.CheckConstraint('CHAR_LENGTH(TRIM(incident_reference)) > 0 AND CHAR_LENGTH(TRIM(reason)) > 0', name=op.f('ck_emergency_suspension_justified')),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_emergency_suspension_organization_id_organization')),
    sa.ForeignKeyConstraint(['released_by_operator_id'], ['platform_operator.id'], name=op.f('fk_emergency_suspension_released_by_operator_id_platform_operator')),
    sa.ForeignKeyConstraint(['suspended_by_operator_id'], ['platform_operator.id'], name=op.f('fk_emergency_suspension_suspended_by_operator_id_platform_operator')),
    sa.ForeignKeyConstraint(['user_id'], ['user_account.id'], name=op.f('fk_emergency_suspension_user_id_user_account')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_emergency_suspension')),
    sa.UniqueConstraint('user_id', 'live_marker', name='uq_emergency_suspension_live'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_table('security_event',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('category', sa.String(length=40), nullable=False),
    sa.Column('reason_code', sa.String(length=40), nullable=False),
    sa.Column('actor_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('support_grant_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('suppressed_before', mysql.INTEGER(unsigned=True), nullable=False),
    sa.Column('actor_type', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('action_code', sa.String(length=100), nullable=False),
    sa.Column('outcome', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('correlation_id', mysql.CHAR(length=36), nullable=False),
    sa.Column('occurred_at', mysql.DATETIME(fsp=6), server_default=sa.text('(utc_timestamp(6))'), nullable=False),
    sa.CheckConstraint("actor_type IN ('USER', 'PLATFORM_OPERATOR', 'SUPPORT', 'SYSTEM', 'UNKNOWN')", name=op.f('ck_security_event_actor_type')),
    sa.CheckConstraint("outcome IN ('SUCCESS', 'DENIED')", name=op.f('ck_security_event_outcome')),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name=op.f('fk_security_event_organization_id_school_id_school')),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_security_event_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_security_event')),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_security_event_school', 'security_event', ['organization_id', 'school_id', 'id'], unique=False)
    op.create_index('ix_security_event_time', 'security_event', ['organization_id', 'id'], unique=False)
    op.create_table('audit_event',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('actor_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('support_grant_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('subject_kind', sa.String(length=50), nullable=False),
    sa.Column('subject_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('changes_json', sa.JSON(none_as_null=True), nullable=True),
    sa.Column('policy_version_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('actor_type', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('action_code', sa.String(length=100), nullable=False),
    sa.Column('outcome', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('correlation_id', mysql.CHAR(length=36), nullable=False),
    sa.Column('occurred_at', mysql.DATETIME(fsp=6), server_default=sa.text('(utc_timestamp(6))'), nullable=False),
    sa.CheckConstraint("(actor_type = 'SUPPORT') = (support_grant_id IS NOT NULL)", name=op.f('ck_audit_event_support')),
    sa.CheckConstraint("(actor_type = 'SYSTEM') = (actor_id IS NULL)", name=op.f('ck_audit_event_actor')),
    sa.CheckConstraint("actor_type IN ('USER', 'PLATFORM_OPERATOR', 'SUPPORT', 'SYSTEM')", name=op.f('ck_audit_event_actor_type')),
    sa.CheckConstraint("outcome IN ('SUCCESS', 'DENIED')", name=op.f('ck_audit_event_outcome')),
    sa.ForeignKeyConstraint(['actor_id'], ['user_account.id'], name=op.f('fk_audit_event_actor_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name=op.f('fk_audit_event_organization_id_school_id_school')),
    sa.ForeignKeyConstraint(['organization_id', 'support_grant_id'], ['support_access_grant.organization_id', 'support_access_grant.id'], name='fk_audit_event_support_grant'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_audit_event_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_event')),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_audit_event_correlation', 'audit_event', ['organization_id', 'correlation_id'], unique=False)
    op.create_index('ix_audit_event_school', 'audit_event', ['organization_id', 'school_id', 'id'], unique=False)
    op.create_index('ix_audit_event_subject', 'audit_event', ['organization_id', 'subject_kind', 'subject_id'], unique=False)
    op.create_index('ix_audit_event_support_grant', 'audit_event', ['organization_id', 'support_grant_id'], unique=False)
    op.create_index('ix_audit_event_time', 'audit_event', ['organization_id', 'id'], unique=False)
    op.create_table('delegation_source',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('source_assignment_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('dependent_assignment_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('dependent_grant_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.CheckConstraint('(dependent_assignment_id IS NULL) <> (dependent_grant_id IS NULL)', name=op.f('ck_delegation_source_one_dependent')),
    sa.ForeignKeyConstraint(['organization_id', 'dependent_assignment_id'], ['role_assignment.organization_id', 'role_assignment.id'], name='fk_delegation_source_assignment'),
    sa.ForeignKeyConstraint(['organization_id', 'dependent_grant_id'], ['support_access_grant.organization_id', 'support_access_grant.id'], name='fk_delegation_source_grant'),
    sa.ForeignKeyConstraint(['organization_id', 'source_assignment_id'], ['role_assignment.organization_id', 'role_assignment.id'], name='fk_delegation_source_source'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_delegation_source')),
    sa.UniqueConstraint('organization_id', 'dependent_assignment_id', 'source_assignment_id', name='uq_delegation_source_assignment'),
    sa.UniqueConstraint('organization_id', 'dependent_grant_id', 'source_assignment_id', name='uq_delegation_source_grant'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_delegation_source_source', 'delegation_source', ['organization_id', 'source_assignment_id'], unique=False)
    op.create_table('notification_obligation',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('emergency_suspension_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('event_type', sa.String(length=40), nullable=False),
    sa.Column('recipient_scope', sa.String(length=40), nullable=False),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('delivered_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.CheckConstraint("(status = 'DELIVERED') = (delivered_at IS NOT NULL)", name=op.f('ck_notification_obligation_delivered')),
    sa.CheckConstraint("event_type IN ('EMERGENCY_SUSPENSION', 'EMERGENCY_RELEASE')", name=op.f('ck_notification_obligation_event_type')),
    sa.CheckConstraint("recipient_scope IN ('TENANT_ADMINISTRATORS')", name=op.f('ck_notification_obligation_recipient')),
    sa.CheckConstraint("status IN ('PENDING', 'DELIVERED', 'FAILED')", name=op.f('ck_notification_obligation_status')),
    sa.ForeignKeyConstraint(['emergency_suspension_id'], ['emergency_suspension.id'], name=op.f('fk_notification_obligation_emergency_suspension_id_emergency_suspension')),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_notification_obligation_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_notification_obligation')),
    sa.UniqueConstraint('organization_id', 'emergency_suspension_id', 'event_type', name='uq_notification_obligation_event'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_notification_obligation_status', 'notification_obligation', ['status', 'id'], unique=False)
    op.add_column('school', sa.Column('contact_email', sa.String(length=254), nullable=True))
    op.add_column('school', sa.Column('contact_phone', sa.String(length=32), nullable=True))
    op.add_column('school', sa.Column('contact_address', sa.String(length=500), nullable=True))
    op.add_column('support_access_grant', sa.Column('renews_grant_id', mysql.BIGINT(unsigned=True), nullable=True))
    op.create_index('ix_support_access_grant_renews', 'support_access_grant', ['organization_id', 'renews_grant_id'], unique=False)
    op.create_foreign_key('fk_support_access_grant_renews', 'support_access_grant', 'support_access_grant', ['organization_id', 'renews_grant_id'], ['organization_id', 'id'])
    _platform_roles("PLATFORM_OWNER", "PLATFORM_SUPPORT", "PLATFORM_SECURITY")
    _seed()


def downgrade() -> None:
    """For disposable databases. Refuses to destroy history or customer data."""
    if not context.is_offline_mode():
        blockers = {
            table: f"SELECT 1 FROM {table} LIMIT 1" for table in TABLES
        }
        blockers["school contact details"] = (
            "SELECT 1 FROM school WHERE COALESCE(contact_email, contact_phone,"
            " contact_address) IS NOT NULL LIMIT 1"
        )
        blockers["support grant renewals"] = (
            "SELECT 1 FROM support_access_grant WHERE renews_grant_id IS NOT NULL LIMIT 1"
        )
        blockers["PLATFORM_SECURITY assignments"] = (
            "SELECT 1 FROM platform_role_assignment"
            " WHERE role_code = 'PLATFORM_SECURITY' LIMIT 1"
        )
        blockers["custom roles holding audit.view"] = (
            "SELECT 1 FROM role_permission rp JOIN permission p ON p.id = rp.permission_id"
            " JOIN role r ON r.id = rp.role_id"
            " WHERE p.code = 'audit.view' AND r.is_system_role = 0 LIMIT 1"
        )
        for what, query in blockers.items():
            if op.get_bind().scalar(sa.text(query)):
                raise RuntimeError(f"Refusing to downgrade: {what} would be lost.")

    op.execute(
        "DELETE rp FROM role_permission rp JOIN permission p ON p.id = rp.permission_id"
        " WHERE p.code = 'audit.view'"
    )
    op.execute("DELETE FROM permission WHERE code = 'audit.view'")
    op.execute(
        "UPDATE permission SET description = 'Change a school''s names'"
        " WHERE code = 'school.manage'"
    )
    _platform_roles("PLATFORM_OWNER", "PLATFORM_SUPPORT")
    op.drop_constraint('fk_support_access_grant_renews', 'support_access_grant', type_='foreignkey')
    op.drop_index('ix_support_access_grant_renews', table_name='support_access_grant')
    op.drop_column('support_access_grant', 'renews_grant_id')
    op.drop_column('school', 'contact_address')
    op.drop_column('school', 'contact_phone')
    op.drop_column('school', 'contact_email')
    for table in TABLES:
        op.drop_table(table)
    op.drop_constraint(
        op.f('uq_role_assignment_organization_id_id'), 'role_assignment', type_='unique'
    )
