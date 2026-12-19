"""Pydantic schemas for SCH-029 (Documents), SCH-022/028 links, SCH-030 (Branding), and SCH-031 (Numbering)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DocumentVersionOut(BaseModel):
    """Never exposes internal storage_key."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    document_id: int
    version_number: int
    display_filename: str
    media_type: str
    file_size_bytes: int
    sha256_hex: str
    scan_status: str
    verification_status: str
    verified_by_user_id: int | None = None
    verified_at: datetime | None = None
    change_reason: str
    uploaded_by_user_id: int | None = None
    created_at: datetime
    row_version: int


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    scope_type: str
    school_id: int | None = None
    category: str
    title: str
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
    verified_by_user_id: int | None = None
    verified_at: datetime | None = None
    verification_notes: str | None = None
    conditions_text: str | None = None
    status: str
    row_version: int
    responsible_officer_name: str | None = None


class ResponsibleOfficerOut(BaseModel):
    membership_id: int
    display_name: str | None = None


class ResponsibleOfficerListOut(BaseModel):
    items: list[ResponsibleOfficerOut]


class DocumentUpdateIn(BaseModel):
    """A correction: only the fields sent are considered; ``null`` clears an optional one."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    change_reason: str = Field(min_length=1, max_length=500)
    title: str | None = Field(default=None, max_length=200)
    category: str | None = Field(default=None, max_length=40)
    issuing_authority: str | None = Field(default=None, max_length=160)
    reference_number: str | None = Field(default=None, max_length=100)
    issue_date: date | None = None
    effective_from: date | None = None
    expiry_date: date | None = None
    renewal_due_on: date | None = None
    renewal_reminder_days: int | None = None
    responsible_membership_id: int | None = Field(default=None, ge=1)
    retention_classification: str | None = Field(default=None, max_length=40)
    conditions_text: str | None = Field(default=None, max_length=1000)


class EvidenceRemoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)


class DocumentItemOut(BaseModel):
    document: DocumentOut
    renewal_state: str


class DocumentListOut(BaseModel):
    items: list[DocumentItemOut]


class DocumentDetailOut(BaseModel):
    document: DocumentOut
    renewal_state: str
    versions: list[DocumentVersionOut]


class DocumentVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    verification_status: str = Field(min_length=1, max_length=24)
    verification_notes: str | None = Field(default=None, max_length=500)


class DocumentRetireIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    change_reason: str = Field(min_length=1, max_length=500)


class DocumentLinkCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: int = Field(ge=1)
    document_version_id: int | None = Field(default=None, ge=1)
    link_role: str = Field(default="EVIDENCE", max_length=24)


class DocumentLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    document_id: int
    document_version_id: int | None = None
    resource_kind: str
    affiliation_id: int | None = None
    appointment_id: int | None = None
    requirement_id: int | None = None
    link_role: str
    created_at: datetime
    removed_at: datetime | None = None
    removed_by_user_id: int | None = None
    removal_reason: str | None = None
    document_title: str | None = None
    removed_by_name: str | None = None


class DocumentLinkListOut(BaseModel):
    items: list[DocumentLinkOut]


class BrandingProfileCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_name: str = Field(min_length=1, max_length=160)
    official_title_override: str | None = Field(default=None, max_length=200)
    primary_color_hex: str | None = Field(default=None, max_length=7)
    secondary_color_hex: str | None = Field(default=None, max_length=7)
    accent_color_hex: str | None = Field(default=None, max_length=7)
    secondary_display_name: str | None = Field(default=None, max_length=160)
    tagline: str | None = Field(default=None, max_length=200)
    logo_document_id: int | None = Field(default=None, ge=1)
    logo_version_id: int | None = Field(default=None, ge=1)
    letterhead_json: dict[str, Any] | None = None
    header_text: str | None = Field(default=None, max_length=500)
    footer_text: str | None = Field(default=None, max_length=500)
    contact_override_json: dict[str, Any] | None = None
    signatories_json: list[dict[str, Any]] | None = None
    effective_from: date
    effective_to: date | None = None
    change_reason: str = Field(min_length=1, max_length=500)


class BrandingProfileActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    replace_active: bool = Field(
        default=False,
        description="Activate: end the overlapping earlier ACTIVE profile at this profile's effective_from.",
    )


class BrandingProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    scope_type: str
    school_id: int | None = None
    version_number: int
    profile_name: str
    official_title_override: str | None = None
    primary_color_hex: str | None = None
    secondary_color_hex: str | None = None
    accent_color_hex: str | None = None
    secondary_display_name: str | None = None
    tagline: str | None = None
    logo_document_id: int | None = None
    logo_version_id: int | None = None
    letterhead_json: dict[str, Any] | None = None
    header_text: str | None = None
    footer_text: str | None = None
    contact_override_json: dict[str, Any] | None = None
    signatories_json: list[dict[str, Any]] | None = None
    allow_school_override: bool
    effective_from: date
    effective_to: date | None = None
    status: str
    change_reason: str
    row_version: int


class BrandingProfileListOut(BaseModel):
    items: list[BrandingProfileOut]


class NumberingSchemeCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scheme_code: str = Field(min_length=1, max_length=40)
    reference_type: str = Field(min_length=1, max_length=24)
    prefix: str = Field(default="", max_length=32)
    suffix: str = Field(default="", max_length=32)
    padding_width: int = Field(default=4, ge=1, le=12)
    start_number: int = Field(default=1, ge=1)
    format_pattern: str = Field(min_length=1, max_length=120)
    reset_policy: str = Field(default="NEVER", max_length=24)
    effective_from: date
    effective_to: date | None = None


class NumberingSchemeActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class NumberingSchemeRetireIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int
    # First day the scheme no longer applies; defaults to today in the School.
    effective_to: date | None = None


class NumberingSchemeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    scope_type: str
    school_id: int | None = None
    scheme_code: str
    reference_type: str
    version_number: int
    prefix: str
    suffix: str
    padding_width: int
    start_number: int
    format_pattern: str
    reset_policy: str
    effective_from: date
    effective_to: date | None = None
    status: str
    row_version: int


class NumberingSchemeListOut(BaseModel):
    items: list[NumberingSchemeOut]


class NumberingPreviewOut(BaseModel):
    scheme_id: int
    reset_scope_key: str
    next_sequence_number: int
    preview_value: str
