"""Student data governance: imports, masked identity matching, consent, privacy requests, retention
(STU-008, STU-016, STU-026).

Revision ID: 0990
Revises: 0991
Create Date: 2026-12-23

ASUS (Student Foundation) line. Candidate migration; not activated on any persistent database.
Adds ten student-side tables and one value ('IMPORT') to ``student_school_record.origin``. No identity,
numbering, enrollment, document or register table is duplicated. Decision and event rows are immutable
history; no account is granted DELETE on any of these tables. The downgrade refuses to run while any of
the new tables holds a row or an imported school record exists.

STU-IMPL-007-R2 amendments (still unactivated): two approval permissions (``student_privacy.approve``,
``student_retention.approve``, seeded to the tenant super-admin only), privacy-request separation of duties
(``DECISION_PROPOSED`` state, preparer/approver columns, distinct-actor check) and independent retention-policy
approval (``REJECTED`` state, rejection columns, distinct-approver check).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision: str = "0990"
down_revision: str | Sequence[str] | None = "0991"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Children first, so a drop never meets a live foreign key.
TABLES = (
    "student_privacy_request_event", "student_import_row", "student_identity_match_decision",
    "student_retention_hold", "student_privacy_request", "student_identity_match_case",
    "student_consent_decision", "student_retention_policy", "student_processing_purpose",
    "student_import_job",
)

PERMISSIONS = (
    ('student_import.view', 'student_import', 'view',
     'View student import jobs and their row outcomes at the school'),
    ('student_import.upload', 'student_import', 'upload',
     'Upload a student file and prepare an import preview'),
    ('student_import.execute', 'student_import', 'execute',
     'Approve and execute a prepared student import'),
    ('student_history.view', 'student_history', 'view',
     "View a student's consolidated institutional history at the school"),
    ('student_match.search', 'student_match', 'search',
     'Search for masked possible matches of a student in other schools of the trust'),
    ('student_match.review', 'student_match', 'review',
     'Review and decide possible cross-school identity matches'),
    ('student_relationship.contact_view', 'student_relationship', 'contact_view',
     'See unmasked guardian and emergency-contact details'),
    ('student_consent.view', 'student_consent', 'view',
     'View student consent purposes and recorded consent decisions'),
    ('student_consent.record', 'student_consent', 'record',
     "Record, change or withdraw a student's consent decision"),
    ('student_consent.configure', 'student_consent', 'configure',
     "Configure the school's student data processing purposes and grounds"),
    ('student_privacy.view', 'student_privacy', 'view',
     'View student privacy requests'),
    ('student_privacy.submit', 'student_privacy', 'submit',
     'Register a student privacy request on behalf of a requester'),
    ('student_privacy.review', 'student_privacy', 'review',
     'Verify, prepare decisions on and complete student privacy requests'),
    ('student_privacy.approve', 'student_privacy', 'approve',
     'Approve or return a consequential student privacy decision prepared by someone else'),
    ('student_retention.view', 'student_retention', 'view',
     'View retention policies, holds and retention evaluations'),
    ('student_retention.manage', 'student_retention', 'manage',
     'Prepare retention policies and place or release holds'),
    ('student_retention.approve', 'student_retention', 'approve',
     'Approve or reject a retention policy prepared by someone else'),
)


def _seed(bind) -> None:
    roles = bind.execute(text(
        "SELECT id, organization_id FROM role "
        "WHERE is_system_role = 1 AND role_code = 'TENANT_SUPER_ADMIN' AND scope_type = 'TENANT'")).all()
    for code, resource, action, description in PERMISSIONS:
        if bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar() is None:
            bind.execute(text("INSERT INTO permission (code, resource, action, description) VALUES (:c, :r, :a, :d)"),
                         {"c": code, "r": resource, "a": action, "d": description})
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        for role_id, org_id in roles:
            bind.execute(text(
                "INSERT INTO role_permission (organization_id, role_id, permission_id, grant_status, row_version) "
                "VALUES (:org, :role, :perm, 'ACTIVE', 1)"), {"org": org_id, "role": role_id, "perm": perm_id})


def _unseed(bind) -> None:
    for code, _, _, _ in PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        if perm_id is None:
            continue
        custom = bind.execute(text(
            "SELECT rp.id FROM role_permission rp JOIN role r ON r.id = rp.role_id "
            "WHERE rp.permission_id = :p AND r.is_system_role = 0 LIMIT 1"), {"p": perm_id}).scalar()
        if custom is not None:
            raise RuntimeError(f"Cannot downgrade 0990 while custom roles hold {code}.")
        bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
        bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})


def upgrade() -> None:
    op.drop_constraint(op.f("ck_student_school_record_origin"), "student_school_record", type_="check")
    op.create_check_constraint(
        op.f("ck_student_school_record_origin"), "student_school_record",
        "origin IN ('CREATED', 'READMISSION', 'TRANSFER', 'IMPORT')")
    op.create_table('student_import_job',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('idempotency_key', sa.String(length=64), nullable=False),
    sa.Column('file_format', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('file_name', sa.String(length=120), nullable=True),
    sa.Column('file_sha256', sa.String(length=64), nullable=False),
    sa.Column('mapping_json', sa.Text(), nullable=False),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('total_rows', sa.Integer(), nullable=False),
    sa.Column('imported_count', sa.Integer(), nullable=False),
    sa.Column('failed_count', sa.Integer(), nullable=False),
    sa.Column('skipped_count', sa.Integer(), nullable=False),
    sa.Column('created_by_user_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('executed_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('executed_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('purged_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("file_format IN ('CSV', 'XLSX')", name=op.f('ck_student_import_job_format')),
    sa.CheckConstraint("status IN ('PREVIEWED', 'COMPLETED', 'COMPLETED_WITH_ERRORS', 'CANCELLED')", name=op.f('ck_student_import_job_status')),
    sa.CheckConstraint('JSON_VALID(mapping_json)', name=op.f('ck_student_import_job_mapping_json')),
    sa.CheckConstraint('total_rows >= 0 AND imported_count >= 0 AND failed_count >= 0 AND skipped_count >= 0', name=op.f('ck_student_import_job_counts')),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['user_account.id'], name=op.f('fk_student_import_job_created_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['executed_by_user_id'], ['user_account.id'], name=op.f('fk_student_import_job_executed_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name='fk_import_job_school'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_student_import_job_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_import_job')),
    sa.UniqueConstraint('organization_id', 'id', 'school_id', name='uq_import_job_scope'),
    sa.UniqueConstraint('organization_id', 'school_id', 'idempotency_key', name='uq_import_job_key'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_import_job_school', 'student_import_job', ['organization_id', 'school_id', 'status'], unique=False)
    op.create_table('student_processing_purpose',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('scope_key', mysql.BIGINT(unsigned=True), sa.Computed('COALESCE(school_id, 0)', persisted=True), nullable=True),
    sa.Column('purpose_code', sa.String(length=64), nullable=False),
    sa.Column('description', sa.String(length=300), nullable=False),
    sa.Column('lawful_basis', sa.String(length=24), nullable=False),
    sa.Column('policy_reference', sa.String(length=160), nullable=False),
    sa.Column('notice_version', sa.String(length=40), nullable=True),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('created_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("lawful_basis IN ('CONSENT', 'LEGAL_OBLIGATION', 'PUBLIC_FUNCTION', 'LEGITIMATE_USE', 'OTHER_APPROVED')", name=op.f('ck_student_processing_purpose_basis')),
    sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name=op.f('ck_student_processing_purpose_status')),
    sa.CheckConstraint('CHAR_LENGTH(TRIM(policy_reference)) > 0', name=op.f('ck_student_processing_purpose_policy_not_blank')),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['user_account.id'], name=op.f('fk_student_processing_purpose_created_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name='fk_purpose_school'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_student_processing_purpose_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_processing_purpose')),
    sa.UniqueConstraint('organization_id', 'id', name='uq_purpose_org_id'),
    sa.UniqueConstraint('organization_id', 'scope_key', 'purpose_code', name='uq_purpose_code'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_table('student_retention_policy',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('scope_key', mysql.BIGINT(unsigned=True), sa.Computed('COALESCE(school_id, 0)', persisted=True), nullable=True),
    sa.Column('data_category', sa.String(length=24), nullable=False),
    sa.Column('policy_version', sa.Integer(), nullable=False),
    sa.Column('retention_basis', sa.String(length=240), nullable=False),
    sa.Column('retention_days', sa.Integer(), nullable=True),
    sa.Column('clock_start', sa.String(length=24), nullable=False),
    sa.Column('effective_from', sa.Date(), nullable=False),
    sa.Column('effective_to', sa.Date(), nullable=True),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('approval_reference', sa.String(length=160), nullable=True),
    sa.Column('approved_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('approved_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('rejected_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('rejected_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('rejection_reason', sa.String(length=240), nullable=True),
    sa.Column('created_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('live_marker', mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("clock_start IN ('SCHOOL_RECORD_END', 'STUDENT_CREATION')", name=op.f('ck_student_retention_policy_clock')),
    sa.CheckConstraint("data_category IN ('IDENTITY', 'GUARDIAN', 'DOCUMENTS', 'ACADEMIC', 'REGISTER', 'CERTIFICATES', 'CONSENT', 'PRIVACY_REQUESTS', 'IMPORT_DATA')", name=op.f('ck_student_retention_policy_category')),
    sa.CheckConstraint("status IN ('DRAFT', 'REJECTED') OR (approval_reference IS NOT NULL AND approved_by_user_id IS NOT NULL AND approved_at IS NOT NULL)", name=op.f('ck_student_retention_policy_approved')),
    sa.CheckConstraint('approved_by_user_id IS NULL OR created_by_user_id IS NULL OR approved_by_user_id <> created_by_user_id', name=op.f('ck_student_retention_policy_distinct_approver')),
    sa.CheckConstraint("status <> 'REJECTED' OR (rejected_by_user_id IS NOT NULL AND rejected_at IS NOT NULL AND rejection_reason IS NOT NULL)", name=op.f('ck_student_retention_policy_rejected')),
    sa.CheckConstraint("status IN ('DRAFT', 'REJECTED', 'ACTIVE', 'RETIRED')", name=op.f('ck_student_retention_policy_status')),
    sa.CheckConstraint('CHAR_LENGTH(TRIM(retention_basis)) > 0', name=op.f('ck_student_retention_policy_basis_not_blank')),
    sa.CheckConstraint('effective_to IS NULL OR effective_to >= effective_from', name=op.f('ck_student_retention_policy_dates')),
    sa.CheckConstraint('retention_days IS NULL OR retention_days >= 1', name=op.f('ck_student_retention_policy_days_positive')),
    sa.ForeignKeyConstraint(['approved_by_user_id'], ['user_account.id'], name=op.f('fk_student_retention_policy_approved_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['user_account.id'], name=op.f('fk_student_retention_policy_created_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['rejected_by_user_id'], ['user_account.id'], name=op.f('fk_student_retention_policy_rejected_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name='fk_retention_school'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_student_retention_policy_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_retention_policy')),
    sa.UniqueConstraint('organization_id', 'scope_key', 'data_category', 'live_marker', name='uq_retention_live'),
    sa.UniqueConstraint('organization_id', 'scope_key', 'data_category', 'policy_version', name='uq_retention_version'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_table('student_consent_decision',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('student_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('purpose_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('version_number', sa.Integer(), nullable=False),
    sa.Column('decision', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('given_by_kind', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('representative_person_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('notice_version', sa.String(length=40), nullable=True),
    sa.Column('evidence_reference', sa.String(length=160), nullable=True),
    sa.Column('reason', sa.String(length=240), nullable=True),
    sa.Column('decided_on', sa.Date(), nullable=False),
    sa.Column('recorded_by_user_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('superseded_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('live_marker', mysql.TINYINT(), sa.Computed('IF(superseded_at IS NULL, 1, NULL)', persisted=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.CheckConstraint("(given_by_kind = 'STUDENT') = (representative_person_id IS NULL)", name=op.f('ck_student_consent_decision_representative')),
    sa.CheckConstraint("decision IN ('GRANTED', 'DECLINED', 'WITHDRAWN')", name=op.f('ck_student_consent_decision_decision')),
    sa.CheckConstraint("given_by_kind IN ('STUDENT', 'GUARDIAN', 'REPRESENTATIVE')", name=op.f('ck_student_consent_decision_giver')),
    sa.CheckConstraint('version_number >= 1', name=op.f('ck_student_consent_decision_version_positive')),
    sa.ForeignKeyConstraint(['organization_id', 'purpose_id'], ['student_processing_purpose.organization_id', 'student_processing_purpose.id'], name='fk_consent_purpose'),
    sa.ForeignKeyConstraint(['organization_id', 'representative_person_id'], ['related_person.organization_id', 'related_person.id'], name='fk_consent_person'),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name='fk_consent_school'),
    sa.ForeignKeyConstraint(['organization_id', 'student_id'], ['student.organization_id', 'student.id'], name='fk_consent_student'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_student_consent_decision_organization_id_organization')),
    sa.ForeignKeyConstraint(['recorded_by_user_id'], ['user_account.id'], name=op.f('fk_student_consent_decision_recorded_by_user_id_user_account')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_consent_decision')),
    sa.UniqueConstraint('organization_id', 'student_id', 'purpose_id', 'live_marker', name='uq_consent_live'),
    sa.UniqueConstraint('organization_id', 'student_id', 'purpose_id', 'version_number', name='uq_consent_version'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_consent_student', 'student_consent_decision', ['organization_id', 'student_id'], unique=False)
    op.create_table('student_identity_match_case',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('student_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('candidate_student_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('basis', sa.String(length=24), nullable=False),
    sa.Column('similarity_permille', sa.Integer(), nullable=False),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('decided_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('decided_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('decision_reason', sa.String(length=240), nullable=True),
    sa.Column('evidence_reference', sa.String(length=160), nullable=True),
    sa.Column('found_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("basis IN ('DOB_AND_NAME', 'NAME_ONLY')", name=op.f('ck_student_identity_match_case_basis')),
    sa.CheckConstraint("status IN ('POTENTIAL_MATCH', 'REQUIRES_REVIEW', 'CONFIRMED_MATCH', 'NOT_A_MATCH')", name=op.f('ck_student_identity_match_case_status')),
    sa.CheckConstraint("status NOT IN ('CONFIRMED_MATCH', 'NOT_A_MATCH') OR (decided_at IS NOT NULL AND decided_by_user_id IS NOT NULL AND decision_reason IS NOT NULL)", name=op.f('ck_student_identity_match_case_decision')),
    sa.CheckConstraint('student_id <> candidate_student_id', name=op.f('ck_student_identity_match_case_different_students')),
    sa.ForeignKeyConstraint(['decided_by_user_id'], ['user_account.id'], name=op.f('fk_student_identity_match_case_decided_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['found_by_user_id'], ['user_account.id'], name=op.f('fk_student_identity_match_case_found_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id', 'candidate_student_id'], ['student.organization_id', 'student.id'], name='fk_match_candidate'),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name='fk_match_school'),
    sa.ForeignKeyConstraint(['organization_id', 'student_id'], ['student.organization_id', 'student.id'], name='fk_match_student'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_student_identity_match_case_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_identity_match_case')),
    sa.UniqueConstraint('organization_id', 'id', name='uq_match_org_id'),
    sa.UniqueConstraint('organization_id', 'school_id', 'student_id', 'candidate_student_id', name='uq_match_pair'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_match_school_status', 'student_identity_match_case', ['organization_id', 'school_id', 'status'], unique=False)
    op.create_table('student_privacy_request',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('student_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('reference', sa.String(length=16), nullable=False),
    sa.Column('category', sa.String(length=24), nullable=False),
    sa.Column('requester_kind', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('requester_person_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('details', sa.Text(), nullable=False),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('verification_reference', sa.String(length=160), nullable=True),
    sa.Column('verified_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('verified_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('disposition', sa.String(length=24), nullable=True),
    sa.Column('decision_reason', sa.String(length=500), nullable=True),
    sa.Column('retention_assessment', sa.Text(), nullable=True),
    sa.Column('decided_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('decided_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('completion_evidence', sa.String(length=240), nullable=True),
    sa.Column('completed_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('completed_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('submitted_by_user_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('requires_approval', sa.Boolean(), nullable=False),
    sa.Column('prepared_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('prepared_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('approved_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('approved_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('approval_note', sa.String(length=300), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("(requester_kind = 'STUDENT') = (requester_person_id IS NULL)", name=op.f('ck_student_privacy_request_requester_person')),
    sa.CheckConstraint("category IN ('ACCESS', 'CORRECTION', 'CONSENT_WITHDRAWAL', 'ERASURE_ASSESSMENT', 'GRIEVANCE', 'OTHER')", name=op.f('ck_student_privacy_request_category')),
    sa.CheckConstraint("disposition IS NULL OR disposition IN ('FULFILLED', 'PARTIALLY_FULFILLED', 'REJECTED', 'RETAINED_UNDER_POLICY', 'REFERRED')", name=op.f('ck_student_privacy_request_disposition')),
    sa.CheckConstraint("requester_kind IN ('STUDENT', 'GUARDIAN', 'REPRESENTATIVE')", name=op.f('ck_student_privacy_request_requester')),
    sa.CheckConstraint("status <> 'COMPLETED' OR (completion_evidence IS NOT NULL AND completed_by_user_id IS NOT NULL)", name=op.f('ck_student_privacy_request_completed')),
    sa.CheckConstraint("status IN ('SUBMITTED', 'VERIFIED', 'DECISION_PROPOSED', 'DECIDED', 'COMPLETED', 'WITHDRAWN')", name=op.f('ck_student_privacy_request_status')),
    sa.CheckConstraint("status <> 'DECISION_PROPOSED' OR (disposition IS NOT NULL AND decision_reason IS NOT NULL AND prepared_by_user_id IS NOT NULL AND requires_approval = 1)", name=op.f('ck_student_privacy_request_proposed')),
    sa.CheckConstraint("status NOT IN ('DECIDED', 'COMPLETED') OR requires_approval = 0 OR (approved_by_user_id IS NOT NULL AND approved_at IS NOT NULL AND prepared_by_user_id IS NOT NULL)", name=op.f('ck_student_privacy_request_approved')),
    sa.CheckConstraint('approved_by_user_id IS NULL OR prepared_by_user_id IS NULL OR approved_by_user_id <> prepared_by_user_id', name=op.f('ck_student_privacy_request_distinct_approver')),
    sa.CheckConstraint("status IN ('SUBMITTED', 'WITHDRAWN') OR (verification_reference IS NOT NULL AND verified_by_user_id IS NOT NULL)", name=op.f('ck_student_privacy_request_verified')),
    sa.CheckConstraint("status NOT IN ('DECIDED', 'COMPLETED') OR (disposition IS NOT NULL AND decision_reason IS NOT NULL AND decided_by_user_id IS NOT NULL)", name=op.f('ck_student_privacy_request_decided')),
    sa.ForeignKeyConstraint(['approved_by_user_id'], ['user_account.id'], name=op.f('fk_student_privacy_request_approved_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['prepared_by_user_id'], ['user_account.id'], name=op.f('fk_student_privacy_request_prepared_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['completed_by_user_id'], ['user_account.id'], name=op.f('fk_student_privacy_request_completed_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['decided_by_user_id'], ['user_account.id'], name=op.f('fk_student_privacy_request_decided_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id', 'requester_person_id'], ['related_person.organization_id', 'related_person.id'], name='fk_privreq_person'),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name='fk_privreq_school'),
    sa.ForeignKeyConstraint(['organization_id', 'student_id'], ['student.organization_id', 'student.id'], name='fk_privreq_student'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_student_privacy_request_organization_id_organization')),
    sa.ForeignKeyConstraint(['submitted_by_user_id'], ['user_account.id'], name=op.f('fk_student_privacy_request_submitted_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['verified_by_user_id'], ['user_account.id'], name=op.f('fk_student_privacy_request_verified_by_user_id_user_account')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_privacy_request')),
    sa.UniqueConstraint('organization_id', 'id', name='uq_privreq_org_id'),
    sa.UniqueConstraint('organization_id', 'reference', name='uq_privreq_reference'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_privreq_school_status', 'student_privacy_request', ['organization_id', 'school_id', 'status'], unique=False)
    op.create_table('student_retention_hold',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('student_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('hold_kind', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('reason', sa.String(length=240), nullable=False),
    sa.Column('reference', sa.String(length=160), nullable=True),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('placed_by_user_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('released_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('released_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('release_reason', sa.String(length=240), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("(status = 'RELEASED') = (released_at IS NOT NULL) AND (status = 'ACTIVE' OR (released_by_user_id IS NOT NULL AND release_reason IS NOT NULL))", name=op.f('ck_student_retention_hold_released')),
    sa.CheckConstraint("hold_kind IN ('LEGAL', 'INSTITUTIONAL')", name=op.f('ck_student_retention_hold_kind')),
    sa.CheckConstraint("status IN ('ACTIVE', 'RELEASED')", name=op.f('ck_student_retention_hold_status')),
    sa.CheckConstraint('CHAR_LENGTH(TRIM(reason)) > 0', name=op.f('ck_student_retention_hold_reason_not_blank')),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name='fk_hold_school'),
    sa.ForeignKeyConstraint(['organization_id', 'student_id'], ['student.organization_id', 'student.id'], name='fk_hold_student'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_student_retention_hold_organization_id_organization')),
    sa.ForeignKeyConstraint(['placed_by_user_id'], ['user_account.id'], name=op.f('fk_student_retention_hold_placed_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['released_by_user_id'], ['user_account.id'], name=op.f('fk_student_retention_hold_released_by_user_id_user_account')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_retention_hold')),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_hold_student', 'student_retention_hold', ['organization_id', 'student_id', 'status'], unique=False)
    op.create_table('student_identity_match_decision',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('case_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('from_status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('decision', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('reason', sa.String(length=240), nullable=False),
    sa.Column('evidence_reference', sa.String(length=160), nullable=True),
    sa.Column('decided_by_user_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.CheckConstraint("decision IN ('POTENTIAL_MATCH', 'REQUIRES_REVIEW', 'CONFIRMED_MATCH', 'NOT_A_MATCH')", name=op.f('ck_student_identity_match_decision_decision')),
    sa.CheckConstraint('CHAR_LENGTH(TRIM(reason)) > 0', name=op.f('ck_student_identity_match_decision_reason_not_blank')),
    sa.ForeignKeyConstraint(['decided_by_user_id'], ['user_account.id'], name=op.f('fk_student_identity_match_decision_decided_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id', 'case_id'], ['student_identity_match_case.organization_id', 'student_identity_match_case.id'], name='fk_match_decision_case'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_student_identity_match_decision_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_identity_match_decision')),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_match_decision_case', 'student_identity_match_decision', ['organization_id', 'case_id'], unique=False)
    op.create_table('student_import_row',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('job_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('row_number', sa.Integer(), nullable=False),
    sa.Column('outcome', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('reason_codes', sa.String(length=400), nullable=False),
    sa.Column('data_json', sa.Text(), nullable=True),
    sa.Column('decision', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=True),
    sa.Column('decision_reason', sa.String(length=240), nullable=True),
    sa.Column('decided_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('decided_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('execution_status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('execution_code', sa.String(length=40), nullable=True),
    sa.Column('student_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('record_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('executed_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("(execution_status = 'IMPORTED') = (record_id IS NOT NULL)", name=op.f('ck_student_import_row_imported_record')),
    sa.CheckConstraint("decision IS NULL OR decision IN ('CREATE_NEW', 'SKIP')", name=op.f('ck_student_import_row_decision')),
    sa.CheckConstraint("execution_status IN ('PENDING', 'IMPORTED', 'FAILED', 'SKIPPED')", name=op.f('ck_student_import_row_execution')),
    sa.CheckConstraint("outcome IN ('VALID', 'INVALID', 'POSSIBLE_DUPLICATE', 'NUMBER_CONFLICT', 'REQUIRES_REVIEW')", name=op.f('ck_student_import_row_outcome')),
    sa.CheckConstraint('decision IS NULL OR (decision_reason IS NOT NULL AND decided_by_user_id IS NOT NULL AND decided_at IS NOT NULL)', name=op.f('ck_student_import_row_decision_evidence')),
    sa.ForeignKeyConstraint(['decided_by_user_id'], ['user_account.id'], name=op.f('fk_student_import_row_decided_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id', 'job_id', 'school_id'], ['student_import_job.organization_id', 'student_import_job.id', 'student_import_job.school_id'], name='fk_import_row_job'),
    sa.ForeignKeyConstraint(['organization_id', 'record_id', 'school_id', 'student_id'], ['student_school_record.organization_id', 'student_school_record.id', 'student_school_record.school_id', 'student_school_record.student_id'], name='fk_import_row_record'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_student_import_row_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_import_row')),
    sa.UniqueConstraint('job_id', 'row_number', name='uq_import_row_number'),
    sa.UniqueConstraint('organization_id', 'record_id', name='uq_import_row_record'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_import_row_job', 'student_import_row', ['organization_id', 'job_id', 'outcome'], unique=False)
    op.create_table('student_privacy_request_event',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('request_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('from_status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=True),
    sa.Column('to_status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('actor_user_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('note', sa.String(length=300), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.ForeignKeyConstraint(['actor_user_id'], ['user_account.id'], name=op.f('fk_student_privacy_request_event_actor_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id', 'request_id'], ['student_privacy_request.organization_id', 'student_privacy_request.id'], name='fk_privreq_event_request'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_student_privacy_request_event_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_privacy_request_event')),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_privreq_event_request', 'student_privacy_request_event', ['organization_id', 'request_id'], unique=False)
    _seed(op.get_bind())


def downgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(text(f"SELECT id FROM `{table}` LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade 0990 while {table} records exist.")
    if bind.execute(text("SELECT id FROM student_school_record WHERE origin = 'IMPORT' LIMIT 1")).scalar() is not None:
        raise RuntimeError("Cannot downgrade 0990 while school records created by an import exist.")
    _unseed(bind)
    op.drop_table('student_privacy_request_event')
    op.drop_table('student_import_row')
    op.drop_table('student_identity_match_decision')
    op.drop_table('student_retention_hold')
    op.drop_table('student_privacy_request')
    op.drop_table('student_identity_match_case')
    op.drop_table('student_consent_decision')
    op.drop_table('student_retention_policy')
    op.drop_table('student_processing_purpose')
    op.drop_table('student_import_job')
    op.drop_constraint(op.f("ck_student_school_record_origin"), "student_school_record", type_="check")
    op.create_check_constraint(
        op.f("ck_student_school_record_origin"), "student_school_record",
        "origin IN ('CREATED', 'READMISSION', 'TRANSFER')")
