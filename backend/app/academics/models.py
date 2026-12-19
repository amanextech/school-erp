"""SQLAlchemy models for the configurable academic foundation."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Computed,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import INTEGER
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked

ACTIVE = "ACTIVE"
INACTIVE = "INACTIVE"
DRAFT = "DRAFT"
ARCHIVED = "ARCHIVED"
CLOSED = "CLOSED"
CANCELLED = "CANCELLED"

CONFIG_STATUSES = frozenset({DRAFT, ACTIVE, ARCHIVED})
ACADEMIC_YEAR_STATUSES = frozenset({DRAFT, ACTIVE, CLOSED, ARCHIVED})
UNIT_STATUSES = frozenset({ACTIVE, INACTIVE})
CALENDAR_ENTRY_STATUSES = frozenset({ACTIVE, CANCELLED})
CALENDAR_ENTRY_TYPES = frozenset(
    {"HOLIDAY", "VACATION", "ACADEMIC_EVENT", "TERM_BOUNDARY", "WORKING_DAY_EXCEPTION", "OTHER"}
)


class AcademicBoard(Tracked, Base):
    """Product-seeded educational board catalogue (extensible; read-only to app/authority)."""

    __tablename__ = "academic_board"
    __table_args__ = (
        UniqueConstraint("board_code", name="uq_academic_board_code"),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(board_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0"
            " AND CHAR_LENGTH(TRIM(short_name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    board_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    short_name: Mapped[str] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(String(500))
    is_system: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)


TEMPLATE_VERSION_STATUSES = frozenset({"DRAFT", "ACTIVE", "INACTIVE"})
TEMPLATE_ORIGINS = frozenset(
    {"PRODUCT_SEED", "BLANK", "PRODUCT_COPY", "VERSION_COPY", "SCHOOL_SNAPSHOT"}
)


class AcademicTemplate(Tracked, Base):
    """Academic template: product-seeded (``organization_id`` NULL, read-only) or Trust-owned (TRUST-018)."""

    __tablename__ = "academic_template"
    __table_args__ = (
        UniqueConstraint("scope_key", "template_code", name="uq_academic_template_scope_code"),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(template_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        CheckConstraint("organization_id IS NOT NULL OR board_id IS NOT NULL", name="product_board"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int | None] = mapped_column(ID, ForeignKey("organization.id"))
    scope_key: Mapped[int | None] = mapped_column(ID, Computed("COALESCE(organization_id, 0)", persisted=True))
    board_id: Mapped[int | None] = mapped_column(ID, ForeignKey("academic_board.id"))
    template_code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    retired_at: Mapped[datetime | None] = mapped_column(INSTANT)


class AcademicTemplateVersion(Tracked, Base):
    """Versioned payload. Product versions and published Trust versions are immutable (DB trigger)."""

    __tablename__ = "academic_template_version"
    __table_args__ = (
        UniqueConstraint("template_id", "version_number", name="uq_academic_template_version_num"),
        UniqueConstraint("template_id", "draft_slot", name="uq_academic_template_version_draft"),
        CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint("version_number >= 1", name="version_positive"),
        CheckConstraint(
            "origin_kind IN ('PRODUCT_SEED', 'BLANK', 'PRODUCT_COPY', 'VERSION_COPY', 'SCHOOL_SNAPSHOT')",
            name="origin_kind",
        ),
        CheckConstraint("status <> 'DRAFT' OR published_at IS NULL", name="draft_unpublished"),
        TABLE_OPTIONS,
    )

    template_id: Mapped[int] = mapped_column(ID, ForeignKey("academic_template.id"))
    version_number: Mapped[int] = mapped_column(INTEGER(unsigned=True))
    version_label: Mapped[str] = mapped_column(String(40))
    structure_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    disclaimer: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)
    draft_slot: Mapped[int | None] = mapped_column(
        INTEGER(unsigned=True), Computed("CASE WHEN status = 'DRAFT' THEN 1 END", persisted=True)
    )
    origin_kind: Mapped[str] = mapped_column(String(24), default="PRODUCT_SEED", server_default="PRODUCT_SEED")
    origin_version_id: Mapped[int | None] = mapped_column(ID, ForeignKey("academic_template_version.id", name="fk_acad_tmpl_version_origin"))
    change_note: Mapped[str | None] = mapped_column(String(500))
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    published_at: Mapped[datetime | None] = mapped_column(INSTANT)
    published_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class SchoolAcademicConfig(Tracked, Base):
    """Versioned, effective-dated academic structure owned by a single School."""

    __tablename__ = "school_academic_config"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_school_academic_config_school",
        ),
        UniqueConstraint("organization_id", "school_id", "id", name="uq_school_academic_config_scope"),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "config_code",
            "version_number",
            name="uq_school_academic_config_code_ver",
        ),
        CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'ARCHIVED')", name="status"),
        CheckConstraint("version_number >= 1", name="version_positive"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to > effective_from",
            name="dates",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(config_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        Index(
            "ix_school_academic_config_effective",
            "organization_id",
            "school_id",
            "status",
            "effective_from",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    config_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    version_number: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    source_board_id: Mapped[int | None] = mapped_column(ID, ForeignKey("academic_board.id"))
    source_template_version_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("academic_template_version.id")
    )
    status: Mapped[str] = mapped_column(STATUS, default=DRAFT)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    activated_at: Mapped[datetime | None] = mapped_column(INSTANT)
    archived_at: Mapped[datetime | None] = mapped_column(INSTANT)
    is_locked_for_history: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("0")
    )
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class AcademicYear(Tracked, Base):
    """School-specific academic year with lifecycle and calendar configuration."""

    __tablename__ = "academic_year"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_academic_year_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_config_id"],
            [
                "school_academic_config.organization_id",
                "school_academic_config.school_id",
                "school_academic_config.id",
            ],
            name="fk_academic_year_config",
        ),
        UniqueConstraint("organization_id", "school_id", "id", name="uq_academic_year_scope"),
        UniqueConstraint("organization_id", "school_id", "year_code", name="uq_academic_year_code"),
        # Lets dependants (STU-006 enrollments) prove the year's configuration.
        UniqueConstraint(
            "organization_id", "school_id", "id", "academic_config_id", name="uq_academic_year_scope_config"
        ),
        CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'CLOSED', 'ARCHIVED')", name="status"),
        CheckConstraint("ends_on >= starts_on", name="dates"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(year_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        Index("ix_academic_year_school_dates", "organization_id", "school_id", "starts_on"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    academic_config_id: Mapped[int | None] = mapped_column(ID)
    year_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default=DRAFT)
    calendar_timezone: Mapped[str | None] = mapped_column(String(64))
    calendar_settings_json: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    activated_at: Mapped[datetime | None] = mapped_column(INSTANT)
    closed_at: Mapped[datetime | None] = mapped_column(INSTANT)


class AcademicTerm(Tracked, Base):
    """Configurable term within a School's academic year."""

    __tablename__ = "academic_term"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_academic_term_year",
        ),
        UniqueConstraint(
            "organization_id", "school_id", "academic_year_id", "id", name="uq_academic_term_scope"
        ),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "academic_year_id",
            "term_code",
            name="uq_academic_term_code",
        ),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint("ends_on >= starts_on", name="dates"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(term_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    academic_year_id: Mapped[int] = mapped_column(ID)
    term_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    display_order: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)


class AcademicCalendarEntry(Tracked, Base):
    """Calendar event/holiday associated with an academic year and optional term."""

    __tablename__ = "academic_calendar_entry"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_academic_calendar_entry_year",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id", "academic_term_id"],
            [
                "academic_term.organization_id",
                "academic_term.school_id",
                "academic_term.academic_year_id",
                "academic_term.id",
            ],
            name="fk_academic_calendar_entry_term",
        ),
        CheckConstraint("status IN ('ACTIVE', 'CANCELLED')", name="status"),
        CheckConstraint(
            "entry_type IN ('HOLIDAY', 'VACATION', 'ACADEMIC_EVENT', 'TERM_BOUNDARY', 'WORKING_DAY_EXCEPTION', 'OTHER')",
            name="entry_type",
        ),
        CheckConstraint("ends_on >= starts_on", name="dates"),
        CheckConstraint("CHAR_LENGTH(TRIM(title)) > 0", name="not_blank"),
        Index(
            "ix_academic_calendar_entry_year",
            "organization_id",
            "school_id",
            "academic_year_id",
            "starts_on",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    academic_year_id: Mapped[int] = mapped_column(ID)
    academic_term_id: Mapped[int | None] = mapped_column(ID)
    entry_code: Mapped[str | None] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(160))
    entry_type: Mapped[str] = mapped_column(STATUS, default="ACADEMIC_EVENT")
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    description: Mapped[str | None] = mapped_column(String(500))
    is_working_day: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)


