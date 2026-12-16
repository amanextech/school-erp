"""SQLAlchemy models for private institutional documents, versions, and resource links."""

from __future__ import annotations

from datetime import date, datetime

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
from sqlalchemy.dialects.mysql import BIGINT, INTEGER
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
DOCUMENT_STATUSES = frozenset({"ACTIVE", "ARCHIVED", "RETIRED"})
SCAN_STATUSES = frozenset({"UNSCANNED", "CLEAN", "REJECTED"})
VERIFICATION_STATUSES = frozenset(
    {"INSTITUTION_PROVIDED", "INTERNALLY_REVIEWED", "EXTERNALLY_VERIFIED"}
)
LINK_RESOURCE_KINDS = frozenset({"SCHOOL_AFFILIATION", "INSTITUTIONAL_APPOINTMENT"})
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
            "category IN ('AFFILIATION_EVIDENCE', 'RECOGNITION_CERTIFICATE', 'BUILDING_SAFETY', "
            "'FIRE_SAFETY', 'SANITATION', 'DRINKING_WATER', 'APPOINTMENT_LETTER', 'BRAND_LOGO', "
            "'COMPLIANCE_OTHER', 'CUSTOM')",
            name="category",
        ),
        CheckConstraint(
            "verification_status IN ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="ver_status",
        ),
        CheckConstraint("status IN ('ACTIVE', 'ARCHIVED', 'RETIRED')", name="status"),
        CheckConstraint("expiry_date IS NULL OR effective_from IS NULL OR expiry_date >= effective_from", name="dates"),
        CheckConstraint("current_version_number >= 1", name="ver_positive"),
        CheckConstraint("CHAR_LENGTH(TRIM(title)) > 0", name="not_blank"),
        Index(
            "ix_inst_doc_lookup",
            "organization_id",
            "scope_type",
            "school_id",
            "category",
            "status",
        ),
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
        CheckConstraint(
            "resource_kind IN ('SCHOOL_AFFILIATION', 'INSTITUTIONAL_APPOINTMENT')",
            name="resource_kind",
        ),
        CheckConstraint(
            "(resource_kind = 'SCHOOL_AFFILIATION' AND affiliation_id IS NOT NULL AND appointment_id IS NULL) "
            "OR (resource_kind = 'INSTITUTIONAL_APPOINTMENT' AND appointment_id IS NOT NULL AND affiliation_id IS NULL)",
            name="target",
        ),
        CheckConstraint(
            "link_role IN ('EVIDENCE', 'CERTIFICATE', 'RENEWAL_PROOF', 'APPOINTMENT_LETTER', 'AUTHORIZATION', 'OTHER')",
            name="link_role",
        ),
        Index("ix_inst_doc_link_affil", "organization_id", "affiliation_id"),
        Index("ix_inst_doc_link_appt", "organization_id", "appointment_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    document_id: Mapped[int] = mapped_column(ID)
    document_version_id: Mapped[int] = mapped_column(ID)
    resource_kind: Mapped[str] = mapped_column(String(32))
    affiliation_id: Mapped[int | None] = mapped_column(ID)
    appointment_id: Mapped[int | None] = mapped_column(ID)
    link_role: Mapped[str] = mapped_column(STATUS, default="EVIDENCE")
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
