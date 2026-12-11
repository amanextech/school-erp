"""Request and response schemas for legal documents, acceptance, consent and data-rights
requests (PRIVACY-LEGAL-001-BE)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.api.schemas import LegalAcceptanceIn

RequestCategory = Literal[
    "ACCESS", "CORRECTION", "COMPLETION_UPDATE", "ERASURE", "CONSENT", "GRIEVANCE", "NOMINATION"
]
RequestStatus = Literal[
    "SUBMITTED", "IN_REVIEW", "AWAITING_REQUESTER", "RESOLVED", "REJECTED", "WITHDRAWN"
]


# --- Documents ------------------------------------------------------------------------


class LegalVersionSummaryOut(BaseModel):
    """A published version without its text."""

    id: int
    document_code: str
    version_label: str
    language: str
    title: str
    content_sha256: str
    material_change: bool
    effective_from: datetime
    published_at: datetime
    supersedes_version_id: int | None


class LegalVersionOut(LegalVersionSummaryOut):
    """A published version with its text: plain text or Markdown; render as text, never
    as HTML."""

    content: str
    content_format: Literal["text/markdown"] = "text/markdown"


class LegalDocumentOut(BaseModel):
    document_code: str
    current_versions: list[LegalVersionSummaryOut]


class LegalDocumentListOut(BaseModel):
    items: list[LegalDocumentOut]


class LegalVersionHistoryOut(BaseModel):
    document_code: str
    items: list[LegalVersionSummaryOut]


class RegistrationRequirementOut(BaseModel):
    document_code: str
    action: Literal["ACKNOWLEDGED", "ACCEPTED"]
    version: LegalVersionSummaryOut | None


class RegistrationRequirementsOut(BaseModel):
    activation_state: Literal[
        "BACKEND_CAPABILITY_AVAILABLE",
        "FRONTEND_INTEGRATION_PENDING",
        "LEGAL_PUBLICATION_PENDING",
        "ENFORCEMENT_ENABLED",
    ]
    enforced: bool
    publication_complete: bool
    frontend_integrated: bool
    requirements: list[RegistrationRequirementOut]


class ProcessingPurposeOut(BaseModel):
    purpose_code: str
    description: str
    data_categories: list[str]
    processing_context: str
    legal_basis: str
    legal_basis_note: str | None
    notice_document_code: str
    consent_required: bool
    optional: bool


class ProcessingPurposeListOut(BaseModel):
    items: list[ProcessingPurposeOut]


# --- Administration -------------------------------------------------------------------


class AdminVersionOut(BaseModel):
    id: int
    document_code: str
    audience: Literal["PUBLIC", "INTERNAL"]
    version_label: str
    language: str
    title: str
    content_sha256: str
    material_change: bool
    status: Literal["DRAFT", "PUBLISHED", "DISCARDED"]
    effective_from: datetime | None
    published_at: datetime | None
    published_by_user_id: int | None
    supersedes_version_id: int | None
    created_by_user_id: int
    created_at: datetime
    row_version: int


class AdminVersionDetailOut(AdminVersionOut):
    content: str


class AdminDocumentOut(BaseModel):
    document_code: str
    audience: Literal["PUBLIC", "INTERNAL"]
    versions: list[AdminVersionOut]


class AdminDocumentListOut(BaseModel):
    items: list[AdminDocumentOut]


class DraftCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_label: str = Field(min_length=1, max_length=20)
    language: str = Field(min_length=2, max_length=8)
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=200_000)
    material_change: bool = False


class VersionChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class PublishIn(VersionChangeIn):
    effective_from: datetime | None = None


# --- Account: acceptance and consent --------------------------------------------------


class LegalStatusDocumentOut(BaseModel):
    document_code: str
    action: Literal["ACKNOWLEDGED", "ACCEPTED"]
    current_version: LegalVersionSummaryOut | None
    confirmed_current: bool
    last_confirmed_version_id: int | None
    last_confirmed_at: datetime | None
    action_required: bool
    reason: Literal["NOT_YET_CONFIRMED", "MATERIAL_CHANGE"] | None


class LegalStatusOut(BaseModel):
    enforced: bool
    action_required: bool
    documents: list[LegalStatusDocumentOut]


class LegalAcceptancesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    acceptances: list[LegalAcceptanceIn] = Field(min_length=1, max_length=10)


class LegalAcceptanceOut(BaseModel):
    document_version_id: int
    action: str
    context: str
    occurred_at: datetime


class LegalAcceptanceListOut(BaseModel):
    recorded: list[LegalAcceptanceOut]


class ConsentStatusOut(BaseModel):
    purpose_code: str
    description: str
    optional: bool
    status: Literal["GRANTED", "WITHDRAWN", "NOT_GIVEN"]
    notice_version_id: int | None
    changed_at: datetime | None
    current_notice_version_id: int | None
    notice_updated: bool


class ConsentStatusListOut(BaseModel):
    items: list[ConsentStatusOut]


class ConsentGrantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purpose_code: str = Field(min_length=1, max_length=40)
    notice_version_id: int = Field(ge=1)


class ConsentHistoryItemOut(BaseModel):
    purpose_code: str
    event_type: Literal["GRANTED", "WITHDRAWN"]
    notice_version_id: int
    context: str
    occurred_at: datetime


class ConsentHistoryOut(BaseModel):
    items: list[ConsentHistoryItemOut]


# --- Data-rights and grievance requests -----------------------------------------------


class PrivacyRequestCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: RequestCategory
    processing_context: Literal["PLATFORM_ACCOUNT", "INSTITUTIONAL"]
    organization_id: int | None = Field(default=None, ge=1)
    details: str = Field(min_length=1, max_length=2000)
    request_key: str | None = Field(default=None, min_length=36, max_length=36)


class PrivacyRequestOut(BaseModel):
    id: int
    reference: str
    category: RequestCategory
    processing_context: Literal["PLATFORM_ACCOUNT", "INSTITUTIONAL"]
    organization_id: int | None
    status: RequestStatus
    created_at: datetime
    closed_at: datetime | None
    row_version: int


class PrivacyRequestEventOut(BaseModel):
    actor_type: Literal["REQUESTER", "TENANT_USER", "PLATFORM_OPERATOR"]
    from_status: RequestStatus | None
    to_status: RequestStatus
    note: str | None
    occurred_at: datetime


class PrivacyRequestDetailOut(PrivacyRequestOut):
    details: str
    history: list[PrivacyRequestEventOut]


class RequesterOut(BaseModel):
    user_id: int
    first_name: str | None
    last_name: str | None
    login_email: str | None


class PrivacyRequestHandlerDetailOut(PrivacyRequestDetailOut):
    requester: RequesterOut


class PrivacyRequestListOut(BaseModel):
    items: list[PrivacyRequestOut]
    total: int
    limit: int
    offset: int


class PrivacyRequestWithdrawIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class PrivacyRequestReplyIn(PrivacyRequestWithdrawIn):
    note: str = Field(min_length=1, max_length=2000)


class PrivacyRequestTransitionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to_status: Literal["IN_REVIEW", "AWAITING_REQUESTER", "RESOLVED", "REJECTED"]
    note: str | None = Field(default=None, max_length=2000)
    expected_row_version: int = Field(ge=1)
