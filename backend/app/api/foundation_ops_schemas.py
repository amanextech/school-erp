"""Pydantic schemas for SCH-032 (Rollover), SCH-034 (Bulk Import/Export), and SCH-033 (Readiness)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class RolloverPreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_academic_year_id: int = Field(ge=1)
    source_config_id: int | None = Field(default=None, ge=1)
    destination_year_code: str = Field(min_length=1, max_length=40)
    destination_year_name: str = Field(min_length=1, max_length=120)
    destination_starts_on: date
    destination_ends_on: date
    destination_config_code: str = Field(min_length=1, max_length=40)
    destination_config_name: str = Field(min_length=1, max_length=160)
    selected_categories: list[str]
    include_draft_capacity: bool = False


class RolloverExecuteIn(RolloverPreviewIn):
    idempotency_key: str = Field(min_length=1, max_length=64)


class RolloverPreviewOut(BaseModel):
    source_academic_year_id: int
    source_config_id: int
    destination_year_code: str
    destination_config_code: str
    selected_categories: list[str]
    can_execute: bool
    conflicts: list[dict[str, Any]]
    warnings: list[dict[str, Any]]
    eligible_counts: dict[str, int]
    skipped_associations: list[dict[str, Any]]
    term_mapping_preview: list[dict[str, Any]]
    capacity_inputs_preview: list[dict[str, Any]]


class AcademicRolloverRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    idempotency_key: str
    source_academic_year_id: int
    source_config_id: int
    destination_academic_year_id: int
    destination_config_id: int
    selected_categories_json: list[str]
    diagnostics_json: dict[str, Any]
    status: str
    executed_by_user_id: int
    executed_at: datetime
    row_version: int


class BulkEntityInventoryOut(BaseModel):
    supported: list[dict[str, Any]]
    unsupported: dict[str, str]
    limits: dict[str, Any]


class BulkTemplateOut(BaseModel):
    entity_type: str
    template_version: str
    formats: list[str]
    required_columns: list[str]
    optional_columns: list[str]
    required_permission: str
    export_permission: str
    example_row: dict[str, Any]
    sample_csv: str


class BulkImportPreviewOut(BaseModel):
    entity_type: str
    template_version: str
    duplicate_mode: str
    file_sha256: str
    total_rows: int
    valid_count: int
    duplicate_count: int
    error_count: int
    can_execute: bool
    errors: list[dict[str, Any]]
    duplicates: list[dict[str, Any]]


class BulkImportBatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    idempotency_key: str
    entity_type: str
    template_version: str
    duplicate_mode: str
    file_sha256: str
    total_rows: int
    created_count: int
    updated_count: int
    skipped_count: int
    failed_count: int
    result_summary_json: dict[str, Any]
    status: str
    executed_by_user_id: int
    executed_at: datetime
    row_version: int


class ReadinessRuleOut(BaseModel):
    rule_id: str
    category: str
    description: str
    applicability: str
    status: str
    evidence_summary: str
    missing_requirement: str | None = None
    recommended_action: str | None = None
    capability_id: str


class SchoolReadinessOut(BaseModel):
    organization_id: int
    school_id: int
    summary: dict[str, Any]
    rules: list[ReadinessRuleOut]
    future_modules: dict[str, Any]
