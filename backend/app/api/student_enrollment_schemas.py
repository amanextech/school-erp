"""Schemas for academic enrollment, placement and year history (STU-006).

Enrollments are institutional records: no response carries a name, birth date or contact
detail, only identifiers of the student and of the school's own academic structures.
"""

from __future__ import annotations

from datetime import date, datetime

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


class PlacementChangeIn(PlacementIn):
    # Required once the enrollment has a current placement: the version the caller saw.
    expected_placement_version: int | None = Field(default=None, ge=1)


class EnrollmentCreateIn(_In):
    academic_year_id: int = Field(ge=1)
    started_on: date | None = None
    enrollment_reference: str | None = Field(default=None, max_length=60)
    remarks: str | None = Field(default=None, max_length=240)
    placement: PlacementIn | None = None


class EnrollmentUpdateIn(_In):
    expected_row_version: int = Field(ge=1)
    enrollment_reference: str | None = Field(default=None, max_length=60)
    remarks: str | None = Field(default=None, max_length=240)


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
