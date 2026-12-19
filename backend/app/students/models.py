"""Tables of the student identity foundation (STU-001, STU-002, STU-024).

A student is owned by one organization (tenant). Which school may see the student is a
separate fact, ``student_school_record``. Every row names its organization and points at
other rows through composite keys that include it, so the database refuses a link across
tenants. Nothing here is a login: a student never has a user account.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Computed,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import BIGINT, INTEGER, SMALLINT, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Created, Tracked

STUDENT_STATUSES = frozenset({"ACTIVE", "INACTIVE"})
RECORD_STATUSES = frozenset({"ACTIVE", "ENDED"})
RECORD_ORIGINS = frozenset({"CREATED", "READMISSION"})
CHANGE_KINDS = frozenset({"INITIAL", "CORRECTION"})
GENDERS = frozenset({"FEMALE", "MALE", "OTHER", "UNDISCLOSED"})
DOCUMENT_CATEGORIES = frozenset(
    {"BIRTH_CERTIFICATE", "PREVIOUS_SCHOOL_RECORD", "MEDICAL_RECORD", "PHOTOGRAPH", "OTHER"}
)
DOCUMENT_STATUSES = frozenset({"ACTIVE", "RETIRED"})
CASE_STATUSES = frozenset({"OPEN", "NOT_DUPLICATE", "CONFIRMED_DUPLICATE", "WITHDRAWN"})
MATCH_BASES = frozenset({"DOB_AND_NAME", "NAME_ONLY"})


class Student(Tracked, Base):
    """The canonical identity anchor. Immutable id; never a login."""

    __tablename__ = "student"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "origin_school_id"],
            ["school.organization_id", "school.id"],
            name="fk_student_origin_school",
        ),
        UniqueConstraint("organization_id", "id", name="uq_student_org_id"),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    origin_school_id: Mapped[int] = mapped_column(ID)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class StudentSchoolRecord(Tracked, Base):
    """A school's relationship with a student. The only way a school sees a student."""

    __tablename__ = "student_school_record"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "student_id"],
            ["student.organization_id", "student.id"],
            name="fk_student_record_student",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_student_record_school",
        ),
        UniqueConstraint("organization_id", "id", name="uq_student_record_org_id"),
        # Lets rows that hang off a record (identifiers, register entries) prove at the database
        # that they name the record's own school and student (added by revision 0994).
        UniqueConstraint(
            "organization_id", "id", "school_id", "student_id", name="uq_student_record_scope"
        ),
        # At most one live relationship per student and school; a readmission is a new row.
        UniqueConstraint(
            "organization_id", "student_id", "school_id", "live_marker", name="uq_student_record_live"
        ),
        CheckConstraint("status IN ('ACTIVE', 'ENDED')", name="status"),
        CheckConstraint("origin IN ('CREATED', 'READMISSION', 'TRANSFER', 'IMPORT')", name="origin"),
        CheckConstraint("(status = 'ENDED') = (ended_on IS NOT NULL)", name="ended"),
        CheckConstraint("ended_on IS NULL OR ended_on >= started_on", name="dates"),
        Index("ix_student_record_school", "organization_id", "school_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    student_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    origin: Mapped[str] = mapped_column(STATUS, default="CREATED")
    started_on: Mapped[date] = mapped_column(Date)
    ended_on: Mapped[date | None] = mapped_column(Date)
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True)
    )


