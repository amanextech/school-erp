"""Schemas for TRUST-019 (Trust branding and official institutional identity)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TrustBrandingCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1, max_length=160)
    secondary_display_name: str | None = Field(default=None, max_length=160)
    tagline: str | None = Field(default=None, max_length=200)
    primary_color_hex: str | None = Field(default=None, max_length=7)
    secondary_color_hex: str | None = Field(default=None, max_length=7)
    accent_color_hex: str | None = Field(default=None, max_length=7)
    logo_version_id: int | None = Field(default=None, ge=1)
    website: str | None = Field(default=None, max_length=300)
    header_text: str | None = Field(default=None, max_length=500)
    footer_text: str | None = Field(default=None, max_length=500)
    letterhead_json: dict[str, Any] | None = None
    effective_from: date
    effective_to: date | None = None
    change_reason: str = Field(min_length=1, max_length=500)


class TrustBrandingUpdateIn(BaseModel):
    """Partial update of a DRAFT; send only what changes."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    display_name: str | None = Field(default=None, max_length=160)
    secondary_display_name: str | None = Field(default=None, max_length=160)
    tagline: str | None = Field(default=None, max_length=200)
    primary_color_hex: str | None = Field(default=None, max_length=7)
    secondary_color_hex: str | None = Field(default=None, max_length=7)
    accent_color_hex: str | None = Field(default=None, max_length=7)
    logo_version_id: int | None = Field(default=None, ge=1)
    website: str | None = Field(default=None, max_length=300)
    header_text: str | None = Field(default=None, max_length=500)
    footer_text: str | None = Field(default=None, max_length=500)
    letterhead_json: dict[str, Any] | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    change_reason: str | None = Field(default=None, max_length=500)


class TrustBrandingActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    replace_active: bool = False


class TrustBrandingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    version_number: int
    display_name: str = Field(validation_alias="profile_name")
    secondary_display_name: str | None = None
    tagline: str | None = None
    primary_color_hex: str | None = None
    secondary_color_hex: str | None = None
    accent_color_hex: str | None = None
    logo_document_id: int | None = None
    logo_version_id: int | None = None
    header_text: str | None = None
    footer_text: str | None = None
    letterhead_json: dict[str, Any] | None = None
    contact_override_json: dict[str, Any] | None = None
    effective_from: date
    effective_to: date | None = None
    status: str
    change_reason: str
    created_by_user_id: int | None = None
    replaces_profile_id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    row_version: int


class TrustBrandingListOut(BaseModel):
    items: list[TrustBrandingOut]


class LogoVersionOut(BaseModel):
    document_id: int
    version_id: int
    version_number: int
    media_type: str
    file_size_bytes: int
    scan_status: str
    uploaded_at: datetime | None = None
    change_reason: str | None = None
    used_by_branding: bool = False


class LogoVersionListOut(BaseModel):
    items: list[LogoVersionOut]


class LogoRefOut(BaseModel):
    document_id: int
    version_id: int
    version_number: int
    media_type: str


class TrustIdentityOut(BaseModel):
    as_of: date
    branding_profile_id: int | None = None
    branding_version_number: int | None = None
    display_name: str
    display_name_source: str
    secondary_display_name: str | None = None
    registered_name: str
    registered_name_source: str
    legal_profile_id: int | None = None
    address_lines: list[str]
    address_source: str
    telephone: str | None = None
    email: str | None = None
    website: str | None = None
    header_text: str | None = None
    footer_text: str | None = None
    letterhead: dict[str, Any] | None = None
    logo: LogoRefOut | None = None
    primary_color_hex: str | None = None
    secondary_color_hex: str | None = None
    accent_color_hex: str | None = None
    tagline: str | None = None


class SchoolEffectiveBrandingOut(BaseModel):
    as_of: date
    school_profile_id: int | None = None
    trust_profile_id: int | None = None
    values: dict[str, Any]
    sources: dict[str, str]
    identity: dict[str, Any]
