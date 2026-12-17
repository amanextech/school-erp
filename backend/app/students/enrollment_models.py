"""Academic enrollment and year history (STU-006).

A student is enrolled for one academic year of one school; where the student sits inside that
year (class, optional stream and section, optional campus) is a *placement*. Nothing here
defines an academic structure: years, classes, streams, sections and campuses are the School
Foundation's rows, referenced by composite keys so the database itself keeps them inside the
same organization, school and academic configuration.

* An enrollment belongs to one school record. At most one enrollment per record is ACTIVE at a
  time (database rule). Ending it keeps the row; it is never deleted or rewritten.
* A placement is a dated row. A change closes the current row the day before the new one starts
  and adds the next, so the whole history of class, section and campus stays readable. At most
  one placement per enrollment is CURRENT (database rule).
* Enrolling does not promote, number or transfer anyone; those are later workflows that can use
  these rows as their input.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import (
    CheckConstraint,
    Computed,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, STATUS, TABLE_OPTIONS, Tracked

ENROLLMENT_STATUSES = frozenset({"ACTIVE", "ENDED"})
PLACEMENT_STATUSES = frozenset({"CURRENT", "HISTORICAL"})


class StudentEnrollment(Tracked, Base):
    __tablename__ = "student_enrollment"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "student_school_record_id", "school_id", "student_id"],
            [
                "student_school_record.organization_id",
                "student_school_record.id",
                "student_school_record.school_id",
                "student_school_record.student_id",
            ],
            name="fk_enrollment_record",
        ),
        # The year must belong to the school and to the configuration the enrollment records.
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id", "config_id"],
            [
                "academic_year.organization_id",
                "academic_year.school_id",
                "academic_year.id",
                "academic_year.academic_config_id",
            ],
            name="fk_enrollment_year",
        ),
        UniqueConstraint("organization_id", "id", name="uq_enrollment_org_id"),
        UniqueConstraint(
            "organization_id", "id", "school_id", "student_id", "config_id", name="uq_enrollment_scope"
        ),
        # One ACTIVE enrollment per school record.
        UniqueConstraint(
            "organization_id", "student_school_record_id", "live_marker", name="uq_enrollment_live"
        ),
        # A reference, when given, names one enrollment of a school and year.
        UniqueConstraint(
            "organization_id", "school_id", "academic_year_id", "enrollment_reference",
            name="uq_enrollment_reference",
        ),
        CheckConstraint("status IN ('ACTIVE', 'ENDED')", name="status"),
        CheckConstraint("(status = 'ENDED') = (ended_on IS NOT NULL)", name="ended"),
        CheckConstraint("ended_on IS NULL OR ended_on >= started_on", name="dates"),
        CheckConstraint("(status = 'ENDED') = (end_reason IS NOT NULL)", name="end_reason"),
        CheckConstraint(
            "enrollment_reference IS NULL OR CHAR_LENGTH(TRIM(enrollment_reference)) > 0",
            name="reference_not_blank",
        ),
        Index("ix_enrollment_student", "organization_id", "school_id", "student_id"),
        Index("ix_enrollment_year", "organization_id", "school_id", "academic_year_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    student_school_record_id: Mapped[int] = mapped_column(ID)
    academic_year_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    started_on: Mapped[date] = mapped_column(Date)
    ended_on: Mapped[date | None] = mapped_column(Date)
    end_reason: Mapped[str | None] = mapped_column(String(240))
    enrollment_reference: Mapped[str | None] = mapped_column(String(60))
    remarks: Mapped[str | None] = mapped_column(String(240))
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    ended_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True)
    )


class StudentEnrollmentPlacement(Tracked, Base):
    __tablename__ = "student_enrollment_placement"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "enrollment_id", "school_id", "student_id", "config_id"],
            [
                "student_enrollment.organization_id",
                "student_enrollment.id",
                "student_enrollment.school_id",
                "student_enrollment.student_id",
                "student_enrollment.config_id",
            ],
            name="fk_placement_enrollment",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            [
                "academic_class.organization_id",
                "academic_class.school_id",
                "academic_class.config_id",
                "academic_class.id",
            ],
            name="fk_placement_class",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            [
                "academic_stream.organization_id",
                "academic_stream.school_id",
                "academic_stream.config_id",
                "academic_stream.id",
            ],
            name="fk_placement_stream",
        ),
        # The section must belong to the class the placement names.
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "section_id", "class_id"],
            [
                "academic_section.organization_id",
                "academic_section.school_id",
                "academic_section.config_id",
                "academic_section.id",
                "academic_section.class_id",
            ],
            name="fk_placement_section",
        ),
        ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_placement_campus",
        ),
        # One CURRENT placement per enrollment.
        UniqueConstraint(
            "organization_id", "enrollment_id", "current_marker", name="uq_placement_current"
        ),
        UniqueConstraint(
            "organization_id", "enrollment_id", "effective_from", name="uq_placement_start"
        ),
        CheckConstraint("status IN ('CURRENT', 'HISTORICAL')", name="status"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        CheckConstraint("(status = 'CURRENT') = (effective_to IS NULL)", name="open_when_current"),
        CheckConstraint("reason IS NULL OR CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        Index("ix_placement_enrollment", "organization_id", "enrollment_id", "effective_from"),
        Index(
            "ix_placement_structure",
            "organization_id", "school_id", "class_id", "section_id", "status",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    enrollment_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    class_id: Mapped[int] = mapped_column(ID)
    stream_id: Mapped[int | None] = mapped_column(ID)
    section_id: Mapped[int | None] = mapped_column(ID)
    campus_id: Mapped[int | None] = mapped_column(ID)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="CURRENT")
    reason: Mapped[str | None] = mapped_column(String(240))
    placed_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    current_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'CURRENT', 1, NULL)", persisted=True)
    )
