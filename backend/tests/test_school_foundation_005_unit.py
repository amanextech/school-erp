"""Unit and structural tests for SCHOOL-FOUNDATION-005 (no database required)."""

from __future__ import annotations

import pytest

from app.audit.events import TENANT_SUBJECTS
from app.authz.permissions import ALL as PERMISSIONS, DEFAULT_PRINCIPAL_PERMISSIONS, SUPPORT_GRANTABLE
from app.errors import InvalidInput
from app.policies.definitions import (
    SETTING_SPECS,
    STARTER_POLICY_DEFINITIONS,
    validate_typed_policy_value,
    validate_typed_setting_value,
)


def test_new_permissions_and_principal_defaults() -> None:
    expected = {
        "academic_progression.manage",
        "policy.view",
        "policy.manage",
        "approval_policy.manage",
    }
    assert expected.issubset(PERMISSIONS)
    assert len(PERMISSIONS) >= 29
    # RBAC-IMPL-001-R2 (activated at 0044): approval policy administration is not a Principal default.
    assert expected - {"approval_policy.manage"} <= DEFAULT_PRINCIPAL_PERMISSIONS
    assert "approval_policy.manage" not in DEFAULT_PRINCIPAL_PERMISSIONS
    assert "policy.view" in SUPPORT_GRANTABLE


def test_audit_subjects_include_new_entities() -> None:
    assert {
        "policy_version",
        "school_setting",
        "approval_policy_rule",
        "academic_progression_rule",
    }.issubset(TENANT_SUBJECTS)


def test_starter_policy_definitions_include_system_mandatory_and_unverified_legal() -> None:
    by_code = {d["policy_code"]: d for d in STARTER_POLICY_DEFINITIONS}
    assert len(by_code) == 6
    assert by_code["security.audit_trail_required"]["allowed_scopes"] == "SYSTEM_ONLY"
    assert by_code["security.audit_trail_required"]["is_system_mandatory"] is True
    assert by_code["security.audit_trail_required"]["default_overridable"] is False
    # Legal definition is starter metadata only, not pre-activated as system-mandatory.
    assert by_code["legal.student_record_retention_years"]["category"] == "LEGAL"
    assert by_code["legal.student_record_retention_years"]["is_system_mandatory"] is False


def test_typed_policy_value_validation() -> None:
    assert validate_typed_policy_value("BOOLEAN", {}, {"value": True}) == {"value": True}
    assert validate_typed_policy_value("INTEGER", {"min": 1, "max": 10}, {"value": 5}) == {"value": 5}
    assert validate_typed_policy_value("ENUM", {"allowed_values": ["MONDAY", "SUNDAY"]}, {"value": "MONDAY"}) == {
        "value": "MONDAY"
    }
    with pytest.raises(InvalidInput):
        validate_typed_policy_value("BOOLEAN", {}, {"value": "yes"})
    with pytest.raises(InvalidInput):
        validate_typed_policy_value("INTEGER", {"min": 1, "max": 10}, {"value": 99})
    with pytest.raises(InvalidInput):
        validate_typed_policy_value("ENUM", {"allowed_values": ["MONDAY"]}, {"value": "FRIDAY"})
    with pytest.raises(InvalidInput):
        validate_typed_policy_value("BOOLEAN", {}, {"value": True, "extra": 1})


def test_typed_setting_value_validation() -> None:
    assert "working_days" in SETTING_SPECS
    assert validate_typed_setting_value("working_days", {"value": ["MON", "TUE"]}) == {"value": ["MON", "TUE"]}
    assert validate_typed_setting_value("day_start_time", {"value": "08:15"}) == {"value": "08:15"}
    with pytest.raises(InvalidInput):
        validate_typed_setting_value("unknown_key", {"value": 1})
    with pytest.raises(InvalidInput):
        validate_typed_setting_value("day_start_time", {"value": "25:99"})
    with pytest.raises(InvalidInput):
        validate_typed_setting_value("working_days", {"value": []})
