"""Schemas for student identifiers, the General Register and the readmission gate.

Numbers are institutional identifiers, not personal details: no response here carries a name,
date of birth or contact detail.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Registry = Literal["ADMISSION_NO", "GR_NO"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SchemeSummaryOut(BaseModel):
    id: int
    scheme_code: str
    version_number: int
    format_pattern: str
    reset_policy: str
    effective_from: date
    effective_to: date | None


class RegistryStatusOut(BaseModel):
    registry: Registry
    scheme: SchemeSummaryOut | None
    issued_count: int


class RegistryStatusListOut(BaseModel):
    items: list[RegistryStatusOut]


class AllocateIn(_In):
    registry: Registry
    effective_on: date | None = None


class ManualIssueIn(_In):
    registry: Registry
    value: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=240)
    effective_on: date | None = None


class CorrectIn(_In):
    expected_row_version: int = Field(ge=1)
    new_value: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=240)


class IdentifierOut(BaseModel):
    id: int
    student_id: int
    student_school_record_id: int
    registry: Registry
    value: str
    status: str
    source: str
    effective_on: date
    superseded_on: date | None
    replaces_identifier_id: int | None
    reason: str | None
    row_version: int


class IdentifierListOut(BaseModel):
    items: list[IdentifierOut]


class AllocationOut(BaseModel):
    identifier: IdentifierOut
    allocated_now: bool


class EntryCreateIn(_In):
    registered_on: date | None = None


class ExitIn(_In):
    expected_row_version: int = Field(ge=1)
    kind: Literal["WITHDRAWN", "TRANSFERRED"]
    exit_on: date
    reference: str | None = Field(default=None, max_length=80)


class FinalizeIn(_In):
    expected_row_version: int = Field(ge=1)


class EntryOut(BaseModel):
    id: int
    student_id: int
    student_school_record_id: int
    registered_on: date
    status: str
    exit_on: date | None
    exit_reference: str | None
    admission_number: str | None
    gr_number: str | None
    admission_identifier_id: int | None
    gr_identifier_id: int | None
    previous_entry_id: int | None
    readmission_rule: str | None
    readmission_basis: str | None
    readmission_policy_id: int | None
    finalized: bool
    finalized_at: datetime | None
    row_version: int


class EntryListOut(BaseModel):
    items: list[EntryOut]


class PolicyIn(_In):
    readmission_gr_rule: Literal["REUSE_PREVIOUS", "ALLOCATE_NEW", "CASE_BY_CASE"]
    basis_reference: str = Field(min_length=1, max_length=240)
    effective_from: date | None = None


class PolicyOut(BaseModel):
    id: int
    readmission_gr_rule: str
    basis_reference: str
    effective_from: date
    status: str
    retired_on: date | None
    row_version: int


class PolicyListOut(BaseModel):
    items: list[PolicyOut]


class DecisionIn(_In):
    previous_entry_id: int = Field(ge=1)
    decision: Literal["REUSE_PREVIOUS", "ALLOCATE_NEW"]
    reason: str = Field(min_length=1, max_length=500)
    basis_reference: str = Field(min_length=1, max_length=240)


class DecisionOut(BaseModel):
    id: int
    student_id: int
    previous_entry_id: int
    decision: str
    reason: str
    basis_reference: str
    status: str
    consumed_by_entry_id: int | None
    decided_by_user_id: int | None
    created_at: datetime


class DecisionListOut(BaseModel):
    items: list[DecisionOut]


class ReadmissionEvaluationOut(BaseModel):
    student_id: int
    state: str
    decision_required: bool
    resolved_rule: str | None
    previous_entry_id: int | None
    previous_admission_number: str | None
    previous_gr_number: str | None
    policy: PolicyOut | None
    decision: DecisionOut | None
    live_record_id: int | None
    live_record_has_entry: bool
