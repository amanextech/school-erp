"""Pydantic schemas for SCH-021 (Regulatory Profile & Identifiers), SCH-022 (Affiliations), and SCH-028 (Committees)."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class InstitutionalIdentifierCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    identifier_type: str = Field(min_length=1, max_length=24)
    identifier_value: str = Field(min_length=1, max_length=120)
    sensitivity: str | None = Field(
        default=None, max_length=12,
        description="OTHER_INSTITUTIONAL only: PUBLIC or SENSITIVE. Left out, the value is treated as sensitive.",
    )
    issuing_authority: str = Field(min_length=1, max_length=160)
    jurisdiction: str | None = Field(default=None, max_length=80)
    effective_from: date
    effective_to: date | None = None
    change_reason: str = Field(min_length=1, max_length=500)


class InstitutionalIdentifierVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    verification_status: str = Field(min_length=1, max_length=24)
    verification_notes: str | None = Field(default=None, max_length=500)


class InstitutionalIdentifierRetireIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    change_reason: str = Field(min_length=1, max_length=500)


class InstitutionalIdentifierOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    scope_type: str
    school_id: int | None = None
    identifier_type: str
    identifier_value: str = Field(description="Sensitive types are masked unless the caller manages or verifies.")
    value_masked: bool = False
    sensitivity: str | None = None
    issuing_authority: str
    jurisdiction: str | None = None
    verification_status: str
    verified_by_user_id: int | None = None
    verified_at: datetime | None = None
    verification_notes: str | None = None
    effective_from: date
    effective_to: date | None = None
    status: str
    effective_status: str | None = Field(
        default=None,
        description="Derived applicability today: ACTIVE, FUTURE, EXPIRED (effective_to is exclusive), HISTORICAL or RETIRED.",
    )
    change_reason: str
    row_version: int


class InstitutionalIdentifierListOut(BaseModel):
    items: list[InstitutionalIdentifierOut]


class SchoolRegulatoryProfileUpsertIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    establishment_precision: str = Field(min_length=1, max_length=24)
    establishment_year: int | None = Field(default=None, ge=1700, le=2200)
    establishment_date: date | None = None
    management_classification: str | None = Field(default=None, max_length=64)
    school_classification: str | None = Field(default=None, max_length=64)
    regulatory_authorities: list[str] | None = None
    declared_grade_coverage: str | None = Field(default=None, max_length=160)
    change_reason: str = Field(min_length=1, max_length=500)
    expected_row_version: int | None = Field(default=None, ge=1)


class SchoolRegulatoryProfileVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    verification_status: str = Field(min_length=1, max_length=24)
    verification_notes: str | None = Field(default=None, max_length=500)


class SchoolRegulatoryProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    establishment_year: int | None = None
    establishment_date: date | None = None
    establishment_precision: str
    management_classification: str | None = None
    school_classification: str | None = None
    regulatory_authorities_json: list[str] | None = None
    declared_grade_coverage: str | None = None
    verification_status: str
    verified_by_user_id: int | None = None
    verified_at: datetime | None = None
    verification_notes: str | None = None
    change_reason: str
    row_version: int


class SchoolRegulatoryOverviewOut(BaseModel):
    profile: SchoolRegulatoryProfileOut | None = None
    derived_academic_levels: list[str]
    identifiers: list[InstitutionalIdentifierOut]


class SchoolAffiliationCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_kind: str = Field(min_length=1, max_length=24)
    academic_board_id: int | None = Field(default=None, ge=1)
    authority_name: str = Field(min_length=1, max_length=160)
    affiliation_number: str = Field(min_length=1, max_length=100)
    category: str | None = Field(default=None, max_length=80)
    applicable_levels: list[str] | None = None
    effective_from: date
    valid_until: date | None = None
    renewal_due_on: date | None = None
    conditions_text: str | None = Field(default=None, max_length=1000)
    supporting_doc_ref: str | None = Field(
        default=None,
        max_length=240,
        description="Deprecated and refused: any non-empty value returns 422. Attach evidence through institutional document links.",
    )
    change_reason: str = Field(min_length=1, max_length=500)


class SchoolAffiliationRenewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    effective_from: date
    valid_until: date | None = None
    renewal_due_on: date | None = None
    conditions_text: str | None = Field(default=None, max_length=1000)
    supporting_doc_ref: str | None = Field(
        default=None,
        max_length=240,
        description="Deprecated and refused: any non-empty value returns 422. Attach evidence through institutional document links.",
    )
    change_reason: str = Field(min_length=1, max_length=500)


class SchoolAffiliationActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    change_reason: str | None = Field(default=None, max_length=500)


class SchoolAffiliationVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    verification_status: str = Field(min_length=1, max_length=24)


class SchoolAffiliationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    record_kind: str
    academic_board_id: int | None = None
    authority_name: str
    affiliation_number: str
    category: str | None = None
    applicable_levels_json: list[str] | None = None
    effective_from: date
    valid_until: date | None = None
    renewal_due_on: date | None = None
    conditions_text: str | None = None
    supporting_doc_ref: str | None = Field(
        default=None, description="Legacy free-text reference kept for history only; never authoritative evidence."
    )
    verification_status: str
    verified_by_user_id: int | None = None
    verified_at: datetime | None = None
    status: str
    effective_status: str | None = Field(
        default=None,
        description="Derived applicability today: ACTIVE, FUTURE, EXPIRED (valid_until is inclusive), or the stored status.",
    )
    superseded_by_id: int | None = None
    change_reason: str
    row_version: int


class SchoolAffiliationListOut(BaseModel):
    items: list[SchoolAffiliationOut]


class InstitutionalBodyCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    body_type: str = Field(min_length=1, max_length=24)
    description: str | None = Field(default=None, max_length=500)


class InstitutionalBodyUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    status: str | None = Field(default=None, max_length=24)


class InstitutionalBodyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    scope_type: str
    school_id: int | None = None
    body_code: str
    name: str
    body_type: str
    description: str | None = None
    status: str
    row_version: int


class InstitutionalBodyListOut(BaseModel):
    items: list[InstitutionalBodyOut]


class InstitutionalPersonCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    person_type: str = Field(min_length=1, max_length=24)
    membership_id: int | None = Field(default=None, ge=1)
    full_name: str = Field(min_length=1, max_length=160)
    contact_email: str | None = Field(default=None, max_length=254)
    contact_phone: str | None = Field(default=None, max_length=32)
    notes: str | None = Field(default=None, max_length=300)


class InstitutionalPersonOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    person_type: str
    membership_id: int | None = None
    full_name: str
    contact_email: str | None = None
    contact_phone: str | None = None
    notes: str | None = None
    status: str
    row_version: int


class InstitutionalPersonListOut(BaseModel):
    items: list[InstitutionalPersonOut]


class InstitutionalAppointmentCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    person_id: int = Field(ge=1)
    designation: str = Field(min_length=1, max_length=100)
    is_office_bearer: bool = False
    appointed_on: date
    effective_from: date
    effective_to: date | None = None
    tenure_label: str | None = Field(default=None, max_length=80)
    supporting_doc_ref: str | None = Field(
        default=None,
        max_length=240,
        description="Deprecated and refused: any non-empty value returns 422. Attach evidence through institutional document links.",
    )


class InstitutionalAppointmentEndIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    effective_to: date
    end_reason: str = Field(min_length=1, max_length=300)


class InstitutionalAppointmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    body_id: int
    person_id: int
    designation: str
    is_office_bearer: bool
    appointed_on: date
    effective_from: date
    effective_to: date | None = None
    tenure_label: str | None = None
    supporting_doc_ref: str | None = None
    end_reason: str | None = None
    status: str
    row_version: int


class InstitutionalAppointmentListOut(BaseModel):
    items: list[InstitutionalAppointmentOut]
