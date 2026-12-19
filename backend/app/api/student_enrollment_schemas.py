"""Schemas for academic enrollment, placement and year history (STU-006).

Enrollments are institutional records: no response carries a name, birth date or contact
detail, only identifiers of the student and of the school's own academic structures.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlacementIn(_In):
    class_id: int = Field(ge=1)
    stream_id: int | None = Field(default=None, ge=1)
    section_id: int | None = Field(default=None, ge=1)
    campus_id: int | None = Field(default=None, ge=1)
    effective_from: date | None = None
    reason: str | None = Field(default=None, max_length=240)
    # PLANNED enrollments only: ask the placement to hold a seat (needs an approved capacity plan).
    reserve_capacity: bool = False


class PlacementChangeIn(PlacementIn):
    # Required once the enrollment has a current placement: the version the caller saw.
    expected_placement_version: int | None = Field(default=None, ge=1)


class EnrollmentCreateIn(_In):
    academic_year_id: int = Field(ge=1)
    # ACTIVE enrols now; PLANNED prepares a year without touching the current enrollment.
    status: Literal["ACTIVE", "PLANNED"] = "ACTIVE"
    started_on: date | None = None
    enrollment_reference: str | None = Field(default=None, max_length=60)
    remarks: str | None = Field(default=None, max_length=240)
    placement: PlacementIn | None = None


class EnrollmentUpdateIn(_In):
    expected_row_version: int = Field(ge=1)
    enrollment_reference: str | None = Field(default=None, max_length=60)
    remarks: str | None = Field(default=None, max_length=240)
    started_on: date | None = None  # PLANNED enrollments only


class EnrollmentActivateIn(_In):
    expected_row_version: int = Field(ge=1)
    started_on: date | None = None


class EnrollmentCancelIn(_In):
    expected_row_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=240)


class EnrollmentEndIn(_In):
    expected_row_version: int = Field(ge=1)
    ended_on: date | None = None
    reason: str = Field(min_length=1, max_length=240)


class PlacementOut(BaseModel):
    id: int
    enrollment_id: int
    class_id: int
    stream_id: int | None
    section_id: int | None
    campus_id: int | None
    effective_from: date
    effective_to: date | None
    status: str
    reason: str | None
    reserves_capacity: bool = False
    created_at: datetime
    row_version: int


class EnrollmentOut(BaseModel):
    id: int
    student_id: int
    student_school_record_id: int
    academic_year_id: int
    status: str
    started_on: date
    ended_on: date | None
    end_reason: str | None
    enrollment_reference: str | None
    remarks: str | None
    activated_at: datetime | None = None
    row_version: int
    current_placement: PlacementOut | None


class EnrollmentListOut(BaseModel):
    items: list[EnrollmentOut]


class PlacementListOut(BaseModel):
    items: list[PlacementOut]


class YearEnrollmentPageOut(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[EnrollmentOut]


# --- STU-IMPL-005: eligibility, capacity, subjects, rosters, search -----------------------------------------


class EligibilityCheckOut(BaseModel):
    code: str
    source: str
    outcome: str
    reason_code: str | None
    message: str | None
    rule_id: int | None
    rule_ref: str | None
    exception_id: int | None
    waivable: bool


class EligibilityOut(BaseModel):
    purpose: str
    disposition: str
    as_of: date
    blocking: list[str]
    unverified: list[str]
    checks: list[EligibilityCheckOut]


class EligibilityCandidateIn(_In):
    academic_year_id: int = Field(ge=1)
    purpose: Literal["PLAN", "ENROLL", "ACTIVATE"] = "ENROLL"
    on: date | None = None
    placement: PlacementIn | None = None


class RuleIn(_In):
    rule_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    rule_type: Literal["MIN_AGE", "MAX_AGE", "PRIOR_CLASS_COMPLETED", "DOCUMENT_VERIFIED"]
    academic_year_id: int | None = Field(default=None, ge=1)
    applies_class_code: str | None = Field(default=None, max_length=40)
    threshold_years: int | None = Field(default=None, ge=0, le=100)
    reference_class_code: str | None = Field(default=None, max_length=40)
    document_category: str | None = Field(default=None, max_length=40)
    min_verification: Literal["INSTITUTION_PROVIDED", "INTERNALLY_REVIEWED", "EXTERNALLY_VERIFIED"] | None = None
    allows_exception: bool = False
    effective_from: date | None = None
    effective_to: date | None = None


class RuleRetireIn(_In):
    expected_row_version: int = Field(ge=1)


class RuleOut(BaseModel):
    id: int
    rule_code: str
    name: str
    rule_type: str
    academic_year_id: int | None
    applies_class_code: str | None
    threshold_years: int | None
    reference_class_code: str | None
    document_category: str | None
    min_verification: str | None
    allows_exception: bool
    status: str
    effective_from: date
    effective_to: date | None
    row_version: int


class RuleListOut(BaseModel):
    items: list[RuleOut]


class ExceptionIn(_In):
    rule_id: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=240)


class ExceptionRevokeIn(_In):
    expected_row_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=240)


class ExceptionOut(BaseModel):
    id: int
    enrollment_id: int
    rule_id: int
    original_outcome: str
    original_reason_code: str
    reason: str
    status: str
    granted_by_user_id: int | None
    revoked_by_user_id: int | None
    revoke_reason: str | None
    created_at: datetime
    row_version: int


class ExceptionListOut(BaseModel):
    items: list[ExceptionOut]


class SubjectAssignIn(_In):
    offering_id: int = Field(ge=1)
    effective_from: date | None = None


class SubjectChangeIn(_In):
    offering_id: int = Field(ge=1)
    expected_row_version: int = Field(ge=1)
    effective_from: date | None = None
    reason: str = Field(min_length=1, max_length=240)


class SubjectEndIn(_In):
    expected_row_version: int = Field(ge=1)
    effective_to: date | None = None
    reason: str = Field(min_length=1, max_length=240)


class SubjectOut(BaseModel):
    id: int
    enrollment_id: int
    offering_id: int
    subject_id: int
    selection_kind: str
    effective_from: date
    effective_to: date | None
    status: str
    reason: str | None
    replaces_id: int | None
    row_version: int


class SubjectListOut(BaseModel):
    items: list[SubjectOut]


class OfferingOut(BaseModel):
    offering_id: int
    subject_id: int
    subject_code: str
    subject_name: str
    offering_type: str


class GroupStateOut(BaseModel):
    group_id: int
    group_code: str
    kind: str
    min_select: int
    max_select: int
    selected: int
    member_count: int = 0
    required: int = 0


class AvailableSubjectsOut(BaseModel):
    offerings: list[OfferingOut]
    groups: list[GroupStateOut]
    unresolved_policy: list[str]


class SeatLineOut(BaseModel):
    scope_level: str
    scope_ref_id: int
    campus_id: int | None
    plan_id: int
    approved_capacity: int
    occupied: int
    reserved: int
    available: int
    enforced: bool


class CapacityOut(BaseModel):
    academic_year_id: int
    as_of: date
    lines: list[SeatLineOut]
    advisory: list[dict]
    policy: str


class RosterRowOut(BaseModel):
    student_id: int
    enrollment_id: int
    enrollment_status: str
    class_id: int
    stream_id: int | None
    section_id: int | None
    campus_id: int | None
    placement_from: date
    placement_to: date | None
    reserves_capacity: bool
    full_name: str | None


class RosterOut(BaseModel):
    academic_year_id: int
    as_of: date | None
    lifecycle: str
    total: int
    limit: int
    offset: int
    items: list[RosterRowOut]


class EnrollmentBriefOut(BaseModel):
    enrollment_id: int
    academic_year_id: int
    status: str
    class_id: int | None
    stream_id: int | None
    section_id: int | None
    campus_id: int | None


class SearchHitOut(BaseModel):
    student_id: int
    full_name: str
    student_status: str
    record_status: str
    admission_no: str | None
    gr_no: str | None
    enrollment: EnrollmentBriefOut | None


class SearchOut(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[SearchHitOut]
