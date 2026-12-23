"""Who teaches what, and when (RBAC-014-R2-S1).

One row per teacher, academic year, responsibility, class, section and subject. Rows are
ended or cancelled, never deleted, and keep the teacher's name as it was recorded.
"""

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
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked

CLASS_TEACHER = "CLASS_TEACHER"
SUBJECT_TEACHER = "SUBJECT_TEACHER"
RESPONSIBILITIES = (CLASS_TEACHER, SUBJECT_TEACHER)

ACTIVE = "ACTIVE"
ENDED = "ENDED"
CANCELLED = "CANCELLED"

END_ADMINISTRATIVE = "ADMINISTRATIVE"
END_LEFT_SCHOOL = "LEFT_SCHOOL"
END_BACK_ENTRY = "BACK_ENTRY"

# Only live rows and back-entries are unique; a row ended by an administrator is history and
# must not stop the same responsibility being recorded again. MariaDB ignores NULLs in a
# unique key, so every nullable part is replaced inside the key.
LIVE_KEY_SQL = (
    "IF(status = 'ACTIVE' OR IFNULL(end_code, '') = 'BACK_ENTRY', "
    "CONCAT(status, '|', responsibility, '|', class_id, '|', IFNULL(section_id, 0), '|', "
    "IFNULL(subject_id, 0), '|', IFNULL(membership_id, CONCAT('name:', teacher_name_snapshot))), "
    "NULL)"
)


class StaffTeachingAssignment(Tracked, Base):
    __tablename__ = "staff_teaching_assignment"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "academic_year_id", "live_key", "starts_on",
            name="uq_staff_teaching_assignment_live",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_teaching_assignment_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_teaching_assignment_membership",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id", "academic_config_id"],
            [
                "academic_year.organization_id", "academic_year.school_id",
                "academic_year.id", "academic_year.academic_config_id",
            ],
            name="fk_teaching_assignment_year",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_config_id", "class_id"],
            [
                "academic_class.organization_id", "academic_class.school_id",
                "academic_class.config_id", "academic_class.id",
            ],
            name="fk_teaching_assignment_class",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_config_id", "section_id", "class_id"],
            [
                "academic_section.organization_id", "academic_section.school_id",
                "academic_section.config_id", "academic_section.id", "academic_section.class_id",
            ],
            name="fk_teaching_assignment_section",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "subject_id"],
            ["academic_subject.organization_id", "academic_subject.school_id", "academic_subject.id"],
            name="fk_teaching_assignment_subject",
        ),
        CheckConstraint("responsibility IN ('CLASS_TEACHER', 'SUBJECT_TEACHER')", name="responsibility"),
        CheckConstraint("status IN ('ACTIVE', 'ENDED', 'CANCELLED')", name="status"),
        CheckConstraint("(responsibility = 'SUBJECT_TEACHER') = (subject_id IS NOT NULL)", name="subject"),
        CheckConstraint("membership_id IS NOT NULL OR status <> 'ACTIVE'", name="member"),
        CheckConstraint("ends_on >= starts_on", name="dates"),
        CheckConstraint(
            "(status = 'ACTIVE') = (end_code IS NULL) AND (status = 'ACTIVE') = (ended_at IS NULL)",
            name="ended",
        ),
        CheckConstraint(
            "end_code IS NULL OR end_code IN ('ADMINISTRATIVE', 'LEFT_SCHOOL', 'BACK_ENTRY')",
            name="end_code",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(teacher_name_snapshot)) > 0 AND CHAR_LENGTH(TRIM(reason)) > 0",
            name="not_blank",
        ),
        Index("ix_teaching_assignment_membership", "organization_id", "membership_id", "school_id", "status"),
        Index(
            "ix_teaching_assignment_class",
            "organization_id", "school_id", "academic_year_id", "class_id", "section_id", "status",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    membership_id: Mapped[int | None] = mapped_column(ID)
    teacher_name_snapshot: Mapped[str] = mapped_column(String(201))
    academic_year_id: Mapped[int] = mapped_column(ID)
    academic_config_id: Mapped[int] = mapped_column(ID)
    responsibility: Mapped[str] = mapped_column(STATUS)
    class_id: Mapped[int] = mapped_column(ID)
    section_id: Mapped[int | None] = mapped_column(ID)
    subject_id: Mapped[int | None] = mapped_column(ID)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)
    reason: Mapped[str] = mapped_column(String(500))
    end_code: Mapped[str | None] = mapped_column(STATUS)
    end_reason: Mapped[str | None] = mapped_column(String(500))
    ended_at: Mapped[datetime | None] = mapped_column(INSTANT)
    ended_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    created_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    live_key: Mapped[str | None] = mapped_column(String(300), Computed(LIVE_KEY_SQL, persisted=True))


