"""Extended academic models for SCH-023 (Mediums), SCH-024 (Subjects/Curriculum), and SCH-027 (Working Patterns/Shifts)."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Computed,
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
from app.db.columns import ID, STATUS, TABLE_OPTIONS, Tracked

MEDIUM_TARGET_KINDS = frozenset({"CONFIG", "CLASS", "STREAM", "SECTION"})
SUBJECT_CATEGORIES = frozenset(
    {"CORE", "LANGUAGE", "ELECTIVE", "CO_CURRICULAR", "VOCATIONAL", "SKILL", "OTHER"}
)
OFFERING_TYPES = frozenset({"MANDATORY", "ELECTIVE"})
GROUP_KINDS = frozenset({"MANDATORY_SET", "ELECTIVE_GROUP"})
WORKING_PATTERN_TYPES = frozenset({"WEEKLY", "ALTERNATING_WEEKS", "WEEK_OF_MONTH"})
VALID_WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")


class TeachingMedium(Tracked, Base):
    """School-owned teaching-language / medium-of-instruction master (SCH-023)."""

    __tablename__ = "teaching_medium"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_teaching_medium_school",
        ),
        UniqueConstraint("organization_id", "school_id", "id", name="uq_teaching_medium_scope"),
        UniqueConstraint("organization_id", "school_id", "medium_code", name="uq_teaching_medium_code"),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE', 'RETIRED')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(medium_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    medium_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(String(500))
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")


class AcademicMediumAssignment(Tracked, Base):
    """Configuration-version-specific medium-of-instruction association (SCH-023)."""

    __tablename__ = "academic_medium_assignment"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_acad_med_assign_cfg",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "medium_id"],
            ["teaching_medium.organization_id", "teaching_medium.school_id", "teaching_medium.id"],
            name="fk_acad_med_assign_medium",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            ["academic_class.organization_id", "academic_class.school_id", "academic_class.config_id", "academic_class.id"],
            name="fk_acad_med_assign_class",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            ["academic_stream.organization_id", "academic_stream.school_id", "academic_stream.config_id", "academic_stream.id"],
            name="fk_acad_med_assign_stream",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "section_id"],
            ["academic_section.organization_id", "academic_section.school_id", "academic_section.config_id", "academic_section.id"],
            name="fk_acad_med_assign_section",
        ),
        CheckConstraint("target_kind IN ('CONFIG', 'CLASS', 'STREAM', 'SECTION')", name="target_kind"),
        CheckConstraint(
            "(target_kind = 'CONFIG' AND class_id IS NULL AND stream_id IS NULL AND section_id IS NULL) "
            "OR (target_kind = 'CLASS' AND class_id IS NOT NULL AND stream_id IS NULL AND section_id IS NULL) "
            "OR (target_kind = 'STREAM' AND stream_id IS NOT NULL AND class_id IS NULL AND section_id IS NULL) "
            "OR (target_kind = 'SECTION' AND section_id IS NOT NULL AND class_id IS NULL AND stream_id IS NULL)",
            name="target_refs",
        ),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "config_id",
            "target_kind",
            "target_ref_id",
            "medium_id",
            name="uq_acad_med_assign_uniq",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    medium_id: Mapped[int] = mapped_column(ID)
    medium_code_snapshot: Mapped[str] = mapped_column(String(40))
    medium_name_snapshot: Mapped[str] = mapped_column(String(160))
    target_kind: Mapped[str] = mapped_column(STATUS)
    class_id: Mapped[int | None] = mapped_column(ID)
    stream_id: Mapped[int | None] = mapped_column(ID)
    section_id: Mapped[int | None] = mapped_column(ID)
    target_ref_id: Mapped[int | None] = mapped_column(
        ID,
        Computed(
            "CASE target_kind "
            "WHEN 'CONFIG' THEN 0 "
            "WHEN 'CLASS' THEN class_id "
            "WHEN 'STREAM' THEN stream_id "
            "ELSE section_id END",
            persisted=True,
        ),
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")


class AcademicSubject(Tracked, Base):
    """School-owned stable subject master (SCH-024)."""

    __tablename__ = "academic_subject"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_acad_subject_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "department_id"],
            ["academic_department.organization_id", "academic_department.school_id", "academic_department.id"],
            name="fk_acad_subject_dept",
        ),
        UniqueConstraint("organization_id", "school_id", "id", name="uq_acad_subject_scope"),
        UniqueConstraint("organization_id", "school_id", "subject_code", name="uq_acad_subject_code"),
        CheckConstraint(
            "category IN ('CORE', 'LANGUAGE', 'ELECTIVE', 'CO_CURRICULAR', 'VOCATIONAL', 'SKILL', 'OTHER')",
            name="category",
        ),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE', 'RETIRED')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(subject_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    subject_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(STATUS, default="CORE")
    description: Mapped[str | None] = mapped_column(String(500))
    department_id: Mapped[int | None] = mapped_column(ID)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")


class CurriculumOffering(Tracked, Base):
    """Versioned subject offering within a SchoolAcademicConfig (SCH-024)."""

    __tablename__ = "curriculum_offering"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_curr_offering_cfg",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "subject_id"],
            ["academic_subject.organization_id", "academic_subject.school_id", "academic_subject.id"],
            name="fk_curr_offering_subject",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "level_id"],
            ["academic_level.organization_id", "academic_level.school_id", "academic_level.config_id", "academic_level.id"],
            name="fk_curr_offering_level",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            ["academic_class.organization_id", "academic_class.school_id", "academic_class.config_id", "academic_class.id"],
            name="fk_curr_offering_class",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            ["academic_stream.organization_id", "academic_stream.school_id", "academic_stream.config_id", "academic_stream.id"],
            name="fk_curr_offering_stream",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "section_id"],
            ["academic_section.organization_id", "academic_section.school_id", "academic_section.config_id", "academic_section.id"],
            name="fk_curr_offering_section",
        ),
        UniqueConstraint("organization_id", "school_id", "config_id", "id", name="uq_curr_offering_scope"),
        # Lets student subject enrollments prove the subject they record is the offering's subject.
        UniqueConstraint(
            "organization_id", "school_id", "config_id", "id", "subject_id", name="uq_curr_offering_scope_subject"
        ),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "config_id",
            "subject_id",
            "scope_target_key",
            name="uq_curr_offering_uniq",
        ),
        CheckConstraint("offering_type IN ('MANDATORY', 'ELECTIVE')", name="offering_type"),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(subject_code_snapshot)) > 0 AND CHAR_LENGTH(TRIM(subject_name_snapshot)) > 0",
            name="snapshot_not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    subject_id: Mapped[int] = mapped_column(ID)
    subject_code_snapshot: Mapped[str] = mapped_column(String(40))
    subject_name_snapshot: Mapped[str] = mapped_column(String(160))
    level_id: Mapped[int | None] = mapped_column(ID)
    class_id: Mapped[int | None] = mapped_column(ID)
    stream_id: Mapped[int | None] = mapped_column(ID)
    section_id: Mapped[int | None] = mapped_column(ID)
    scope_target_key: Mapped[str | None] = mapped_column(
        String(80),
        Computed(
            "CONCAT_WS(':', COALESCE(level_id, 0), COALESCE(class_id, 0), COALESCE(stream_id, 0), COALESCE(section_id, 0))",
            persisted=True,
        ),
    )
    offering_type: Mapped[str] = mapped_column(STATUS, default="MANDATORY")
    display_order: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")


class SubjectGroup(Tracked, Base):
    """Configurable mandatory/elective subject group & selection rules (SCH-024)."""

    __tablename__ = "subject_group"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_subject_group_cfg",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            ["academic_class.organization_id", "academic_class.school_id", "academic_class.config_id", "academic_class.id"],
            name="fk_subject_group_class",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            ["academic_stream.organization_id", "academic_stream.school_id", "academic_stream.config_id", "academic_stream.id"],
            name="fk_subject_group_stream",
        ),
        UniqueConstraint("organization_id", "school_id", "config_id", "id", name="uq_subject_group_scope"),
        UniqueConstraint("organization_id", "school_id", "config_id", "group_code", name="uq_subject_group_code"),
        CheckConstraint("group_kind IN ('MANDATORY_SET', 'ELECTIVE_GROUP')", name="group_kind"),
        CheckConstraint("max_select >= min_select AND max_select >= 1", name="select_bounds"),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(group_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    group_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    group_kind: Mapped[str] = mapped_column(STATUS, default="ELECTIVE_GROUP")
    class_id: Mapped[int | None] = mapped_column(ID)
    stream_id: Mapped[int | None] = mapped_column(ID)
    min_select: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    max_select: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    display_order: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")


class SubjectGroupItem(Tracked, Base):
    """Membership linking a CurriculumOffering into a SubjectGroup (SCH-024)."""

    __tablename__ = "subject_group_item"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "group_id"],
            ["subject_group.organization_id", "subject_group.school_id", "subject_group.config_id", "subject_group.id"],
            name="fk_subject_group_item_grp",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "offering_id"],
            ["curriculum_offering.organization_id", "curriculum_offering.school_id", "curriculum_offering.config_id", "curriculum_offering.id"],
            name="fk_subject_group_item_off",
        ),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "config_id",
            "group_id",
            "offering_id",
            name="uq_subject_group_item_uniq",
        ),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    group_id: Mapped[int] = mapped_column(ID)
    offering_id: Mapped[int] = mapped_column(ID)
    display_order: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")


class SchoolWorkingPattern(Tracked, Base):
    """Effective-dated, deterministic recurring operational working pattern (SCH-027)."""

    __tablename__ = "school_working_pattern"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_working_pattern_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_working_pattern_campus",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_working_pattern_year",
        ),
        UniqueConstraint("organization_id", "school_id", "pattern_code", "revision_number", name="uq_working_pattern_code"),
        CheckConstraint("pattern_type IN ('WEEKLY', 'ALTERNATING_WEEKS', 'WEEK_OF_MONTH')", name="pattern_type"),
        CheckConstraint(
            "is_historical = 0 OR (effective_to IS NOT NULL AND historical_reason IS NOT NULL"
            " AND CHAR_LENGTH(TRIM(historical_reason)) > 0 AND status <> 'ACTIVE')",
            name="historical",
        ),
        CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED', 'CANCELLED')", name="status"),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(pattern_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        Index(
            "ix_working_pattern_lookup",
            "organization_id",
            "school_id",
            "status",
            "effective_from",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    campus_id: Mapped[int | None] = mapped_column(ID)
    academic_year_id: Mapped[int | None] = mapped_column(ID)
    pattern_code: Mapped[str] = mapped_column(String(40))
    revision_number: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1, server_default=text("1"))
    name: Mapped[str] = mapped_column(String(160))
    pattern_type: Mapped[str] = mapped_column(STATUS, default="WEEKLY")
    weekdays_json: Mapped[list[str]] = mapped_column(JSON)
    anchor_date: Mapped[date | None] = mapped_column(Date)
    alternate_weekdays_json: Mapped[list[str] | None] = mapped_column(JSON)
    week_of_month_rules_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="DRAFT")
    # 0036: a record of past configuration made at onboarding (always ended, never ACTIVE).
    is_historical: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    historical_reason: Mapped[str | None] = mapped_column(String(500))


class SchoolShift(Tracked, Base):
    """Configurable School operational shift (SCH-027)."""

    __tablename__ = "school_shift"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_school_shift_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_school_shift_campus",
        ),
        UniqueConstraint("organization_id", "school_id", "shift_code", "revision_number", name="uq_school_shift_code"),
        CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED', 'CANCELLED')", name="status"),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        CheckConstraint("end_time_local > start_time_local", name="times"),
        CheckConstraint(
            "is_historical = 0 OR (effective_to IS NOT NULL AND historical_reason IS NOT NULL"
            " AND CHAR_LENGTH(TRIM(historical_reason)) > 0 AND status <> 'ACTIVE')",
            name="historical",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(shift_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        Index(
            "ix_school_shift_lookup",
            "organization_id",
            "school_id",
            "status",
            "effective_from",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    campus_id: Mapped[int | None] = mapped_column(ID)
    shift_code: Mapped[str] = mapped_column(String(40))
    revision_number: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1, server_default=text("1"))
    name: Mapped[str] = mapped_column(String(160))
    start_time_local: Mapped[str] = mapped_column(String(5))
    end_time_local: Mapped[str] = mapped_column(String(5))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="DRAFT")
    # 0036: a record of past configuration made at onboarding (always ended, never ACTIVE).
    is_historical: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    historical_reason: Mapped[str | None] = mapped_column(String(500))
