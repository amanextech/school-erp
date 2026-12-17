"""Student academic enrollment and placement history (STU-006).

Revision ID: 0993
Revises: 0994
Create Date: 2026-12-20

ASUS (Student Foundation) line. Candidate migration; not activated on any persistent database.
Adds no academic master of its own: enrollments reference ``academic_year`` and placements
reference ``academic_class``, ``academic_stream``, ``academic_section`` and ``campus`` by
composite keys. Two additive unique keys are placed on School Foundation tables so the database
can prove that an enrollment's year carries the configuration it records and that a placement's
section belongs to the class it names (no column or row of those tables changes).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

ID = mysql.BIGINT(unsigned=True)
INSTANT = mysql.DATETIME(fsp=6)
STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
TABLE_KWARGS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}

TABLES = ("student_enrollment_placement", "student_enrollment")

PERMISSIONS = (
    ("student_enrollment.view", "student_enrollment", "view",
     "View a student's current academic enrollment and list the students enrolled in a year"),
    ("student_enrollment.manage", "student_enrollment", "manage",
     "Enroll a student in an academic year, change its administrative details and end it"),
    ("student_enrollment.history", "student_enrollment", "history",
     "View a student's earlier enrollments and placement history"),
    ("student_placement.manage", "student_placement", "manage",
     "Place a student in a class, stream, section and campus and change that placement"),
)


def _std() -> list[sa.Column]:
    return [
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("created_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
    ]


def _tail() -> list[sa.Column]:
    return [
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False, server_default=sa.text("1")),
        sa.Column("updated_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)"),
                  onupdate=sa.text("CURRENT_TIMESTAMP(6)")),
    ]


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
            raise RuntimeError(f"Cannot downgrade 0993 while custom roles hold {code}.")
        bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
        bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})


revision = "0993"
down_revision = "0994"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_academic_year_scope_config", "academic_year", ["organization_id", "school_id", "id", "academic_config_id"]
    )
    op.create_unique_constraint(
        "uq_academic_section_scope_class", "academic_section",
        ["organization_id", "school_id", "config_id", "id", "class_id"],
    )

    op.create_table(
        "student_enrollment", *_std(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("student_school_record_id", ID, nullable=False),
        sa.Column("academic_year_id", ID, nullable=False),
        sa.Column("config_id", ID, nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("started_on", sa.Date(), nullable=False),
        sa.Column("ended_on", sa.Date(), nullable=True),
        sa.Column("end_reason", sa.String(240), nullable=True),
        sa.Column("enrollment_reference", sa.String(60), nullable=True),
        sa.Column("remarks", sa.String(240), nullable=True),
        sa.Column("created_by_user_id", ID, nullable=True),
        sa.Column("ended_by_user_id", ID, nullable=True),
        sa.Column("activated_by_user_id", ID, nullable=True),
        sa.Column("activated_at", INSTANT, nullable=True),
        sa.Column("eligibility_snapshot_json", sa.Text(), nullable=True),
        sa.Column("live_marker", mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True), nullable=True),
        sa.Column("open_marker", mysql.TINYINT(),
                  sa.Computed("IF(status IN ('PLANNED', 'ACTIVE'), 1, NULL)", persisted=True), nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_enrollment_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "student_school_record_id", "school_id", "student_id"],
            ["student_school_record.organization_id", "student_school_record.id",
             "student_school_record.school_id", "student_school_record.student_id"],
            name="fk_enrollment_record"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id", "config_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id",
             "academic_year.academic_config_id"],
            name="fk_enrollment_year"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_enrollment_created_by"),
        sa.ForeignKeyConstraint(["ended_by_user_id"], ["user_account.id"], name="fk_enrollment_ended_by"),
        sa.ForeignKeyConstraint(["activated_by_user_id"], ["user_account.id"], name="fk_enrollment_activated_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_enrollment_org_id"),
        sa.UniqueConstraint("organization_id", "id", "school_id", "student_id", "config_id", name="uq_enrollment_scope"),
        sa.UniqueConstraint("organization_id", "student_school_record_id", "live_marker", name="uq_enrollment_live"),
        sa.UniqueConstraint("organization_id", "student_school_record_id", "academic_year_id", "open_marker",
                            name="uq_enrollment_open_year"),
        sa.UniqueConstraint("organization_id", "school_id", "academic_year_id", "enrollment_reference",
                            name="uq_enrollment_reference"),
        sa.CheckConstraint("status IN ('PLANNED', 'ACTIVE', 'ENDED', 'CANCELLED')", name="status"),
        sa.CheckConstraint("(status = 'ENDED') = (ended_on IS NOT NULL)", name="ended"),
        sa.CheckConstraint("ended_on IS NULL OR ended_on >= started_on", name="dates"),
        sa.CheckConstraint("(status IN ('ENDED', 'CANCELLED')) = (end_reason IS NOT NULL)", name="end_reason"),
        sa.CheckConstraint("(status IN ('ACTIVE', 'ENDED')) = (activated_at IS NOT NULL)", name="activated"),
        sa.CheckConstraint("eligibility_snapshot_json IS NULL OR JSON_VALID(eligibility_snapshot_json)",
                           name="snapshot_json"),
        sa.CheckConstraint("enrollment_reference IS NULL OR CHAR_LENGTH(TRIM(enrollment_reference)) > 0",
                           name="reference_not_blank"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_enrollment_student", "student_enrollment", ["organization_id", "school_id", "student_id"])
    op.create_index("ix_enrollment_year", "student_enrollment",
                    ["organization_id", "school_id", "academic_year_id", "status"])

    op.create_table(
        "student_enrollment_placement", *_std(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("enrollment_id", ID, nullable=False),
        sa.Column("config_id", ID, nullable=False),
        sa.Column("class_id", ID, nullable=False),
        sa.Column("stream_id", ID, nullable=True),
        sa.Column("section_id", ID, nullable=True),
        sa.Column("campus_id", ID, nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'CURRENT'")),
        sa.Column("reason", sa.String(240), nullable=True),
        sa.Column("placed_by_user_id", ID, nullable=True),
        sa.Column("reserves_capacity", mysql.TINYINT(), nullable=False, server_default=sa.text("0")),
        sa.Column("start_marker", sa.Date(),
                  sa.Computed("IF(status = 'WITHDRAWN', NULL, effective_from)", persisted=True), nullable=True),
        sa.Column("current_marker", mysql.TINYINT(), sa.Computed("IF(status = 'CURRENT', 1, NULL)", persisted=True), nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_placement_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "enrollment_id", "school_id", "student_id", "config_id"],
            ["student_enrollment.organization_id", "student_enrollment.id", "student_enrollment.school_id",
             "student_enrollment.student_id", "student_enrollment.config_id"],
            name="fk_placement_enrollment"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            ["academic_class.organization_id", "academic_class.school_id", "academic_class.config_id",
             "academic_class.id"],
            name="fk_placement_class"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            ["academic_stream.organization_id", "academic_stream.school_id", "academic_stream.config_id",
             "academic_stream.id"],
            name="fk_placement_stream"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "section_id", "class_id"],
            ["academic_section.organization_id", "academic_section.school_id", "academic_section.config_id",
             "academic_section.id", "academic_section.class_id"],
            name="fk_placement_section"),
        sa.ForeignKeyConstraint(["organization_id", "campus_id"], ["campus.organization_id", "campus.id"],
                                name="fk_placement_campus"),
        sa.ForeignKeyConstraint(["placed_by_user_id"], ["user_account.id"], name="fk_placement_placed_by"),
        sa.UniqueConstraint("organization_id", "enrollment_id", "current_marker", name="uq_placement_current"),
        # A withdrawn planned placement (a correction before activation) frees its start date.
        sa.UniqueConstraint("organization_id", "enrollment_id", "start_marker", name="uq_placement_start"),
        sa.CheckConstraint("status IN ('CURRENT', 'HISTORICAL', 'WITHDRAWN')", name="status"),
        sa.CheckConstraint("reserves_capacity IN (0, 1)", name="reserves_flag"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        sa.CheckConstraint("(status = 'CURRENT') = (effective_to IS NULL)", name="open_when_current"),
        sa.CheckConstraint("reason IS NULL OR CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_placement_enrollment", "student_enrollment_placement",
                    ["organization_id", "enrollment_id", "effective_from"])
    op.create_index("ix_placement_structure", "student_enrollment_placement",
                    ["organization_id", "school_id", "class_id", "section_id", "status"])

    _seed(op.get_bind())


def downgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(text(f"SELECT id FROM `{table}` LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade 0993 while {table} records exist.")
    _unseed(bind)
    op.drop_table("student_enrollment_placement")
    op.drop_table("student_enrollment")
    op.drop_constraint("uq_academic_section_scope_class", "academic_section", type_="unique")
    op.drop_constraint("uq_academic_year_scope_config", "academic_year", type_="unique")
