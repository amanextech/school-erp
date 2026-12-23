"""RBAC-014-R2-S5: individual record viewing exceptions.

Self-contained (zero ``app.*`` imports) following ``0048``. Additive only.

Revision ID: 0049
Revises: 0048
Create Date: 2026-12-23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None

ID = mysql.BIGINT(unsigned=True)
INSTANT = mysql.DATETIME(fsp=6)
STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")

TABLE = "staff_record_access"

RECORD_KEY_SQL = "IF(revoked_at IS NULL, CONCAT(membership_id, '|', effect, '|', target_kind, '|', IFNULL(academic_year_id, 0), '|', IFNULL(class_id, 0), '|', IFNULL(section_id, 0), '|', IFNULL(student_id, 0)), NULL)"
RECORD_TARGET_SQL = "(target_kind = 'STUDENT' AND student_id IS NOT NULL AND academic_year_id IS NULL AND academic_config_id IS NULL AND class_id IS NULL AND section_id IS NULL) OR (target_kind IN ('CLASS', 'SECTION') AND student_id IS NULL AND academic_year_id IS NOT NULL AND academic_config_id IS NOT NULL AND class_id IS NOT NULL AND (target_kind = 'SECTION') = (section_id IS NOT NULL))"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("created_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column("updated_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("membership_id", ID, nullable=False),
        sa.Column("effect", STATUS, nullable=False),
        sa.Column("target_kind", STATUS, nullable=False),
        sa.Column("academic_year_id", ID, nullable=True),
        sa.Column("academic_config_id", ID, nullable=True),
        sa.Column("class_id", ID, nullable=True),
        sa.Column("section_id", ID, nullable=True),
        sa.Column("student_id", ID, nullable=True),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("granted_by_user_id", ID, nullable=False),
        sa.Column("revoked_at", INSTANT, nullable=True),
        sa.Column("revoked_by_user_id", ID, nullable=True),
        sa.Column("revoke_reason", sa.String(500), nullable=True),
        sa.Column("live_key", sa.String(200), sa.Computed(RECORD_KEY_SQL, persisted=True), nullable=True),
        sa.UniqueConstraint("organization_id", "school_id", "live_key", "starts_on", name="uq_staff_record_access_live"),
        sa.ForeignKeyConstraint(["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_record_access_school"),
        sa.ForeignKeyConstraint(["organization_id", "membership_id"], ["organization_membership.organization_id", "organization_membership.id"], name="fk_record_access_membership"),
        sa.ForeignKeyConstraint(["organization_id", "school_id", "academic_year_id", "academic_config_id"], ["academic_year.organization_id", "academic_year.school_id", "academic_year.id", "academic_year.academic_config_id"], name="fk_record_access_year"),
        sa.ForeignKeyConstraint(["organization_id", "school_id", "academic_config_id", "class_id"], ["academic_class.organization_id", "academic_class.school_id", "academic_class.config_id", "academic_class.id"], name="fk_record_access_class"),
        sa.ForeignKeyConstraint(["organization_id", "school_id", "academic_config_id", "section_id", "class_id"], ["academic_section.organization_id", "academic_section.school_id", "academic_section.config_id", "academic_section.id", "academic_section.class_id"], name="fk_record_access_section"),
        sa.ForeignKeyConstraint(["organization_id", "student_id"], ["student.organization_id", "student.id"], name="fk_record_access_student"),
        sa.ForeignKeyConstraint(["granted_by_user_id"], ["user_account.id"], name="fk_record_access_granted_by"),
        sa.ForeignKeyConstraint(["revoked_by_user_id"], ["user_account.id"], name="fk_record_access_revoked_by"),
        sa.CheckConstraint("effect IN ('ALLOW', 'DENY')", name="ck_staff_record_access_effect"),
        sa.CheckConstraint(RECORD_TARGET_SQL, name="ck_staff_record_access_target"),
        sa.CheckConstraint("NOT (effect = 'ALLOW' AND target_kind = 'STUDENT' AND ends_on IS NULL)", name="ck_staff_record_access_student_end"),
        sa.CheckConstraint('ends_on IS NULL OR ends_on >= starts_on', name="ck_staff_record_access_dates"),
        sa.CheckConstraint('(revoked_at IS NULL) = (revoked_by_user_id IS NULL) AND (revoked_at IS NULL) = (revoke_reason IS NULL)', name="ck_staff_record_access_revoked"),
        sa.CheckConstraint('CHAR_LENGTH(TRIM(reason)) > 0', name="ck_staff_record_access_not_blank"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_index(
        "ix_record_access_membership", TABLE, ["organization_id", "membership_id", "school_id", "effect"]
    )


def downgrade() -> None:
    if op.get_bind().execute(sa.text(f"SELECT COUNT(*) FROM {TABLE}")).scalar_one():
        raise RuntimeError("Cannot downgrade 0049: record access exceptions exist.")
    op.drop_table(TABLE)