class StudentIdentityVersion(Created, Base):
    """One version of the identity attributes. Values are never edited: a correction ends
    this version (``superseded_at``) and adds the next."""

    __tablename__ = "student_identity_version"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "student_id"],
            ["student.organization_id", "student.id"],
            name="fk_student_identity_student",
        ),
        UniqueConstraint(
            "organization_id", "student_id", "version_number", name="uq_student_identity_number"
        ),
        UniqueConstraint(
            "organization_id", "student_id", "live_marker", name="uq_student_identity_live"
        ),
        CheckConstraint("version_number >= 1", name="ver_positive"),
        CheckConstraint("change_kind IN ('INITIAL', 'CORRECTION')", name="kind"),
        CheckConstraint("CHAR_LENGTH(TRIM(full_name)) > 0", name="name_not_blank"),
        CheckConstraint(
            "(change_kind = 'INITIAL' AND version_number = 1)"
            " OR (change_kind = 'CORRECTION' AND version_number > 1"
            " AND correction_reason IS NOT NULL AND CHAR_LENGTH(TRIM(correction_reason)) > 0)",
            name="correction_reason",
        ),
        Index("ix_student_identity_dob", "organization_id", "date_of_birth"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    student_id: Mapped[int] = mapped_column(ID)
    version_number: Mapped[int] = mapped_column(INTEGER(unsigned=True))
    full_name: Mapped[str] = mapped_column(String(160))
    given_name: Mapped[str | None] = mapped_column(String(100))
    family_name: Mapped[str | None] = mapped_column(String(100))
    preferred_name: Mapped[str | None] = mapped_column(String(100))
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    change_kind: Mapped[str] = mapped_column(STATUS)
    correction_reason: Mapped[str | None] = mapped_column(String(500))
    changed_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    superseded_at: Mapped[datetime | None] = mapped_column(INSTANT)
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(superseded_at IS NULL, 1, NULL)", persisted=True)
    )


