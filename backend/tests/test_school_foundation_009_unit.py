"""Unit and structural tests for SCHOOL-FOUNDATION-009 (SCH-025, SCH-035, SCH-026)."""

from __future__ import annotations

from app.academics.planning_models import (
    AcademicCampusAssociation,
    AcademicCapacityPlan,
    AcademicFacilityAssociation,
)
from app.authz.permissions import CATALOGUE, DEFAULT_PRINCIPAL_PERMISSIONS, SCHOOL_APPLICABLE
from app.facilities.models import CampusBuilding, CampusFacility, CampusFloor


def test_009_permission_catalogue_and_default_principal_boundary() -> None:
    assert "academic_capacity.approve" in CATALOGUE
    assert "academic_capacity.approve" in SCHOOL_APPLICABLE
    # RBAC-IMPL-001-R2 (approved, activated at 0044) added it to the Principal bundle.
    assert "academic_capacity.approve" in DEFAULT_PRINCIPAL_PERMISSIONS


def test_009_tables_and_columns_registered() -> None:
    assert CampusBuilding.__tablename__ == "campus_building"
    assert CampusFloor.__tablename__ == "campus_floor"
    assert CampusFacility.__tablename__ == "campus_facility"
    assert AcademicCampusAssociation.__tablename__ == "academic_campus_association"
    assert AcademicFacilityAssociation.__tablename__ == "academic_facility_association"
    assert AcademicCapacityPlan.__tablename__ == "academic_capacity_plan"
