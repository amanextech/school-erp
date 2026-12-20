"""Pydantic schemas for SCH-023 (Mediums), SCH-024 (Subjects/Curriculum), and SCH-027 (Working Patterns/Shifts)."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class TeachingMediumCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    medium_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    is_default: bool = False


class TeachingMediumUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    is_default: bool | None = None
    status: str | None = Field(default=None, max_length=24)


class TeachingMediumOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    medium_code: str
    name: str
    description: str | None = None
    is_default: bool
    status: str
    row_version: int


class TeachingMediumListOut(BaseModel):
    items: list[TeachingMediumOut]


class AcademicMediumAssignmentCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    medium_id: int = Field(ge=1)
    target_kind: str = Field(min_length=1, max_length=24)
    class_id: int | None = Field(default=None, ge=1)
    stream_id: int | None = Field(default=None, ge=1)
    section_id: int | None = Field(default=None, ge=1)
    is_primary: bool = True


class AcademicMediumAssignmentActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class AcademicMediumAssignmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    config_id: int
    medium_id: int
    medium_code_snapshot: str | None = None
    medium_name_snapshot: str | None = None
    target_kind: str
    class_id: int | None = None
    stream_id: int | None = None
    section_id: int | None = None
    is_primary: bool
    status: str
    row_version: int


class AcademicMediumAssignmentListOut(BaseModel):
    items: list[AcademicMediumAssignmentOut]


class EffectiveMediumResolutionOut(BaseModel):
    source_level: str
    mediums: list[TeachingMediumOut]


class AcademicSubjectCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    category: str = Field(default="CORE", max_length=24)
    description: str | None = Field(default=None, max_length=500)
    department_id: int | None = Field(default=None, ge=1)


class AcademicSubjectUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    category: str | None = Field(default=None, max_length=24)
    description: str | None = Field(default=None, max_length=500)
    department_id: int | None = Field(default=None, ge=1)
    status: str | None = Field(default=None, max_length=24)


class AcademicSubjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    subject_code: str
    name: str
    category: str
    description: str | None = None
    department_id: int | None = None
    status: str
    row_version: int


class AcademicSubjectListOut(BaseModel):
    items: list[AcademicSubjectOut]


class CurriculumOfferingCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_id: int = Field(ge=1)
    level_id: int | None = Field(default=None, ge=1)
    class_id: int | None = Field(default=None, ge=1)
    stream_id: int | None = Field(default=None, ge=1)
    section_id: int | None = Field(default=None, ge=1)
    offering_type: str = Field(default="MANDATORY", max_length=24)
    display_order: int = Field(default=1, ge=1)


class CurriculumOfferingActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class CurriculumOfferingUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    offering_type: str | None = Field(default=None, max_length=24)
    display_order: int | None = Field(default=None, ge=1)


class CurriculumOfferingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    config_id: int
    subject_id: int
    subject_code_snapshot: str
    subject_name_snapshot: str
    level_id: int | None = None
    class_id: int | None = None
    stream_id: int | None = None
    section_id: int | None = None
    offering_type: str
    display_order: int
    status: str
    row_version: int


class CurriculumOfferingListOut(BaseModel):
    items: list[CurriculumOfferingOut]


class SubjectGroupCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    group_kind: str = Field(default="ELECTIVE_GROUP", max_length=24)
    class_id: int | None = Field(default=None, ge=1)
    stream_id: int | None = Field(default=None, ge=1)
    min_select: int = Field(default=1, ge=0)
    max_select: int = Field(default=1, ge=1)
    display_order: int = Field(default=1, ge=1)


class SubjectGroupUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    min_select: int | None = Field(default=None, ge=0)
    max_select: int | None = Field(default=None, ge=1)
    display_order: int | None = Field(default=None, ge=1)


class SubjectGroupActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class SubjectGroupItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    config_id: int
    group_id: int
    offering_id: int
    display_order: int
    status: str


class SubjectGroupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    config_id: int
    group_code: str
    name: str
    group_kind: str
    class_id: int | None = None
    stream_id: int | None = None
    min_select: int
    max_select: int
    display_order: int
    status: str
    row_version: int
    #: Current (ACTIVE) members, in display order.
    items: list[SubjectGroupItemOut]


class SubjectGroupListOut(BaseModel):
    items: list[SubjectGroupOut]


class SubjectGroupItemCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offering_id: int = Field(ge=1)
    display_order: int = Field(default=1, ge=1)


class WorkingPatternCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pattern_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    pattern_type: str = Field(min_length=1, max_length=24)
    weekdays: list[str]
    anchor_date: date | None = None
    alternate_weekdays: list[str] | None = None
    week_of_month_rules: dict[str, list[int]] | None = None
    campus_id: int | None = Field(default=None, ge=1)
    academic_year_id: int | None = Field(default=None, ge=1)
    effective_from: date
    effective_to: date | None = None
    # Records past configuration made at onboarding (needs effective_to and a reason; see SCH-027).
    historical: bool = False
    historical_reason: str | None = Field(default=None, max_length=500)


class WorkingPatternActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class WorkingPatternUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    pattern_type: str | None = Field(default=None, max_length=24)
    weekdays: list[str] | None = None
    anchor_date: date | None = None
    alternate_weekdays: list[str] | None = None
    week_of_month_rules: dict[str, list[int]] | None = None
    campus_id: int | None = Field(default=None, ge=1)
    academic_year_id: int | None = Field(default=None, ge=1)
    effective_from: date | None = None
    effective_to: date | None = None
    clear_effective_to: bool = False
    clear_campus: bool = False
    clear_academic_year: bool = False


class HistoricalCorrectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    change_reason: str = Field(min_length=1, max_length=500)


class WorkingPatternRetireIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    effective_to: date | None = None


class WorkingPatternOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    campus_id: int | None = None
    academic_year_id: int | None = None
    pattern_code: str
    revision_number: int = 1
    name: str
    pattern_type: str
    weekdays_json: list[str]
    anchor_date: date | None = None
    alternate_weekdays_json: list[str] | None = None
    week_of_month_rules_json: dict[str, list[int]] | None = None
    effective_from: date
    effective_to: date | None = None
    status: str
    is_historical: bool = False
    historical_reason: str | None = None
    row_version: int
    # Campus records only, derived on read (L-6): where the record stands against the Campus assignment it
    # was set up under. NONE: that assignment was cancelled or never held the record's first day.
    assignment_id: int | None = None
    assignment_state: Literal["CURRENT", "UPCOMING", "ENDED", "NONE"] | None = None
    assignment_ends_on: date | None = None
    superseded_by_reassignment: bool = False


class WorkingPatternListOut(BaseModel):
    items: list[WorkingPatternOut]


class SchoolShiftCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shift_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    start_time_local: str = Field(min_length=5, max_length=5)
    end_time_local: str = Field(min_length=5, max_length=5)
    campus_id: int | None = Field(default=None, ge=1)
    effective_from: date
    effective_to: date | None = None
    historical: bool = False
    historical_reason: str | None = Field(default=None, max_length=500)


class SchoolShiftActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class SchoolShiftUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    start_time_local: str | None = Field(default=None, min_length=5, max_length=5)
    end_time_local: str | None = Field(default=None, min_length=5, max_length=5)
    campus_id: int | None = Field(default=None, ge=1)
    effective_from: date | None = None
    effective_to: date | None = None
    clear_effective_to: bool = False
    clear_campus: bool = False


class SchoolShiftRetireIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    effective_to: date | None = None


class SchoolShiftOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    campus_id: int | None = None
    shift_code: str
    revision_number: int = 1
    name: str
    start_time_local: str
    end_time_local: str
    effective_from: date
    effective_to: date | None = None
    status: str
    is_historical: bool = False
    historical_reason: str | None = None
    row_version: int
    # Campus records only, derived on read (L-6): where the record stands against the Campus assignment it
    # was set up under. NONE: that assignment was cancelled or never held the record's first day.
    assignment_id: int | None = None
    assignment_state: Literal["CURRENT", "UPCOMING", "ENDED", "NONE"] | None = None
    assignment_ends_on: date | None = None
    superseded_by_reassignment: bool = False


class SchoolShiftListOut(BaseModel):
    items: list[SchoolShiftOut]


class OperatingWindowOut(BaseModel):
    shift_id: int | None = None
    shift_code: str
    name: str
    campus_id: int | None = None
    start_time_local: str
    end_time_local: str


class WorkingDayResolutionOut(BaseModel):
    target_date: date
    timezone: str
    is_working_day: bool
    resolution_source: str
    working_pattern_id: int | None = None
    calendar_entry_id: int | None = None
    from_historical_record: bool = False
    operating_windows: list[OperatingWindowOut]
