"""SQLAlchemy models for SCH-021, SCH-022, and SCH-028 (shared institutional bodies)."""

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
    text,
)
from sqlalchemy.dialects.mysql import BIGINT, SMALLINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked

IDENTIFIER_TYPES = frozenset(
    {
        "UDISE_PLUS",
        "BOARD_SCHOOL_CODE",
        "AFFILIATION_NO",
        "RECOGNITION_NO",
        "TRUST_REG_NO",
        "TAX_PAN",
        "TAX_TAN",
        "TAX_80G",
        "TAX_12A",
        "TAX_GSTIN",
        "FCRA_REG_NO",
        "CSR1_REG_NO",
        "OTHER_INSTITUTIONAL",
    }
)
VERIFICATION_STATUSES = frozenset(
    {"INSTITUTION_PROVIDED", "INTERNALLY_REVIEWED", "EXTERNALLY_VERIFIED"}
)
IDENTIFIER_STATUSES = frozenset({"ACTIVE", "HISTORICAL", "RETIRED"})
ESTABLISHMENT_PRECISIONS = frozenset({"YEAR_ONLY", "EXACT_DATE", "UNKNOWN"})
AFFILIATION_KINDS = frozenset({"AFFILIATION", "RECOGNITION"})
AFFILIATION_STATUSES = frozenset({"DRAFT", "ACTIVE", "RENEWED", "EXPIRED", "RETIRED"})
BODY_TYPES = frozenset(
    {
        "SMC",
        "PTA",
        "ACADEMIC_COMMITTEE",
        "DISCIPLINARY_COMMITTEE",
        "FINANCE_COMMITTEE",
        "GOVERNING_BODY",
        "BOARD_OF_TRUSTEES",
        "MANAGING_COMMITTEE",
        "ADVISORY_BODY",
        "CUSTOM",
    }
)
BODY_STATUSES = frozenset({"ACTIVE", "INACTIVE", "RETIRED"})
PERSON_TYPES = frozenset({"INSTITUTIONAL_MEMBER", "EXTERNAL_PERSON"})
APPOINTMENT_STATUSES = frozenset({"ACTIVE", "ENDED", "CANCELLED"})