class AcademicDepartment(Tracked, Base):
    """School-specific academic department, independent of class hierarchy."""

    __tablename__ = "academic_department"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_academic_department_school",
        ),
        UniqueConstraint("organization_id", "school_id", "id", name="uq_academic_department_scope"),
        UniqueConstraint(
            "organization_id", "school_id", "department_code", name="uq_academic_department_code"
        ),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(department_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    department_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(String(500))
    display_order: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)


class AcademicStream(Tracked, Base):
    """Configurable optional academic stream within a School academic configuration."""

    __tablename__ = "academic_stream"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            [
                "school_academic_config.organization_id",
                "school_academic_config.school_id",
                "school_academic_config.id",
            ],
            name="fk_academic_stream_config",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "department_id"],
            [
                "academic_department.organization_id",
                "academic_department.school_id",
                "academic_department.id",
            ],
            name="fk_academic_stream_department",
        ),
        UniqueConstraint(
            "organization_id", "school_id", "config_id", "id", name="uq_academic_stream_scope"
        ),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "config_id",
            "stream_code",
            name="uq_academic_stream_code",
        ),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(stream_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    department_id: Mapped[int | None] = mapped_column(ID)
    department_name_snapshot: Mapped[str | None] = mapped_column(String(160))
    stream_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    display_order: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)


