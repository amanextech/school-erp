"""Contract compatibility tests for RBAC-FE-001 typed response models (29 RBAC operations)."""

from __future__ import annotations

from datetime import UTC, datetime

from app.api.entitlements import (
    EntitlementListOut,
    EntitlementOut,
    InstitutionModuleStatusListOut,
    InstitutionModuleStatusOut,
    ModuleCatalogueListOut,
)
from app.api.rbac_delegations import (
    AuthorizationAuditListOut,
    DelegationListOut,
    DelegationMutationOut,
    DelegationOut,
)
from app.api.rbac_overrides import (
    EffectiveAccessOut,
    PermissionOverrideListOut,
    PermissionOverrideMutationOut,
    PermissionOverrideOut,
    SodRuleListOut,
    SodRuleOut,
)
from app.main import app

NEW_RBAC_PATHS = {
    ("/api/v1/organizations/{organization_id}/role-templates", "GET"),
    ("/api/v1/organizations/{organization_id}/role-templates/{template_code}", "GET"),
    ("/api/v1/organizations/{organization_id}/role-templates/{template_code}/copy", "POST"),
    ("/api/v1/organizations/{organization_id}/roles/{role_id}/copy", "POST"),
    ("/api/v1/organizations/{organization_id}/roles/{role_id}/impact-preview", "POST"),
    ("/api/v1/organizations/{organization_id}/members/{membership_id}/effective-access", "GET"),
    ("/api/v1/organizations/{organization_id}/members/{membership_id}/permission-overrides", "GET"),
    ("/api/v1/organizations/{organization_id}/members/{membership_id}/permission-overrides", "POST"),
    ("/api/v1/organizations/{organization_id}/members/{membership_id}/permission-overrides/{override_id}", "PATCH"),
    ("/api/v1/organizations/{organization_id}/members/{membership_id}/permission-overrides/{override_id}/revoke", "POST"),
    ("/api/v1/organizations/{organization_id}/sod-rules", "GET"),
    ("/api/v1/organizations/{organization_id}/sod-rules", "POST"),
    ("/api/v1/organizations/{organization_id}/sod-rules/{rule_id}/retire", "POST"),
    ("/api/v1/organizations/{organization_id}/delegations", "GET"),
    ("/api/v1/organizations/{organization_id}/delegations", "POST"),
    ("/api/v1/organizations/{organization_id}/delegations/{delegation_id}/revoke", "POST"),
    ("/api/v1/organizations/{organization_id}/schools/{school_id}/acting-authority", "GET"),
    ("/api/v1/organizations/{organization_id}/schools/{school_id}/acting-authority", "POST"),
    ("/api/v1/organizations/{organization_id}/schools/{school_id}/acting-authority/{delegation_id}/revoke", "POST"),
    ("/api/v1/organizations/{organization_id}/approval-delegations", "GET"),
    ("/api/v1/organizations/{organization_id}/approval-delegations", "POST"),
    ("/api/v1/organizations/{organization_id}/approval-delegations/{delegation_id}/revoke", "POST"),
    ("/api/v1/organizations/{organization_id}/authorization-audit", "GET"),
    ("/api/v1/organizations/{organization_id}/module-entitlements", "GET"),
    ("/api/v1/platform/modules", "GET"),
    ("/api/v1/platform/organizations/{organization_id}/entitlements", "GET"),
    ("/api/v1/platform/organizations/{organization_id}/entitlements", "POST"),
    ("/api/v1/platform/organizations/{organization_id}/entitlements/{entitlement_id}", "PATCH"),
    ("/api/v1/platform/organizations/{organization_id}/entitlements/{entitlement_id}/revoke", "POST"),
}


def test_openapi_has_608_ops_and_all_29_rbac_ops_typed() -> None:
    schema = app.openapi()
    all_ops = {
        (p, m.upper())
        for p, ms in schema["paths"].items()
        for m in ms
        if m.lower() in ("get", "post", "put", "patch", "delete")
    }
    # 608 at RBAC-FE-001; RBAC-DB-BE-REMEDIATION-001 added the effective-access inventory read;
    # RBAC-014-R2 added 22 teaching, history, record-access and contact-privacy operations.
    # AUTH-022 to AUTH-036 added 24 authentication, activation, recovery and security operations.
    # RBAC-FE-REMEDIATION-001 added work-contact read, suspend, restore and removal impact.
    assert len(all_ops) == 659
    assert NEW_RBAC_PATHS <= all_ops
    for path, method in NEW_RBAC_PATHS:
        op = schema["paths"][path][method.lower()]
        for code in ("200", "201"):
            if code in op.get("responses", {}):
                body = op["responses"][code]["content"]["application/json"]["schema"]
                assert "$ref" in body, f"{method} {path} ({code}) response must reference a typed schema"


