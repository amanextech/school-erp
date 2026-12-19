"""Schemas for the student lifecycle (STU-009 .. STU-013): transfers, promotion, withdrawal, certificates,
readmission and lifecycle history.

Responses carry identifiers, statuses, dates and reasons the caller's permission allows. A student's name appears
only on transfer views (the two schools of a transfer need to recognise the student) and in certificate
snapshots, which are the printed document.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- transfers --------------------------------------------------------------------------------------------------


class TransferRequestIn(_In):
    student_id: int = Field(ge=1)
    destination_school_id: int = Field(ge=1)
    effective_on: date
    reason: str = Field(min_length=1, max_length=240)


class TransferDecisionIn(_In):
    decision: Literal["ACCEPT", "REJECT"]
    reason: str = Field(min_length=1, max_length=240)
    expected_row_version: int = Field(ge=1)


class TransferCancelIn(_In):
    reason: str = Field(min_length=1, max_length=240)
    expected_row_version: int = Field(ge=1)


class TransferPlacementIn(_In):
    academic_year_id: int = Field(ge=1)
    class_id: int = Field(ge=1)
    stream_id: int | None = Field(default=None, ge=1)
    section_id: int | None = Field(default=None, ge=1)
    campus_id: int | None = Field(default=None, ge=1)
    status: Literal["ACTIVE", "PLANNED"] = "ACTIVE"
    reserve_capacity: bool = False
    started_on: date | None = None


class TransferCompleteIn(_In):
    expected_row_version: int = Field(ge=1)
    placement: TransferPlacementIn | None = None


class TransferOut(_Out):
    id: int
    student_id: int
    student_name: str
    source_school_id: int
    destination_school_id: int
    status: str
    reason: str
    effective_on: date
    decision_reason: str | None
    decided_at: datetime | None
    completed_at: datetime | None
    source_record_id: int
    destination_record_id: int | None
    destination_enrollment_id: int | None
    cancel_reason: str | None
    created_at: datetime
    row_version: int


class TransferListOut(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[TransferOut]


# --- promotion ---------------------------------------------------------------------------------------------------


class PromotionBatchIn(_In):
    source_year_id: int = Field(ge=1)
    target_year_id: int = Field(ge=1)
    class_id: int | None = Field(default=None, ge=1)
    section_id: int | None = Field(default=None, ge=1)
    reference: str | None = Field(default=None, max_length=80)


class PromotionReviewIn(_In):
    decision: Literal["APPROVED", "REJECTED"]
    reason: str = Field(min_length=1, max_length=240)
    expected_row_version: int = Field(ge=1)
    target_section_id: int | None = Field(default=None, ge=1)


class PromotionCancelIn(_In):
    expected_row_version: int = Field(ge=1)


class PromotionBatchOut(_Out):
    id: int
    school_id: int
    source_year_id: int
    target_year_id: int
    scope_class_id: int | None
    scope_section_id: int | None
    batch_reference: str | None
    status: str
    total_items: int
    promoted_count: int
    failed_count: int
    executed_at: datetime | None
    row_version: int
    outcomes: dict[str, int]


class PromotionItemOut(_Out):
    id: int
    batch_id: int
    student_id: int
    enrollment_id: int
    source_class_id: int | None
    target_class_id: int | None
    target_stream_id: int | None
    target_section_id: int | None
    rule_id: int | None
    outcome: str
    reason_codes: list[str]
    decision: str | None
    decision_rule: str | None
    decision_reason: str | None
    decided_by_user_id: int | None
    decided_at: datetime | None
    execution_status: str
    execution_code: str | None
    result_enrollment_id: int | None
    row_version: int


class PromotionItemsOut(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[PromotionItemOut]


class PromotionBatchListOut(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[PromotionBatchOut]


# --- withdrawal ---------------------------------------------------------------------------------------------------


class WithdrawalIn(_In):
    leaving_on: date | None = None
    reason: str = Field(min_length=1, max_length=240)
    institutional_reference: str | None = Field(default=None, max_length=80)
    remarks: str | None = Field(default=None, max_length=240)


class WithdrawalOut(_Out):
    id: int
    school_id: int
    student_id: int
    record_id: int
    leaving_on: date
    reason: str
    institutional_reference: str | None
    remarks: str | None
    ended_enrollment_id: int | None
    cancelled_planned_count: int
    created_at: datetime
    # Fee clearance belongs to a module that does not exist yet; it is reported, never assumed.
    clearance: Literal["NOT_CONFIGURED"] = "NOT_CONFIGURED"


class WithdrawalListOut(BaseModel):
    items: list[WithdrawalOut]


# --- certificates -------------------------------------------------------------------------------------------------


class CertificateConfigIn(_In):
    certificate_type: Literal["LEAVING", "TRANSFER"]
    title: str = Field(min_length=1, max_length=160)
    field_keys: list[str] = Field(min_length=1, max_length=20)
    notice_text: str | None = Field(default=None, max_length=500)


class CertificateConfigActivateIn(_In):
    approval_reference: str = Field(min_length=1, max_length=160)
    expected_row_version: int = Field(ge=1)


class CertificateConfigRetireIn(_In):
    expected_row_version: int = Field(ge=1)


class CertificateConfigOut(_Out):
    id: int
    school_id: int
    certificate_type: str
    title: str
    field_keys: list[str]
    notice_text: str | None
    status: str
    approval_reference: str | None
    approved_at: datetime | None
    row_version: int


class CertificateConfigListOut(BaseModel):
    items: list[CertificateConfigOut]


class CertificateIssueIn(_In):
    certificate_type: Literal["LEAVING", "TRANSFER"]


class CertificateAmendIn(_In):
    kind: Literal["CORRECTION", "REISSUE"]
    reason: str = Field(min_length=1, max_length=240)
    expected_row_version: int = Field(ge=1)


class CertificateVoidIn(_In):
    reason: str = Field(min_length=1, max_length=240)
    expected_row_version: int = Field(ge=1)


class CertificateVersionOut(_Out):
    version_number: int
    version_kind: str
    reason: str | None
    issued_on: date
    issued_by_user_id: int | None
    snapshot_sha256: str
    created_at: datetime


class CertificateOut(_Out):
    id: int
    school_id: int
    student_id: int
    record_id: int
    certificate_type: str
    departure_kind: str
    certificate_number: str
    status: str
    current_version_number: int
    issued_on: date
    void_reason: str | None
    row_version: int


class CertificateDetailOut(CertificateOut):
    version: CertificateVersionOut
    snapshot: dict[str, Any]
    versions: list[CertificateVersionOut]


class CertificateListOut(BaseModel):
    items: list[CertificateOut]


# --- readmission ---------------------------------------------------------------------------------------------------


class ReadmissionPlacementIn(_In):
    academic_year_id: int = Field(ge=1)
    class_id: int = Field(ge=1)
    stream_id: int | None = Field(default=None, ge=1)
    section_id: int | None = Field(default=None, ge=1)
    campus_id: int | None = Field(default=None, ge=1)
    reserve_capacity: bool = False


class ReadmissionIn(_In):
    reason: str = Field(min_length=1, max_length=240)
    # Deliberately optional in the schema so that a missing decision is a stable 409, not a generic 422.
    admission_number_decision: str | None = Field(default=None, max_length=24)
    started_on: date | None = None
    placement: ReadmissionPlacementIn | None = None


class ReadmissionOut(_Out):
    id: int
    school_id: int
    student_id: int
    previous_record_id: int
    new_record_id: int
    new_enrollment_id: int | None
    reason: str
    admission_number_decision: str
    previous_admission_number: str | None
    previous_gr_number: str | None
    gr_state: str
    created_at: datetime


class ReadmissionResultOut(BaseModel):
    readmission: ReadmissionOut
    admission_number: str | None
    unresolved: list[str]


class ReadmissionListOut(BaseModel):
    items: list[ReadmissionOut]


# --- history -------------------------------------------------------------------------------------------------------


class LifecycleEventOut(BaseModel):
    kind: str
    id: int
    at: datetime
    status: str
    detail: dict[str, Any]


class LifecycleHistoryOut(BaseModel):
    items: list[LifecycleEventOut]
