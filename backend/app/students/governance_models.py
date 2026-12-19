"""Student data governance tables (STU-008, STU-016, STU-026): imports, masked identity matching,
consent, privacy requests and retention.

Nothing here competes with the canonical student, school-record, identifier or history tables: an
imported student is an ordinary ``student`` created through the ordinary services, and the import
rows only point at it. Every row names its organization and reaches schools, students and school
records through composite keys that include it, so the database refuses a link across trusts.
Decision and event rows are immutable; workflow rows keep their history in those rows and the
audit trail. Nothing is ever deleted by any of these tables (no account holds DELETE).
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
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import BIGINT, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Created, Tracked

IMPORT_STATUSES = ("PREVIEWED", "COMPLETED", "COMPLETED_WITH_ERRORS", "CANCELLED")
ROW_OUTCOMES = ("VALID", "INVALID", "POSSIBLE_DUPLICATE", "NUMBER_CONFLICT", "REQUIRES_REVIEW")
ROW_EXECUTION = ("PENDING", "IMPORTED", "FAILED", "SKIPPED")
MATCH_STATUSES = ("POTENTIAL_MATCH", "REQUIRES_REVIEW", "CONFIRMED_MATCH", "NOT_A_MATCH")
LAWFUL_BASES = ("CONSENT", "LEGAL_OBLIGATION", "PUBLIC_FUNCTION", "LEGITIMATE_USE", "OTHER_APPROVED")
CONSENT_DECISIONS = ("GRANTED", "DECLINED", "WITHDRAWN")
CONSENT_GIVERS = ("STUDENT", "GUARDIAN", "REPRESENTATIVE")
REQUEST_CATEGORIES = ("ACCESS", "CORRECTION", "CONSENT_WITHDRAWAL", "ERASURE_ASSESSMENT", "GRIEVANCE", "OTHER")
REQUEST_STATUSES = ("SUBMITTED", "VERIFIED", "DECISION_PROPOSED", "DECIDED", "COMPLETED", "WITHDRAWN")
DISPOSITIONS = ("FULFILLED", "PARTIALLY_FULFILLED", "REJECTED", "RETAINED_UNDER_POLICY", "REFERRED")
DATA_CATEGORIES = (
    "IDENTITY", "GUARDIAN", "DOCUMENTS", "ACADEMIC", "REGISTER", "CERTIFICATES", "CONSENT",
    "PRIVACY_REQUESTS", "IMPORT_DATA",
)
CLOCK_STARTS = ("SCHOOL_RECORD_END", "STUDENT_CREATION")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _school_fk(name: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["organization_id", "school_id"], ["school.organization_id", "school.id"], name=name)


def _student_fk(name: str, column: str = "student_id") -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["organization_id", column], ["student.organization_id", "student.id"], name=name)


class StudentImportJob(Tracked, Base):
    """One uploaded file and its preview / execution (STU-008). The file itself is never kept."""

    __tablename__ = "student_import_job"
    __table_args__ = (
        _school_fk("fk_import_job_school"),
        UniqueConstraint("organization_id", "id", "school_id", name="uq_import_job_scope"),
        # The same file with the same mapping can be uploaded once per school: a retry finds this row.
        UniqueConstraint("organization_id", "school_id", "idempotency_key", name="uq_import_job_key"),
        CheckConstraint(_in("status", IMPORT_STATUSES), name="status"),
        CheckConstraint("file_format IN ('CSV', 'XLSX')", name="format"),
        CheckConstraint(
            "total_rows >= 0 AND imported_count >= 0 AND failed_count >= 0 AND skipped_count >= 0", name="counts"
        ),
        CheckConstraint("JSON_VALID(mapping_json)", name="mapping_json"),
        Index("ix_import_job_school", "organization_id", "school_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    idempotency_key: Mapped[str] = mapped_column(String(64))
    file_format: Mapped[str] = mapped_column(STATUS)
    file_name: Mapped[str | None] = mapped_column(String(120))
    file_sha256: Mapped[str] = mapped_column(String(64))
    mapping_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(STATUS, default="PREVIEWED")
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    imported_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0)
    created_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    executed_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    executed_at: Mapped[datetime | None] = mapped_column(INSTANT)
    purged_at: Mapped[datetime | None] = mapped_column(INSTANT)


class StudentImportRow(Tracked, Base):
    """The outcome of one source row. ``data_json`` is cleared once the job is finished."""

    __tablename__ = "student_import_row"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "job_id", "school_id"],
            ["student_import_job.organization_id", "student_import_job.id", "student_import_job.school_id"],
            name="fk_import_row_job",
        ),
        ForeignKeyConstraint(
            ["organization_id", "record_id", "school_id", "student_id"],
            [
                "student_school_record.organization_id",
                "student_school_record.id",
                "student_school_record.school_id",
                "student_school_record.student_id",
            ],
            name="fk_import_row_record",
        ),
        UniqueConstraint("job_id", "row_number", name="uq_import_row_number"),
        # A school record is created by at most one import row.
        UniqueConstraint("organization_id", "record_id", name="uq_import_row_record"),
        CheckConstraint(_in("outcome", ROW_OUTCOMES), name="outcome"),
        CheckConstraint(_in("execution_status", ROW_EXECUTION), name="execution"),
        CheckConstraint("decision IS NULL OR decision IN ('CREATE_NEW', 'SKIP')", name="decision"),
        CheckConstraint(
            "decision IS NULL OR (decision_reason IS NOT NULL AND decided_by_user_id IS NOT NULL"
            " AND decided_at IS NOT NULL)",
            name="decision_evidence",
        ),
        CheckConstraint("(execution_status = 'IMPORTED') = (record_id IS NOT NULL)", name="imported_record"),
        Index("ix_import_row_job", "organization_id", "job_id", "outcome"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    job_id: Mapped[int] = mapped_column(ID)
    row_number: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(STATUS)
    reason_codes: Mapped[str] = mapped_column(String(400), default="")
    data_json: Mapped[str | None] = mapped_column(Text)
    decision: Mapped[str | None] = mapped_column(STATUS)
    decision_reason: Mapped[str | None] = mapped_column(String(240))
    decided_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    decided_at: Mapped[datetime | None] = mapped_column(INSTANT)
    execution_status: Mapped[str] = mapped_column(STATUS, default="PENDING")
    execution_code: Mapped[str | None] = mapped_column(String(40))
    student_id: Mapped[int | None] = mapped_column(ID)
    record_id: Mapped[int | None] = mapped_column(ID)
    executed_at: Mapped[datetime | None] = mapped_column(INSTANT)


class StudentIdentityMatchCase(Tracked, Base):
    """A possible match between a student of the school and a student of another school of the trust."""

    __tablename__ = "student_identity_match_case"
    __table_args__ = (
        _school_fk("fk_match_school"),
        _student_fk("fk_match_student"),
        _student_fk("fk_match_candidate", "candidate_student_id"),
        UniqueConstraint("organization_id", "id", name="uq_match_org_id"),
        UniqueConstraint(
            "organization_id", "school_id", "student_id", "candidate_student_id", name="uq_match_pair"
        ),
        CheckConstraint("student_id <> candidate_student_id", name="different_students"),
        CheckConstraint(_in("status", MATCH_STATUSES), name="status"),
        CheckConstraint("basis IN ('DOB_AND_NAME', 'NAME_ONLY')", name="basis"),
        CheckConstraint(
            "status NOT IN ('CONFIRMED_MATCH', 'NOT_A_MATCH') OR (decided_at IS NOT NULL"
            " AND decided_by_user_id IS NOT NULL AND decision_reason IS NOT NULL)",
            name="decision",
        ),
        Index("ix_match_school_status", "organization_id", "school_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    candidate_student_id: Mapped[int] = mapped_column(ID)
    basis: Mapped[str] = mapped_column(String(24))
    similarity_permille: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(STATUS, default="POTENTIAL_MATCH")
    decided_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    decided_at: Mapped[datetime | None] = mapped_column(INSTANT)
    decision_reason: Mapped[str | None] = mapped_column(String(240))
    evidence_reference: Mapped[str | None] = mapped_column(String(160))
    found_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class StudentIdentityMatchDecision(Created, Base):
    """Every review of a match case, kept; the case row only shows the latest."""

    __tablename__ = "student_identity_match_decision"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "case_id"],
            ["student_identity_match_case.organization_id", "student_identity_match_case.id"],
            name="fk_match_decision_case",
        ),
        CheckConstraint(_in("decision", MATCH_STATUSES), name="decision"),
        CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        Index("ix_match_decision_case", "organization_id", "case_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    case_id: Mapped[int] = mapped_column(ID)
    from_status: Mapped[str] = mapped_column(STATUS)
    decision: Mapped[str] = mapped_column(STATUS)
    reason: Mapped[str] = mapped_column(String(240))
    evidence_reference: Mapped[str | None] = mapped_column(String(160))
    decided_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))


class StudentProcessingPurpose(Tracked, Base):
    """A purpose for which a school or the trust processes student data, with its configured ground.

    The ground is what the institution configured. It is not a legal conclusion: only a purpose
    configured with the ``CONSENT`` ground makes a recorded consent a condition of the operation.
    """

    __tablename__ = "student_processing_purpose"
    __table_args__ = (
        _school_fk("fk_purpose_school"),
        UniqueConstraint("organization_id", "id", name="uq_purpose_org_id"),
        UniqueConstraint("organization_id", "scope_key", "purpose_code", name="uq_purpose_code"),
        CheckConstraint(_in("lawful_basis", LAWFUL_BASES), name="basis"),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint("CHAR_LENGTH(TRIM(policy_reference)) > 0", name="policy_not_blank"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int | None] = mapped_column(ID)  # null = configured for the whole trust
    scope_key: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), Computed("COALESCE(school_id, 0)", persisted=True), nullable=True
    )
    purpose_code: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(String(300))
    lawful_basis: Mapped[str] = mapped_column(String(24))
    policy_reference: Mapped[str] = mapped_column(String(160))
    notice_version: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class StudentConsentDecision(Created, Base):
    """One recorded consent decision. A change is a new row; the old one is only marked superseded."""

    __tablename__ = "student_consent_decision"
    __table_args__ = (
        _school_fk("fk_consent_school"),
        _student_fk("fk_consent_student"),
        ForeignKeyConstraint(
            ["organization_id", "purpose_id"],
            ["student_processing_purpose.organization_id", "student_processing_purpose.id"],
            name="fk_consent_purpose",
        ),
        ForeignKeyConstraint(
            ["organization_id", "representative_person_id"],
            ["related_person.organization_id", "related_person.id"],
            name="fk_consent_person",
        ),
        UniqueConstraint("organization_id", "student_id", "purpose_id", "version_number", name="uq_consent_version"),
        UniqueConstraint("organization_id", "student_id", "purpose_id", "live_marker", name="uq_consent_live"),
        CheckConstraint(_in("decision", CONSENT_DECISIONS), name="decision"),
        CheckConstraint(_in("given_by_kind", CONSENT_GIVERS), name="giver"),
        CheckConstraint(
            "(given_by_kind = 'STUDENT') = (representative_person_id IS NULL)", name="representative"
        ),
        CheckConstraint("version_number >= 1", name="version_positive"),
        Index("ix_consent_student", "organization_id", "student_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    purpose_id: Mapped[int] = mapped_column(ID)
    version_number: Mapped[int] = mapped_column(Integer)
    decision: Mapped[str] = mapped_column(STATUS)
    given_by_kind: Mapped[str] = mapped_column(STATUS)
    representative_person_id: Mapped[int | None] = mapped_column(ID)
    notice_version: Mapped[str | None] = mapped_column(String(40))
    evidence_reference: Mapped[str | None] = mapped_column(String(160))
    reason: Mapped[str | None] = mapped_column(String(240))
    decided_on: Mapped[date] = mapped_column(Date)
    recorded_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    superseded_at: Mapped[datetime | None] = mapped_column(INSTANT)
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(superseded_at IS NULL, 1, NULL)", persisted=True)
    )


class StudentPrivacyRequest(Tracked, Base):
    """A privacy request about one student (STU-026). Nothing here deletes anything."""

    __tablename__ = "student_privacy_request"
    __table_args__ = (
        _school_fk("fk_privreq_school"),
        _student_fk("fk_privreq_student"),
        ForeignKeyConstraint(
            ["organization_id", "requester_person_id"],
            ["related_person.organization_id", "related_person.id"],
            name="fk_privreq_person",
        ),
        UniqueConstraint("organization_id", "id", name="uq_privreq_org_id"),
        UniqueConstraint("organization_id", "reference", name="uq_privreq_reference"),
        CheckConstraint(_in("category", REQUEST_CATEGORIES), name="category"),
        CheckConstraint(_in("status", REQUEST_STATUSES), name="status"),
        CheckConstraint(_in("requester_kind", CONSENT_GIVERS), name="requester"),
        CheckConstraint("(requester_kind = 'STUDENT') = (requester_person_id IS NULL)", name="requester_person"),
        CheckConstraint("disposition IS NULL OR " + _in("disposition", DISPOSITIONS), name="disposition"),
        CheckConstraint(
            "status NOT IN ('DECIDED', 'COMPLETED')"
            " OR (disposition IS NOT NULL AND decision_reason IS NOT NULL AND decided_by_user_id IS NOT NULL)",
            name="decided",
        ),
        CheckConstraint(
            "status <> 'DECISION_PROPOSED' OR (disposition IS NOT NULL AND decision_reason IS NOT NULL"
            " AND prepared_by_user_id IS NOT NULL AND requires_approval = 1)",
            name="proposed",
        ),
        CheckConstraint(
            "status NOT IN ('DECIDED', 'COMPLETED') OR requires_approval = 0"
            " OR (approved_by_user_id IS NOT NULL AND approved_at IS NOT NULL AND prepared_by_user_id IS NOT NULL)",
            name="approved",
        ),
        CheckConstraint(
            "approved_by_user_id IS NULL OR prepared_by_user_id IS NULL OR approved_by_user_id <> prepared_by_user_id",
            name="distinct_approver",
        ),
        CheckConstraint(
            "status <> 'COMPLETED' OR (completion_evidence IS NOT NULL AND completed_by_user_id IS NOT NULL)",
            name="completed",
        ),
        CheckConstraint(
            "status IN ('SUBMITTED', 'WITHDRAWN') OR (verification_reference IS NOT NULL"
            " AND verified_by_user_id IS NOT NULL)",
            name="verified",
        ),
        Index("ix_privreq_school_status", "organization_id", "school_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    reference: Mapped[str] = mapped_column(String(16))
    category: Mapped[str] = mapped_column(String(24))
    requester_kind: Mapped[str] = mapped_column(STATUS)
    requester_person_id: Mapped[int | None] = mapped_column(ID)
    details: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(STATUS, default="SUBMITTED")
    verification_reference: Mapped[str | None] = mapped_column(String(160))
    verified_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    verified_at: Mapped[datetime | None] = mapped_column(INSTANT)
    disposition: Mapped[str | None] = mapped_column(String(24))
    decision_reason: Mapped[str | None] = mapped_column(String(500))
    retention_assessment: Mapped[str | None] = mapped_column(Text)
    decided_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    decided_at: Mapped[datetime | None] = mapped_column(INSTANT)
    completion_evidence: Mapped[str | None] = mapped_column(String(240))
    completed_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    completed_at: Mapped[datetime | None] = mapped_column(INSTANT)
    submitted_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    prepared_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    prepared_at: Mapped[datetime | None] = mapped_column(INSTANT)
    approved_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    approved_at: Mapped[datetime | None] = mapped_column(INSTANT)
    approval_note: Mapped[str | None] = mapped_column(String(300))


class StudentPrivacyRequestEvent(Created, Base):
    """Every status change of a privacy request, kept."""

    __tablename__ = "student_privacy_request_event"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "request_id"],
            ["student_privacy_request.organization_id", "student_privacy_request.id"],
            name="fk_privreq_event_request",
        ),
        Index("ix_privreq_event_request", "organization_id", "request_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    request_id: Mapped[int] = mapped_column(ID)
    from_status: Mapped[str | None] = mapped_column(STATUS)
    to_status: Mapped[str] = mapped_column(STATUS)
    actor_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    note: Mapped[str | None] = mapped_column(String(300))


class StudentRetentionPolicy(Tracked, Base):
    """A versioned retention rule for one data category. Configuring it deletes nothing."""

    __tablename__ = "student_retention_policy"
    __table_args__ = (
        _school_fk("fk_retention_school"),
        UniqueConstraint(
            "organization_id", "scope_key", "data_category", "policy_version", name="uq_retention_version"
        ),
        UniqueConstraint(
            "organization_id", "scope_key", "data_category", "live_marker", name="uq_retention_live"
        ),
        CheckConstraint(_in("data_category", DATA_CATEGORIES), name="category"),
        CheckConstraint("status IN ('DRAFT', 'REJECTED', 'ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint(_in("clock_start", CLOCK_STARTS), name="clock"),
        CheckConstraint("retention_days IS NULL OR retention_days >= 1", name="days_positive"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        CheckConstraint("CHAR_LENGTH(TRIM(retention_basis)) > 0", name="basis_not_blank"),
        CheckConstraint(
            "status IN ('DRAFT', 'REJECTED')"
            " OR (approval_reference IS NOT NULL AND approved_by_user_id IS NOT NULL AND approved_at IS NOT NULL)",
            name="approved",
        ),
        CheckConstraint(
            "approved_by_user_id IS NULL OR created_by_user_id IS NULL OR approved_by_user_id <> created_by_user_id",
            name="distinct_approver",
        ),
        CheckConstraint(
            "status <> 'REJECTED' OR (rejected_by_user_id IS NOT NULL AND rejected_at IS NOT NULL"
            " AND rejection_reason IS NOT NULL)",
            name="rejected",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int | None] = mapped_column(ID)
    scope_key: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), Computed("COALESCE(school_id, 0)", persisted=True), nullable=True
    )
    data_category: Mapped[str] = mapped_column(String(24))
    policy_version: Mapped[int] = mapped_column(Integer)
    retention_basis: Mapped[str] = mapped_column(String(240))
    retention_days: Mapped[int | None] = mapped_column(Integer)
    clock_start: Mapped[str] = mapped_column(String(24))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="DRAFT")
    approval_reference: Mapped[str | None] = mapped_column(String(160))
    approved_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    approved_at: Mapped[datetime | None] = mapped_column(INSTANT)
    rejected_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    rejected_at: Mapped[datetime | None] = mapped_column(INSTANT)
    rejection_reason: Mapped[str | None] = mapped_column(String(240))
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True)
    )


class StudentRetentionHold(Tracked, Base):
    """A legal or institutional hold on a student's records. Releasing it is recorded, never deleted."""

    __tablename__ = "student_retention_hold"
    __table_args__ = (
        _school_fk("fk_hold_school"),
        _student_fk("fk_hold_student"),
        CheckConstraint("hold_kind IN ('LEGAL', 'INSTITUTIONAL')", name="kind"),
        CheckConstraint("status IN ('ACTIVE', 'RELEASED')", name="status"),
        CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        CheckConstraint(
            "(status = 'RELEASED') = (released_at IS NOT NULL)"
            " AND (status = 'ACTIVE' OR (released_by_user_id IS NOT NULL AND release_reason IS NOT NULL))",
            name="released",
        ),
        Index("ix_hold_student", "organization_id", "student_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    hold_kind: Mapped[str] = mapped_column(STATUS)
    reason: Mapped[str] = mapped_column(String(240))
    reference: Mapped[str | None] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    placed_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    released_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    released_at: Mapped[datetime | None] = mapped_column(INSTANT)
    release_reason: Mapped[str | None] = mapped_column(String(240))