class InstitutionalIdentifier(Tracked, Base):
    """Reusable typed external identifier for Schools (SCH-021) and future Trust records."""

    __tablename__ = "institutional_identifier"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_inst_id_school",
        ),
        UniqueConstraint(
            "organization_id",
            "scope_key",
            "identifier_type",
            "identifier_value",
            "effective_from",
            name="uq_inst_id_scope_val_eff",
        ),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint(
            "identifier_type IN ('UDISE_PLUS', 'BOARD_SCHOOL_CODE', 'AFFILIATION_NO', 'RECOGNITION_NO', "
            "'TRUST_REG_NO', 'TAX_PAN', 'TAX_TAN', 'TAX_80G', 'TAX_12A', 'TAX_GSTIN', 'FCRA_REG_NO', "
            "'CSR1_REG_NO', 'OTHER_INSTITUTIONAL')",
            name="type",
        ),
        CheckConstraint(
            "verification_status IN ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="ver_status",
        ),
        CheckConstraint("status IN ('ACTIVE', 'HISTORICAL', 'RETIRED')", name="status"),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        CheckConstraint(
            "sensitivity IS NULL OR (identifier_type = 'OTHER_INSTITUTIONAL' AND sensitivity IN ('PUBLIC', 'SENSITIVE'))",
            name="sensitivity",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(identifier_value)) > 0 AND CHAR_LENGTH(TRIM(issuing_authority)) > 0 "
            "AND CHAR_LENGTH(TRIM(change_reason)) > 0",
            name="not_blank",
        ),
        Index(
            "ix_inst_id_lookup",
            "organization_id",
            "scope_type",
            "school_id",
            "identifier_type",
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
    identifier_type: Mapped[str] = mapped_column(STATUS)
    identifier_value: Mapped[str] = mapped_column(String(120))
    # Only for OTHER_INSTITUTIONAL; NULL is handled as sensitive.
    sensitivity: Mapped[str | None] = mapped_column(String(12))
    issuing_authority: Mapped[str] = mapped_column(String(160))
    jurisdiction: Mapped[str | None] = mapped_column(String(80))
    verification_status: Mapped[str] = mapped_column(STATUS, default="INSTITUTION_PROVIDED")
    verified_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    verified_at: Mapped[datetime | None] = mapped_column(INSTANT)
    verification_notes: Mapped[str | None] = mapped_column(String(500))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    change_reason: Mapped[str] = mapped_column(String(500))
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class SchoolRegulatoryProfile(Tracked, Base):
    """School statutory & regulatory profile extending School without duplicating identity (SCH-021)."""

    __tablename__ = "school_regulatory_profile"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_reg_profile_school",
        ),
        UniqueConstraint("organization_id", "school_id", name="uq_reg_profile_school"),
        CheckConstraint(
            "establishment_precision IN ('YEAR_ONLY', 'EXACT_DATE', 'UNKNOWN')",
            name="est_prec",
        ),
        CheckConstraint(
            "establishment_year IS NULL OR (establishment_year >= 1700 AND establishment_year <= 2200)",
            name="est_year",
        ),
        CheckConstraint(
            "verification_status IN ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="ver_status",
        ),
        CheckConstraint("CHAR_LENGTH(TRIM(change_reason)) > 0", name="not_blank"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    establishment_year: Mapped[int | None] = mapped_column(SMALLINT(unsigned=True))
    establishment_date: Mapped[date | None] = mapped_column(Date)
    establishment_precision: Mapped[str] = mapped_column(STATUS, default="UNKNOWN")
    management_classification: Mapped[str | None] = mapped_column(String(64))
    school_classification: Mapped[str | None] = mapped_column(String(64))
    regulatory_authorities_json: Mapped[list[str] | None] = mapped_column(JSON)
    declared_grade_coverage: Mapped[str | None] = mapped_column(String(160))
    verification_status: Mapped[str] = mapped_column(STATUS, default="INSTITUTION_PROVIDED")
    verified_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    verified_at: Mapped[datetime | None] = mapped_column(INSTANT)
    verification_notes: Mapped[str | None] = mapped_column(String(500))
    change_reason: Mapped[str] = mapped_column(String(500))
    updated_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class SchoolAffiliation(Tracked, Base):
    """Official School board affiliation and recognition history (SCH-022)."""

    __tablename__ = "school_affiliation"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_school_affiliation_school",
        ),
        ForeignKeyConstraint(
            ["academic_board_id"],
            ["academic_board.id"],
            name="fk_school_affiliation_board",
        ),
        UniqueConstraint("organization_id", "school_id", "id", name="uq_school_affiliation_scope_id"),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "superseded_by_id"],
            ["school_affiliation.organization_id", "school_affiliation.school_id", "school_affiliation.id"],
            name="fk_school_affiliation_superseded",
        ),
        UniqueConstraint("organization_id", "id", name="uq_school_affiliation_org_id"),
        CheckConstraint("record_kind IN ('AFFILIATION', 'RECOGNITION')", name="kind"),
        CheckConstraint(
            "verification_status IN ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="ver_status",
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'ACTIVE', 'RENEWED', 'EXPIRED', 'RETIRED')",
            name="status",
        ),
        CheckConstraint("valid_until IS NULL OR valid_until >= effective_from", name="dates"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(authority_name)) > 0 AND CHAR_LENGTH(TRIM(affiliation_number)) > 0 "
            "AND CHAR_LENGTH(TRIM(change_reason)) > 0",
            name="not_blank",
        ),
        Index(
            "ix_school_affiliation_lookup",
            "organization_id",
            "school_id",
            "record_kind",
            "status",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    record_kind: Mapped[str] = mapped_column(STATUS)
    academic_board_id: Mapped[int | None] = mapped_column(ID)
    authority_name: Mapped[str] = mapped_column(String(160))
    affiliation_number: Mapped[str] = mapped_column(String(100))
    category: Mapped[str | None] = mapped_column(String(80))
    applicable_levels_json: Mapped[list[str] | None] = mapped_column(JSON)
    effective_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)
    renewal_due_on: Mapped[date | None] = mapped_column(Date)
    conditions_text: Mapped[str | None] = mapped_column(String(1000))
    supporting_doc_ref: Mapped[str | None] = mapped_column(String(240))
    verification_status: Mapped[str] = mapped_column(STATUS, default="INSTITUTION_PROVIDED")
    verified_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    verified_at: Mapped[datetime | None] = mapped_column(INSTANT)
    status: Mapped[str] = mapped_column(STATUS, default="DRAFT")
    superseded_by_id: Mapped[int | None] = mapped_column(ID)
    change_reason: Mapped[str] = mapped_column(String(500))
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class InstitutionalBody(Tracked, Base):
    """Shared School committee and future Trust governing-body definition (SCH-028)."""

    __tablename__ = "institutional_body"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_inst_body_school",
        ),
        UniqueConstraint("organization_id", "id", name="uq_inst_body_org_id"),
        UniqueConstraint("organization_id", "scope_key", "body_code", name="uq_inst_body_code"),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint(
            "body_type IN ('SMC', 'PTA', 'ACADEMIC_COMMITTEE', 'DISCIPLINARY_COMMITTEE', "
            "'FINANCE_COMMITTEE', 'GOVERNING_BODY', 'BOARD_OF_TRUSTEES', 'MANAGING_COMMITTEE', "
            "'ADVISORY_BODY', 'CUSTOM')",
            name="type",
        ),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE', 'RETIRED')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(body_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        Index("ix_inst_body_lookup", "organization_id", "scope_type", "school_id", "status"),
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
    body_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    body_type: Mapped[str] = mapped_column(STATUS)
    description: Mapped[str | None] = mapped_column(String(500))
    established_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class InstitutionalPerson(Tracked, Base):
    """Person reference for committee/body appointments (member or external, no ERP account required)."""

    __tablename__ = "institutional_person"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_inst_person_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_inst_person_membership",
        ),
        UniqueConstraint("organization_id", "id", name="uq_inst_person_org_id"),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint(
            "(person_type = 'INSTITUTIONAL_MEMBER' AND membership_id IS NOT NULL) "
            "OR (person_type = 'EXTERNAL_PERSON' AND membership_id IS NULL)",
            name="person_type",
        ),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint("CHAR_LENGTH(TRIM(full_name)) > 0", name="not_blank"),
        Index("ix_inst_person_org", "organization_id", "scope_type", "school_id", "person_type", "membership_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    scope_type: Mapped[str] = mapped_column(STATUS, default="SCHOOL")
    school_id: Mapped[int | None] = mapped_column(ID)
    person_type: Mapped[str] = mapped_column(STATUS)
    membership_id: Mapped[int | None] = mapped_column(ID)
    full_name: Mapped[str] = mapped_column(String(160))
    contact_email: Mapped[str | None] = mapped_column(String(254))
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    notes: Mapped[str | None] = mapped_column(String(300))
    occupation: Mapped[str | None] = mapped_column(String(120))
    correspondence_address: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")


class InstitutionalAppointment(Tracked, Base):
    """Effective-dated appointment to an InstitutionalBody (never grants ERP authorization)."""

    __tablename__ = "institutional_appointment"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "body_id"],
            ["institutional_body.organization_id", "institutional_body.id"],
            name="fk_inst_appt_body",
        ),
        ForeignKeyConstraint(
            ["organization_id", "person_id"],
            ["institutional_person.organization_id", "institutional_person.id"],
            name="fk_inst_appt_person",
        ),
        UniqueConstraint("organization_id", "id", name="uq_inst_appt_org_id"),
        CheckConstraint("status IN ('ACTIVE', 'ENDED', 'CANCELLED')", name="status"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        CheckConstraint("CHAR_LENGTH(TRIM(designation)) > 0", name="not_blank"),
        CheckConstraint(
            "(status = 'ACTIVE' AND cessation_kind IS NULL) "
            "OR (status = 'ENDED' AND (cessation_kind IS NULL OR cessation_kind IN "
            "('RESIGNED', 'REMOVED', 'TENURE_COMPLETED'))) "
            "OR (status = 'CANCELLED' AND cessation_kind = 'CANCELLED')",
            name="cessation",
        ),
        CheckConstraint(
            "(is_authorized_representative = 1 AND representation_purpose IS NOT NULL "
            "AND CHAR_LENGTH(TRIM(representation_purpose)) > 0) "
            "OR (is_authorized_representative = 0 AND representation_purpose IS NULL)",
            name="representative",
        ),
        Index("ix_inst_appt_lookup", "organization_id", "body_id", "person_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    body_id: Mapped[int] = mapped_column(ID)
    person_id: Mapped[int] = mapped_column(ID)
    designation: Mapped[str] = mapped_column(String(100))
    is_office_bearer: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    appointed_on: Mapped[date] = mapped_column(Date)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    tenure_label: Mapped[str | None] = mapped_column(String(80))
    supporting_doc_ref: Mapped[str | None] = mapped_column(String(240))
    end_reason: Mapped[str | None] = mapped_column(String(300))
    appointment_reference: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(String(500))
    is_authorized_representative: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    representation_purpose: Mapped[str | None] = mapped_column(String(300))
    planned_effective_to: Mapped[date | None] = mapped_column(Date)
    cessation_kind: Mapped[str | None] = mapped_column(STATUS)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