ALLOW = "ALLOW"
DENY = "DENY"
TARGET_CLASS = "CLASS"
TARGET_SECTION = "SECTION"
TARGET_STUDENT = "STUDENT"

# One unrevoked exception per person, effect and target and start date; see LIVE_KEY_SQL.
RECORD_KEY_SQL = (
    "IF(revoked_at IS NULL, CONCAT(membership_id, '|', effect, '|', target_kind, '|', "
    "IFNULL(academic_year_id, 0), '|', IFNULL(class_id, 0), '|', IFNULL(section_id, 0), '|', "
    "IFNULL(student_id, 0)), NULL)"
)

# Which identifiers each kind of target carries, and nothing else.
RECORD_TARGET_SQL = (
    "(target_kind = 'STUDENT' AND student_id IS NOT NULL AND academic_year_id IS NULL "
    "AND academic_config_id IS NULL AND class_id IS NULL AND section_id IS NULL) OR "
    "(target_kind IN ('CLASS', 'SECTION') AND student_id IS NULL AND academic_year_id IS NOT NULL "
    "AND academic_config_id IS NOT NULL AND class_id IS NOT NULL "
    "AND (target_kind = 'SECTION') = (section_id IS NOT NULL))"
)


class StaffRecordAccess(Tracked, Base):
    """An individual viewing exception (RBAC-014-R2-S5). It never grants a write."""

    __tablename__ = "staff_record_access"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "school_id", "live_key", "starts_on", name="uq_staff_record_access_live"
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_record_access_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_record_access_membership",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id", "academic_config_id"],
            [
                "academic_year.organization_id", "academic_year.school_id",
                "academic_year.id", "academic_year.academic_config_id",
            ],
            name="fk_record_access_year",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_config_id", "class_id"],
            [
                "academic_class.organization_id", "academic_class.school_id",
                "academic_class.config_id", "academic_class.id",
            ],
            name="fk_record_access_class",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_config_id", "section_id", "class_id"],
            [
                "academic_section.organization_id", "academic_section.school_id",
                "academic_section.config_id", "academic_section.id", "academic_section.class_id",
            ],
            name="fk_record_access_section",
        ),
        ForeignKeyConstraint(
            ["organization_id", "student_id"],
            ["student.organization_id", "student.id"],
            name="fk_record_access_student",
        ),
        CheckConstraint("effect IN ('ALLOW', 'DENY')", name="effect"),
        CheckConstraint(RECORD_TARGET_SQL, name="target"),
        CheckConstraint(
            "NOT (effect = 'ALLOW' AND target_kind = 'STUDENT' AND ends_on IS NULL)", name="student_end"
        ),
        CheckConstraint("ends_on IS NULL OR ends_on >= starts_on", name="dates"),
        CheckConstraint(
            "(revoked_at IS NULL) = (revoked_by_user_id IS NULL) "
            "AND (revoked_at IS NULL) = (revoke_reason IS NULL)",
            name="revoked",
        ),
        CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="not_blank"),
        Index("ix_record_access_membership", "organization_id", "membership_id", "school_id", "effect"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    membership_id: Mapped[int] = mapped_column(ID)
    effect: Mapped[str] = mapped_column(STATUS)
    target_kind: Mapped[str] = mapped_column(STATUS)
    academic_year_id: Mapped[int | None] = mapped_column(ID)
    academic_config_id: Mapped[int | None] = mapped_column(ID)
    class_id: Mapped[int | None] = mapped_column(ID)
    section_id: Mapped[int | None] = mapped_column(ID)
    student_id: Mapped[int | None] = mapped_column(ID)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String(500))
    granted_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    revoked_at: Mapped[datetime | None] = mapped_column(INSTANT)
    revoked_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    revoke_reason: Mapped[str | None] = mapped_column(String(500))
    live_key: Mapped[str | None] = mapped_column(String(200), Computed(RECORD_KEY_SQL, persisted=True))


class SchoolTeacherAccessSetting(Tracked, Base):
    """Whether teachers of a School may see guardian contacts (RBAC-014-R2-S6). No row means off."""

    __tablename__ = "school_teacher_access_setting"
    __table_args__ = (
        UniqueConstraint("organization_id", "school_id", name="uq_teacher_access_setting_school"),
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_teacher_access_setting_school",
        ),
        CheckConstraint(
            "guardian_contacts_enabled = 0 OR reviewed_at IS NOT NULL", name="reviewed"
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    guardian_contacts_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    reviewed_at: Mapped[datetime | None] = mapped_column(INSTANT)
    reviewed_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
