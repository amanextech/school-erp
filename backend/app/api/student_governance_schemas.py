"""Schemas for student data governance (STU-IMPL-007: STU-008, STU-014, STU-016, STU-020, STU-026).

Responses carry ids, statuses, codes and dates. Import rows show outcome codes and never the values of the file;
match candidates are masked; privacy-request details appear only on the single-request read.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- imports --------------------------------------------------------------------------------------------------------


class ImportJobOut(_Out):
    id: int
    school_id: int
    file_format: str
    status: str
    total_rows: int
    imported_count: int
    failed_count: int
    skipped_count: int
    created_at: datetime
    executed_at: datetime | None
    purged_at: datetime | None
    row_version: int
    outcomes: dict[str, int] = Field(default_factory=dict)
    replayed: bool = False
    legacy_number_rows: int = 0
    scheme_overlap_rows: int = 0
    excluded_columns: list[str] = Field(default_factory=list)
    date_format: str = "ISO"


class ImportJobListOut(BaseModel):
    items: list[ImportJobOut]


class ImportRowOut(_Out):
    row_number: int
    outcome: str
    reason_codes: list[str]
    decision: str | None
    decision_reason: str | None
    execution_status: str
    execution_code: str | None
    student_id: int | None


class ImportRowListOut(BaseModel):
    items: list[ImportRowOut]


class ImportRowDecisionIn(_In):
    decision: Literal["CREATE_NEW", "SKIP"]
    reason: str = Field(min_length=1, max_length=240)


# --- history --------------------------------------------------------------------------------------------------------


class HistoryEventOut(BaseModel):
    kind: str
    id: int
    at: datetime
    school_id: int | None
    detail: dict[str, Any]


class HistoryOut(BaseModel):
    items: list[HistoryEventOut]
    total: int
    limit: int
    offset: int


# --- identity matching ----------------------------------------------------------------------------------------------


class MatchCaseOut(BaseModel):
    id: int
    student_id: int
    masked_name: str
    birth_year: int | None
    basis: str
    similarity_permille: int
    status: str
    decision_reason: str | None
    decided_at: datetime | None
    row_version: int


class MatchCaseListOut(BaseModel):
    items: list[MatchCaseOut]


class MatchReviewIn(_In):
    decision: Literal["REQUIRES_REVIEW", "CONFIRMED_MATCH", "NOT_A_MATCH"]
    reason: str = Field(min_length=1, max_length=240)
    evidence_reference: str | None = Field(default=None, max_length=160)
    expected_row_version: int = Field(ge=1)


class MatchDecisionOut(_Out):
    id: int
    from_status: str
    decision: str
    reason: str
    evidence_reference: str | None
    decided_by_user_id: int
    created_at: datetime


class MatchDecisionListOut(BaseModel):
    items: list[MatchDecisionOut]


# --- consent --------------------------------------------------------------------------------------------------------


class PurposeIn(_In):
    purpose_code: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=300)
    lawful_basis: Literal["CONSENT", "LEGAL_OBLIGATION", "PUBLIC_FUNCTION", "LEGITIMATE_USE", "OTHER_APPROVED"]
    policy_reference: str = Field(min_length=1, max_length=160)
    notice_version: str | None = Field(default=None, max_length=40)
    trust_wide: bool = False


class PurposeOut(_Out):
    id: int
    school_id: int | None
    purpose_code: str
    description: str
    lawful_basis: str
    policy_reference: str
    notice_version: str | None
    status: str


class PurposeListOut(BaseModel):
    items: list[PurposeOut]


class ConsentIn(_In):
    purpose_id: int = Field(ge=1)
    decision: Literal["GRANTED", "DECLINED", "WITHDRAWN"]
    given_by_kind: Literal["STUDENT", "GUARDIAN", "REPRESENTATIVE"]
    representative_person_id: int | None = Field(default=None, ge=1)
    notice_version: str | None = Field(default=None, max_length=40)
    evidence_reference: str | None = Field(default=None, max_length=160)
    reason: str | None = Field(default=None, max_length=240)
    decided_on: date | None = None


class ConsentOut(_Out):
    id: int
    student_id: int
    purpose_id: int
    version_number: int
    decision: str
    given_by_kind: str
    representative_person_id: int | None
    notice_version: str | None
    evidence_reference: str | None
    reason: str | None
    decided_on: date
    recorded_by_user_id: int
    superseded_at: datetime | None
    created_at: datetime


class ConsentListOut(BaseModel):
    items: list[ConsentOut]


class PurposeEvaluationOut(BaseModel):
    purpose_code: str
    allowed: bool
    ground: str | None
    reason_code: str


# --- privacy requests -----------------------------------------------------------------------------------------------


class PrivacyRequestIn(_In):
    student_id: int = Field(ge=1)
    category: Literal["ACCESS", "CORRECTION", "CONSENT_WITHDRAWAL", "ERASURE_ASSESSMENT", "GRIEVANCE", "OTHER"]
    requester_kind: Literal["STUDENT", "GUARDIAN", "REPRESENTATIVE"]
    requester_person_id: int | None = Field(default=None, ge=1)
    details: str = Field(min_length=1, max_length=2000)


class PrivacyRequestOut(_Out):
    id: int
    reference: str
    student_id: int
    category: str
    requester_kind: str
    status: str
    verification_reference: str | None
    disposition: str | None
    decision_reason: str | None
    retention_assessment: str | None
    completion_evidence: str | None
    created_at: datetime
    decided_at: datetime | None
    completed_at: datetime | None
    requires_approval: bool = False
    prepared_by_user_id: int | None = None
    prepared_at: datetime | None = None
    approved_by_user_id: int | None = None
    approved_at: datetime | None = None
    approval_note: str | None = None
    row_version: int


class PrivacyRequestDetailOut(PrivacyRequestOut):
    details: str
    requester_person_id: int | None


class PrivacyRequestListOut(BaseModel):
    items: list[PrivacyRequestOut]


class PrivacyVerifyIn(_In):
    verification_reference: str = Field(min_length=1, max_length=160)
    expected_row_version: int = Field(ge=1)


class PrivacyDecideIn(_In):
    disposition: Literal["FULFILLED", "PARTIALLY_FULFILLED", "REJECTED", "RETAINED_UNDER_POLICY", "REFERRED"]
    reason: str = Field(min_length=1, max_length=500)
    expected_row_version: int = Field(ge=1)


class PrivacyApproveIn(_In):
    note: str | None = Field(default=None, max_length=300)
    expected_row_version: int = Field(ge=1)


class PrivacyReturnIn(_In):
    note: str = Field(min_length=1, max_length=300)
    expected_row_version: int = Field(ge=1)


class PrivacyCompleteIn(_In):
    completion_evidence: str = Field(min_length=1, max_length=240)
    expected_row_version: int = Field(ge=1)


class PrivacyWithdrawIn(_In):
    note: str | None = Field(default=None, max_length=300)
    expected_row_version: int = Field(ge=1)


class PrivacyEventOut(_Out):
    id: int
    from_status: str | None
    to_status: str
    actor_user_id: int
    note: str | None
    created_at: datetime


class PrivacyEventListOut(BaseModel):
    items: list[PrivacyEventOut]


# --- retention ------------------------------------------------------------------------------------------------------

Category = Literal[
    "IDENTITY", "GUARDIAN", "DOCUMENTS", "ACADEMIC", "REGISTER", "CERTIFICATES", "CONSENT", "PRIVACY_REQUESTS",
    "IMPORT_DATA",
]


class RetentionPolicyIn(_In):
    data_category: Category
    retention_basis: str = Field(min_length=1, max_length=240)
    retention_days: int | None = Field(default=None, ge=1)
    clock_start: Literal["SCHOOL_RECORD_END", "STUDENT_CREATION"]
    effective_from: date
    effective_to: date | None = None
    trust_wide: bool = False


class RetentionPolicyOut(_Out):
    id: int
    school_id: int | None
    data_category: str
    policy_version: int
    retention_basis: str
    retention_days: int | None
    clock_start: str
    effective_from: date
    effective_to: date | None
    status: str
    approval_reference: str | None
    created_by_user_id: int | None = None
    approved_by_user_id: int | None = None
    approved_at: datetime | None = None
    rejection_reason: str | None = None
    row_version: int


class RetentionPolicyListOut(BaseModel):
    items: list[RetentionPolicyOut]


class PolicyActivateIn(_In):
    approval_reference: str = Field(min_length=1, max_length=160)
    expected_row_version: int = Field(ge=1)


class PolicyRejectIn(_In):
    reason: str = Field(min_length=1, max_length=240)
    expected_row_version: int = Field(ge=1)


class PolicyRetireIn(_In):
    expected_row_version: int = Field(ge=1)


class HoldIn(_In):
    hold_kind: Literal["LEGAL", "INSTITUTIONAL"]
    reason: str = Field(min_length=1, max_length=240)
    reference: str | None = Field(default=None, max_length=160)


class HoldReleaseIn(_In):
    reason: str = Field(min_length=1, max_length=240)
    expected_row_version: int = Field(ge=1)


class HoldOut(_Out):
    id: int
    student_id: int
    hold_kind: str
    reason: str
    reference: str | None
    status: str
    released_at: datetime | None
    release_reason: str | None
    row_version: int


class HoldListOut(BaseModel):
    items: list[HoldOut]


class RetentionCategoryOut(BaseModel):
    data_category: str
    policy_id: int
    policy_version: int
    clock_start: str
    clock_started_on: date | None
    expires_on: date | None
    state: str


class RetentionEvaluationOut(BaseModel):
    as_of: date
    active_holds: int
    categories: list[RetentionCategoryOut]
    action_available: bool
