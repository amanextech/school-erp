"""RBAC-014-R2-S6: guardian contact restriction, School review setting, staff work contact.

Self-contained (zero ``app.*`` imports) following ``0049``. Additive only.

Revision ID: 0050
Revises: 0049
Create Date: 2026-12-23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None

ID = mysql.BIGINT(unsigned=True)
INSTANT = mysql.DATETIME(fsp=6)
STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")

GUARDIAN = "student_guardian_relationship"
SETTING = "school_teacher_access_setting"
MEMBERSHIP = "organization_membership"


def upgrade() -> None:
    op.add_column(GUARDIAN, sa.Column("contact_restriction", STATUS, nullable=False, server_default="NONE"))
    op.add_column(GUARDIAN, sa.Column("restriction_reason", sa.String(500), nullable=True))
    op.add_column(GUARDIAN, sa.Column("restricted_at", INSTANT, nullable=True))
    op.add_column(GUARDIAN, sa.Column("restricted_by_user_id", ID, nullable=True))
    op.create_foreign_key(
        "fk_guardian_rel_restricted_by", GUARDIAN, "user_account", ["restricted_by_user_id"], ["id"]
    )
    op.create_check_constraint(
        "ck_student_guardian_relationship_contact_restriction",
        GUARDIAN,
        "contact_restriction IN ('NONE', 'WITHHOLD')",
    )
    op.create_check_constraint(
        "ck_student_guardian_relationship_restriction_trail",
        GUARDIAN,
        "(contact_restriction = 'WITHHOLD') = (restriction_reason IS NOT NULL)"
        " AND (contact_restriction = 'WITHHOLD') = (restricted_at IS NOT NULL)"
        " AND (contact_restriction = 'WITHHOLD') = (restricted_by_user_id IS NOT NULL)",
    )
    op.add_column(MEMBERSHIP, sa.Column("work_email", sa.String(254), nullable=True))
    op.add_column(MEMBERSHIP, sa.Column("work_phone", sa.String(32), nullable=True))
    op.create_table(
        SETTING,
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("created_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column("updated_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("guardian_contacts_enabled", sa.Boolean(), nullable=False),
        sa.Column("reviewed_at", INSTANT, nullable=True),
        sa.Column("reviewed_by_user_id", ID, nullable=True),
        sa.UniqueConstraint("organization_id", "school_id", name="uq_teacher_access_setting_school"),
        sa.ForeignKeyConstraint(["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_teacher_access_setting_school"),
        sa.ForeignKeyConstraint(["reviewed_by_user_id"], ["user_account.id"], name="fk_teacher_access_setting_reviewed_by"),
        sa.CheckConstraint('guardian_contacts_enabled = 0 OR reviewed_at IS NOT NULL', name="ck_school_teacher_access_setting_reviewed"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )


def downgrade() -> None:
    conn = op.get_bind()
    recorded = conn.execute(
        sa.text(
            f"SELECT (SELECT COUNT(*) FROM {GUARDIAN} WHERE contact_restriction <> 'NONE') + "
            f"(SELECT COUNT(*) FROM {SETTING}) + "
            f"(SELECT COUNT(*) FROM {MEMBERSHIP} WHERE work_email IS NOT NULL OR work_phone IS NOT NULL)"
        )
    ).scalar_one()
    if recorded:
        raise RuntimeError("Cannot downgrade 0050: contact restrictions, settings or work contacts exist.")
    op.drop_table(SETTING)
    op.drop_column(MEMBERSHIP, "work_phone")
    op.drop_column(MEMBERSHIP, "work_email")
    op.drop_constraint("ck_student_guardian_relationship_restriction_trail", GUARDIAN, type_="check")
    op.drop_constraint("ck_student_guardian_relationship_contact_restriction", GUARDIAN, type_="check")
    op.drop_constraint("fk_guardian_rel_restricted_by", GUARDIAN, type_="foreignkey")
    for column in ("restricted_by_user_id", "restricted_at", "restriction_reason", "contact_restriction"):
        op.drop_column(GUARDIAN, column)
