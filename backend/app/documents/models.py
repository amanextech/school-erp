"""SQLAlchemy models for private institutional documents, versions, and resource links."""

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
from sqlalchemy.dialects.mysql import BIGINT, INTEGER, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked

DOCUMENT_CATEGORIES = frozenset(
    {
        "AFFILIATION_EVIDENCE",
        "RECOGNITION_CERTIFICATE",
        "BUILDING_SAFETY",
        "FIRE_SAFETY",
        "SANITATION",
        "DRINKING_WATER",
        "APPOINTMENT_LETTER",
        "BRAND_LOGO",
        "COMPLIANCE_OTHER",
        "CUSTOM",
    }
)
# TRUST-017: the Trust-scope classification. These are organizational aids, never a statement that a
# document is mandatory for every legal entity. School documents keep the set above.
TRUST_DOCUMENT_CATEGORIES = frozenset(
    {
        "LEGAL_REGISTRATION",
        "TRUST_DEED",
        "TAX_STATUTORY",
        "GOVERNANCE_EVIDENCE",
        "REGULATORY_CERTIFICATE",
        "FINANCIAL_COMPLIANCE",
        "INSURANCE",
        "GENERAL_INSTITUTIONAL",
        "BRAND_LOGO",
        "CUSTOM",
    }
)
VALIDITY_ENTRY_KINDS = frozenset({"RENEWAL", "CORRECTION"})
DOCUMENT_STATUSES = frozenset({"ACTIVE", "ARCHIVED", "RETIRED"})
SCAN_STATUSES = frozenset({"UNSCANNED", "CLEAN", "REJECTED"})
VERIFICATION_STATUSES = frozenset(
    {"INSTITUTION_PROVIDED", "INTERNALLY_REVIEWED", "EXTERNALLY_VERIFIED"}
)
LINK_RESOURCE_KINDS = frozenset(
    {
        "SCHOOL_AFFILIATION",
        "INSTITUTIONAL_APPOINTMENT",
        "LEGAL_PROFILE",
        "GOVERNING_BODY",
        "GOVERNANCE_MEMBER",
        "COMPLIANCE_REQUIREMENT",
    }
)
TRUST_LINK_KINDS = frozenset({"LEGAL_PROFILE", "GOVERNING_BODY", "GOVERNANCE_MEMBER", "INSTITUTIONAL_APPOINTMENT"})
LINK_ROLES = frozenset(
    {"EVIDENCE", "CERTIFICATE", "RENEWAL_PROOF", "APPOINTMENT_LETTER", "AUTHORIZATION", "OTHER"}
)


