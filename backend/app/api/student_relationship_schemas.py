"""Schemas for related persons, guardian relationships and emergency contacts."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

RelationshipType = Literal[
    "MOTHER", "FATHER", "LEGAL_GUARDIAN", "STEP_PARENT", "GRANDPARENT", "SIBLING", "RELATIVE", "OTHER"
]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PersonIn(_In):
    full_name: str = Field(min_length=1, max_length=160)
    mobile_number: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=254)
    alternate_number: str | None = Field(default=None, max_length=32)
    address: dict[str, Any] | None = None


class PersonUpdateIn(_In):
    expected_row_version: int = Field(ge=1)
    full_name: str | None = Field(default=None, min_length=1, max_length=160)
    mobile_number: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=254)
    alternate_number: str | None = Field(default=None, max_length=32)
    address: dict[str, Any] | None = None
    status: Literal["ACTIVE", "INACTIVE"] | None = None


class PersonSummaryOut(BaseModel):
    """Search results carry a name only, never a contact detail."""

    id: int
    full_name: str
    status: str


class PersonSummaryListOut(BaseModel):
    items: list[PersonSummaryOut]


class PersonOut(BaseModel):
    id: int
    full_name: str
    status: str
    mobile_number: str | None
    email: str | None
    alternate_number: str | None
    address: dict[str, Any] | None
    origin_school_id: int
    row_version: int


class GuardianCreateIn(_In):
    person_id: int | None = Field(default=None, ge=1)
    new_person: PersonIn | None = None
    relationship_type: RelationshipType
    is_primary: bool = False
    started_on: date | None = None


class GuardianUpdateIn(_In):
    expected_row_version: int = Field(ge=1)
    relationship_type: RelationshipType | None = None
    started_on: date | None = None


class GuardianVerifyIn(_In):
    expected_row_version: int = Field(ge=1)
    outcome: Literal["UNVERIFIED", "VERIFIED", "REJECTED"]
    evidence_document_id: int | None = Field(default=None, ge=1)


class PrimaryIn(_In):
    expected_row_version: int = Field(ge=1)
    primary: bool = True


class EndIn(_In):
    expected_row_version: int = Field(ge=1)
    ended_on: date | None = None


class GuardianOut(BaseModel):
    id: int
    student_id: int
    person: PersonOut
    relationship_type: str
    status: str
    is_primary: bool
    started_on: date
    ended_on: date | None
    verification_status: str
    verified_by_user_id: int | None
    verified_at: datetime | None
    evidence_document_id: int | None
    is_current: bool
    row_version: int
    contact_restriction: str = "NONE"


class GuardianContactRestrictionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    contact_restriction: Literal["NONE", "WITHHOLD"]
    reason: str | None = Field(default=None, max_length=500)


class GuardianListOut(BaseModel):
    items: list[GuardianOut]


class EmergencyContactCreateIn(_In):
    person_id: int | None = Field(default=None, ge=1)
    new_person: PersonIn | None = None
    relationship_label: str = Field(min_length=1, max_length=60)
    priority: int = Field(ge=1, le=99)
    is_authorized_pickup: bool = False
    started_on: date | None = None


class EmergencyContactUpdateIn(_In):
    expected_row_version: int = Field(ge=1)
    relationship_label: str | None = Field(default=None, min_length=1, max_length=60)
    priority: int | None = Field(default=None, ge=1, le=99)
    is_authorized_pickup: bool | None = None


class EmergencyContactOut(BaseModel):
    id: int
    student_id: int
    person: PersonOut
    relationship_label: str
    priority: int
    is_authorized_pickup: bool
    status: str
    started_on: date
    ended_on: date | None
    is_current: bool
    row_version: int


class EmergencyContactListOut(BaseModel):
    items: list[EmergencyContactOut]
