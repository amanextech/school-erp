"""Pydantic request and response schemas for the Academic Foundation APIs."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AcademicTemplateSummaryOut(BaseModel):
    id: int
    board_id: int
    template_code: str
    name: str
    description: str | None = None
    is_working_day: bool | None = None
    status: str
    latest_version_id: int | None = None
    latest_version_number: int | None = None
    latest_version_label: str | None = None


class AcademicBoardOut(BaseModel):
    id: int
    board_code: str
    name: str
    short_name: str
    description: str | None = None
    is_system: bool
    status: str
    templates: list[AcademicTemplateSummaryOut] = Field(default_factory=list)


class AcademicBoardListOut(BaseModel):
    items: list[AcademicBoardOut]


class AcademicTemplateVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    template_id: int
    version_number: int
    version_label: str
    structure_json: dict[str, Any]
    disclaimer: str
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class AcademicTemplateVersionListOut(BaseModel):
    items: list[AcademicTemplateVersionOut]


class SchoolAcademicConfigFromTemplateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_version_id: int = Field(ge=1)
    config_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    effective_from: date
    effective_to: date | None = None
    activate: bool = False


class SchoolAcademicConfigCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    effective_from: date
    effective_to: date | None = None
    source_config_id: int | None = Field(default=None, ge=1)
    source_board_id: int | None = Field(default=None, ge=1)


class SchoolAcademicConfigUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None


class SchoolAcademicConfigTransitionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class SchoolAcademicConfigOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    config_code: str
    name: str
    version_number: int
    source_board_id: int | None = None
    source_template_version_id: int | None = None
    status: str
    effective_from: date
    effective_to: date | None = None
    activated_at: datetime | None = None
    archived_at: datetime | None = None
    cloning_diagnostics: dict[str, Any] | None = None
    is_locked_for_history: bool
    created_by_user_id: int | None = None
    created_at: datetime
    updated_at: datetime
    row_version: int


class SchoolAcademicConfigListOut(BaseModel):
    items: list[SchoolAcademicConfigOut]
    total: int
    limit: int
    offset: int


class AcademicLevelCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    parent_level_id: int | None = Field(default=None, ge=1)
    display_order: int = Field(default=1, ge=1)
    effective_from: date | None = None
    effective_to: date | None = None


class AcademicLevelUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = None
    parent_level_id: int | None = Field(default=None, ge=1)
    display_order: int | None = Field(default=None, ge=1)
    effective_from: date | None = None
    effective_to: date | None = None
    status: Literal["ACTIVE", "INACTIVE"] | None = None


class AcademicLevelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    config_id: int
    parent_level_id: int | None = None
    level_code: str
    name: str
    display_order: int
    effective_from: date | None = None
    effective_to: date | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class AcademicLevelListOut(BaseModel):
    items: list[AcademicLevelOut]


class AcademicDepartmentCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    display_order: int = Field(default=1, ge=1)


class AcademicDepartmentUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = None
    description: str | None = Field(default=None, max_length=500)
    display_order: int | None = Field(default=None, ge=1)
    status: Literal["ACTIVE", "INACTIVE"] | None = None


class AcademicDepartmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    department_code: str
    name: str
    description: str | None = None
    display_order: int
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class AcademicDepartmentListOut(BaseModel):
    items: list[AcademicDepartmentOut]


class AcademicStreamCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stream_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    department_id: int | None = Field(default=None, ge=1)
    display_order: int = Field(default=1, ge=1)


class AcademicStreamUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = None
    department_id: int | None = Field(default=None, ge=1)
    display_order: int | None = Field(default=None, ge=1)
    status: Literal["ACTIVE", "INACTIVE"] | None = None


class AcademicStreamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    config_id: int
    department_id: int | None = None
    department_name_snapshot: str | None = None
    stream_code: str
    name: str
    display_order: int
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class AcademicStreamListOut(BaseModel):
    items: list[AcademicStreamOut]


class AcademicClassCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    level_id: int | None = Field(default=None, ge=1)
    department_id: int | None = Field(default=None, ge=1)
    display_order: int = Field(default=1, ge=1)
    allows_streams: bool = False
    effective_from: date | None = None
    effective_to: date | None = None


class AcademicClassUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = None
    level_id: int | None = Field(default=None, ge=1)
    department_id: int | None = Field(default=None, ge=1)
    display_order: int | None = Field(default=None, ge=1)
    allows_streams: bool | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    status: Literal["ACTIVE", "INACTIVE"] | None = None


class AcademicClassOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    config_id: int
    level_id: int | None = None
    department_id: int | None = None
    department_name_snapshot: str | None = None
    class_code: str
    name: str
    display_order: int
    allows_streams: bool
    effective_from: date | None = None
    effective_to: date | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class AcademicClassListOut(BaseModel):
    items: list[AcademicClassOut]


class AcademicSectionCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_id: int = Field(ge=1)
    section_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    stream_id: int | None = Field(default=None, ge=1)
    display_order: int = Field(default=1, ge=1)
    capacity: int | None = Field(default=None, ge=1)
    effective_from: date | None = None
    effective_to: date | None = None


class AcademicSectionUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = None
    stream_id: int | None = Field(default=None, ge=1)
    display_order: int | None = Field(default=None, ge=1)
    capacity: int | None = Field(default=None, ge=1)
    effective_from: date | None = None
    effective_to: date | None = None
    status: Literal["ACTIVE", "INACTIVE"] | None = None


class AcademicSectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    config_id: int
    class_id: int
    stream_id: int | None = None
    section_code: str
    name: str
    display_order: int
    capacity: int | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class AcademicSectionListOut(BaseModel):
    items: list[AcademicSectionOut]


class SchoolAcademicConfigDetailOut(BaseModel):
    config: SchoolAcademicConfigOut
    levels: list[AcademicLevelOut]
    streams: list[AcademicStreamOut]
    classes: list[AcademicClassOut]
    sections: list[AcademicSectionOut]


class AcademicYearCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    year_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    starts_on: date
    ends_on: date
    academic_config_id: int | None = Field(default=None, ge=1)
    calendar_settings_json: dict[str, Any] | None = None


class AcademicYearUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    academic_config_id: int | None = Field(default=None, ge=1)
    calendar_settings_json: dict[str, Any] | None = None


class AcademicYearLifecycleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    action: Literal["ACTIVATE", "CLOSE", "ARCHIVE"]


class AcademicYearOut(BaseModel):
    id: int
    organization_id: int
    school_id: int
    academic_config_id: int | None = None
    year_code: str
    name: str
    starts_on: date
    ends_on: date
    status: str
    calendar_timezone: str | None = None
    effective_timezone: str
    timezone_inherited: bool
    calendar_settings_json: dict[str, Any] | None = None
    activated_at: datetime | None = None
    closed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    row_version: int


class AcademicYearListOut(BaseModel):
    items: list[AcademicYearOut]
    total: int
    limit: int
    offset: int


class AcademicTermCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    term_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    starts_on: date
    ends_on: date
    display_order: int = Field(default=1, ge=1)


class AcademicTermUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = None
    display_order: int | None = Field(default=None, ge=1)
    starts_on: date | None = None
    ends_on: date | None = None
    status: Literal["ACTIVE", "INACTIVE"] | None = None


class AcademicTermOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    academic_year_id: int
    term_code: str
    name: str
    display_order: int
    starts_on: date
    ends_on: date
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class AcademicTermListOut(BaseModel):
    items: list[AcademicTermOut]


class AcademicCalendarEntryCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=160)
    entry_type: Literal["HOLIDAY", "VACATION", "ACADEMIC_EVENT", "TERM_BOUNDARY", "WORKING_DAY_EXCEPTION", "OTHER"]
    starts_on: date
    ends_on: date
    academic_term_id: int | None = Field(default=None, ge=1)
    entry_code: str | None = Field(default=None, max_length=40)
    description: str | None = Field(default=None, max_length=500)
    is_working_day: bool | None = None


class AcademicCalendarEntryUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    title: str | None = None
    entry_type: Literal["HOLIDAY", "VACATION", "ACADEMIC_EVENT", "TERM_BOUNDARY", "WORKING_DAY_EXCEPTION", "OTHER"] | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    description: str | None = Field(default=None, max_length=500)
    is_working_day: bool | None = None
    status: Literal["ACTIVE", "CANCELLED"] | None = None


class AcademicCalendarEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    academic_year_id: int
    academic_term_id: int | None = None
    entry_code: str | None = None
    title: str
    entry_type: str
    starts_on: date
    ends_on: date
    description: str | None = None
    is_working_day: bool | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class AcademicCalendarEntryListOut(BaseModel):
    items: list[AcademicCalendarEntryOut]


class AcademicProgressionRuleCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config_id: int = Field(ge=1)
    rule_name: str = Field(min_length=1, max_length=160)
    source_class_id: int = Field(ge=1)
    source_stream_id: int | None = Field(default=None, ge=1)
    outcome_type: Literal["PROMOTE", "GRADUATE", "RETAIN", "ALTERNATIVE_PATHWAY"]
    target_class_id: int | None = Field(default=None, ge=1)
    target_stream_id: int | None = Field(default=None, ge=1)
    is_default: bool = True
    requires_approval: bool = False
    criteria_json: dict[str, Any] | None = None
    effective_from: date
    effective_to: date | None = None


class AcademicProgressionRuleActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class AcademicProgressionRuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    config_id: int
    rule_name: str
    source_class_id: int
    source_stream_id: int | None = None
    outcome_type: str
    target_class_id: int | None = None
    target_stream_id: int | None = None
    is_default: bool
    requires_approval: bool
    criteria_json: dict[str, Any] | None = None
    effective_from: date
    effective_to: date | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class AcademicProgressionRuleListOut(BaseModel):
    items: list[AcademicProgressionRuleOut]


class AcademicProgressionPreviewOut(BaseModel):
    config_id: int
    source_class_id: int
    source_stream_id: int | None = None
    as_of: date
    default_rule: AcademicProgressionRuleOut | None = None
    available_pathways: list[AcademicProgressionRuleOut]
