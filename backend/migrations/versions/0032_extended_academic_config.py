"""Extended academic configuration: mediums, subjects, curriculum, working patterns, and shifts.

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-15
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql
from sqlalchemy.sql import text

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def _id_col() -> mysql.BIGINT:
    return mysql.BIGINT(unsigned=True)


def _status_col() -> mysql.VARCHAR:
    return mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin")


def _tracked_cols() -> tuple[sa.Column, ...]:
    return (
        sa.Column("id", _id_col(), autoincrement=True, nullable=False),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
    )


def upgrade() -> None:
    # 1. Extend academic_calendar_entry for explicit working-day exceptions (SCH-027)
    op.add_column(
        "academic_calendar_entry",
        sa.Column("is_working_day", sa.Boolean(), nullable=True),
    )
    op.drop_constraint("entry_type", "academic_calendar_entry", type_="check")
    op.create_check_constraint(
        "entry_type",
        "academic_calendar_entry",
        "entry_type IN ('HOLIDAY', 'VACATION', 'ACADEMIC_EVENT', 'TERM_BOUNDARY', 'WORKING_DAY_EXCEPTION', 'OTHER')",
    )

    # 2. teaching_medium (SCH-023)
    op.create_table(
        "teaching_medium",
        *_tracked_cols(),
        sa.Column("organization_id", _id_col(), nullable=False),
        sa.Column("school_id", _id_col(), nullable=False),
        sa.Column("medium_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("status", _status_col(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"]),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_teaching_medium_school",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "id", name="uq_teaching_medium_scope"),
        sa.UniqueConstraint("organization_id", "school_id", "medium_code", name="uq_teaching_medium_code"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(medium_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 3. academic_medium_assignment (SCH-023)
    op.create_table(
        "academic_medium_assignment",
        *_tracked_cols(),
        sa.Column("organization_id", _id_col(), nullable=False),
        sa.Column("school_id", _id_col(), nullable=False),
        sa.Column("config_id", _id_col(), nullable=False),
        sa.Column("medium_id", _id_col(), nullable=False),
        sa.Column("medium_code_snapshot", sa.String(length=40), nullable=False),
        sa.Column("medium_name_snapshot", sa.String(length=160), nullable=False),
        sa.Column("target_kind", _status_col(), nullable=False),
        sa.Column("class_id", _id_col(), nullable=True),
        sa.Column("stream_id", _id_col(), nullable=True),
        sa.Column("section_id", _id_col(), nullable=True),
        sa.Column(
            "target_ref_id",
            _id_col(),
            sa.Computed(
                "CASE target_kind "
                "WHEN 'CONFIG' THEN 0 "
                "WHEN 'CLASS' THEN class_id "
                "WHEN 'STREAM' THEN stream_id "
                "ELSE section_id END",
                persisted=True,
            ),
            nullable=True,
        ),
        sa.Column("is_primary", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("status", _status_col(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"]),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_acad_med_assign_cfg",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "medium_id"],
            ["teaching_medium.organization_id", "teaching_medium.school_id", "teaching_medium.id"],
            name="fk_acad_med_assign_medium",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            ["academic_class.organization_id", "academic_class.school_id", "academic_class.config_id", "academic_class.id"],
            name="fk_acad_med_assign_class",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            ["academic_stream.organization_id", "academic_stream.school_id", "academic_stream.config_id", "academic_stream.id"],
            name="fk_acad_med_assign_stream",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "section_id"],
            ["academic_section.organization_id", "academic_section.school_id", "academic_section.config_id", "academic_section.id"],
            name="fk_acad_med_assign_section",
        ),
        sa.CheckConstraint("target_kind IN ('CONFIG', 'CLASS', 'STREAM', 'SECTION')", name="target_kind"),
        sa.CheckConstraint(
            "(target_kind = 'CONFIG' AND class_id IS NULL AND stream_id IS NULL AND section_id IS NULL) "
            "OR (target_kind = 'CLASS' AND class_id IS NOT NULL AND stream_id IS NULL AND section_id IS NULL) "
            "OR (target_kind = 'STREAM' AND stream_id IS NOT NULL AND class_id IS NULL AND section_id IS NULL) "
            "OR (target_kind = 'SECTION' AND section_id IS NOT NULL AND class_id IS NULL AND stream_id IS NULL)",
            name="target_refs",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        sa.UniqueConstraint(
            "organization_id",
            "school_id",
            "config_id",
            "target_kind",
            "target_ref_id",
            "medium_id",
            name="uq_acad_med_assign_uniq",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 4. academic_subject (SCH-024)
    op.create_table(
        "academic_subject",
        *_tracked_cols(),
        sa.Column("organization_id", _id_col(), nullable=False),
        sa.Column("school_id", _id_col(), nullable=False),
        sa.Column("subject_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("category", _status_col(), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("department_id", _id_col(), nullable=True),
        sa.Column("status", _status_col(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"]),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_acad_subject_school",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "department_id"],
            ["academic_department.organization_id", "academic_department.school_id", "academic_department.id"],
            name="fk_acad_subject_dept",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "id", name="uq_acad_subject_scope"),
        sa.UniqueConstraint("organization_id", "school_id", "subject_code", name="uq_acad_subject_code"),
        sa.CheckConstraint(
            "category IN ('CORE', 'LANGUAGE', 'ELECTIVE', 'CO_CURRICULAR', 'VOCATIONAL', 'SKILL', 'OTHER')",
            name="category",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(subject_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 5. curriculum_offering (SCH-024)
    op.create_table(
        "curriculum_offering",
        *_tracked_cols(),
        sa.Column("organization_id", _id_col(), nullable=False),
        sa.Column("school_id", _id_col(), nullable=False),
        sa.Column("config_id", _id_col(), nullable=False),
        sa.Column("subject_id", _id_col(), nullable=False),
        sa.Column("subject_code_snapshot", sa.String(length=40), nullable=False),
        sa.Column("subject_name_snapshot", sa.String(length=160), nullable=False),
        sa.Column("level_id", _id_col(), nullable=True),
        sa.Column("class_id", _id_col(), nullable=True),
        sa.Column("stream_id", _id_col(), nullable=True),
        sa.Column("section_id", _id_col(), nullable=True),
        sa.Column(
            "scope_target_key",
            sa.String(length=80),
            sa.Computed(
                "CONCAT_WS(':', COALESCE(level_id, 0), COALESCE(class_id, 0), COALESCE(stream_id, 0), COALESCE(section_id, 0))",
                persisted=True,
            ),
            nullable=True,
        ),
        sa.Column("offering_type", _status_col(), nullable=False),
        sa.Column("display_order", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("status", _status_col(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"]),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_curr_offering_cfg",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "subject_id"],
            ["academic_subject.organization_id", "academic_subject.school_id", "academic_subject.id"],
            name="fk_curr_offering_subject",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "level_id"],
            ["academic_level.organization_id", "academic_level.school_id", "academic_level.config_id", "academic_level.id"],
            name="fk_curr_offering_level",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            ["academic_class.organization_id", "academic_class.school_id", "academic_class.config_id", "academic_class.id"],
            name="fk_curr_offering_class",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            ["academic_stream.organization_id", "academic_stream.school_id", "academic_stream.config_id", "academic_stream.id"],
            name="fk_curr_offering_stream",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "section_id"],
            ["academic_section.organization_id", "academic_section.school_id", "academic_section.config_id", "academic_section.id"],
            name="fk_curr_offering_section",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "config_id", "id", name="uq_curr_offering_scope"),
        sa.UniqueConstraint(
            "organization_id",
            "school_id",
            "config_id",
            "subject_id",
            "scope_target_key",
            name="uq_curr_offering_uniq",
        ),
        sa.CheckConstraint("offering_type IN ('MANDATORY', 'ELECTIVE')", name="offering_type"),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(subject_code_snapshot)) > 0 AND CHAR_LENGTH(TRIM(subject_name_snapshot)) > 0",
            name="snapshot_not_blank",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 6. subject_group (SCH-024)
    op.create_table(
        "subject_group",
        *_tracked_cols(),
        sa.Column("organization_id", _id_col(), nullable=False),
        sa.Column("school_id", _id_col(), nullable=False),
        sa.Column("config_id", _id_col(), nullable=False),
        sa.Column("group_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("group_kind", _status_col(), nullable=False),
        sa.Column("class_id", _id_col(), nullable=True),
        sa.Column("stream_id", _id_col(), nullable=True),
        sa.Column("min_select", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("max_select", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("display_order", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("status", _status_col(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"]),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_subject_group_cfg",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            ["academic_class.organization_id", "academic_class.school_id", "academic_class.config_id", "academic_class.id"],
            name="fk_subject_group_class",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            ["academic_stream.organization_id", "academic_stream.school_id", "academic_stream.config_id", "academic_stream.id"],
            name="fk_subject_group_stream",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "config_id", "id", name="uq_subject_group_scope"),
        sa.UniqueConstraint("organization_id", "school_id", "config_id", "group_code", name="uq_subject_group_code"),
        sa.CheckConstraint("group_kind IN ('MANDATORY_SET', 'ELECTIVE_GROUP')", name="group_kind"),
        sa.CheckConstraint("max_select >= min_select AND max_select >= 1", name="select_bounds"),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(group_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 7. subject_group_item (SCH-024)
    op.create_table(
        "subject_group_item",
        *_tracked_cols(),
        sa.Column("organization_id", _id_col(), nullable=False),
        sa.Column("school_id", _id_col(), nullable=False),
        sa.Column("config_id", _id_col(), nullable=False),
        sa.Column("group_id", _id_col(), nullable=False),
        sa.Column("offering_id", _id_col(), nullable=False),
        sa.Column("display_order", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("status", _status_col(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"]),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "group_id"],
            ["subject_group.organization_id", "subject_group.school_id", "subject_group.config_id", "subject_group.id"],
            name="fk_subject_group_item_grp",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "offering_id"],
            ["curriculum_offering.organization_id", "curriculum_offering.school_id", "curriculum_offering.config_id", "curriculum_offering.id"],
            name="fk_subject_group_item_off",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "school_id",
            "config_id",
            "group_id",
            "offering_id",
            name="uq_subject_group_item_uniq",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 8. school_working_pattern (SCH-027)
    op.create_table(
        "school_working_pattern",
        *_tracked_cols(),
        sa.Column("organization_id", _id_col(), nullable=False),
        sa.Column("school_id", _id_col(), nullable=False),
        sa.Column("campus_id", _id_col(), nullable=True),
        sa.Column("academic_year_id", _id_col(), nullable=True),
        sa.Column("pattern_code", sa.String(length=40), nullable=False),
        # F-32: a logical pattern keeps its code across corrections; each replacement is a revision.
        sa.Column("revision_number", mysql.INTEGER(unsigned=True), server_default=sa.text("1"), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("pattern_type", _status_col(), nullable=False),
        sa.Column("weekdays_json", sa.JSON(), nullable=False),
        sa.Column("anchor_date", sa.Date(), nullable=True),
        sa.Column("alternate_weekdays_json", sa.JSON(), nullable=True),
        sa.Column("week_of_month_rules_json", sa.JSON(), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", _status_col(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"]),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_working_pattern_school",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_working_pattern_campus",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_working_pattern_year",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "pattern_code", "revision_number", name="uq_working_pattern_code"),
        sa.CheckConstraint("pattern_type IN ('WEEKLY', 'ALTERNATING_WEEKS', 'WEEK_OF_MONTH')", name="pattern_type"),
        sa.CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED', 'CANCELLED')", name="status"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(pattern_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_working_pattern_lookup",
        "school_working_pattern",
        ["organization_id", "school_id", "status", "effective_from"],
    )

    # 9. school_shift (SCH-027)
    op.create_table(
        "school_shift",
        *_tracked_cols(),
        sa.Column("organization_id", _id_col(), nullable=False),
        sa.Column("school_id", _id_col(), nullable=False),
        sa.Column("campus_id", _id_col(), nullable=True),
        sa.Column("shift_code", sa.String(length=40), nullable=False),
        sa.Column("revision_number", mysql.INTEGER(unsigned=True), server_default=sa.text("1"), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("start_time_local", sa.String(length=5), nullable=False),
        sa.Column("end_time_local", sa.String(length=5), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", _status_col(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"]),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_school_shift_school",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_school_shift_campus",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "shift_code", "revision_number", name="uq_school_shift_code"),
        sa.CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED', 'CANCELLED')", name="status"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        sa.CheckConstraint("end_time_local > start_time_local", name="times"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(shift_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_school_shift_lookup",
        "school_shift",
        ["organization_id", "school_id", "status", "effective_from"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    for tbl in (
        "school_shift",
        "school_working_pattern",
        "subject_group_item",
        "subject_group",
        "curriculum_offering",
        "academic_subject",
        "academic_medium_assignment",
        "teaching_medium",
    ):
        if bind.execute(text(f"SELECT id FROM {tbl} LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade 0032 while {tbl} records exist.")

    if (
        bind.execute(
            text(
                "SELECT id FROM academic_calendar_entry "
                "WHERE is_working_day IS NOT NULL OR entry_type = 'WORKING_DAY_EXCEPTION' LIMIT 1"
            )
        ).scalar()
        is not None
    ):
        raise RuntimeError(
            "Cannot downgrade 0032 while working-day calendar exceptions exist in academic_calendar_entry."
        )

    op.drop_table("school_shift")
    op.drop_table("school_working_pattern")
    op.drop_table("subject_group_item")
    op.drop_table("subject_group")
    op.drop_table("curriculum_offering")
    op.drop_table("academic_subject")
    op.drop_table("academic_medium_assignment")
    op.drop_table("teaching_medium")

    op.drop_constraint("entry_type", "academic_calendar_entry", type_="check")
    op.create_check_constraint(
        "entry_type",
        "academic_calendar_entry",
        "entry_type IN ('HOLIDAY', 'VACATION', 'ACADEMIC_EVENT', 'TERM_BOUNDARY', 'OTHER')",
    )
    op.drop_column("academic_calendar_entry", "is_working_day")
