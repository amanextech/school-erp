"""Request and response schemas for the Student Foundation API (STU-001, 002, 024)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class StudentCreateIn(_In):
    full_name: str = Field(min_length=1, max_length=160)
    given_name: str | None = Field(default=None, max_length=100)
    family_name: str | None = Field(default=None, max_length=100)
    preferred_name: str | None = Field(default=None, max_length=100)
    date_of_birth: date | None = None
    duplicate_acknowledgement_reason: str | None = Field(default=None, max_length=500)


class DuplicateCheckIn(_In):
    full_name: str = Field(min_length=1, max_length=160)
    date_of_birth: date | None = None


class IdentityOut(_Out):
    version_number: int
    full_name: str
    given_name: str | None
    family_name: str | None
    preferred_name: str | None
    date_of_birth: date | None
    change_kind: str
    correction_reason: str | None
    valid_from: datetime = Field(validation_alias="created_at")
    superseded_at: datetime | None


class PersonalDetailOut(_Out):
    gender: str | None
    contact_phone: str | None
    contact_email: str | None
    address_json: dict[str, Any] | None
    row_version: int


class StudentOut(BaseModel):
    id: int
    organization_id: int
    status: str
    record_status: str
    origin_school_id: int
    row_version: int
    identity: IdentityOut
    personal: PersonalDetailOut | None = None


class StudentListOut(BaseModel):
    items: list[StudentOut]
    total: int


class PersonalDetailUpdateIn(_In):
    expected_row_version: int | None = Field(default=None, ge=1)
    gender: str | None = None
    contact_phone: str | None = None
    contact_email: str | None = None
    address: dict[str, Any] | None = None


class SensitiveDetailOut(_Out):
    blood_group: str | None
    special_needs_note: str | None
    row_version: int


class SensitiveDetailUpdateIn(_In):
    expected_row_version: int | None = Field(default=None, ge=1)
    blood_group: str | None = None
    special_needs_note: str | None = None


class IdentityCorrectionIn(_In):
    expected_version_number: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)
    full_name: str | None = Field(default=None, min_length=1, max_length=160)
    given_name: str | None = Field(default=None, max_length=100)
    family_name: str | None = Field(default=None, max_length=100)
    preferred_name: str | None = Field(default=None, max_length=100)
    date_of_birth: date | None = None


class IdentityVersionListOut(BaseModel):
    items: list[IdentityOut]


class SchoolRecordOut(_Out):
    student_id: int
    school_id: int
    status: str
    origin: str
    started_on: date
    ended_on: date | None


class DocumentOut(_Out):
    id: int
    student_id: int
    category: str
    title: str
    status: str
    current_version_number: int
    verification_status: Literal["INSTITUTION_PROVIDED", "INTERNALLY_REVIEWED", "EXTERNALLY_VERIFIED"]
    verified_at: datetime | None
    row_version: int


class DocumentVersionOut(_Out):
    id: int
    version_number: int
    display_filename: str
    media_type: str
    file_size_bytes: int
    scan_status: str
    change_reason: str
    created_at: datetime


class DocumentDetailOut(BaseModel):
    document: DocumentOut
    versions: list[DocumentVersionOut]


class DocumentListOut(BaseModel):
    items: list[DocumentOut]


class DocumentVerifyIn(_In):
    expected_row_version: int = Field(ge=1)
    verification_status: Literal["INSTITUTION_PROVIDED", "INTERNALLY_REVIEWED", "EXTERNALLY_VERIFIED"]


class DocumentRetireIn(_In):
    expected_row_version: int = Field(ge=1)


class CandidateOut(BaseModel):
    student_id: int
    basis: str
    similarity_permille: int
    name: str
    masked: bool
    birth_year: int | None
    date_of_birth: date | None


class DuplicateCheckOut(BaseModel):
    candidates: list[CandidateOut]


class DuplicateCaseOut(BaseModel):
    id: int
    status: str
    match_basis: str
    similarity_permille: int
    students: list[CandidateOut]
    decided_by_user_id: int | None
    decided_at: datetime | None
    decision_reason: str | None
    row_version: int


class DuplicateCaseListOut(BaseModel):
    items: list[DuplicateCaseOut]
    total: int


class DuplicateDecisionIn(_In):
    expected_row_version: int = Field(ge=1)
    outcome: Literal["NOT_DUPLICATE", "CONFIRMED_DUPLICATE", "WITHDRAWN"]
    reason: str = Field(min_length=1, max_length=500)
