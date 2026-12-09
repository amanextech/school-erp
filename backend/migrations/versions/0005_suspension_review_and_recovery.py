"""Independent review of emergency suspensions and the recovery case record.

Adds the 24-hour review deadline, append-only review decisions, recovery cases and
recovery notices (M1A-CLOSE-01, -02). Retention (-03) and delegation (-04) need no
schema change.

Existing rows are kept. Active suspensions get their deadline from the time they were
made, and the platform audit history says so. Suspensions already released keep no
deadline: no review was required of them.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import mysql

revision: str = '0005'
down_revision: str | Sequence[str] | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SUSPENSION_CHECKS = {
    "review_due": "review_due_at IS NOT NULL OR status = 'RELEASED'",
    "review_period": "review_due_at IS NULL OR review_due_at <= created_at + INTERVAL 24 HOUR",
    "release_reviewed": (
        "status <> 'RELEASED' OR review_due_at IS NULL OR release_review_id IS NOT NULL"
    ),
    "release_review": "release_review_id IS NULL OR status = 'RELEASED'",
}


def _event_types(*types: str) -> None:
    name = op.f("ck_notification_obligation_event_type")
    op.drop_constraint(name, "notification_obligation", type_="check")
    allowed = ", ".join(f"'{kind}'" for kind in types)
    op.create_check_constraint(name, "notification_obligation", f"event_type IN ({allowed})")


def upgrade() -> None:
    op.add_column('emergency_suspension', sa.Column('review_due_at', mysql.DATETIME(fsp=6), nullable=True))
    op.add_column('emergency_suspension', sa.Column('release_review_id', mysql.BIGINT(unsigned=True), nullable=True))
    op.execute(
        "UPDATE emergency_suspension SET review_due_at = created_at + INTERVAL 24 HOUR"
        " WHERE status = 'ACTIVE'"
    )
    op.execute(
        "INSERT INTO platform_audit_event (actor_type, organization_id, action_code,"
        " subject_kind, subject_id, outcome, changes_json, correlation_id)"
        " SELECT 'SYSTEM', organization_id, 'account.review_deadline_set',"
        " 'emergency_suspension', id, 'SUCCESS', JSON_OBJECT('migration', '0005'), UUID()"
        " FROM emergency_suspension WHERE status = 'ACTIVE'"
    )
    # Referenced by the two new tables, so it comes first.
    op.create_unique_constraint(
        'uq_emergency_suspension_by', 'emergency_suspension', ['id', 'suspended_by_operator_id']
    )

    op.create_table(
        'suspension_review',
        sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column('emergency_suspension_id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('suspended_by_operator_id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('reviewer_operator_id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('outcome', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
        sa.Column('reason', sa.String(length=500), nullable=False),
        sa.Column('correlation_id', mysql.CHAR(length=36), nullable=False),
        sa.Column('reviewed_at', mysql.DATETIME(fsp=6), server_default=sa.text('(utc_timestamp(6))'), nullable=False),
        sa.CheckConstraint("outcome IN ('CONTINUE', 'RELEASE')", name=op.f('ck_suspension_review_outcome')),
        sa.CheckConstraint('CHAR_LENGTH(TRIM(reason)) > 0', name=op.f('ck_suspension_review_reason')),
        sa.CheckConstraint('reviewer_operator_id <> suspended_by_operator_id', name=op.f('ck_suspension_review_independent')),
        sa.ForeignKeyConstraint(
            ['emergency_suspension_id', 'suspended_by_operator_id'],
            ['emergency_suspension.id', 'emergency_suspension.suspended_by_operator_id'],
            name='fk_suspension_review_suspension',
        ),
        sa.ForeignKeyConstraint(['reviewer_operator_id'], ['platform_operator.id'], name=op.f('fk_suspension_review_reviewer_operator_id_platform_operator')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_suspension_review')),
        sa.UniqueConstraint('id', 'emergency_suspension_id', 'reviewer_operator_id', name='uq_suspension_review_decision'),
        mariadb_charset='utf8mb4',
        mariadb_collate='utf8mb4_unicode_ci',
        mariadb_engine='InnoDB',
    )
    op.create_index('ix_suspension_review_suspension', 'suspension_review', ['emergency_suspension_id', 'suspended_by_operator_id'])

    op.create_index('ix_emergency_suspension_release_review', 'emergency_suspension', ['release_review_id', 'id', 'released_by_operator_id'])
    op.create_foreign_key(
        'fk_emergency_suspension_release_review', 'emergency_suspension', 'suspension_review',
        ['release_review_id', 'id', 'released_by_operator_id'],
        ['id', 'emergency_suspension_id', 'reviewer_operator_id'],
    )
    for name, condition in SUSPENSION_CHECKS.items():
        op.create_check_constraint(op.f(f'ck_emergency_suspension_{name}'), 'emergency_suspension', condition)

    op.create_table(
        'recovery_case',
        sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('emergency_suspension_id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('suspended_by_operator_id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('membership_id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('case_reference', sa.String(length=80), nullable=False),
        sa.Column('justification', sa.String(length=500), nullable=False),
        sa.Column('outcome', sa.String(length=40), nullable=False),
        sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
        sa.Column('requested_by_operator_id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('decided_by_operator_id', mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column('decided_at', mysql.DATETIME(fsp=6), nullable=True),
        sa.Column('decision_reason', sa.String(length=500), nullable=True),
        sa.Column('identity_status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
        sa.Column('identity_evidence_reference', sa.String(length=120), nullable=True),
        sa.Column('live_marker', mysql.TINYINT(), sa.Computed("IF(status <> 'REJECTED', 1, NULL)", persisted=True), nullable=True),
        sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
        sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
        sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
        sa.CheckConstraint("(status = 'REQUESTED') = (decided_by_operator_id IS NULL) AND (status = 'REQUESTED') = (decided_at IS NULL) AND (status = 'REQUESTED') = (decision_reason IS NULL)", name=op.f('ck_recovery_case_decided')),
        sa.CheckConstraint("identity_status = 'NOT_VERIFIED' AND identity_evidence_reference IS NULL", name=op.f('ck_recovery_case_identity_unverified')),
        sa.CheckConstraint("outcome IN ('RESTORE_ADMINISTRATOR')", name=op.f('ck_recovery_case_outcome')),
        sa.CheckConstraint("status IN ('REQUESTED', 'APPROVED', 'REJECTED')", name=op.f('ck_recovery_case_status')),
        sa.CheckConstraint('CHAR_LENGTH(TRIM(case_reference)) > 0 AND CHAR_LENGTH(TRIM(justification)) > 0', name=op.f('ck_recovery_case_justified')),
        sa.CheckConstraint('decided_by_operator_id IS NULL OR (decided_by_operator_id <> requested_by_operator_id AND decided_by_operator_id <> suspended_by_operator_id)', name=op.f('ck_recovery_case_independent')),
        sa.ForeignKeyConstraint(['decided_by_operator_id'], ['platform_operator.id'], name=op.f('fk_recovery_case_decided_by_operator_id_platform_operator')),
        sa.ForeignKeyConstraint(
            ['emergency_suspension_id', 'suspended_by_operator_id'],
            ['emergency_suspension.id', 'emergency_suspension.suspended_by_operator_id'],
            name='fk_recovery_case_suspension',
        ),
        sa.ForeignKeyConstraint(
            ['organization_id', 'membership_id'],
            ['organization_membership.organization_id', 'organization_membership.id'],
            name='fk_recovery_case_membership',
        ),
        sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_recovery_case_organization_id_organization')),
        sa.ForeignKeyConstraint(['requested_by_operator_id'], ['platform_operator.id'], name=op.f('fk_recovery_case_requested_by_operator_id_platform_operator')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_recovery_case')),
        sa.UniqueConstraint('emergency_suspension_id', 'organization_id', 'live_marker', name='uq_recovery_case_live'),
        sa.UniqueConstraint('organization_id', 'case_reference', name='uq_recovery_case_reference'),
        sa.UniqueConstraint('organization_id', 'id', name=op.f('uq_recovery_case_organization_id_id')),
        mariadb_charset='utf8mb4',
        mariadb_collate='utf8mb4_unicode_ci',
        mariadb_engine='InnoDB',
    )
    op.create_index('ix_recovery_case_membership', 'recovery_case', ['organization_id', 'membership_id'])
    op.create_index('ix_recovery_case_suspension', 'recovery_case', ['emergency_suspension_id', 'suspended_by_operator_id'])

    op.add_column('notification_obligation', sa.Column('recovery_case_id', mysql.BIGINT(unsigned=True), nullable=True))
    op.add_column('notification_obligation', sa.Column('case_key', mysql.BIGINT(unsigned=True), sa.Computed('IFNULL(recovery_case_id, 0)', persisted=True), nullable=True))
    # The new key is created before the old one goes: a foreign key relies on the index.
    op.create_unique_constraint('uq_notification_obligation_case_event', 'notification_obligation', ['organization_id', 'emergency_suspension_id', 'event_type', 'case_key'])
    op.drop_constraint('uq_notification_obligation_event', 'notification_obligation', type_='unique')
    op.create_index('ix_notification_obligation_recovery_case', 'notification_obligation', ['organization_id', 'recovery_case_id'])
    op.create_foreign_key('fk_notification_obligation_recovery_case', 'notification_obligation', 'recovery_case', ['organization_id', 'recovery_case_id'], ['organization_id', 'id'])
    _event_types(
        "EMERGENCY_SUSPENSION", "EMERGENCY_RELEASE",
        "RECOVERY_REQUESTED", "RECOVERY_APPROVED", "RECOVERY_REJECTED",
    )


def downgrade() -> None:
    """For disposable databases. Refuses to destroy reviews, cases or deadlines."""
    if not context.is_offline_mode():
        blockers = {
            "suspension reviews": "SELECT 1 FROM suspension_review LIMIT 1",
            "recovery cases": "SELECT 1 FROM recovery_case LIMIT 1",
            "suspension review deadlines": (
                "SELECT 1 FROM emergency_suspension WHERE review_due_at IS NOT NULL LIMIT 1"
            ),
        }
        for what, query in blockers.items():
            if op.get_bind().scalar(sa.text(query)):
                raise RuntimeError(f"Refusing to downgrade: {what} would be lost.")

    _event_types("EMERGENCY_SUSPENSION", "EMERGENCY_RELEASE")
    op.drop_constraint('fk_notification_obligation_recovery_case', 'notification_obligation', type_='foreignkey')
    op.create_unique_constraint('uq_notification_obligation_event', 'notification_obligation', ['organization_id', 'emergency_suspension_id', 'event_type'])
    op.drop_constraint('uq_notification_obligation_case_event', 'notification_obligation', type_='unique')
    op.drop_index('ix_notification_obligation_recovery_case', table_name='notification_obligation')
    op.drop_column('notification_obligation', 'case_key')
    op.drop_column('notification_obligation', 'recovery_case_id')
    op.drop_table('recovery_case')
    for name in SUSPENSION_CHECKS:
        op.drop_constraint(op.f(f'ck_emergency_suspension_{name}'), 'emergency_suspension', type_='check')
    op.drop_constraint('fk_emergency_suspension_release_review', 'emergency_suspension', type_='foreignkey')
    op.drop_index('ix_emergency_suspension_release_review', table_name='emergency_suspension')
    op.drop_table('suspension_review')
    op.drop_constraint('uq_emergency_suspension_by', 'emergency_suspension', type_='unique')
    op.drop_column('emergency_suspension', 'release_review_id')
    op.drop_column('emergency_suspension', 'review_due_at')
