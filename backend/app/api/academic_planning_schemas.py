"""Pydantic schemas for SCH-035 (Academic Campus/Facility Associations) & SCH-026 (Capacity Planning)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AcademicCampusAssociationCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_kind: str = Field(min_length=1, max_length=24)
    level_id: int | None = Field(default=None, ge=1)
    class_id: int | None = Field(default=None, ge=1)
    stream_id: int | None = Field(default=None, ge=1)
    section_id: int | None = Field(default=None, ge=1)
    campus_id: int = Field(ge=1)
    is_primary: bool = True
    effective_from: date
    effective_to: date | None = None


class AcademicAssociationUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    is_primary: bool | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    clear_effective_to: bool = False


class AcademicAssociationActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class AcademicAssociationEndIn(BaseModel):
    """End present/future applicability (F-22). ``effective_to`` is exclusive."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    effective_to: date


class AcademicCampusAssociationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    config_id: int
    target_kind: str
    level_id: int | None = None
    class_id: int | None = None
    stream_id: int | None = None
    section_id: int | None = None
    campus_id: int
    campus_code_snapshot: str | None = None
    campus_name_snapshot: str
    is_primary: bool
    effective_from: date
    effective_to: date | None = None
    status: str
    row_version: int


class AcademicCampusAssociationListOut(BaseModel):
    items: list[AcademicCampusAssociationOut]


class AcademicFacilityAssociationCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_kind: str = Field(min_length=1, max_length=24)
    level_id: int | None = Field(default=None, ge=1)
    class_id: int | None = Field(default=None, ge=1)
    stream_id: int | None = Field(default=None, ge=1)
    section_id: int | None = Field(default=None, ge=1)
    campus_id: int = Field(ge=1)
    facility_id: int = Field(ge=1)
    is_primary: bool = True
    effective_from: date
    effective_to: date | None = None


class AcademicFacilityAssociationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    config_id: int
    target_kind: str
    level_id: int | None = None
    class_id: int | None = None
    stream_id: int | None = None
    section_id: int | None = None
    campus_id: int
    facility_id: int
    facility_code_snapshot: str
    facility_name_snapshot: str
    facility_type_snapshot: str
    facility_capacity_snapshot: int | None = None
    is_primary: bool
    effective_from: date
    effective_to: date | None = None
    status: str
    row_version: int


class AcademicFacilityAssociationListOut(BaseModel):
    items: list[AcademicFacilityAssociationOut]


class AcademicCapacityPlanCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    academic_year_id: int = Field(ge=1)
    config_id: int = Field(ge=1)
    scope_level: str = Field(min_length=1, max_length=24)
    class_id: int | None = Field(default=None, ge=1)
    stream_id: int | None = Field(default=None, ge=1)
    section_id: int | None = Field(default=None, ge=1)
    campus_id: int | None = Field(default=None, ge=1)
    planned_capacity: int = Field(ge=0)
    effective_from: date | None = None
    effective_to: date | None = None
    remarks: str | None = Field(default=None, max_length=500)


class AcademicCapacityPlanUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    planned_capacity: int | None = Field(default=None, ge=0)
    effective_from: date | None = None
    effective_to: date | None = None
    remarks: str | None = Field(default=None, max_length=500)


class AcademicCapacityPlanActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=500)
    remarks: str | None = Field(default=None, max_length=500)


class AcademicCapacityPlanReviseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    planned_capacity: int = Field(ge=0)
    remarks: str | None = Field(default=None, max_length=500)
    # F-19: optional future date on which the replacement takes effect (default: same period).
    effective_from: date | None = None


class AcademicCapacityPlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    academic_year_id: int
    config_id: int
    scope_level: str
    class_id: int | None = None
    stream_id: int | None = None
    section_id: int | None = None
    campus_id: int | None = None
    revision_number: int
    supersedes_plan_id: int | None = None
    planned_capacity: int
    approved_capacity: int | None = None
    effective_from: date
    effective_to: date | None = None
    remarks: str | None = None
    status: str
    approval_request_id: int | None = None
    created_by_user_id: int
    approved_by_user_id: int | None = None
    approved_at: datetime | None = None
    row_version: int
    # Server-calculated on the list only; the decision is re-checked on submit.
    may_approve: bool | None = None
    may_reject: bool | None = None


class AcademicCapacityPlanListOut(BaseModel):
    items: list[AcademicCapacityPlanOut]


class CapacityResolutionOut(BaseModel):
    academic_year_id: int
    as_of_date: date
    inherited_aggregate_capacity: int | None = None
    resolved_capacity: int | None = None
    source_kind: str
    resolved_scope: str | None = None
    approval_status: str | None = None
    is_authoritative: bool
    is_inherited: bool = False
    plan_id: int | None = None
    broader_approved_constraint: dict[str, Any] | None = None
    broader_approved_constraints: list[dict[str, Any]] = []
    aggregate_advisory: dict[str, Any] | None = None
    physical_advisory: dict[str, Any] | None = None
