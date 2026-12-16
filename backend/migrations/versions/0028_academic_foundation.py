"""Configurable academic foundation: boards, starter templates, years, calendars, and hierarchy.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-15
"""

from __future__ import annotations

import json

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import mysql

from app.academics.templates import STARTER_BOARDS, STARTER_DISCLAIMER

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

_STATUS_COL = lambda: mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin")

NEW_PERMISSIONS = (
    ("academic.view", "academic", "view", "View academic structure, years, calendars and templates"),
    ("academic.manage", "academic", "manage", "Manage academic configurations, templates, hierarchy, departments and streams"),
    ("academic_calendar.manage", "academic_calendar", "manage", "Manage academic years, terms and calendar entries"),
)


def _tracked_cols() -> list[sa.Column]:
    return [
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
    ]


def upgrade() -> None:
    # 1. Board & starter template catalogues
    op.create_table(
        "academic_board",
        *_tracked_cols(),
        sa.Column("board_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("short_name", sa.String(length=40), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("is_system", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_board")),
        sa.UniqueConstraint("board_code", name="uq_academic_board_code"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f("ck_academic_board_status")),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(board_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0 AND CHAR_LENGTH(TRIM(short_name)) > 0",
            name=op.f("ck_academic_board_not_blank"),
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    op.create_table(
        "academic_template",
        *_tracked_cols(),
        sa.Column("board_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("template_code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_template")),
        sa.ForeignKeyConstraint(["board_id"], ["academic_board.id"], name=op.f("fk_academic_template_board_id_academic_board")),
        sa.UniqueConstraint("template_code", name="uq_academic_template_code"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f("ck_academic_template_status")),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(template_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name=op.f("ck_academic_template_not_blank"),
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    op.create_table(
        "academic_template_version",
        *_tracked_cols(),
        sa.Column("template_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("version_number", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("version_label", sa.String(length=40), nullable=False),
        sa.Column("structure_json", sa.JSON(), nullable=False),
        sa.Column("disclaimer", sa.String(length=500), nullable=False),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_template_version")),
        sa.ForeignKeyConstraint(["template_id"], ["academic_template.id"], name=op.f("fk_academic_template_version_template_id_academic_template")),
        sa.UniqueConstraint("template_id", "version_number", name="uq_academic_template_version_num"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f("ck_academic_template_version_status")),
        sa.CheckConstraint("version_number >= 1", name=op.f("ck_academic_template_version_version_positive")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 2. Versioned, effective-dated school academic configuration
    op.create_table(
        "school_academic_config",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("config_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("version_number", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("source_board_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("source_template_version_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("activated_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("archived_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("is_locked_for_history", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_school_academic_config")),
        sa.ForeignKeyConstraint(["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_school_academic_config_school"),
        sa.ForeignKeyConstraint(["source_board_id"], ["academic_board.id"], name=op.f("fk_school_academic_config_source_board_id_academic_board")),
        sa.ForeignKeyConstraint(["source_template_version_id"], ["academic_template_version.id"], name=op.f("fk_school_academic_config_source_template_version_id_academic_template_version")),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name=op.f("fk_school_academic_config_created_by_user_id_user_account")),
        sa.UniqueConstraint("organization_id", "school_id", "id", name="uq_school_academic_config_scope"),
        sa.UniqueConstraint("organization_id", "school_id", "config_code", "version_number", name="uq_school_academic_config_code_ver"),
        sa.CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'ARCHIVED')", name=op.f("ck_school_academic_config_status")),
        sa.CheckConstraint("version_number >= 1", name=op.f("ck_school_academic_config_version_positive")),
        sa.CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name=op.f("ck_school_academic_config_dates")),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(config_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0", name=op.f("ck_school_academic_config_not_blank")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_school_academic_config_effective", "school_academic_config", ["organization_id", "school_id", "status", "effective_from"])

    # 3. Academic years, terms, and calendar entries
    op.create_table(
        "academic_year",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("academic_config_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("year_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("calendar_timezone", sa.String(length=64), nullable=True),
        sa.Column("calendar_settings_json", sa.JSON(), nullable=True),
        sa.Column("activated_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("closed_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_year")),
        sa.ForeignKeyConstraint(["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_academic_year_school"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_academic_year_config",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "id", name="uq_academic_year_scope"),
        sa.UniqueConstraint("organization_id", "school_id", "year_code", name="uq_academic_year_code"),
        sa.CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'CLOSED', 'ARCHIVED')", name=op.f("ck_academic_year_status")),
        sa.CheckConstraint("ends_on >= starts_on", name=op.f("ck_academic_year_dates")),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(year_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0", name=op.f("ck_academic_year_not_blank")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_academic_year_school_dates", "academic_year", ["organization_id", "school_id", "starts_on"])

    op.create_table(
        "academic_term",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("academic_year_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("term_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("display_order", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_term")),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_academic_term_year",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "academic_year_id", "id", name="uq_academic_term_scope"),
        sa.UniqueConstraint("organization_id", "school_id", "academic_year_id", "term_code", name="uq_academic_term_code"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f("ck_academic_term_status")),
        sa.CheckConstraint("ends_on >= starts_on", name=op.f("ck_academic_term_dates")),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(term_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0", name=op.f("ck_academic_term_not_blank")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    op.create_table(
        "academic_calendar_entry",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("academic_year_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("academic_term_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("entry_code", sa.String(length=40), nullable=True),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("entry_type", _STATUS_COL(), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_calendar_entry")),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_academic_calendar_entry_year",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id", "academic_term_id"],
            ["academic_term.organization_id", "academic_term.school_id", "academic_term.academic_year_id", "academic_term.id"],
            name="fk_academic_calendar_entry_term",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'CANCELLED')", name=op.f("ck_academic_calendar_entry_status")),
        sa.CheckConstraint("entry_type IN ('HOLIDAY', 'VACATION', 'ACADEMIC_EVENT', 'TERM_BOUNDARY', 'OTHER')", name=op.f("ck_academic_calendar_entry_entry_type")),
        sa.CheckConstraint("ends_on >= starts_on", name=op.f("ck_academic_calendar_entry_dates")),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(title)) > 0", name=op.f("ck_academic_calendar_entry_not_blank")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_academic_calendar_entry_year", "academic_calendar_entry", ["organization_id", "school_id", "academic_year_id", "starts_on"])

    # 4. Departments, streams, and configurable hierarchy
    op.create_table(
        "academic_department",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("department_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("display_order", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_department")),
        sa.ForeignKeyConstraint(["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_academic_department_school"),
        sa.UniqueConstraint("organization_id", "school_id", "id", name="uq_academic_department_scope"),
        sa.UniqueConstraint("organization_id", "school_id", "department_code", name="uq_academic_department_code"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f("ck_academic_department_status")),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(department_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0", name=op.f("ck_academic_department_not_blank")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    op.create_table(
        "academic_stream",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("config_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("department_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("department_name_snapshot", sa.String(length=160), nullable=True),
        sa.Column("stream_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("display_order", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_stream")),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_academic_stream_config",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "department_id"],
            ["academic_department.organization_id", "academic_department.school_id", "academic_department.id"],
            name="fk_academic_stream_department",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "config_id", "id", name="uq_academic_stream_scope"),
        sa.UniqueConstraint("organization_id", "school_id", "config_id", "stream_code", name="uq_academic_stream_code"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f("ck_academic_stream_status")),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(stream_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0", name=op.f("ck_academic_stream_not_blank")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    op.create_table(
        "academic_level",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("config_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("parent_level_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("level_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("display_order", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_level")),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_academic_level_config",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "parent_level_id"],
            ["academic_level.organization_id", "academic_level.school_id", "academic_level.config_id", "academic_level.id"],
            name="fk_academic_level_parent",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "config_id", "id", name="uq_academic_level_scope"),
        sa.UniqueConstraint("organization_id", "school_id", "config_id", "level_code", name="uq_academic_level_code"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f("ck_academic_level_status")),
        sa.CheckConstraint("effective_from IS NULL OR effective_to IS NULL OR effective_to > effective_from", name=op.f("ck_academic_level_dates")),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(level_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0", name=op.f("ck_academic_level_not_blank")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    op.create_table(
        "academic_class",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("config_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("level_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("department_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("department_name_snapshot", sa.String(length=160), nullable=True),
        sa.Column("class_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("display_order", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("allows_streams", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_class")),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_academic_class_config",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "level_id"],
            ["academic_level.organization_id", "academic_level.school_id", "academic_level.config_id", "academic_level.id"],
            name="fk_academic_class_level",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "department_id"],
            ["academic_department.organization_id", "academic_department.school_id", "academic_department.id"],
            name="fk_academic_class_department",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "config_id", "id", name="uq_academic_class_scope"),
        sa.UniqueConstraint("organization_id", "school_id", "config_id", "class_code", name="uq_academic_class_code"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f("ck_academic_class_status")),
        sa.CheckConstraint("effective_from IS NULL OR effective_to IS NULL OR effective_to > effective_from", name=op.f("ck_academic_class_dates")),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(class_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0", name=op.f("ck_academic_class_not_blank")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    op.create_table(
        "academic_section",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("config_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("class_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("stream_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("section_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("display_order", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("capacity", mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_section")),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            ["academic_class.organization_id", "academic_class.school_id", "academic_class.config_id", "academic_class.id"],
            name="fk_academic_section_class",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            ["academic_stream.organization_id", "academic_stream.school_id", "academic_stream.config_id", "academic_stream.id"],
            name="fk_academic_section_stream",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "config_id", "id", name="uq_academic_section_scope"),
        sa.UniqueConstraint("organization_id", "school_id", "config_id", "class_id", "section_code", name="uq_academic_section_code"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f("ck_academic_section_status")),
        sa.CheckConstraint("capacity IS NULL OR capacity >= 1", name=op.f("ck_academic_section_capacity")),
        sa.CheckConstraint("effective_from IS NULL OR effective_to IS NULL OR effective_to > effective_from", name=op.f("ck_academic_section_dates")),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(section_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0", name=op.f("ck_academic_section_not_blank")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 5. Seed academic permissions (granted ONLY to TENANT_SUPER_ADMIN; custom roles untouched)
    bind = op.get_bind()
    for code, resource, action, description in NEW_PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :code"), {"code": code}).scalar()
        if perm_id is None:
            bind.execute(
                text(
                    "INSERT INTO permission (code, resource, action, description) "
                    "VALUES (:code, :resource, :action, :description)"
                ),
                {"code": code, "resource": resource, "action": action, "description": description},
            )
            perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :code"), {"code": code}).scalar()
        admin_roles = bind.execute(text("SELECT id, organization_id FROM role WHERE is_system_role = 1")).all()
        for role_id, org_id in admin_roles:
            has_grant = bind.execute(
                text(
                    "SELECT id FROM role_permission "
                    "WHERE organization_id = :org AND role_id = :role AND permission_id = :perm"
                ),
                {"org": org_id, "role": role_id, "perm": perm_id},
            ).scalar()
            if has_grant is None:
                bind.execute(
                    text(
                        "INSERT INTO role_permission "
                        "(organization_id, role_id, permission_id, grant_status, row_version) "
                        "VALUES (:org, :role, :perm, 'ACTIVE', 1)"
                    ),
                    {"org": org_id, "role": role_id, "perm": perm_id},
                )

    # 6. Seed starter boards and templates (CBSE, CISCE, GSEB)
    for board_code, board_name, short_name, board_desc, tmpl_code, tmpl_name, structure in STARTER_BOARDS:
        bind.execute(
            text(
                "INSERT INTO academic_board (board_code, name, short_name, description, is_system, status, row_version) "
                "VALUES (:code, :name, :short_name, :desc, 1, 'ACTIVE', 1)"
            ),
            {"code": board_code, "name": board_name, "short_name": short_name, "desc": board_desc},
        )
        board_id = bind.execute(text("SELECT id FROM academic_board WHERE board_code = :code"), {"code": board_code}).scalar()
        bind.execute(
            text(
                "INSERT INTO academic_template (board_id, template_code, name, description, status, row_version) "
                "VALUES (:board_id, :code, :name, :desc, 'ACTIVE', 1)"
            ),
            {"board_id": board_id, "code": tmpl_code, "name": tmpl_name, "desc": STARTER_DISCLAIMER},
        )
        tmpl_id = bind.execute(text("SELECT id FROM academic_template WHERE template_code = :code"), {"code": tmpl_code}).scalar()
        bind.execute(
            text(
                "INSERT INTO academic_template_version "
                "(template_id, version_number, version_label, structure_json, disclaimer, status, row_version) "
                "VALUES (:tmpl_id, 1, '1.0-starter', :structure_json, :disclaimer, 'ACTIVE', 1)"
            ),
            {
                "tmpl_id": tmpl_id,
                "structure_json": json.dumps(structure),
                "disclaimer": STARTER_DISCLAIMER,
            },
        )


def downgrade() -> None:
    bind = op.get_bind()
    for tbl in (
        "academic_section",
        "academic_class",
        "academic_level",
        "academic_stream",
        "academic_department",
        "academic_calendar_entry",
        "academic_term",
        "academic_year",
        "school_academic_config",
    ):
        if bind.execute(text(f"SELECT id FROM {tbl} LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade 0028 while {tbl} records exist.")

    for code, _, _, _ in NEW_PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :code"), {"code": code}).scalar()
        if perm_id is not None:
            custom_grant = bind.execute(
                text(
                    "SELECT rp.id FROM role_permission rp "
                    "JOIN role r ON r.id = rp.role_id "
                    "WHERE rp.permission_id = :perm AND r.is_system_role = 0 LIMIT 1"
                ),
                {"perm": perm_id},
            ).scalar()
            if custom_grant is not None:
                raise RuntimeError(f"Cannot downgrade 0028 while custom roles hold {code}.")
            bind.execute(text("DELETE FROM role_permission WHERE permission_id = :perm"), {"perm": perm_id})
            bind.execute(text("DELETE FROM permission WHERE id = :perm"), {"perm": perm_id})

    op.drop_table("academic_section")
    op.drop_table("academic_class")
    op.drop_table("academic_level")
    op.drop_table("academic_stream")
    op.drop_table("academic_department")
    op.drop_index("ix_academic_calendar_entry_year", table_name="academic_calendar_entry")
    op.drop_table("academic_calendar_entry")
    op.drop_table("academic_term")
    op.drop_index("ix_academic_year_school_dates", table_name="academic_year")
    op.drop_table("academic_year")
    op.drop_index("ix_school_academic_config_effective", table_name="school_academic_config")
    op.drop_table("school_academic_config")
    op.drop_table("academic_template_version")
    op.drop_table("academic_template")
    op.drop_table("academic_board")
