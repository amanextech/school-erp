"""Schemas for student reports, government identifiers, regulatory mappings and data exchange (STU-IMPL-008).

Report rows and exchange records are shaped by the report kind or the schema, so they are carried as objects whose keys
are listed in ``columns`` / ``fields``. Identifier values are masked unless a caller with the reveal permission asks.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- reports --------------------------------------------------------------------------------------------------------


class ReportKindOut(BaseModel):
    kind: str
    description: str
    needs_academic_year: bool
    statuses: list[str]


class ReportKindListOut(BaseModel):
    items: list[ReportKindOut]


class ReportOut(BaseModel):
    kind: str
    columns: list[str]
    rows: list[dict[str, Any]]
    total: int
    limit: int
    offset: int
    summary: dict[str, Any] = Field(default_factory=dict)


# --- government identifiers -----------------------------------------------------------------------------------------


class GovIdTypeIn(_In):
    type_code: str = Field(min_length=1, max_length=40)
    display_name: str = Field(min_length=1, max_length=120)
    authority_name: str = Field(min_length=1, max_length=160)
    authority_reference: str | None = Field(default=None, max_length=160)
    min_length: int = Field(ge=1, le=64)
    max_length: int = Field(ge=1, le=64)
    character_class: Literal["NUMERIC", "ALPHANUMERIC", "ANY"]
    trust_wide: bool = False


class GovIdTypeRetireIn(_In):
    expected_row_version: int = Field(ge=1)


class GovIdTypeOut(_Out):
    id: int
    school_id: int | None
    type_code: str
    display_name: str
    authority_name: str
    authority_reference: str | None
    min_length: int
    max_length: int
    character_class: str
    status: str
    row_version: int


class GovIdTypeListOut(BaseModel):
    items: list[GovIdTypeOut]


class GovIdIn(_In):
    type_id: int = Field(ge=1)
    value: str = Field(min_length=1, max_length=64)
    effective_from: date | None = None
    issuing_authority_reference: str | None = Field(default=None, max_length=160)


class GovIdCorrectIn(_In):
    new_value: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=240)
    expected_row_version: int = Field(ge=1)
    issuing_authority_reference: str | None = Field(default=None, max_length=160)


class GovIdVerifyIn(_In):
    decision: Literal["VERIFIED", "REJECTED"]
    reference: str | None = Field(default=None, max_length=160)
    expected_row_version: int = Field(ge=1)


class GovIdOut(BaseModel):
    id: int
    school_id: int | None
    type_id: int
    type_code: str
    display_name: str
    value: str
    value_revealed: bool
    status: str
    verification_status: str
    verification_reference: str | None
    verified_at: datetime | None
    effective_from: date
    superseded_on: date | None
    issuing_authority_reference: str | None
    replaces_identifier_id: int | None
    reason: str | None
    row_version: int
    created_at: datetime


class GovIdListOut(BaseModel):
    items: list[GovIdOut]


# --- regulatory mappings --------------------------------------------------------------------------------------------


class MappingFieldIO(_In):
    source: str = Field(min_length=1, max_length=80)
    target: str = Field(min_length=1, max_length=80)
    required: bool = False
    validation: Literal["NONE", "NON_BLANK", "NUMERIC", "ALPHANUMERIC", "DATE"] = "NONE"
    max_length: int | None = Field(default=None, ge=1, le=500)


class MappingIn(_In):
    mapping_code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    authority_name: str = Field(min_length=1, max_length=160)
    reporting_context: str = Field(min_length=1, max_length=160)
    fields: list[MappingFieldIO] = Field(min_length=1, max_length=100)
    trust_wide: bool = False


class MappingUpdateIn(_In):
    expected_row_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    authority_name: str | None = Field(default=None, min_length=1, max_length=160)
    reporting_context: str | None = Field(default=None, min_length=1, max_length=160)
    fields: list[MappingFieldIO] | None = Field(default=None, min_length=1, max_length=100)


class MappingActivateIn(_In):
    basis_reference: str = Field(min_length=1, max_length=240)
    effective_from: date | None = None
    effective_to: date | None = None
    expected_row_version: int = Field(ge=1)


class MappingRetireIn(_In):
    expected_row_version: int = Field(ge=1)


class MappingEvaluateIn(_In):
    student_ids: list[int] = Field(min_length=1, max_length=500)


class MappingFieldOut(BaseModel):
    source: str
    target: str
    required: bool
    validation: str
    max_length: int | None


class MappingOut(BaseModel):
    id: int
    school_id: int | None
    mapping_code: str
    version_number: int
    name: str
    authority_name: str
    reporting_context: str
    status: str
    effective_from: date | None
    effective_to: date | None
    basis_reference: str | None
    fields: list[MappingFieldOut]
    row_version: int
    created_at: datetime
    activated_at: datetime | None


class MappingListOut(BaseModel):
    items: list[MappingOut]


# --- exchange -------------------------------------------------------------------------------------------------------


class ExchangeExportIn(_In):
    schema_code: str = Field(alias="schema", min_length=1, max_length=64)
    version: int = Field(ge=1)
    student_ids: list[int] | None = Field(default=None, max_length=200)
    academic_year_id: int | None = Field(default=None, ge=1)
    class_id: int | None = Field(default=None, ge=1)
    section_id: int | None = Field(default=None, ge=1)
    mapping_id: int | None = Field(default=None, ge=1)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ExchangeValidateIn(_In):
    schema_code: str = Field(alias="schema", min_length=1, max_length=64)
    version: int = Field(ge=1)
    records: list[dict[str, Any]] = Field(min_length=1, max_length=500)
    mapping_id: int | None = Field(default=None, ge=1)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)
