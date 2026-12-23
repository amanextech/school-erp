"""Related persons, guardian relationships and emergency contacts (STU-003, STU-027).

A related person is a tenant-owned contact record, never a login and never merged by
matching names or numbers. What the person is *to a student* lives in separate rows:
a guardian relationship (with verification and at most one primary contact) and an
emergency-contact entry (with a priority). History is kept: ending a row sets its status
and end date, a re-established relationship is a new row.
"""

from __future__ import annotations

from datetime import date, datetime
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
)
from sqlalchemy.dialects.mysql import INTEGER, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked

PERSON_STATUSES = frozenset({"ACTIVE", "INACTIVE"})
RELATIONSHIP_TYPES = frozenset(
    {"MOTHER", "FATHER", "LEGAL_GUARDIAN", "STEP_PARENT", "GRANDPARENT", "SIBLING", "RELATIVE", "OTHER"}
)
VERIFICATION_STATES = frozenset({"UNVERIFIED", "VERIFIED", "REJECTED"})
LIFECYCLE = frozenset({"ACTIVE", "ENDED"})


class RelatedPerson(Tracked, Base):
    """A reusable contact record of one organization. Not an account."""

    __tablename__ = "related_person"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "origin_school_id"],
            ["school.organization_id", "school.id"],
            name="fk_related_person_origin_school",
        ),
        UniqueConstraint("organization_id", "id", name="uq_related_person_org_id"),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint("CHAR_LENGTH(TRIM(full_name)) > 0", name="name_not_blank"),
        Index("ix_related_person_origin", "organization_id", "origin_school_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    origin_school_id: Mapped[int] = mapped_column(ID)
    full_name: Mapped[str] = mapped_column(String(160))
    mobile_number: Mapped[str | None] = mapped_column(String(32))
    email: Mapped[str | None] = mapped_column(String(254))
    alternate_number: Mapped[str | None] = mapped_column(String(32))
    address_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    updated_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class StudentGuardianRelationship(Tracked, Base):
    __tablename__ = "student_guardian_relationship"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "student_id"],
            ["student.organization_id", "student.id"],
            name="fk_guardian_rel_student",
        ),
        ForeignKeyConstraint(
            ["organization_id", "person_id"],
            ["related_person.organization_id", "related_person.id"],
            name="fk_guardian_rel_person",
        ),
        # The evidence must be a document of the same student.
        ForeignKeyConstraint(
            ["organization_id", "student_id", "evidence_document_id"],
            ["student_document.organization_id", "student_document.student_id", "student_document.id"],
            name="fk_guardian_rel_evidence",
        ),
        UniqueConstraint("organization_id", "student_id", "id", name="uq_guardian_rel_owner"),
        # BR-09: one live relationship of a type per person and student.
        UniqueConstraint(
            "organization_id", "student_id", "person_id", "relationship_type", "live_marker",
            name="uq_guardian_rel_live",
        ),
        # BR-10: at most one live primary contact per student.
        UniqueConstraint("organization_id", "student_id", "primary_marker", name="uq_guardian_rel_primary"),
        CheckConstraint(
            "relationship_type IN ('MOTHER', 'FATHER', 'LEGAL_GUARDIAN', 'STEP_PARENT', 'GRANDPARENT',"
            " 'SIBLING', 'RELATIVE', 'OTHER')",
            name="type",
        ),
        CheckConstraint("status IN ('ACTIVE', 'ENDED')", name="status"),
        CheckConstraint("verification_status IN ('UNVERIFIED', 'VERIFIED', 'REJECTED')", name="verification"),
        CheckConstraint("(status = 'ENDED') = (ended_on IS NOT NULL)", name="ended"),
        CheckConstraint("ended_on IS NULL OR ended_on >= started_on", name="dates"),
        CheckConstraint(
            "(verification_status = 'UNVERIFIED') = (verified_at IS NULL)"
            " AND (verified_at IS NULL OR verified_by_user_id IS NOT NULL)",
            name="verification_trail",
        ),
        CheckConstraint("contact_restriction IN ('NONE', 'WITHHOLD')", name="contact_restriction"),
        CheckConstraint(
            "(contact_restriction = 'WITHHOLD') = (restriction_reason IS NOT NULL)"
            " AND (contact_restriction = 'WITHHOLD') = (restricted_at IS NOT NULL)"
            " AND (contact_restriction = 'WITHHOLD') = (restricted_by_user_id IS NOT NULL)",
            name="restriction_trail",
        ),
        Index("ix_guardian_rel_person", "organization_id", "person_id"),
        Index("ix_guardian_rel_student", "organization_id", "student_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    student_id: Mapped[int] = mapped_column(ID)
    person_id: Mapped[int] = mapped_column(ID)
    relationship_type: Mapped[str] = mapped_column(STATUS)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    started_on: Mapped[date] = mapped_column(Date)
    ended_on: Mapped[date | None] = mapped_column(Date)
    verification_status: Mapped[str] = mapped_column(STATUS, default="UNVERIFIED")
    verified_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    verified_at: Mapped[datetime | None] = mapped_column(INSTANT)
    evidence_document_id: Mapped[int | None] = mapped_column(ID)
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    # RBAC-014-R2-S6: WITHHOLD hides this relationship's phone and email from ordinary readers.
    contact_restriction: Mapped[str] = mapped_column(STATUS, default="NONE", server_default="NONE")
    restriction_reason: Mapped[str | None] = mapped_column(String(500))
    restricted_at: Mapped[datetime | None] = mapped_column(INSTANT)
    restricted_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True)
    )
    primary_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE' AND is_primary = 1, 1, NULL)", persisted=True)
    )


class StudentEmergencyContact(Tracked, Base):
    __tablename__ = "student_emergency_contact"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "student_id"],
            ["student.organization_id", "student.id"],
            name="fk_emergency_student",
        ),
        ForeignKeyConstraint(
            ["organization_id", "person_id"],
            ["related_person.organization_id", "related_person.id"],
            name="fk_emergency_person",
        ),
        # BR-11: active priorities are unique within a student's list.
        UniqueConstraint(
            "organization_id", "student_id", "priority", "live_marker", name="uq_emergency_priority"
        ),
        # A person appears once in a student's live list; being a guardian as well is fine.
        UniqueConstraint(
            "organization_id", "student_id", "person_id", "live_marker", name="uq_emergency_person_live"
        ),
        CheckConstraint("priority >= 1", name="priority_positive"),
        CheckConstraint("status IN ('ACTIVE', 'ENDED')", name="status"),
        CheckConstraint("(status = 'ENDED') = (ended_on IS NOT NULL)", name="ended"),
        CheckConstraint("ended_on IS NULL OR ended_on >= started_on", name="dates"),
        CheckConstraint("CHAR_LENGTH(TRIM(relationship_label)) > 0", name="label_not_blank"),
        Index("ix_emergency_person", "organization_id", "person_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    student_id: Mapped[int] = mapped_column(ID)
    person_id: Mapped[int] = mapped_column(ID)
    relationship_label: Mapped[str] = mapped_column(String(60))
    priority: Mapped[int] = mapped_column(INTEGER(unsigned=True))
    is_authorized_pickup: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    started_on: Mapped[date] = mapped_column(Date)
    ended_on: Mapped[date | None] = mapped_column(Date)
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True)
    )