class AcademicLevel(Tracked, Base):
    """Configurable academic level (e.g. Primary, Middle) within a config."""

    __tablename__ = "academic_level"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            [
                "school_academic_config.organization_id",
                "school_academic_config.school_id",
                "school_academic_config.id",
            ],
            name="fk_academic_level_config",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "parent_level_id"],
            [
                "academic_level.organization_id",
                "academic_level.school_id",
                "academic_level.config_id",
                "academic_level.id",
            ],
            name="fk_academic_level_parent",
        ),
        UniqueConstraint(
            "organization_id", "school_id", "config_id", "id", name="uq_academic_level_scope"
        ),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "config_id",
            "level_code",
            name="uq_academic_level_code",
        ),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint(
            "effective_from IS NULL OR effective_to IS NULL OR effective_to > effective_from",
            name="dates",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(level_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    parent_level_id: Mapped[int | None] = mapped_column(ID)
    level_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    display_order: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)


class AcademicClass(Tracked, Base):
    """Configurable class or grade unit within a config."""

    __tablename__ = "academic_class"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            [
                "school_academic_config.organization_id",
                "school_academic_config.school_id",
                "school_academic_config.id",
            ],
            name="fk_academic_class_config",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "level_id"],
            [
                "academic_level.organization_id",
                "academic_level.school_id",
                "academic_level.config_id",
                "academic_level.id",
            ],
            name="fk_academic_class_level",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "department_id"],
            [
                "academic_department.organization_id",
                "academic_department.school_id",
                "academic_department.id",
            ],
            name="fk_academic_class_department",
        ),
        UniqueConstraint(
            "organization_id", "school_id", "config_id", "id", name="uq_academic_class_scope"
        ),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "config_id",
            "class_code",
            name="uq_academic_class_code",
        ),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint(
            "effective_from IS NULL OR effective_to IS NULL OR effective_to > effective_from",
            name="dates",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(class_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    level_id: Mapped[int | None] = mapped_column(ID)
    department_id: Mapped[int | None] = mapped_column(ID)
    department_name_snapshot: Mapped[str | None] = mapped_column(String(160))
    class_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    display_order: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    allows_streams: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)


class AcademicSection(Tracked, Base):
    """Configurable section/division under a class, with optional stream."""

    __tablename__ = "academic_section"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            [
                "academic_class.organization_id",
                "academic_class.school_id",
                "academic_class.config_id",
                "academic_class.id",
            ],
            name="fk_academic_section_class",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            [
                "academic_stream.organization_id",
                "academic_stream.school_id",
                "academic_stream.config_id",
                "academic_stream.id",
            ],
            name="fk_academic_section_stream",
        ),
        UniqueConstraint(
            "organization_id", "school_id", "config_id", "id", name="uq_academic_section_scope"
        ),
        # Lets dependants (STU-006 placements) prove the section belongs to the class they name.
        UniqueConstraint(
            "organization_id", "school_id", "config_id", "id", "class_id", name="uq_academic_section_scope_class"
        ),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "config_id",
            "class_id",
            "section_code",
            name="uq_academic_section_code",
        ),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint("capacity IS NULL OR capacity >= 1", name="capacity"),
        CheckConstraint(
            "effective_from IS NULL OR effective_to IS NULL OR effective_to > effective_from",
            name="dates",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(section_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    class_id: Mapped[int] = mapped_column(ID)
    stream_id: Mapped[int | None] = mapped_column(ID)
    section_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    display_order: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    capacity: Mapped[int | None] = mapped_column(INTEGER(unsigned=True))
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)


PROGRESSION_OUTCOMES = frozenset({"PROMOTE", "GRADUATE", "RETAIN", "ALTERNATIVE_PATHWAY"})
PROGRESSION_STATUSES = frozenset({"DRAFT", "ACTIVE", "RETIRED", "CANCELLED"})


class AcademicProgressionRule(Tracked, Base):
    """School-scoped, effective-dated class progression and promotion rule (SCH-013)."""

    __tablename__ = "academic_progression_rule"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            [
                "school_academic_config.organization_id",
                "school_academic_config.school_id",
                "school_academic_config.id",
            ],
            name="fk_progression_config",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "source_class_id"],
            [
                "academic_class.organization_id",
                "academic_class.school_id",
                "academic_class.config_id",
                "academic_class.id",
            ],
            name="fk_progression_source_class",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "target_class_id"],
            [
                "academic_class.organization_id",
                "academic_class.school_id",
                "academic_class.config_id",
                "academic_class.id",
            ],
            name="fk_progression_target_class",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "source_stream_id"],
            [
                "academic_stream.organization_id",
                "academic_stream.school_id",
                "academic_stream.config_id",
                "academic_stream.id",
            ],
            name="fk_progression_source_stream",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "target_stream_id"],
            [
                "academic_stream.organization_id",
                "academic_stream.school_id",
                "academic_stream.config_id",
                "academic_stream.id",
            ],
            name="fk_progression_target_stream",
        ),
        CheckConstraint(
            "outcome_type IN ('PROMOTE', 'GRADUATE', 'RETAIN', 'ALTERNATIVE_PATHWAY')",
            name="outcome",
        ),
        CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED', 'CANCELLED')", name="status"),
        CheckConstraint(
            "(outcome_type = 'GRADUATE' AND target_class_id IS NULL) OR (outcome_type <> 'GRADUATE' AND target_class_id IS NOT NULL)",
            name="target",
        ),
        CheckConstraint(
            "outcome_type <> 'PROMOTE' OR target_class_id <> source_class_id",
            name="promote_diff_class",
        ),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        CheckConstraint("CHAR_LENGTH(TRIM(rule_name)) > 0", name="not_blank"),
        Index(
            "ix_progression_lookup",
            "organization_id",
            "school_id",
            "config_id",
            "source_class_id",
            "status",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    rule_name: Mapped[str] = mapped_column(String(160))
    source_class_id: Mapped[int] = mapped_column(ID)
    source_stream_id: Mapped[int | None] = mapped_column(ID)
    outcome_type: Mapped[str] = mapped_column(String(32))
    target_class_id: Mapped[int | None] = mapped_column(ID)
    target_stream_id: Mapped[int | None] = mapped_column(ID)
    is_default: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    criteria_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="DRAFT")
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
