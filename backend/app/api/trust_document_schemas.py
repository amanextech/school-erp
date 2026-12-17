"""Pydantic schemas for TRUST-017 (Institutional Documents & Compliance Register).

The version output never carries the internal storage key.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.api.operations_schemas import DocumentVersionOut


class TrustDocumentCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1, max_length=40)
    category_label: str | None = Field(default=None, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    issuing_authority: str | None = Field(default=None, max_length=160)
    reference_number: str | None = Field(default=None, max_length=100)
    issue_date: date | None = None
    effective_from: date | None = None
    expiry_date: date | None = None
    renewal_due_on: date | None = None
    renewal_reminder_days: int | None = Field(default=None, ge=0, le=3650)
    responsible_membership_id: int | None = Field(default=None, ge=1)
    retention_classification: str = Field(default="STANDARD_INSTITUTIONAL", max_length=40)
    conditions_text: str | None = Field(default=None, max_length=1000)


class TrustDocumentUpdateIn(BaseModel):
    """Fields left out are unchanged; send ``null`` to clear one. A change to the reference number or a
    validity date needs ``change_reason`` and is kept in the history."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    change_reason: str | None = Field(default=None, max_length=500)
    category: str | None = Field(default=None, max_length=40)
    category_label: str | None = Field(default=None, max_length=80)
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    issuing_authority: str | None = Field(default=None, max_length=160)
    reference_number: str | None = Field(default=None, max_length=100)
    issue_date: date | None = None
    effective_from: date | None = None
    expiry_date: date | None = None
    renewal_due_on: date | None = None
    renewal_reminder_days: int | None = Field(default=None, ge=0, le=3650)
    responsible_membership_id: int | None = Field(default=None, ge=1)
    retention_classification: str | None = Field(default=None, max_length=40)
    conditions_text: str | None = Field(default=None, max_length=1000)


class TrustDocumentRetireIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    change_reason: str = Field(min_length=1, max_length=500)


class TrustDocumentLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_kind: str = Field(min_length=1, max_length=32)
    target_id: int = Field(ge=1)
    document_version_id: int | None = Field(default=None, ge=1)
    link_role: str = Field(default="EVIDENCE", max_length=24)


class TrustDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    category: str
    category_label: str | None = None
    title: str
    description: str | None = None
    issuing_authority: str | None = None
    reference_number: str | None = None
    issue_date: date | None = None
    effective_from: date | None = None
    expiry_date: date | None = None
    renewal_due_on: date | None = None
    renewal_reminder_days: int | None = None
    responsible_membership_id: int | None = None
    retention_classification: str
    current_version_id: int | None = None
    current_version_number: int
    verification_status: str
    conditions_text: str | None = None
    status: str
    row_version: int
    has_file: bool = False
    renewal_state: str = ""


class TrustDocumentListOut(BaseModel):
    items: list[TrustDocumentOut]
    total: int
    limit: int
    offset: int


class TrustDocumentLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    document_id: int
    document_version_id: int | None = None
    resource_kind: str
    legal_profile_id: int | None = None
    body_id: int | None = None
    person_id: int | None = None
    appointment_id: int | None = None
    link_role: str
    created_at: datetime


class ValidityEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    entry_no: int
    entry_kind: str
    recorded_on: date
    renewed_on: date | None = None
    renewal_reference: str | None = None
    reason: str
    previous_reference_number: str | None = None
    previous_issue_date: date | None = None
    previous_effective_from: date | None = None
    previous_expiry_date: date | None = None
    previous_renewal_due_on: date | None = None
    previous_version_id: int | None = None
    new_reference_number: str | None = None
    new_issue_date: date | None = None
    new_effective_from: date | None = None
    new_expiry_date: date | None = None
    new_renewal_due_on: date | None = None
    new_version_id: int | None = None
    recorded_by_user_id: int | None = None
    created_at: datetime


class TrustDocumentDetailOut(BaseModel):
    document: TrustDocumentOut
    versions: list[DocumentVersionOut]
    links: list[TrustDocumentLinkOut]
    history: list[ValidityEntryOut]


class TrustDocumentOptionsOut(BaseModel):
    categories: list[str]
    validity_states: list[str]
    link_kinds: list[str]
    link_roles: list[str]
    allowed_media_types: list[str]
    max_upload_bytes: int
