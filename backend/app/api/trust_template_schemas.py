"""Pydantic schemas for TRUST-018 (Trust-wide master configuration and templates)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

LIFECYCLE = {"DRAFT": "DRAFT", "ACTIVE": "PUBLISHED", "INACTIVE": "RETIRED"}


class TrustTemplateCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    board_id: int | None = Field(default=None, ge=1)
    source_kind: str = Field(default="BLANK", max_length=24)
    product_version_id: int | None = Field(default=None, ge=1)
    school_id: int | None = Field(default=None, ge=1)
    config_id: int | None = Field(default=None, ge=1)
    structure: dict[str, Any] | None = None
    version_label: str | None = Field(default=None, max_length=40)
    change_note: str | None = Field(default=None, max_length=500)


class TrustTemplateUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    board_id: int | None = Field(default=None, ge=1)


class TrustTemplateDraftUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    structure: dict[str, Any] | None = None
    version_label: str | None = Field(default=None, max_length=40)
    change_note: str | None = Field(default=None, max_length=500)


class TrustTemplatePublishIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class TrustTemplateNewDraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_version_id: int = Field(ge=1)
    version_label: str | None = Field(default=None, max_length=40)
    change_note: str | None = Field(default=None, max_length=500)


class TrustTemplateRetireIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)


class TemplateVersionSummaryOut(BaseModel):
    id: int
    version_number: int
    version_label: str
    lifecycle: str
    origin_kind: str
    origin_version_id: int | None = None
    change_note: str | None = None
    published_at: datetime | None = None
    published_by_user_id: int | None = None
    created_by_user_id: int | None = None
    row_version: int


class TemplateVersionDetailOut(TemplateVersionSummaryOut):
    structure: dict[str, Any]
    disclaimer: str
    validation_errors: list[str] = []


class TrustTemplateOut(BaseModel):
    id: int
    organization_id: int | None = None
    template_code: str
    name: str
    description: str | None = None
    board_id: int | None = None
    status: str
    retired_at: datetime | None = None
    created_by_user_id: int | None = None
    row_version: int
    latest_version_number: int | None = None
    latest_published_version_id: int | None = None
    latest_published_version_number: int | None = None
    has_draft: bool = False


class TrustTemplateListOut(BaseModel):
    items: list[TrustTemplateOut]
    total: int
    limit: int
    offset: int


class TrustTemplateDetailOut(BaseModel):
    template: TrustTemplateOut
    versions: list[TemplateVersionSummaryOut]
    excluded: dict[str, int] | None = None
    validation_errors: list[str] = []


class ProductTemplateOut(BaseModel):
    template_id: int
    template_code: str
    name: str
    board_id: int | None = None
    version_id: int | None = None
    version_number: int | None = None


class ProductTemplateListOut(BaseModel):
    items: list[ProductTemplateOut]


class AdoptionRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_version_id: int = Field(ge=1)
    config_code: str = Field(min_length=1, max_length=40)
    name: str = Field(default="Adopted template", min_length=1, max_length=160)
    effective_from: date
    effective_to: date | None = None
    activate: bool = False


class AdoptionPlanOut(BaseModel):
    template_id: int
    template_code: str
    template_name: str
    template_version_id: int
    template_version_number: int
    origin: str
    can_adopt: bool
    next_config_version: int | None = None
    will_create: dict[str, int] = {}
    will_reuse: dict[str, int] = {}
    conflicts: list[dict[str, str]] = []
    validation_errors: list[str] = []


class AdoptionResultOut(BaseModel):
    config_id: int
    config_code: str
    version_number: int
    status: str
    source_template_version_id: int | None = None
    created: dict[str, int]
    reused: dict[str, int]


class AdoptionRecordOut(BaseModel):
    config_id: int
    school_id: int
    config_code: str
    config_version_number: int
    config_status: str
    template_id: int
    template_code: str
    template_name: str
    template_origin: str
    template_version_id: int
    template_version_number: int
    adopted_by_user_id: int | None = None
    adopted_at: datetime
    outcome: str


class AdoptionRecordListOut(BaseModel):
    items: list[AdoptionRecordOut]
    total: int
    limit: int
    offset: int


class PublishedTemplateOut(BaseModel):
    template_id: int
    template_code: str
    name: str
    description: str | None = None
    version_id: int | None = None
    version_number: int | None = None
    version_label: str | None = None


class PublishedTemplateListOut(BaseModel):
    items: list[PublishedTemplateOut]
    total: int
    limit: int
    offset: int
