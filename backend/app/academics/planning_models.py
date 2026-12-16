"""SQLAlchemy models for SCH-035 (Academic Campus/Facility Associations) & SCH-026 (Capacity Planning)."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import INTEGER, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked

ASSOCIATION_TARGET_KINDS = frozenset({"CONFIG", "LEVEL", "CLASS", "STREAM", "SECTION"})
CAPACITY_SCOPE_LEVELS = frozenset({"SCHOOL", "CLASS", "STREAM", "SECTION"})
CAPACITY_PLAN_STATUSES = frozenset(
    {"DRAFT", "PENDING_APPROVAL", "APPROVED", "REJECTED", "SUPERSEDED", "RETIRED"}
)


class AcademicCampusAssociation(Tracked, Base):
    """Effective-dated association between an academic structure node and a Campus (SCH-035)."""

    __tablename__ = "academic_campus_association"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            [
                "school_academic_config.organization_id",
                "school_academic_config.school_id",
                "school_academic_config.id",
            ],
            name="fk_acad_campus_assoc_config",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "level_id"],
            [
                "academic_level.organization_id",
                "academic_level.school_id",
                "academic_level.config_id",
                "academic_level.id",
            ],
            name="fk_acad_campus_assoc_level",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            [
                "academic_class.organization_id",
                "academic_class.school_id",
                "academic_class.config_id",
                "academic_class.id",
            ],
            name="fk_acad_campus_assoc_class",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            [
                "academic_stream.organization_id",
                "academic_stream.school_id",
                "academic_stream.config_id",
                "academic_stream.id",
            ],
            name="fk_acad_campus_assoc_stream",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "section_id"],
            [
                "academic_section.organization_id",
                "academic_section.school_id",
                "academic_section.config_id",
                "academic_section.id",
            ],
            name="fk_acad_campus_assoc_section",
        ),
        ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_acad_campus_assoc_campus",
        ),
        CheckConstraint(
            "target_kind IN ('CONFIG', 'LEVEL', 'CLASS', 'STREAM', 'SECTION')",
            name="target_kind",
        ),
        CheckConstraint(
            "(target_kind = 'CONFIG' AND level_id IS NULL AND class_id IS NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (target_kind = 'LEVEL' AND level_id IS NOT NULL AND class_id IS NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (target_kind = 'CLASS' AND level_id IS NULL AND class_id IS NOT NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (target_kind = 'STREAM' AND level_id IS NULL AND class_id IS NULL AND stream_id IS NOT NULL AND section_id IS NULL)"
            " OR (target_kind = 'SECTION' AND level_id IS NULL AND class_id IS NULL AND stream_id IS NULL AND section_id IS NOT NULL)",
            name="target_shape",
        ),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint("CHAR_LENGTH(TRIM(campus_name_snapshot)) > 0", name="snapshot_not_blank"),
        Index(
            "ix_acad_campus_assoc_lookup",
            "organization_id",
            "school_id",
            "config_id",
            "target_kind",
            "target_ref_id",
            "status",
        ),
        Index("ix_acad_campus_assoc_campus", "organization_id", "campus_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    target_kind: Mapped[str] = mapped_column(String(24))
    level_id: Mapped[int | None] = mapped_column(ID)
    class_id: Mapped[int | None] = mapped_column(ID)
    stream_id: Mapped[int | None] = mapped_column(ID)
    section_id: Mapped[int | None] = mapped_column(ID)
    target_ref_id: Mapped[int | None] = mapped_column(
        ID,
        Computed("COALESCE(section_id, stream_id, class_id, level_id, 0)", persisted=True),
        nullable=True,
    )
    campus_id: Mapped[int] = mapped_column(ID)
    campus_code_snapshot: Mapped[str | None] = mapped_column(String(40))
    campus_name_snapshot: Mapped[str] = mapped_column(String(180))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")


class AcademicFacilityAssociation(Tracked, Base):
    """Effective-dated association between an academic structure node and a physical CampusFacility (SCH-035)."""

    __tablename__ = "academic_facility_association"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            [
                "school_academic_config.organization_id",
                "school_academic_config.school_id",
                "school_academic_config.id",
            ],
            name="fk_acad_fac_assoc_config",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "level_id"],
            [
                "academic_level.organization_id",
                "academic_level.school_id",
                "academic_level.config_id",
                "academic_level.id",
            ],
            name="fk_acad_fac_assoc_level",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            [
                "academic_class.organization_id",
                "academic_class.school_id",
                "academic_class.config_id",
                "academic_class.id",
            ],
            name="fk_acad_fac_assoc_class",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            [
                "academic_stream.organization_id",
                "academic_stream.school_id",
                "academic_stream.config_id",
                "academic_stream.id",
            ],
            name="fk_acad_fac_assoc_stream",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "section_id"],
            [
                "academic_section.organization_id",
                "academic_section.school_id",
                "academic_section.config_id",
                "academic_section.id",
            ],
            name="fk_acad_fac_assoc_section",
        ),
        ForeignKeyConstraint(
            ["organization_id", "campus_id", "facility_id"],
            ["campus_facility.organization_id", "campus_facility.campus_id", "campus_facility.id"],
            name="fk_acad_fac_assoc_facility",
        ),
        CheckConstraint(
            "target_kind IN ('CONFIG', 'LEVEL', 'CLASS', 'STREAM', 'SECTION')",
            name="target_kind",
        ),
        CheckConstraint(
            "(target_kind = 'CONFIG' AND level_id IS NULL AND class_id IS NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (target_kind = 'LEVEL' AND level_id IS NOT NULL AND class_id IS NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (target_kind = 'CLASS' AND level_id IS NULL AND class_id IS NOT NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (target_kind = 'STREAM' AND level_id IS NULL AND class_id IS NULL AND stream_id IS NOT NULL AND section_id IS NULL)"
            " OR (target_kind = 'SECTION' AND level_id IS NULL AND class_id IS NULL AND stream_id IS NULL AND section_id IS NOT NULL)",
            name="target_shape",
        ),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(facility_code_snapshot)) > 0"
            " AND CHAR_LENGTH(TRIM(facility_name_snapshot)) > 0"
            " AND CHAR_LENGTH(TRIM(facility_type_snapshot)) > 0",
            name="snapshot_not_blank",
        ),
        Index(
            "ix_acad_fac_assoc_lookup",
            "organization_id",
            "school_id",
            "config_id",
            "target_kind",
            "target_ref_id",
            "status",
        ),
        Index("ix_acad_fac_assoc_facility", "organization_id", "campus_id", "facility_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    target_kind: Mapped[str] = mapped_column(String(24))
    level_id: Mapped[int | None] = mapped_column(ID)
    class_id: Mapped[int | None] = mapped_column(ID)
    stream_id: Mapped[int | None] = mapped_column(ID)
    section_id: Mapped[int | None] = mapped_column(ID)
    target_ref_id: Mapped[int | None] = mapped_column(
        ID,
        Computed("COALESCE(section_id, stream_id, class_id, level_id, 0)", persisted=True),
        nullable=True,
    )
    campus_id: Mapped[int] = mapped_column(ID)
    facility_id: Mapped[int] = mapped_column(ID)
    facility_code_snapshot: Mapped[str] = mapped_column(String(40))
    facility_name_snapshot: Mapped[str] = mapped_column(String(160))
    facility_type_snapshot: Mapped[str] = mapped_column(String(40))
    facility_capacity_snapshot: Mapped[int | None] = mapped_column(Integer)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")


class AcademicCapacityPlan(Tracked, Base):
    """Academic-year-specific seat planning and approved capacity record (SCH-026)."""

    __tablename__ = "academic_capacity_plan"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_acad_cap_plan_year",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            [
                "school_academic_config.organization_id",
                "school_academic_config.school_id",
                "school_academic_config.id",
            ],
            name="fk_acad_cap_plan_config",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            [
                "academic_class.organization_id",
                "academic_class.school_id",
                "academic_class.config_id",
                "academic_class.id",
            ],
            name="fk_acad_cap_plan_class",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            [
                "academic_stream.organization_id",
                "academic_stream.school_id",
                "academic_stream.config_id",
                "academic_stream.id",
            ],
            name="fk_acad_cap_plan_stream",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "section_id"],
            [
                "academic_section.organization_id",
                "academic_section.school_id",
                "academic_section.config_id",
                "academic_section.id",
            ],
            name="fk_acad_cap_plan_section",
        ),
        ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_acad_cap_plan_campus",
        ),
        ForeignKeyConstraint(
            ["organization_id", "approval_request_id"],
            ["approval_request.organization_id", "approval_request.id"],
            name="fk_acad_cap_plan_approval",
        ),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "academic_year_id",
            "config_id",
            "scope_level",
            "scope_ref_id",
            "campus_ref_id",
            "approved_slot_marker",
            name="uq_academic_capacity_plan_approved",
        ),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "academic_year_id",
            "config_id",
            "scope_level",
            "scope_ref_id",
            "campus_ref_id",
            "pending_slot_marker",
            name="uq_academic_capacity_plan_pending",
        ),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "academic_year_id",
            "config_id",
            "id",
            name="uq_acad_cap_plan_scope_id",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id", "config_id", "supersedes_plan_id"],
            [
                "academic_capacity_plan.organization_id",
                "academic_capacity_plan.school_id",
                "academic_capacity_plan.academic_year_id",
                "academic_capacity_plan.config_id",
                "academic_capacity_plan.id",
            ],
            name="fk_acad_cap_plan_supersedes",
        ),
        CheckConstraint(
            "scope_level IN ('SCHOOL', 'CLASS', 'STREAM', 'SECTION')",
            name="scope_level",
        ),
        CheckConstraint(
            "(scope_level = 'SCHOOL' AND class_id IS NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (scope_level = 'CLASS' AND class_id IS NOT NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (scope_level = 'STREAM' AND class_id IS NULL AND stream_id IS NOT NULL AND section_id IS NULL)"
            " OR (scope_level = 'SECTION' AND class_id IS NULL AND stream_id IS NULL AND section_id IS NOT NULL)",
            name="scope_shape",
        ),
        CheckConstraint("planned_capacity >= 0", name="planned_nonneg"),
        CheckConstraint("approved_capacity IS NULL OR approved_capacity >= 0", name="approved_nonneg"),
        CheckConstraint("revision_number >= 1", name="revision_pos"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        CheckConstraint(
            "status IN ('DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'REJECTED', 'SUPERSEDED', 'RETIRED')",
            name="status",
        ),
        CheckConstraint(
            "(status IN ('DRAFT', 'PENDING_APPROVAL', 'REJECTED') AND approved_capacity IS NULL)"
            " OR (status = 'APPROVED' AND approved_capacity IS NOT NULL)"
            " OR (status IN ('SUPERSEDED', 'RETIRED'))",
            name="approved_value_state",
        ),
        Index(
            "ix_acad_cap_plan_lookup",
            "organization_id",
            "school_id",
            "academic_year_id",
            "scope_level",
            "status",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    academic_year_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    scope_level: Mapped[str] = mapped_column(String(24))
    class_id: Mapped[int | None] = mapped_column(ID)
    stream_id: Mapped[int | None] = mapped_column(ID)
    section_id: Mapped[int | None] = mapped_column(ID)
    campus_id: Mapped[int | None] = mapped_column(ID)
    scope_ref_id: Mapped[int | None] = mapped_column(
        ID,
        Computed("COALESCE(section_id, stream_id, class_id, 0)", persisted=True),
        nullable=True,
    )
    campus_ref_id: Mapped[int | None] = mapped_column(
        ID,
        Computed("COALESCE(campus_id, 0)", persisted=True),
        nullable=True,
    )
    approved_slot_marker: Mapped[int | None] = mapped_column(
        INTEGER(unsigned=True),
        Computed("IF(status = 'APPROVED', TO_DAYS(effective_from), NULL)", persisted=True),
        nullable=True,
    )
    pending_slot_marker: Mapped[int | None] = mapped_column(
        TINYINT,
        Computed("IF(status IN ('DRAFT', 'PENDING_APPROVAL'), 1, NULL)", persisted=True),
        nullable=True,
    )
    revision_number: Mapped[int] = mapped_column(Integer, default=1)
    supersedes_plan_id: Mapped[int | None] = mapped_column(ID)
    planned_capacity: Mapped[int] = mapped_column(Integer)
    approved_capacity: Mapped[int | None] = mapped_column(Integer)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    remarks: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(STATUS, default="DRAFT")
    approval_request_id: Mapped[int | None] = mapped_column(ID)
    created_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    approved_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    approved_at: Mapped[datetime | None] = mapped_column(INSTANT)