class InstitutionalDocument(Tracked, Base):
    """Institutional document & compliance register metadata (OPS-006 / SCH-029)."""

    __tablename__ = "institutional_document"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_inst_doc_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "responsible_membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_inst_doc_resp_member",
        ),
        UniqueConstraint("organization_id", "id", name="uq_inst_doc_org_id"),
        ForeignKeyConstraint(
            ["organization_id", "id", "current_version_id"],
            [
                "institutional_document_version.organization_id",
                "institutional_document_version.document_id",
                "institutional_document_version.id",
            ],
            name="fk_inst_doc_curr_ver",
            use_alter=True,
        ),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint(
            "(scope_type = 'SCHOOL' AND category IN ('AFFILIATION_EVIDENCE', 'RECOGNITION_CERTIFICATE', "
            "'BUILDING_SAFETY', 'FIRE_SAFETY', 'SANITATION', 'DRINKING_WATER', 'APPOINTMENT_LETTER', "
            "'BRAND_LOGO', 'COMPLIANCE_OTHER', 'CUSTOM')) "
            "OR (scope_type = 'TENANT' AND category IN ('LEGAL_REGISTRATION', 'TRUST_DEED', 'TAX_STATUTORY', "
            "'GOVERNANCE_EVIDENCE', 'REGULATORY_CERTIFICATE', 'FINANCIAL_COMPLIANCE', 'INSURANCE', "
            "'GENERAL_INSTITUTIONAL', 'BRAND_LOGO', 'CUSTOM'))",
            name="scope_category",
        ),
        CheckConstraint(
            "scope_type = 'SCHOOL' OR category <> 'CUSTOM' "
            "OR (category_label IS NOT NULL AND CHAR_LENGTH(TRIM(category_label)) > 0)",
            name="custom_label",
        ),
        CheckConstraint(
            "verification_status IN ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="ver_status",
        ),
        CheckConstraint("status IN ('ACTIVE', 'ARCHIVED', 'RETIRED')", name="status"),
        CheckConstraint("expiry_date IS NULL OR effective_from IS NULL OR expiry_date >= effective_from", name="dates"),
        CheckConstraint("current_version_number >= 0", name="ver_nonneg"),
        CheckConstraint("CHAR_LENGTH(TRIM(title)) > 0", name="not_blank"),
        Index(
            "ix_inst_doc_lookup",
            "organization_id",
            "scope_type",
            "school_id",
            "category",
            "status",
        ),
        Index("ix_inst_doc_expiry", "organization_id", "scope_type", "status", "expiry_date"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    scope_type: Mapped[str] = mapped_column(STATUS)
    school_id: Mapped[int | None] = mapped_column(ID)
    scope_key: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True),
        Computed("IF(scope_type = 'TENANT', 0, school_id)", persisted=True),
        nullable=True,
    )
    category: Mapped[str] = mapped_column(String(40))
    category_label: Mapped[str | None] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(String(500))
    title: Mapped[str] = mapped_column(String(200))
    issuing_authority: Mapped[str | None] = mapped_column(String(160))
    reference_number: Mapped[str | None] = mapped_column(String(100))
    issue_date: Mapped[date | None] = mapped_column(Date)
    effective_from: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    renewal_due_on: Mapped[date | None] = mapped_column(Date)
    renewal_reminder_days: Mapped[int | None] = mapped_column(INTEGER(unsigned=True))
    responsible_membership_id: Mapped[int | None] = mapped_column(ID)
    retention_classification: Mapped[str] = mapped_column(String(40), default="STANDARD_INSTITUTIONAL")
    current_version_id: Mapped[int | None] = mapped_column(ID)
    current_version_number: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    verification_status: Mapped[str] = mapped_column(STATUS, default="INSTITUTION_PROVIDED")
    verified_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    verified_at: Mapped[datetime | None] = mapped_column(INSTANT)
    verification_notes: Mapped[str | None] = mapped_column(String(500))
    conditions_text: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class InstitutionalDocumentVersion(Tracked, Base):
    """Immutable versioned file metadata pointing to opaque private storage."""

    __tablename__ = "institutional_document_version"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["institutional_document.organization_id", "institutional_document.id"],
            name="fk_inst_doc_ver_doc",
        ),
        UniqueConstraint("organization_id", "id", name="uq_inst_doc_ver_org_id"),
        UniqueConstraint("organization_id", "document_id", "id", name="uq_inst_doc_ver_org_doc_id"),
        UniqueConstraint("organization_id", "document_id", "version_number", name="uq_inst_doc_ver_num"),
        UniqueConstraint("storage_key", name="uq_inst_doc_ver_storage_key"),
        CheckConstraint("version_number >= 1", name="ver_positive"),
        CheckConstraint("file_size_bytes >= 1", name="size_positive"),
        CheckConstraint("scan_status IN ('UNSCANNED', 'CLEAN', 'REJECTED')", name="scan_status"),
        CheckConstraint(
            "verification_status IN ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="ver_status",
        ),
        CheckConstraint("CHAR_LENGTH(TRIM(change_reason)) > 0", name="not_blank"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    document_id: Mapped[int] = mapped_column(ID)
    version_number: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    original_filename: Mapped[str] = mapped_column(String(255))
    display_filename: Mapped[str] = mapped_column(String(160))
    storage_key: Mapped[str] = mapped_column(String(128))
    media_type: Mapped[str] = mapped_column(String(100))
    file_size_bytes: Mapped[int] = mapped_column(BIGINT(unsigned=True))
    sha256_hex: Mapped[str] = mapped_column(String(64))
    scan_status: Mapped[str] = mapped_column(STATUS, default="UNSCANNED")
    verification_status: Mapped[str] = mapped_column(STATUS, default="INSTITUTION_PROVIDED")
    verified_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    verified_at: Mapped[datetime | None] = mapped_column(INSTANT)
    change_reason: Mapped[str] = mapped_column(String(500))
    uploaded_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class InstitutionalDocumentLink(Tracked, Base):
    """Validated association between a document version and an affiliation or appointment."""

    __tablename__ = "institutional_document_link"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_inst_doc_link_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["institutional_document.organization_id", "institutional_document.id"],
            name="fk_inst_doc_link_doc",
        ),
        ForeignKeyConstraint(
            ["organization_id", "document_id", "document_version_id"],
            [
                "institutional_document_version.organization_id",
                "institutional_document_version.document_id",
                "institutional_document_version.id",
            ],
            name="fk_inst_doc_link_ver",
        ),
        ForeignKeyConstraint(
            ["organization_id", "affiliation_id"],
            ["school_affiliation.organization_id", "school_affiliation.id"],
            name="fk_inst_doc_link_affil",
        ),
        ForeignKeyConstraint(
            ["organization_id", "appointment_id"],
            ["institutional_appointment.organization_id", "institutional_appointment.id"],
            name="fk_inst_doc_link_appt",
        ),
        ForeignKeyConstraint(
            ["organization_id", "legal_profile_id"],
            ["organization_legal_profile.organization_id", "organization_legal_profile.id"],
            name="fk_inst_doc_link_legal",
        ),
        ForeignKeyConstraint(
            ["organization_id", "body_id"],
            ["institutional_body.organization_id", "institutional_body.id"],
            name="fk_inst_doc_link_body",
        ),
        ForeignKeyConstraint(
            ["organization_id", "person_id"],
            ["institutional_person.organization_id", "institutional_person.id"],
            name="fk_inst_doc_link_person",
        ),
        CheckConstraint(
            "resource_kind IN ('SCHOOL_AFFILIATION', 'INSTITUTIONAL_APPOINTMENT', 'LEGAL_PROFILE', "
            "'GOVERNING_BODY', 'GOVERNANCE_MEMBER', 'COMPLIANCE_REQUIREMENT')",
            name="resource_kind",
        ),
        CheckConstraint(
            "(resource_kind = 'SCHOOL_AFFILIATION' AND affiliation_id IS NOT NULL AND appointment_id IS NULL "
            "AND legal_profile_id IS NULL AND body_id IS NULL AND person_id IS NULL AND requirement_id IS NULL) "
            "OR (resource_kind = 'INSTITUTIONAL_APPOINTMENT' AND appointment_id IS NOT NULL AND affiliation_id IS NULL "
            "AND legal_profile_id IS NULL AND body_id IS NULL AND person_id IS NULL AND requirement_id IS NULL) "
            "OR (resource_kind = 'LEGAL_PROFILE' AND legal_profile_id IS NOT NULL AND affiliation_id IS NULL "
            "AND appointment_id IS NULL AND body_id IS NULL AND person_id IS NULL AND requirement_id IS NULL) "
            "OR (resource_kind = 'GOVERNING_BODY' AND body_id IS NOT NULL AND affiliation_id IS NULL "
            "AND appointment_id IS NULL AND legal_profile_id IS NULL AND person_id IS NULL AND requirement_id IS NULL) "
            "OR (resource_kind = 'GOVERNANCE_MEMBER' AND person_id IS NOT NULL AND affiliation_id IS NULL "
            "AND appointment_id IS NULL AND legal_profile_id IS NULL AND body_id IS NULL AND requirement_id IS NULL) "
            "OR (resource_kind = 'COMPLIANCE_REQUIREMENT' AND requirement_id IS NOT NULL AND affiliation_id IS NULL "
            "AND appointment_id IS NULL AND legal_profile_id IS NULL AND body_id IS NULL AND person_id IS NULL)",
            name="target",
        ),
        CheckConstraint(
            "resource_kind = 'INSTITUTIONAL_APPOINTMENT' "
            "OR (resource_kind IN ('SCHOOL_AFFILIATION', 'COMPLIANCE_REQUIREMENT') AND school_id IS NOT NULL) "
            "OR (resource_kind IN ('LEGAL_PROFILE', 'GOVERNING_BODY', 'GOVERNANCE_MEMBER') AND school_id IS NULL)",
            name="scope_target",
        ),
        # A link is ended, never deleted; only School evidence associations can be ended.
        CheckConstraint(
            "(removed_at IS NULL AND removed_by_user_id IS NULL AND removal_reason IS NULL) "
            "OR (removed_at IS NOT NULL AND removed_by_user_id IS NOT NULL AND removal_reason IS NOT NULL "
            "AND CHAR_LENGTH(TRIM(removal_reason)) > 0 "
            "AND resource_kind IN ('SCHOOL_AFFILIATION', 'COMPLIANCE_REQUIREMENT'))",
            name="removal",
        ),
        ForeignKeyConstraint(
            ["organization_id", "requirement_id"],
            ["compliance_requirement.organization_id", "compliance_requirement.id"],
            name="fk_inst_doc_link_req",
        ),
        CheckConstraint(
            "link_role IN ('EVIDENCE', 'CERTIFICATE', 'RENEWAL_PROOF', 'APPOINTMENT_LETTER', 'AUTHORIZATION', 'OTHER')",
            name="link_role",
        ),
        Index("ix_inst_doc_link_affil", "organization_id", "affiliation_id"),
        Index("ix_inst_doc_link_appt", "organization_id", "appointment_id"),
        Index("ix_inst_doc_link_legal", "organization_id", "legal_profile_id"),
        Index("ix_inst_doc_link_body", "organization_id", "body_id"),
        Index("ix_inst_doc_link_person", "organization_id", "person_id"),
        Index("ix_inst_doc_link_req", "organization_id", "requirement_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int | None] = mapped_column(ID)  # NULL for a Trust-scope link (TRUST-017)
    document_id: Mapped[int] = mapped_column(ID)
    document_version_id: Mapped[int | None] = mapped_column(ID)  # NULL: the link is to the document, not one version
    resource_kind: Mapped[str] = mapped_column(String(32))
    affiliation_id: Mapped[int | None] = mapped_column(ID)
    appointment_id: Mapped[int | None] = mapped_column(ID)
    legal_profile_id: Mapped[int | None] = mapped_column(ID)
    body_id: Mapped[int | None] = mapped_column(ID)
    person_id: Mapped[int | None] = mapped_column(ID)
    requirement_id: Mapped[int | None] = mapped_column(ID)
    removed_at: Mapped[datetime | None] = mapped_column(INSTANT)
    removed_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id", name="fk_inst_doc_link_remover"))
    removal_reason: Mapped[str | None] = mapped_column(String(500))
    link_role: Mapped[str] = mapped_column(STATUS, default="EVIDENCE")
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class InstitutionalDocumentValidity(Tracked, Base):
    """Append-only history of a document's registration and validity details (TRUST-017).

    Each renewal or correction keeps the details it replaced, so earlier validity periods are never
    lost or silently rewritten. File versions are kept separately by ``InstitutionalDocumentVersion``.
    """

    __tablename__ = "institutional_document_validity"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["institutional_document.organization_id", "institutional_document.id"],
            name="fk_inst_doc_validity_doc",
        ),
        ForeignKeyConstraint(
            ["organization_id", "document_id", "previous_version_id"],
            [
                "institutional_document_version.organization_id",
                "institutional_document_version.document_id",
                "institutional_document_version.id",
            ],
            name="fk_inst_doc_validity_prev",
        ),
        ForeignKeyConstraint(
            ["organization_id", "document_id", "new_version_id"],
            [
                "institutional_document_version.organization_id",
                "institutional_document_version.document_id",
                "institutional_document_version.id",
            ],
            name="fk_inst_doc_validity_new",
        ),
        UniqueConstraint("organization_id", "document_id", "entry_no", name="uq_inst_doc_validity_no"),
        CheckConstraint("entry_kind IN ('RENEWAL', 'CORRECTION')", name="kind"),
        CheckConstraint("entry_no >= 1", name="entry_positive"),
        CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="not_blank"),
        CheckConstraint(
            "entry_kind <> 'RENEWAL' OR renewed_on IS NOT NULL",
            name="renewal_date",
        ),
        CheckConstraint(
            "new_expiry_date IS NULL OR new_effective_from IS NULL OR new_expiry_date >= new_effective_from",
            name="new_dates",
        ),
        Index("ix_inst_doc_validity_doc", "organization_id", "document_id", "entry_no"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id", name="fk_inst_doc_validity_org"))
    document_id: Mapped[int] = mapped_column(ID)
    entry_no: Mapped[int] = mapped_column(INTEGER(unsigned=True))
    entry_kind: Mapped[str] = mapped_column(STATUS)
    recorded_on: Mapped[date] = mapped_column(Date)
    renewed_on: Mapped[date | None] = mapped_column(Date)
    renewal_reference: Mapped[str | None] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(String(500))
    previous_reference_number: Mapped[str | None] = mapped_column(String(100))
    previous_issue_date: Mapped[date | None] = mapped_column(Date)
    previous_effective_from: Mapped[date | None] = mapped_column(Date)
    previous_expiry_date: Mapped[date | None] = mapped_column(Date)
    previous_renewal_due_on: Mapped[date | None] = mapped_column(Date)
    previous_version_id: Mapped[int | None] = mapped_column(ID)
    new_reference_number: Mapped[str | None] = mapped_column(String(100))
    new_issue_date: Mapped[date | None] = mapped_column(Date)
    new_effective_from: Mapped[date | None] = mapped_column(Date)
    new_expiry_date: Mapped[date | None] = mapped_column(Date)
    new_renewal_due_on: Mapped[date | None] = mapped_column(Date)
    new_version_id: Mapped[int | None] = mapped_column(ID)
    recorded_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id", name="fk_inst_doc_validity_user"))


REQUIREMENT_DESIGNATIONS = frozenset({"MANDATORY", "RECOMMENDED", "NOT_APPLICABLE"})
REQUIREMENT_STATUSES = frozenset({"DRAFT", "ACTIVE", "RETIRED"})


class ComplianceRequirement(Tracked, Base):
    """A document a School is expected to hold (SCH-029). Defined by the Trust for every School
    (``school_id`` NULL) or by one School. An active definition is never edited: it is superseded by a
    new row with the same code, or retired."""

    __tablename__ = "compliance_requirement"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_compliance_req_school",
        ),
        UniqueConstraint("organization_id", "id", name="uq_compliance_req_org_id"),
        ForeignKeyConstraint(
            ["organization_id", "supersedes_id"],
            ["compliance_requirement.organization_id", "compliance_requirement.id"],
            name="fk_compliance_req_supersedes",
        ),
        CheckConstraint("designation IN ('MANDATORY', 'RECOMMENDED', 'NOT_APPLICABLE')", name="designation"),
        # Only a School may declare a requirement not applicable to itself.
        CheckConstraint("designation <> 'NOT_APPLICABLE' OR school_id IS NOT NULL", name="not_applicable_scope"),
        CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(requirement_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0 "
            "AND CHAR_LENGTH(TRIM(change_reason)) > 0",
            name="not_blank",
        ),
        Index("ix_compliance_req_code", "organization_id", "school_id", "requirement_code", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id", name="fk_compliance_req_org"))
    school_id: Mapped[int | None] = mapped_column(ID)
    requirement_code: Mapped[str] = mapped_column(VARCHAR(40, charset="utf8mb4", collation="utf8mb4_nopad_bin"))
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(String(500))
    category: Mapped[str] = mapped_column(String(40))
    designation: Mapped[str] = mapped_column(STATUS)
    verification_required: Mapped[bool] = mapped_column(Boolean)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="DRAFT")
    supersedes_id: Mapped[int | None] = mapped_column(ID)
    change_reason: Mapped[str] = mapped_column(String(500))
    created_by_user_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("user_account.id", name="fk_compliance_req_creator")
    )
