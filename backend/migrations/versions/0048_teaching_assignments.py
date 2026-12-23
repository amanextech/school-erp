"""RBAC-014-R2-S1: staff teaching assignments and their two permissions.

Self-contained (zero ``app.*`` imports) following ``0047``. Additive: one table, two permission
rows, and one grant of each to the protected system roles. Confers no access by itself.

Revision ID: 0048
Revises: 0047
Create Date: 2026-12-23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None

ID = mysql.BIGINT(unsigned=True)
INSTANT = mysql.DATETIME(fsp=6)
STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")

TABLE = "staff_teaching_assignment"

_PERMISSIONS = (
    ("teaching_assignment.view", "teaching_assignment", "view", "View teaching assignments"),
    ("teaching_assignment.manage", "teaching_assignment", "manage", "Assign teachers to classes and subjects"),
)

LIVE_KEY_SQL = (
    "IF(status = 'ACTIVE' OR IFNULL(end_code, '') = 'BACK_ENTRY', "
    "CONCAT(status, '|', responsibility, '|', class_id, '|', IFNULL(section_id, 0), '|', "
    "IFNULL(subject_id, 0), '|', IFNULL(membership_id, CONCAT('name:', teacher_name_snapshot))), "
    "NULL)"
)


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("created_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column("updated_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("membership_id", ID, nullable=True),
        sa.Column("teacher_name_snapshot", sa.String(201), nullable=False),
        sa.Column("academic_year_id", ID, nullable=False),
        sa.Column("academic_config_id", ID, nullable=False),
        sa.Column("responsibility", STATUS, nullable=False),
        sa.Column("class_id", ID, nullable=False),
        sa.Column("section_id", ID, nullable=True),
        sa.Column("subject_id", ID, nullable=True),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("status", STATUS, nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("end_code", STATUS, nullable=True),
        sa.Column("end_reason", sa.String(500), nullable=True),
        sa.Column("ended_at", INSTANT, nullable=True),
        sa.Column("ended_by_user_id", ID, nullable=True),
        sa.Column("created_by_user_id", ID, nullable=False),
        sa.Column("live_key", sa.String(300), sa.Computed(LIVE_KEY_SQL, persisted=True), nullable=True),
        sa.UniqueConstraint(
            "organization_id", "academic_year_id", "live_key", "starts_on",
            name="uq_staff_teaching_assignment_live",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_teaching_assignment_school",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_teaching_assignment_membership",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id", "academic_config_id"],
            [
                "academic_year.organization_id", "academic_year.school_id",
                "academic_year.id", "academic_year.academic_config_id",
            ],
            name="fk_teaching_assignment_year",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_config_id", "class_id"],
            [
                "academic_class.organization_id", "academic_class.school_id",
                "academic_class.config_id", "academic_class.id",
            ],
            name="fk_teaching_assignment_class",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_config_id", "section_id", "class_id"],
            [
                "academic_section.organization_id", "academic_section.school_id",
                "academic_section.config_id", "academic_section.id", "academic_section.class_id",
            ],
            name="fk_teaching_assignment_section",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "subject_id"],
            ["academic_subject.organization_id", "academic_subject.school_id", "academic_subject.id"],
            name="fk_teaching_assignment_subject",
        ),
        sa.CheckConstraint("responsibility IN ('CLASS_TEACHER', 'SUBJECT_TEACHER')", name="ck_staff_teaching_assignment_responsibility"),
        sa.CheckConstraint("status IN ('ACTIVE', 'ENDED', 'CANCELLED')", name="ck_staff_teaching_assignment_status"),
        sa.CheckConstraint("(responsibility = 'SUBJECT_TEACHER') = (subject_id IS NOT NULL)", name="ck_staff_teaching_assignment_subject"),
        sa.CheckConstraint("membership_id IS NOT NULL OR status <> 'ACTIVE'", name="ck_staff_teaching_assignment_member"),
        sa.CheckConstraint("ends_on >= starts_on", name="ck_staff_teaching_assignment_dates"),
        sa.CheckConstraint(
            "(status = 'ACTIVE') = (end_code IS NULL) AND (status = 'ACTIVE') = (ended_at IS NULL)",
            name="ck_staff_teaching_assignment_ended",
        ),
        sa.CheckConstraint(
            "end_code IS NULL OR end_code IN ('ADMINISTRATIVE', 'LEFT_SCHOOL', 'BACK_ENTRY')",
            name="ck_staff_teaching_assignment_end_code",
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(teacher_name_snapshot)) > 0 AND CHAR_LENGTH(TRIM(reason)) > 0",
            name="ck_staff_teaching_assignment_not_blank",
        ),
        sa.ForeignKeyConstraint(["ended_by_user_id"], ["user_account.id"], name="fk_teaching_assignment_ended_by"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_teaching_assignment_created_by"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_index("ix_teaching_assignment_membership", TABLE, ["organization_id", "membership_id", "school_id", "status"])
    op.create_index(
        "ix_teaching_assignment_class",
        TABLE,
        ["organization_id", "school_id", "academic_year_id", "class_id", "section_id", "status"],
    )

    conn = op.get_bind()
    for code, resource, action, description in _PERMISSIONS:
        conn.execute(
            sa.text(
                "INSERT INTO permission (code, resource, action, description) "
                "VALUES (:code, :resource, :action, :description)"
            ),
            {"code": code, "resource": resource, "action": action, "description": description},
        )
        conn.execute(
            sa.text(
                "INSERT INTO role_permission (organization_id, role_id, permission_id, grant_status, row_version) "
                "SELECT r.organization_id, r.id, p.id, 'ACTIVE', 1 FROM role r "
                "JOIN permission p ON p.code = :code WHERE r.is_system_role = 1"
            ),
            {"code": code},
        )


def downgrade() -> None:
    conn = op.get_bind()
    codes = {"a": _PERMISSIONS[0][0], "b": _PERMISSIONS[1][0]}
    if conn.execute(sa.text(f"SELECT COUNT(*) FROM {TABLE}")).scalar_one():
        raise RuntimeError("Cannot downgrade 0048: teaching assignments exist.")
    ids = "SELECT id FROM permission WHERE code IN (:a, :b)"
    used = conn.execute(
        sa.text(
            "SELECT "
            f"(SELECT COUNT(*) FROM role_permission rp JOIN role r ON r.id = rp.role_id "
            f"WHERE rp.permission_id IN ({ids}) AND r.is_system_role = 0) + "
            f"(SELECT COUNT(*) FROM user_permission_override WHERE permission_id IN ({ids})) + "
            f"(SELECT COUNT(*) FROM permission_delegation WHERE permission_id IN ({ids}))"
        ),
        codes,
    ).scalar_one()
    if used:
        raise RuntimeError("Cannot downgrade 0048: a teaching permission has been granted to a role or person.")
    conn.execute(sa.text(f"DELETE FROM role_permission WHERE permission_id IN ({ids})"), codes)
    conn.execute(sa.text("DELETE FROM permission WHERE code IN (:a, :b)"), codes)
    op.drop_table(TABLE)