class StudentPersonalDetail(Tracked, Base):
    """Optional, non-sensitive details the school keeps. Each has a collection purpose:
    gender (statutory returns, class and section planning), contact phone and email
    (reaching the student where the school holds one), address (correspondence)."""

    __tablename__ = "student_personal_detail"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "student_id"],
            ["student.organization_id", "student.id"],
            name="fk_student_personal_student",
        ),
        UniqueConstraint("organization_id", "student_id", name="uq_student_personal_student"),
        CheckConstraint(
            "gender IS NULL OR gender IN ('FEMALE', 'MALE', 'OTHER', 'UNDISCLOSED')", name="gender"
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    student_id: Mapped[int] = mapped_column(ID)
    gender: Mapped[str | None] = mapped_column(STATUS)
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    contact_email: Mapped[str | None] = mapped_column(String(254))
    address_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    updated_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class StudentSensitiveDetail(Tracked, Base):
    """Sensitive details, kept apart and gated by their own permission. Only attributes with
    a stated purpose exist: blood group (emergency medical response) and a special-needs
    note (reasonable accommodation). Religion, social category and government identifiers
    are deliberately not collected."""

    __tablename__ = "student_sensitive_detail"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "student_id"],
            ["student.organization_id", "student.id"],
            name="fk_student_sensitive_student",
        ),
        UniqueConstraint("organization_id", "student_id", name="uq_student_sensitive_student"),
        CheckConstraint(
            "blood_group IS NULL OR blood_group IN"
            " ('A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-')",
            name="blood_group",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    student_id: Mapped[int] = mapped_column(ID)
    blood_group: Mapped[str | None] = mapped_column(String(3))
    special_needs_note: Mapped[str | None] = mapped_column(String(500))
    updated_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class StudentDocument(Tracked, Base):
    """A private document owned by one student. File bytes live in the shared storage
    abstraction; this row and its versions are metadata."""

    __tablename__ = "student_document"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "student_id"],
            ["student.organization_id", "student.id"],
            name="fk_student_document_student",
        ),
        UniqueConstraint("organization_id", "student_id", "id", name="uq_student_document_owner"),
        CheckConstraint(
            "category IN ('BIRTH_CERTIFICATE', 'PREVIOUS_SCHOOL_RECORD', 'MEDICAL_RECORD',"
            " 'PHOTOGRAPH', 'OTHER')",
            name="category",
        ),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint(
            "verification_status IN ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="ver_status",
        ),
        CheckConstraint("CHAR_LENGTH(TRIM(title)) > 0", name="not_blank"),
        Index("ix_student_document_student", "organization_id", "student_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    student_id: Mapped[int] = mapped_column(ID)
    category: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    current_version_id: Mapped[int | None] = mapped_column(ID)
    current_version_number: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    verification_status: Mapped[str] = mapped_column(STATUS, default="INSTITUTION_PROVIDED")
    verified_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    verified_at: Mapped[datetime | None] = mapped_column(INSTANT)
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class StudentDocumentVersion(Created, Base):
    """Immutable file metadata pointing at opaque private storage."""

    __tablename__ = "student_document_version"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "student_id", "document_id"],
            [
                "student_document.organization_id",
                "student_document.student_id",
                "student_document.id",
            ],
            name="fk_student_doc_ver_doc",
        ),
        UniqueConstraint("organization_id", "document_id", "id", name="uq_student_doc_ver_doc_id"),
        UniqueConstraint(
            "organization_id", "document_id", "version_number", name="uq_student_doc_ver_num"
        ),
        UniqueConstraint("storage_key", name="uq_student_doc_ver_storage_key"),
        CheckConstraint("version_number >= 1", name="ver_positive"),
        CheckConstraint("file_size_bytes >= 1", name="size_positive"),
        CheckConstraint("scan_status IN ('UNSCANNED', 'CLEAN', 'REJECTED')", name="scan_status"),
        CheckConstraint("CHAR_LENGTH(TRIM(change_reason)) > 0", name="not_blank"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    student_id: Mapped[int] = mapped_column(ID)
    document_id: Mapped[int] = mapped_column(ID)
    version_number: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    original_filename: Mapped[str] = mapped_column(String(255))
    display_filename: Mapped[str] = mapped_column(String(160))
    storage_key: Mapped[str] = mapped_column(String(128))
    media_type: Mapped[str] = mapped_column(String(100))
    file_size_bytes: Mapped[int] = mapped_column(BIGINT(unsigned=True))
    sha256_hex: Mapped[str] = mapped_column(String(64))
    scan_status: Mapped[str] = mapped_column(STATUS, default="UNSCANNED")
    change_reason: Mapped[str] = mapped_column(String(500))
    uploaded_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class StudentDuplicateCase(Tracked, Base):
    """A possible duplicate, found within one school's own students, and its review.

    A decision is a recorded outcome only. Nothing is merged, repointed or superseded:
    consolidating confirmed duplicates needs a policy that is not yet approved.
    """

    __tablename__ = "student_duplicate_case"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_student_dup_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "student_id"],
            ["student.organization_id", "student.id"],
            name="fk_student_dup_student",
        ),
        ForeignKeyConstraint(
            ["organization_id", "candidate_student_id"],
            ["student.organization_id", "student.id"],
            name="fk_student_dup_candidate",
        ),
        # Each pair is stored once per school, lower id first, so a rescan never reopens it.
        UniqueConstraint(
            "organization_id",
            "school_id",
            "student_id",
            "candidate_student_id",
            name="uq_student_dup_pair",
        ),
        CheckConstraint("student_id < candidate_student_id", name="pair_order"),
        CheckConstraint(
            "status IN ('OPEN', 'NOT_DUPLICATE', 'CONFIRMED_DUPLICATE', 'WITHDRAWN')", name="status"
        ),
        CheckConstraint("match_basis IN ('DOB_AND_NAME', 'NAME_ONLY')", name="basis"),
        CheckConstraint(
            "(status = 'OPEN') = (decided_at IS NULL)"
            " AND (status = 'OPEN' OR (decided_by_user_id IS NOT NULL AND decision_reason IS NOT NULL))",
            name="decision",
        ),
        Index("ix_student_dup_school_status", "organization_id", "school_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    candidate_student_id: Mapped[int] = mapped_column(ID)
    match_basis: Mapped[str] = mapped_column(String(24))
    similarity_permille: Mapped[int] = mapped_column(SMALLINT(unsigned=True))
    status: Mapped[str] = mapped_column(STATUS, default="OPEN")
    opened_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    decided_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    decided_at: Mapped[datetime | None] = mapped_column(INSTANT)
    decision_reason: Mapped[str | None] = mapped_column(String(500))
