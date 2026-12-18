"""Student reports, government identifiers, regulatory mapping and data exchange
(STU-015, STU-017, STU-021, STU-029).

Revision ID: 0989
Revises: 0990
Create Date: 2026-12-18

ASUS (Student Foundation) line. Candidate migration; not activated on any persistent database.
Adds three student-side tables: ``student_government_id_type`` (institution-defined identifier types with
the shape of a valid value), ``student_government_identifier`` (values with verification and correction
history) and ``student_regulatory_mapping`` (versioned, effective-dated mapping definitions). Reports, the
dashboard, campus placement validation and the exchange contracts need no table: they read existing rows
or are code-defined. Seven permissions are seeded to the tenant super-admin only. No account is granted
DELETE. The downgrade refuses to run while any of the new tables holds a row or a custom role holds one of
the new permissions.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision: str = "0989"
down_revision: str | Sequence[str] | None = "0990"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Children first, so a drop never meets a live foreign key.
TABLES = ("student_government_identifier", "student_government_id_type", "student_regulatory_mapping")

PERMISSIONS = (
    ('student_report.view', 'student_report', 'view',
     "View student reports and the student dashboard for the school"),
    ('student_report.export', 'student_report', 'export',
     "Export a student report as a file (also needs the report's own view permissions)"),
    ('student_government_id.view', 'student_government_id', 'view',
     "View government student identifiers, masked, and their correction history"),
    ('student_government_id.reveal', 'student_government_id', 'reveal',
     "See government student identifier values unmasked"),
    ('student_government_id.manage', 'student_government_id', 'manage',
     "Record, correct and verify government student identifiers and define their types"),
    ('student_regulatory.manage', 'student_regulatory', 'manage',
     "Define, activate and evaluate regulatory mappings of student information"),
    ('student_exchange.use', 'student_exchange', 'use',
     "Export and validate student data through the versioned exchange contracts"),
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
            raise RuntimeError(f"Cannot downgrade 0989 while custom roles hold {code}.")
        bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
        bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})


def upgrade() -> None:
    op.create_table('student_government_id_type',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('scope_key', mysql.BIGINT(unsigned=True), sa.Computed('COALESCE(school_id, 0)', persisted=True), nullable=True),
    sa.Column('type_code', sa.String(length=40), nullable=False),
    sa.Column('display_name', sa.String(length=120), nullable=False),
    sa.Column('authority_name', sa.String(length=160), nullable=False),
    sa.Column('authority_reference', sa.String(length=160), nullable=True),
    sa.Column('min_length', sa.Integer(), nullable=False),
    sa.Column('max_length', sa.Integer(), nullable=False),
    sa.Column('character_class', sa.String(length=16), nullable=False),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('created_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("character_class IN ('NUMERIC', 'ALPHANUMERIC', 'ANY')", name=op.f('ck_student_government_id_type_class')),
    sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name=op.f('ck_student_government_id_type_status')),
    sa.CheckConstraint('CHAR_LENGTH(TRIM(authority_name)) > 0', name=op.f('ck_student_government_id_type_authority_not_blank')),
    sa.CheckConstraint('min_length >= 1 AND max_length <= 64 AND min_length <= max_length', name=op.f('ck_student_government_id_type_lengths')),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['user_account.id'], name=op.f('fk_student_government_id_type_created_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name='fk_govid_type_school'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_student_government_id_type_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_government_id_type')),
    sa.UniqueConstraint('organization_id', 'id', name='uq_govid_type_org_id'),
    sa.UniqueConstraint('organization_id', 'scope_key', 'type_code', name='uq_govid_type_code'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_table('student_regulatory_mapping',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('scope_key', mysql.BIGINT(unsigned=True), sa.Computed('COALESCE(school_id, 0)', persisted=True), nullable=True),
    sa.Column('mapping_code', sa.String(length=64), nullable=False),
    sa.Column('version_number', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('authority_name', sa.String(length=160), nullable=False),
    sa.Column('reporting_context', sa.String(length=160), nullable=False),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('effective_from', sa.Date(), nullable=True),
    sa.Column('effective_to', sa.Date(), nullable=True),
    sa.Column('basis_reference', sa.String(length=240), nullable=True),
    sa.Column('fields_json', sa.Text(), nullable=False),
    sa.Column('created_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('activated_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('activated_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('live_marker', mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("(status = 'DRAFT') = (activated_at IS NULL)", name=op.f('ck_student_regulatory_mapping_activated')),
    sa.CheckConstraint("status = 'DRAFT' OR (basis_reference IS NOT NULL AND CHAR_LENGTH(TRIM(basis_reference)) > 0 AND effective_from IS NOT NULL)", name=op.f('ck_student_regulatory_mapping_activation_basis')),
    sa.CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED')", name=op.f('ck_student_regulatory_mapping_status')),
    sa.CheckConstraint('JSON_VALID(fields_json)', name=op.f('ck_student_regulatory_mapping_fields_json')),
    sa.CheckConstraint('effective_to IS NULL OR effective_from IS NOT NULL', name=op.f('ck_student_regulatory_mapping_period')),
    sa.CheckConstraint('effective_to IS NULL OR effective_to >= effective_from', name=op.f('ck_student_regulatory_mapping_dates')),
    sa.CheckConstraint('version_number >= 1', name=op.f('ck_student_regulatory_mapping_ver_positive')),
    sa.ForeignKeyConstraint(['activated_by_user_id'], ['user_account.id'], name=op.f('fk_student_regulatory_mapping_activated_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['user_account.id'], name=op.f('fk_student_regulatory_mapping_created_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name='fk_regmap_school'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_student_regulatory_mapping_organization_id_organization')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_regulatory_mapping')),
    sa.UniqueConstraint('organization_id', 'id', name='uq_regmap_org_id'),
    sa.UniqueConstraint('organization_id', 'scope_key', 'mapping_code', 'live_marker', name='uq_regmap_live'),
    sa.UniqueConstraint('organization_id', 'scope_key', 'mapping_code', 'version_number', name='uq_regmap_version'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_regmap_scope', 'student_regulatory_mapping', ['organization_id', 'scope_key', 'mapping_code'], unique=False)
    op.create_table('student_government_identifier',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('organization_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('school_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('scope_key', mysql.BIGINT(unsigned=True), sa.Computed('COALESCE(school_id, 0)', persisted=True), nullable=True),
    sa.Column('student_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('type_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('identifier_value', sa.String(length=64), nullable=False),
    sa.Column('status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('verification_status', mysql.VARCHAR(charset='utf8mb4', collation='utf8mb4_nopad_bin', length=24), nullable=False),
    sa.Column('verification_reference', sa.String(length=160), nullable=True),
    sa.Column('verified_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('verified_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('effective_from', sa.Date(), nullable=False),
    sa.Column('superseded_on', sa.Date(), nullable=True),
    sa.Column('issuing_authority_reference', sa.String(length=160), nullable=True),
    sa.Column('replaces_identifier_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('reason', sa.String(length=240), nullable=True),
    sa.Column('recorded_by_user_id', mysql.BIGINT(unsigned=True), nullable=True),
    sa.Column('current_marker', mysql.TINYINT(), sa.Computed("IF(status = 'CURRENT', 1, NULL)", persisted=True), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('row_version', mysql.INTEGER(unsigned=True), nullable=False),
    sa.CheckConstraint("(status = 'SUPERSEDED') = (superseded_on IS NOT NULL)", name=op.f('ck_student_government_identifier_superseded')),
    sa.CheckConstraint("(verification_status = 'UNVERIFIED') = (verified_at IS NULL) AND (verification_status = 'UNVERIFIED') = (verified_by_user_id IS NULL)", name=op.f('ck_student_government_identifier_verified_by')),
    sa.CheckConstraint("status IN ('CURRENT', 'SUPERSEDED')", name=op.f('ck_student_government_identifier_status')),
    sa.CheckConstraint("verification_status <> 'VERIFIED' OR (verification_reference IS NOT NULL AND CHAR_LENGTH(TRIM(verification_reference)) > 0)", name=op.f('ck_student_government_identifier_verified_reference')),
    sa.CheckConstraint("verification_status IN ('UNVERIFIED', 'VERIFIED', 'REJECTED')", name=op.f('ck_student_government_identifier_verification')),
    sa.CheckConstraint('(replaces_identifier_id IS NULL) = (reason IS NULL)', name=op.f('ck_student_government_identifier_correction_reason')),
    sa.CheckConstraint('CHAR_LENGTH(TRIM(identifier_value)) > 0', name=op.f('ck_student_government_identifier_value_not_blank')),
    sa.CheckConstraint('superseded_on IS NULL OR superseded_on >= effective_from', name=op.f('ck_student_government_identifier_dates')),
    sa.ForeignKeyConstraint(['organization_id', 'replaces_identifier_id'], ['student_government_identifier.organization_id', 'student_government_identifier.id'], name='fk_govid_replaces'),
    sa.ForeignKeyConstraint(['organization_id', 'school_id'], ['school.organization_id', 'school.id'], name='fk_govid_school'),
    sa.ForeignKeyConstraint(['organization_id', 'student_id'], ['student.organization_id', 'student.id'], name='fk_govid_student'),
    sa.ForeignKeyConstraint(['organization_id', 'type_id'], ['student_government_id_type.organization_id', 'student_government_id_type.id'], name='fk_govid_type'),
    sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], name=op.f('fk_student_government_identifier_organization_id_organization')),
    sa.ForeignKeyConstraint(['recorded_by_user_id'], ['user_account.id'], name=op.f('fk_student_government_identifier_recorded_by_user_id_user_account')),
    sa.ForeignKeyConstraint(['verified_by_user_id'], ['user_account.id'], name=op.f('fk_student_government_identifier_verified_by_user_id_user_account')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_student_government_identifier')),
    sa.UniqueConstraint('organization_id', 'id', name='uq_govid_org_id'),
    sa.UniqueConstraint('organization_id', 'student_id', 'type_id', 'scope_key', 'current_marker', name='uq_govid_current'),
    sa.UniqueConstraint('organization_id', 'type_id', 'identifier_value', 'current_marker', name='uq_govid_value'),
    mariadb_charset='utf8mb4',
    mariadb_collate='utf8mb4_unicode_ci',
    mariadb_engine='InnoDB'
    )
    op.create_index('ix_govid_student', 'student_government_identifier', ['organization_id', 'student_id', 'type_id'], unique=False)

    _seed(op.get_bind())

def downgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(text(f"SELECT id FROM `{table}` LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade 0989 while {table} records exist.")
    _unseed(bind)
    op.drop_index('ix_govid_student', table_name='student_government_identifier')
    op.drop_table('student_government_identifier')
    op.drop_table('student_government_id_type')
    op.drop_index('ix_regmap_scope', table_name='student_regulatory_mapping')
    op.drop_table('student_regulatory_mapping')
