"""Pydantic schemas for SCH-025 (Campus Buildings, Floors, and Facilities)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class CampusBuildingCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    building_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=500)


class CampusBuildingUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    status: str | None = Field(default=None, max_length=24)


class CampusBuildingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    campus_id: int
    building_code: str
    name: str
    description: str | None = None
    status: str
    row_version: int


class CampusBuildingListOut(BaseModel):
    items: list[CampusBuildingOut]


class CampusFloorCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    floor_code: str = Field(min_length=1, max_length=40)
    label: str = Field(min_length=1, max_length=120)
    display_order: int = 0


class CampusFloorUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    label: str | None = Field(default=None, min_length=1, max_length=120)
    display_order: int | None = None
    status: str | None = Field(default=None, max_length=24)


class CampusFloorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    campus_id: int
    building_id: int
    floor_code: str
    label: str
    display_order: int
    status: str
    row_version: int


class CampusFloorListOut(BaseModel):
    items: list[CampusFloorOut]


class CampusFacilityCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    facility_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    facility_type: str = Field(min_length=2, max_length=40)
    building_id: int | None = Field(default=None, ge=1)
    floor_id: int | None = Field(default=None, ge=1)
    description: str | None = Field(default=None, max_length=500)
    physical_capacity: int | None = Field(default=None, ge=1)


class CampusFacilityUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    facility_type: str | None = Field(default=None, min_length=2, max_length=40)
    description: str | None = Field(default=None, max_length=500)
    physical_capacity: int | None = Field(default=None, ge=1)
    clear_physical_capacity: bool = False
    status: str | None = Field(default=None, max_length=24)


class CampusFacilityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    campus_id: int
    building_id: int | None = None
    floor_id: int | None = None
    facility_code: str
    name: str
    facility_type: str
    description: str | None = None
    physical_capacity: int | None = None
    status: str
    row_version: int


class CampusFacilityListOut(BaseModel):
    items: list[CampusFacilityOut]
