"""Unit and structural tests for SCHOOL-FOUNDATION-004."""

from __future__ import annotations

from app.academics.templates import STARTER_BOARDS, STARTER_DISCLAIMER
from app.authz.permissions import (
    ALL,
    CATALOGUE,
    DEFAULT_PRINCIPAL_PERMISSIONS,
    SCHOOL_APPLICABLE,
    SUPPORT_GRANTABLE,
)
from app.main import create_app


def test_academic_permissions_registered_and_school_applicable() -> None:
    expected = {"academic.view", "academic.manage", "academic_calendar.manage"}
    assert expected.issubset(ALL)
    assert expected.issubset(SCHOOL_APPLICABLE)
    assert expected.issubset(DEFAULT_PRINCIPAL_PERMISSIONS)
    assert "academic.view" in SUPPORT_GRANTABLE
    assert "academic.manage" not in SUPPORT_GRANTABLE
    assert len(CATALOGUE) == 111  # +39 student (incl. 2 approval, 7 reporting/regulatory), +14 student lifecycle permissions


def test_starter_board_templates_cover_cbse_cisce_gseb() -> None:
    codes = {entry[0] for entry in STARTER_BOARDS}
    assert codes == {"CBSE", "CISCE", "GSEB"}
    assert "not an officially certified" in STARTER_DISCLAIMER
    for _, _, _, _, _, _, structure in STARTER_BOARDS:
        assert structure["levels"]
        assert structure["departments"]
        assert structure["streams"]
        assert structure["classes"]
        for cls in structure["classes"]:
            assert cls["sections"]


def test_academic_routes_registered_in_openapi() -> None:
    app = create_app()
    paths = app.openapi()["paths"]
    base = "/api/v1/organizations/{organization_id}/schools/{school_id}"
    for suffix in (
        "/academic-boards",
        "/academic-templates/{template_id}/versions",
        "/academic-configs/from-template",
        "/academic-configs",
        "/academic-configs/{config_id}",
        "/academic-configs/{config_id}/activate",
        "/academic-configs/{config_id}/archive",
        "/academic-years",
        "/academic-years/{year_id}",
        "/academic-years/{year_id}/lifecycle",
        "/academic-years/{year_id}/terms",
        "/academic-years/{year_id}/calendar-entries",
        "/academic-departments",
        "/academic-configs/{config_id}/streams",
        "/academic-configs/{config_id}/levels",
        "/academic-configs/{config_id}/classes",
        "/academic-configs/{config_id}/sections",
    ):
        assert f"{base}{suffix}" in paths