def test_override_effective_access_and_sod_models_match_serializers() -> None:
    now = datetime(2026, 12, 22, 4, 0, tzinfo=UTC)
    ov = {
        "id": 1,
        "organization_id": 1,
        "membership_id": 2,
        "permission_code": "student.view",
        "effect": "DENY",
        "scope_type": "SCHOOL",
        "school_id": 1,
        "resource_id": None,
        "status": "ACTIVE",
        "starts_at": now,
        "ends_at": None,
        "reason": "Temporary restriction",
        "granted_by_user_id": 1,
        "granted_by_source_assignment_id": 1,
        "revoked_at": None,
        "revoked_by_user_id": None,
        "revocation_reason": None,
        "created_at": now,
        "updated_at": now,
        "row_version": 1,
        "effective_state": "ACTIVE",
    }
    PermissionOverrideOut.model_validate(ov)
    PermissionOverrideListOut.model_validate({"items": [ov], "total": 1})
    PermissionOverrideMutationOut.model_validate({**ov, "advisory_sod_warnings": []})

    EffectiveAccessOut.model_validate(
        {
            "membership_id": 2,
            "permission_code": "student.view",
            "school_id": 1,
            "scope_type": "SCHOOL",
            "resource_id": None,
            "decision": "DENY",
            "allowed": False,
            "role_sources": [{"assignment_id": 2, "scope_type": "SCHOOL", "school_id": 1, "ends_at": None}],
            "allow_overrides": [],
            "deny_overrides": [
                {
                    "override_id": 1,
                    "scope_type": "SCHOOL",
                    "school_id": 1,
                    "resource_id": None,
                    "ends_at": None,
                    "reason": "Temporary restriction",
                }
            ],
            "delegations": [],
            "blocked_reasons": ["EXPLICIT_SCHOOL_DENY"],
            "record_restricted": False,
            "independent_allowed": False,
            "entitlement": {
                "module_code": "STUDENT_MANAGEMENT",
                "state": "ACTIVE",
                "availability": "AVAILABLE",
                "expiry_exempt": False,
                "requires_partner_school": False,
            },
        }
    )

    sod = {
        "id": 1,
        "organization_id": 1,
        "rule_code": "NO_SELF_APPROVE",
        "display_name": "Separate request and approval",
        "description": "Users cannot hold both permissions.",
        "permission_a_code": "student_transfer.request",
        "permission_b_code": "student_transfer.decide",
        "severity": "MANDATORY",
        "status": "ACTIVE",
        "row_version": 1,
    }
    SodRuleOut.model_validate(sod)
    SodRuleListOut.model_validate({"items": [sod], "total": 1})


def test_delegation_audit_and_entitlement_models_match_serializers() -> None:
    now = datetime(2026, 12, 22, 4, 0, tzinfo=UTC)
    deleg = {
        "id": 10,
        "organization_id": 1,
        "delegation_kind": "ACTING_AUTHORITY",
        "grantor_membership_id": 1,
        "recipient_membership_id": 2,
        "permission_code": "student.view",
        "scope_type": "SCHOOL",
        "school_id": 1,
        "resource_id": None,
        "acting_for_membership_id": 3,
        "approval_policy_rule_id": None,
        "approval_target_kind": None,
        "approval_action_code": None,
        "is_continuing": False,
        "source_assignment_id": 1,
        "starts_at": now,
        "ends_at": now,
        "reason": "Acting during leave",
        "status": "ACTIVE",
        "effective_state": "ACTIVE",
        "granted_by_user_id": 1,
        "revoked_at": None,
        "revoked_by_user_id": None,
        "revocation_reason": None,
        "row_version": 1,
        "created_at": now,
        "updated_at": now,
    }
    DelegationOut.model_validate(deleg)
    DelegationListOut.model_validate({"items": [deleg], "total": 1})
    DelegationMutationOut.model_validate({**deleg, "advisory_sod_warnings": []})

    AuthorizationAuditListOut.model_validate(
        {
            "items": [
                {
                    "id": 1,
                    "occurred_at": now,
                    "actor_user_id": 1,
                    "action_code": "role.updated",
                    "outcome": "ALLOWED",
                    "school_id": None,
                    "subject_type": "role",
                    "subject_id": 2,
                    "changes_json": {"added": ["student.view"]},
                }
            ],
            "total": 1,
        }
    )

    ModuleCatalogueListOut.model_validate(
        {
            "items": [
                {
                    "module_code": "STUDENT_MANAGEMENT",
                    "display_name": "Student Management",
                    "description": "Students",
                    "is_mandatory": False,
                    "commercial_package_code": "STD",
                }
            ],
            "total": 1,
        }
    )
    ent = {
        "id": 1,
        "organization_id": 1,
        "module_code": "STUDENT_MANAGEMENT",
        "scope_type": "SCHOOL",
        "school_id": 1,
        "status": "ACTIVE",
        "starts_at": now,
        "ends_at": None,
        "reason": "QA dev entitlement",
        "granted_by_operator_id": 1,
        "revoked_at": None,
        "revoked_by_operator_id": None,
        "revocation_reason": None,
        "created_at": now,
        "updated_at": now,
        "row_version": 1,
    }
    EntitlementOut.model_validate(ent)
    EntitlementListOut.model_validate({"items": [ent], "total": 1})
    for state in (
        "MANDATORY",
        "ACTIVE",
        "SCHEDULED",
        "EXPIRED",
        "RESTRICTED",
        "REVOKED",
        "NEVER_ENTITLED",
        "TIME_UNVERIFIED",
    ):
        InstitutionModuleStatusOut.model_validate(
            {
                "module_code": "STUDENT_MANAGEMENT",
                "display_name": "Student Management",
                "is_mandatory": state == "MANDATORY",
                "commercial_package_code": None,
                "state": state,
                "read_allowed": state in ("MANDATORY", "ACTIVE", "EXPIRED"),
                "write_allowed": state in ("MANDATORY", "ACTIVE"),
                "read_only": state == "EXPIRED",
            }
        )
    InstitutionModuleStatusListOut.model_validate({"items": [], "total": 0})
