"""Student academic operations (STU-022, STU-023, STU-028): subject enrollment, school
eligibility rules and recorded exceptions.

Nothing here is an academic master. A subject assignment points at the School Foundation's
``curriculum_offering`` (and so at its ``academic_subject``) by composite key, and always belongs to
one student enrollment, so the database keeps the organization, school, configuration and
student together. Eligibility rules are the school's own configuration (what it requires), never a
board or statutory rule that this code assumes; an exception waives one rule for one enrollment
and keeps who, why and what the outcome was before the waiver.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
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
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked

SUBJECT_STATUSES = frozenset({"ACTIVE", "ENDED"})
RULE_TYPES = frozenset({"MIN_AGE", "MAX_AGE", "PRIOR_CLASS_COMPLETED", "DOCUMENT_VERIFIED"})
RULE_STATUSES = frozenset({"ACTIVE", "RETIRED"})
EXCEPTION_STATUSES = frozenset({"ACTIVE", "REVOKED"})
VERIFICATION_LEVELS = ("INSTITUTION_PROVIDED", "INTERNALLY_REVIEWED", "EXTERNALLY_VERIFIED")


class StudentSubjectEnrollment(Tracked, Base):
    __tablename__ = "student_subject_enrollment"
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
            name="fk_subj_enr_enrollment",
        ),
        # The offering belongs to the enrollment's configuration and is for the subject recorded here.
        ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "offering_id", "subject_id"],
            [
                "curriculum_offering.organization_id",
                "curriculum_offering.school_id",
                "curriculum_offering.config_id",
                "curriculum_offering.id",
                "curriculum_offering.subject_id",
            ],
            name="fk_subj_enr_offering",
        ),
        ForeignKeyConstraint(
            ["organization_id", "replaces_id"],
            ["student_subject_enrollment.organization_id", "student_subject_enrollment.id"],
            name="fk_subj_enr_replaces",
        ),
        ForeignKeyConstraint(["assigned_by_user_id"], ["user_account.id"], name="fk_subj_enr_assigned_by"),
        ForeignKeyConstraint(["ended_by_user_id"], ["user_account.id"], name="fk_subj_enr_ended_by"),
        UniqueConstraint("organization_id", "id", name="uq_subj_enr_org_id"),
        # One live assignment of a subject per enrollment, however many offerings carry the subject.
        UniqueConstraint(
            "organization_id", "enrollment_id", "subject_id", "live_marker", name="uq_subj_enr_live"
        ),
        CheckConstraint("status IN ('ACTIVE', 'ENDED')", name="status"),
        CheckConstraint("selection_kind IN ('MANDATORY', 'ELECTIVE')", name="kind"),
        CheckConstraint("(status = 'ENDED') = (effective_to IS NOT NULL)", name="ended"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        CheckConstraint("reason IS NULL OR CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        Index("ix_subj_enr_enrollment", "organization_id", "enrollment_id", "status"),
        Index("ix_subj_enr_student", "organization_id", "school_id", "student_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    enrollment_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    offering_id: Mapped[int] = mapped_column(ID)
    subject_id: Mapped[int] = mapped_column(ID)
    selection_kind: Mapped[str] = mapped_column(STATUS)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    reason: Mapped[str | None] = mapped_column(String(240))
    replaces_id: Mapped[int | None] = mapped_column(ID)
    assigned_by_user_id: Mapped[int | None] = mapped_column(ID)
    ended_by_user_id: Mapped[int | None] = mapped_column(ID)
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True)
    )


class StudentEligibilityRule(Tracked, Base):
    """One requirement the school has chosen to impose on enrollment (configuration, not law)."""

    __tablename__ = "student_eligibility_rule"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_elig_rule_school"
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_elig_rule_year",
        ),
        ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_elig_rule_created_by"),
        UniqueConstraint("organization_id", "school_id", "id", name="uq_elig_rule_scope"),
        UniqueConstraint("organization_id", "school_id", "rule_code", name="uq_elig_rule_code"),
        CheckConstraint(
            "rule_type IN ('MIN_AGE', 'MAX_AGE', 'PRIOR_CLASS_COMPLETED', 'DOCUMENT_VERIFIED')", name="type"
        ),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint(
            "(rule_type IN ('MIN_AGE', 'MAX_AGE') AND threshold_years IS NOT NULL AND threshold_years BETWEEN 0 AND 100"
            " AND reference_class_code IS NULL AND document_category IS NULL AND min_verification IS NULL)"
            " OR (rule_type = 'PRIOR_CLASS_COMPLETED' AND reference_class_code IS NOT NULL"
            " AND threshold_years IS NULL AND document_category IS NULL AND min_verification IS NULL)"
            " OR (rule_type = 'DOCUMENT_VERIFIED' AND document_category IS NOT NULL AND min_verification IS NOT NULL"
            " AND threshold_years IS NULL AND reference_class_code IS NULL)",
            name="shape",
        ),
        CheckConstraint(
            "min_verification IS NULL OR min_verification IN"
            " ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="verification",
        ),
        CheckConstraint("allows_exception IN (0, 1)", name="exception_flag"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        CheckConstraint("CHAR_LENGTH(TRIM(rule_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0", name="not_blank"),
        Index("ix_elig_rule_school", "organization_id", "school_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    rule_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    rule_type: Mapped[str] = mapped_column(STATUS)
    academic_year_id: Mapped[int | None] = mapped_column(ID)
    applies_class_code: Mapped[str | None] = mapped_column(String(40))
    threshold_years: Mapped[int | None] = mapped_column(Integer)
    reference_class_code: Mapped[str | None] = mapped_column(String(40))
    document_category: Mapped[str | None] = mapped_column(String(40))
    min_verification: Mapped[str | None] = mapped_column(STATUS)
    allows_exception: Mapped[int] = mapped_column(TINYINT, default=0, server_default="0")
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    created_by_user_id: Mapped[int | None] = mapped_column(ID)


class StudentEligibilityException(Tracked, Base):
    """A waiver of one school rule for one enrollment. Revoked, never deleted."""

    __tablename__ = "student_eligibility_exception"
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
            name="fk_elig_exc_enrollment",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "rule_id"],
            ["student_eligibility_rule.organization_id", "student_eligibility_rule.school_id",
             "student_eligibility_rule.id"],
            name="fk_elig_exc_rule",
        ),
        ForeignKeyConstraint(["granted_by_user_id"], ["user_account.id"], name="fk_elig_exc_granted_by"),
        ForeignKeyConstraint(["revoked_by_user_id"], ["user_account.id"], name="fk_elig_exc_revoked_by"),
        UniqueConstraint("organization_id", "id", name="uq_elig_exc_org_id"),
        UniqueConstraint(
            "organization_id", "enrollment_id", "rule_id", "live_marker", name="uq_elig_exc_live"
        ),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
        CheckConstraint("original_outcome = 'FAILED'", name="original"),
        CheckConstraint(
            "(status = 'REVOKED') = (revoked_at IS NOT NULL AND revoked_by_user_id IS NOT NULL"
            " AND revoke_reason IS NOT NULL)"
            " AND (status = 'REVOKED' OR (revoked_at IS NULL AND revoked_by_user_id IS NULL"
            " AND revoke_reason IS NULL))",
            name="revoked",
        ),
        CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        Index("ix_elig_exc_enrollment", "organization_id", "enrollment_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    enrollment_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    rule_id: Mapped[int] = mapped_column(ID)
    original_outcome: Mapped[str] = mapped_column(STATUS, default="FAILED")
    original_reason_code: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(String(240))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    granted_by_user_id: Mapped[int | None] = mapped_column(ID)
    revoked_by_user_id: Mapped[int | None] = mapped_column(ID)
    revoked_at: Mapped[datetime | None] = mapped_column(INSTANT)
    revoke_reason: Mapped[str | None] = mapped_column(String(240))
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True)
    )
