"""Pydantic schemas for TRUST-016 (Trustees & Governing Body Register)."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class BodyCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    body_type: str = Field(min_length=1, max_length=24)
    description: str | None = Field(default=None, max_length=500)
    established_on: date | None = None


class BodyUpdateIn(BaseModel):
    """Fields left out are unchanged; ``description`` and ``established_on`` may be sent as null to clear."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = Field(default=None, max_length=160)
    body_type: str | None = Field(default=None, max_length=24)
    description: str | None = Field(default=None, max_length=500)
    established_on: date | None = None


class VersionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class BodyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    body_code: str
    name: str
    body_type: str
    description: str | None = None
    established_on: date | None = None
    status: str
    row_version: int


class BodyListOut(BaseModel):
    items: list[BodyOut]


class MemberCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1, max_length=160)
    contact_email: str | None = Field(default=None, max_length=254)
    contact_phone: str | None = Field(default=None, max_length=32)
    occupation: str | None = Field(default=None, max_length=120)
    correspondence_address: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=300)
    membership_id: int | None = Field(default=None, ge=1, description="Optional link to an existing account; grants nothing.")


class MemberUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    full_name: str | None = Field(default=None, max_length=160)
    contact_email: str | None = Field(default=None, max_length=254)
    contact_phone: str | None = Field(default=None, max_length=32)
    occupation: str | None = Field(default=None, max_length=120)
    correspondence_address: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=300)
    status: str | None = Field(default=None, max_length=24)


class MemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    person_type: str
    membership_id: int | None = None
    full_name: str
    contact_email: str | None = None
    contact_phone: str | None = None
    occupation: str | None = None
    correspondence_address: str | None = None
    notes: str | None = None
    status: str
    row_version: int


class MemberListOut(BaseModel):
    items: list[MemberOut]


class AppointmentCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body_id: int = Field(ge=1)
    person_id: int = Field(ge=1)
    designation: str = Field(min_length=1, max_length=100)
    effective_from: date
    effective_to: date | None = None
    appointed_on: date | None = None
    appointment_reference: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=500)
    tenure_label: str | None = Field(default=None, max_length=80)
    is_office_bearer: bool = False
    is_authorized_representative: bool = False
    representation_purpose: str | None = Field(default=None, max_length=300)


class AppointmentUpdateIn(BaseModel):
    """Administrative details, or the recorded end of an ACTIVE tenure (needs ``change_reason``)."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    appointment_reference: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=500)
    tenure_label: str | None = Field(default=None, max_length=80)
    is_office_bearer: bool | None = None
    representation_purpose: str | None = Field(default=None, max_length=300)
    effective_to: date | None = None
    change_reason: str | None = Field(default=None, max_length=300)


class AppointmentEndIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    cessation_kind: str = Field(min_length=1, max_length=24)
    cessation_date: date
    reason: str | None = Field(default=None, max_length=300)


class AppointmentCancelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=300)


class AppointmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    body_id: int
    person_id: int
    designation: str
    is_office_bearer: bool
    is_authorized_representative: bool
    representation_purpose: str | None = None
    appointed_on: date
    effective_from: date
    effective_to: date | None = None
    planned_effective_to: date | None = None
    tenure_label: str | None = None
    appointment_reference: str | None = None
    notes: str | None = None
    status: str
    cessation_kind: str | None = None
    end_reason: str | None = None
    tenure_state: str = ""
    row_version: int


class AppointmentListOut(BaseModel):
    items: list[AppointmentOut]
    as_of: date | None = None


class RegisterBodyOut(BaseModel):
    body: BodyOut
    appointments: list[AppointmentOut]


class RegisterOut(BaseModel):
    today: date
    as_of: date
    bodies: list[RegisterBodyOut]


class OptionsOut(BaseModel):
    body_types: list[str]
    suggested_designations: list[str]
    cessation_kinds: list[str]
    tenure_states: list[str]
