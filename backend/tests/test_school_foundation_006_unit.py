"""Unit and structural tests for SCHOOL-FOUNDATION-006 (no database required)."""

from __future__ import annotations

from app.audit.events import TENANT_SUBJECTS
from app.authz.permissions import ALL as PERMISSIONS, DEFAULT_PRINCIPAL_PERMISSIONS, SUPPORT_GRANTABLE
from app.governance.models import (
    AFFILIATION_KINDS,
    BODY_TYPES,
    ESTABLISHMENT_PRECISIONS,
    IDENTIFIER_TYPES,
    PERSON_TYPES,
    VERIFICATION_STATUSES,
)


def test_006_permissions_and_governance_boundaries() -> None:
    expected = {
        "school_regulatory.view",
        "school_regulatory.manage",
        "school_regulatory.verify",
        "committee.view",
        "committee.manage",
    }
    assert expected.issubset(PERMISSIONS)
    assert len(PERMISSIONS) >= 34
    # RBAC-IMPL-001-R2 (approved, activated at 0044) added these five to the Principal bundle.
    assert expected <= DEFAULT_PRINCIPAL_PERMISSIONS
    assert {"school_regulatory.view", "committee.view"}.issubset(SUPPORT_GRANTABLE)
    assert {"school_regulatory.manage", "school_regulatory.verify", "committee.manage"}.isdisjoint(
        SUPPORT_GRANTABLE
    )


def test_006_audit_subjects_and_model_enums() -> None:
    assert {
        "institutional_identifier",
        "school_regulatory_profile",
        "school_affiliation",
        "institutional_body",
        "institutional_person",
        "institutional_appointment",
    }.issubset(TENANT_SUBJECTS)
    assert "UDISE_PLUS" in IDENTIFIER_TYPES
    assert "TRUST_REG_NO" in IDENTIFIER_TYPES
    assert {"INSTITUTION_PROVIDED", "INTERNALLY_REVIEWED", "EXTERNALLY_VERIFIED"} == VERIFICATION_STATUSES
    assert {"YEAR_ONLY", "EXACT_DATE", "UNKNOWN"} == ESTABLISHMENT_PRECISIONS
    assert {"AFFILIATION", "RECOGNITION"} == AFFILIATION_KINDS
    assert {"SMC", "PTA", "GOVERNING_BODY"}.issubset(BODY_TYPES)
    assert {"INSTITUTIONAL_MEMBER", "EXTERNAL_PERSON"} == PERSON_TYPES
