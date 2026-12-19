"""Pydantic schemas for TRUST-015 (Legal Entity & Registration Profile)."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.api.governance_schemas import (
    InstitutionalIdentifierCreateIn,
    InstitutionalIdentifierRetireIn,
    InstitutionalIdentifierVerifyIn,
)

__all__ = [
    "InstitutionalIdentifierCreateIn",
    "InstitutionalIdentifierRetireIn",
    "InstitutionalIdentifierVerifyIn",
]


class LegalProfileRecordIn(BaseModel):
    """A first statement or an amendment. Fields left out carry over from the current revision;
    a field sent as ``null`` is cleared."""

    model_config = ConfigDict(extra="forbid")

    amendment_kind: str = Field(min_length=1, max_length=24)
    effective_from: date
    expected_revision_no: int | None = Field(default=None, ge=1, description="Required for an amendment.")
    change_reason: str = Field(min_length=1, max_length=500)
    amendment_date: date | None = None
    amendment_reference: str | None = Field(default=None, max_length=160)

    legal_name: str | None = Field(default=None, max_length=240)
    entity_type: str | None = Field(default=None, max_length=40)
    entity_type_other: str | None = Field(default=None, max_length=120)
    registration_status: str | None = Field(default=None, max_length=24)
    registration_number: str | None = Field(default=None, max_length=120)
    registration_date: date | None = None
    registering_authority: str | None = Field(default=None, max_length=160)
    jurisdiction: str | None = Field(default=None, max_length=120)
    registration_valid_until: date | None = None
    office_line1: str | None = Field(default=None, max_length=200)
    office_line2: str | None = Field(default=None, max_length=200)
    office_city: str | None = Field(default=None, max_length=100)
    office_state: str | None = Field(default=None, max_length=100)
    office_postal_code: str | None = Field(default=None, max_length=16)
    office_country_code: str | None = Field(default=None, max_length=2)


class LegalProfileVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    verification_status: str = Field(min_length=1, max_length=24)
    verification_notes: str | None = Field(default=None, max_length=500)


class LegalProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    revision_no: int
    status: str
    effective_from: date
    effective_to: date | None = None
    legal_name: str
    entity_type: str
    entity_type_other: str | None = None
    registration_status: str
    registration_state: str | None = Field(
        default=None, description="Derived today: a registered entity past its validity is EXPIRED."
    )
    registration_number: str | None = None
    registration_date: date | None = None
    registering_authority: str | None = None
    jurisdiction: str | None = None
    registration_valid_until: date | None = None
    office_line1: str | None = None
    office_line2: str | None = None
    office_city: str | None = None
    office_state: str | None = None
    office_postal_code: str | None = None
    office_country_code: str | None = None
    amendment_kind: str
    amendment_date: date | None = None
    amendment_reference: str | None = None
    change_reason: str
    verification_status: str
    verified_by_user_id: int | None = None
    verified_at: datetime | None = None
    verification_notes: str | None = None
    created_at: datetime
    row_version: int


class LegalOverviewOut(BaseModel):
    current: LegalProfileOut | None = None
    revision_count: int
    registration_state: str | None = None


class LegalHistoryOut(BaseModel):
    items: list[LegalProfileOut]


class EntityTypeOut(BaseModel):
    code: str
    registration_expected: bool = Field(description="Informational only: nothing is ever required by type.")
    suggested_identifier_types: list[str]


class EntityTypeListOut(BaseModel):
    items: list[EntityTypeOut]
    registration_statuses: list[str]
    amendment_kinds: list[str]


class LegalIdentifierOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sensitivity: str | None = None
    organization_id: int
    identifier_type: str
    identifier_value: str = Field(description="Masked (last four characters) unless the caller manages or verifies.")
    value_masked: bool = False
    issuing_authority: str
    jurisdiction: str | None = None
    verification_status: str
    verified_by_user_id: int | None = None
    verified_at: datetime | None = None
    verification_notes: str | None = None
    effective_from: date
    effective_to: date | None = None
    status: str
    effective_status: str | None = None
    change_reason: str
    row_version: int


class LegalIdentifierListOut(BaseModel):
    items: list[LegalIdentifierOut]
