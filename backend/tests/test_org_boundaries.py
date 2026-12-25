"""Fail-closed behaviour that needs no database: refused before any query."""

import inspect
import re
from dataclasses import fields
from pathlib import Path

import pytest

from app.audit import repository as audit_repository
from app.authz import repository as access_repository
from app.authz import service as access_service
from app.authz.context import AuthContext, PlatformContext, ScopeType, SupportContext
from app.errors import AccessDenied
from app.organizations import repository, service
from app.platform import emergency, recovery, support
from app.platform import service as platform_service

APP = Path(__file__).resolve().parents[1] / "app"

PLATFORM = PlatformContext(actor_user_id=1)
SUPPORT = SupportContext(actor_user_id=1, organization_id=1, grant_id=1)

MODULES = (
    repository,
    service,
    access_repository,
    access_service,
    audit_repository,
    platform_service,
    support,
    emergency,
    recovery,
)


class NoDatabase:
    """Any attribute access means a query was about to happen."""

    def __getattr__(self, name: str):
        raise AssertionError(f"database used before authorization: {name}")


def _operations(*modules) -> list:
    """Every public function acting for someone: ``(session, context, ...)``."""
    found = []
    for module in modules:
        for name, function in inspect.getmembers(module, inspect.isfunction):
            parameters = list(inspect.signature(function).parameters)
            if (
                function.__module__ == module.__name__
                and not name.startswith("_")
                and parameters[1:2] in (["context"], ["platform"])
            ):
                found.append(function)
    return found


def _name(function) -> str:
    return f"{function.__module__.removeprefix('app.')}.{function.__name__}"


def _call(function, context) -> None:
    signature = inspect.signature(function)
    # Dummy values for everything after (session, context).
    arguments = {
        name: "ACTIVE" if name == "status" else 1
        for name, parameter in list(signature.parameters.items())[2:]
        if parameter.default is inspect.Parameter.empty
        and parameter.kind is not inspect.Parameter.VAR_POSITIONAL
    }
    function(NoDatabase(), context, **arguments)


def test_the_operations_under_test_are_all_found() -> None:
    assert len(_operations(*MODULES)) >= 30


@pytest.mark.parametrize("function", _operations(*MODULES), ids=_name)
@pytest.mark.parametrize("context", [None, 1, {"organization_id": 1}], ids=["none", "int", "dict"])
def test_every_operation_refuses_a_missing_or_forged_context(function, context) -> None:
    with pytest.raises(AccessDenied):
        _call(function, context)


@pytest.mark.parametrize("function", _operations(repository, access_repository), ids=_name)
def test_platform_authority_reads_no_tenant_data(function) -> None:
    with pytest.raises(AccessDenied):
        _call(function, PLATFORM)


@pytest.mark.parametrize(
    "function",
    _operations(access_service, support, emergency, recovery, audit_repository),
    ids=_name,
)
def test_support_access_cannot_administer_access(function) -> None:
    with pytest.raises(AccessDenied):
        _call(function, SUPPORT)


@pytest.mark.parametrize("function", _operations(platform_service), ids=_name)
def test_a_tenant_user_has_no_platform_operations(function) -> None:
    context = AuthContext(actor_user_id=1, organization_id=1, scope=ScopeType.TENANT)
    with pytest.raises(AccessDenied):
        _call(function, context)


@pytest.mark.parametrize("kind", [AuthContext, PlatformContext, SupportContext])
def test_no_context_carries_a_permission(kind) -> None:
    names = {field.name for field in fields(kind)}
    assert not names & {"permissions", "role", "roles", "is_admin", "superuser"}
    assert not issubclass(PlatformContext, AuthContext)


@pytest.mark.parametrize("value", [0, -1, "1", True, None])
def test_platform_context_needs_a_real_user_id(value) -> None:
    with pytest.raises(ValueError):
        PlatformContext(actor_user_id=value)


def test_application_routes_and_administrative_authentication() -> None:
    """Pin the route inventory and authentication on mounted administrative routes."""
    from fastapi.routing import APIRoute
    from fastapi.testclient import TestClient

    from app.api import account_access, academic_planning, academics, compliance, entitlements, extended_academics, facilities, foundation_ops, governance, legal, legal_entity, operations, trust_documents, trust_governance, trust_branding, trust_templates, organizations, platform, policies, rbac_delegations, rbac_overrides, student_academic_ops, student_governance, student_lifecycle, student_reporting, students, teacher_views, teaching_assignments
    from app.api.auth import auth_router
    from app.api.dependencies import require_authenticated_session
    from app.main import create_app

    for path in APP.rglob("*.py"):
        if path.name == "main.py" or "api" in path.parts:
            continue
        source = path.read_text(encoding="utf-8")
        for marker in ("APIRouter", "FastAPI(", "@app.", "@router."):
            assert marker not in source, f"{path.name} defines a route"

    app = create_app()
    openapi_paths = {
        (path, frozenset(m.upper() for m in ops))
        for path, ops in app.openapi()["paths"].items()
    }
    approved_additions = {
        # RBAC-014-R2-S1
        "/api/v1/organizations/{organization_id}/schools/{school_id}/teaching-assignments": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/teaching-staff": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/teaching-assignments/history": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/teaching-assignments/{assignment_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/teaching-assignments/{assignment_id}/end": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/teaching-assignments/{assignment_id}/cancel": {"POST"},
        # RBAC-014-R2-S3..S6
        "/api/v1/organizations/{organization_id}/schools/{school_id}/my-classes": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/my-students": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/my-students/{student_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/my-students/{student_id}/guardians": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-history/years": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-history/years/{academic_year_id}/students": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-history/years/{academic_year_id}/students/{student_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-history/years/{academic_year_id}/teachers": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/record-access": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/record-access/{record_access_id}/revoke": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/teacher-access-setting": {"GET", "PUT"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/teaching-staff/{membership_id}/work-contact": {"GET", "PUT"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/guardians/{relationship_id}/contact-restriction": {"PUT"},
        "/api/v1/auth/me/profile": {"PATCH"},
        # AUTH-BATCH-001 (AUTH-022 contact removal, AUTH-023 password change by code)
        "/api/v1/auth/contacts/email/remove": {"POST"},
        "/api/v1/auth/contacts/mobile/remove": {"POST"},
        "/api/v1/auth/password/change/otp": {"POST"},
        "/api/v1/auth/workspaces": {"GET"},
        "/api/v1/auth/workspaces/select": {"POST"},
        "/api/v1/organizations/{organization_id}/campuses": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/campuses/{campus_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/campuses/{campus_id}/administrators": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/campuses/{campus_id}/administrators/{admin_id}/revoke": {"POST"},
        "/api/v1/organizations/{organization_id}/campus-assignments": {"GET"},
        "/api/v1/organizations/{organization_id}/campus-assignments/{assignment_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/campus-assignments": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/campus-assignments/{assignment_id}/end": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/campus-assignments/{assignment_id}/cancel": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/campuses": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/campuses/{campus_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/governing-principals": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/documents": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/documents/{document_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/document-requirements": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/document-requirements/{requirement_id}/supersede": {"POST"},
        "/api/v1/organizations/{organization_id}/document-requirements/{requirement_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/document-requirements/{requirement_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/document-requirements": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/document-requirements/{requirement_id}/supersede": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/document-requirements/{requirement_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/document-requirements/{requirement_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/document-compliance": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/document-requirements/{requirement_id}/evidence": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/document-requirement-evidence/{link_id}/remove": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/documents/responsible-officers": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/affiliations/{affiliation_id}/documents/{link_id}/remove": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/documents/{document_id}/versions": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/documents/{document_id}/verify": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/documents/{document_id}/download": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/affiliations/{affiliation_id}/documents": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/committees/{body_id}/appointments/{appointment_id}/documents": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/branding-profiles": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/branding-profiles/{profile_id}/activate": {"POST"},
        # STUDENT FOUNDATION
        "/api/v1/organizations/{organization_id}/schools/{school_id}/related-persons": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/related-persons/{person_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/guardians": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/guardians/{relationship_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/guardians/{relationship_id}/verify": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/guardians/{relationship_id}/primary": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/guardians/{relationship_id}/end": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/emergency-contacts": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/emergency-contacts/{contact_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/emergency-contacts/{contact_id}/end": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-registries": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-register-policy": {"GET", "PUT"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/identifiers": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/identifiers/allocate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/identifiers/manual": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/identifiers/{student_identifier_id}/correct": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/register": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/register/{register_entry_id}/exit": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/register/{register_entry_id}/finalize": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/register-readmission": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/register-decisions": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments/current": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments/{student_enrollment_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments/{student_enrollment_id}/end": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments/{student_enrollment_id}/placements": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-years/{year_id}/student-enrollments": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/search": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments/{student_enrollment_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments/{student_enrollment_id}/cancel": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollment-eligibility": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments/{student_enrollment_id}/eligibility": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-eligibility-rules": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-eligibility-rules/{rule_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments/{student_enrollment_id}/eligibility-exceptions": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments/{student_enrollment_id}/eligibility-exceptions/{exception_id}/revoke": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments/{student_enrollment_id}/subjects": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments/{student_enrollment_id}/available-subjects": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments/{student_enrollment_id}/subjects/{subject_enrollment_id}/change": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/enrollments/{student_enrollment_id}/subjects/{subject_enrollment_id}/end": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-years/{year_id}/student-capacity": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-years/{year_id}/student-roster": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-imports": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-imports/{job_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-imports/{job_id}/rows": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-imports/{job_id}/rows/{row_number}/decision": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-imports/{job_id}/execute": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-imports/{job_id}/cancel": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/history": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/identity-matches/search": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-identity-matches": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-identity-matches/{case_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-identity-matches/{case_id}/review": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-identity-matches/{case_id}/decisions": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-processing-purposes": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-processing-purposes/{purpose_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/consents": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/consents/evaluate": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-privacy-requests": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-privacy-requests/{request_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-privacy-requests/{request_id}/events": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-privacy-requests/{request_id}/verify": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-privacy-requests/{request_id}/decide": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-privacy-requests/{request_id}/approve-decision": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-privacy-requests/{request_id}/return-decision": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-privacy-requests/{request_id}/complete": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-privacy-requests/{request_id}/withdraw": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-retention-policies": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-retention-policies/{policy_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-retention-policies/{policy_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-retention-policies/{policy_id}/reject": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/retention-holds": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-retention-holds/{hold_id}/release": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/retention-evaluation": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-reports": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-reports/dashboard": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-reports/{kind}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-reports/{kind}/export": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-government-id-types": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-government-id-types/{type_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/government-identifiers": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/government-identifiers/{identifier_id}/correct": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/government-identifiers/{identifier_id}/verify": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-regulatory-mappings": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-regulatory-mappings/{mapping_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-regulatory-mappings/{mapping_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-regulatory-mappings/{mapping_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-regulatory-mappings/{mapping_id}/new-version": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-regulatory-mappings/{mapping_id}/evaluate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-exchange/schemas": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-exchange/schemas/{code}/versions/{version}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-exchange/export": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-exchange/validate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-transfers": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-transfers/{transfer_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-transfers/{transfer_id}/decision": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-transfers/{transfer_id}/cancel": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-transfers/{transfer_id}/complete": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-promotion-batches": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-promotion-batches/{batch_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-promotion-batches/{batch_id}/items": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-promotion-batches/{batch_id}/items/{item_id}/review": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-promotion-batches/{batch_id}/execute": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-promotion-batches/{batch_id}/cancel": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/withdrawal": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/withdrawals": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-certificate-configs": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-certificate-configs/{config_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-certificate-configs/{config_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/certificates": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/certificates/{certificate_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/certificates/{certificate_id}/amend": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/certificates/{certificate_id}/void": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/readmission": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/readmissions": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/lifecycle-history": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-duplicate-checks": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/personal-details": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/sensitive-details": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/documents": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/documents/{document_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/documents/{document_id}/versions": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/documents/{document_id}/download": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/documents/{document_id}/verify": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/documents/{document_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/identity-versions": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/identity-corrections": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/students/{student_id}/duplicate-scan": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-duplicate-cases": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/student-duplicate-cases/{case_id}/decision": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/numbering-schemes": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/numbering-schemes/{scheme_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/numbering-schemes/{scheme_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/numbering-schemes/{scheme_id}/preview": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/teaching-mediums": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/teaching-mediums/{medium_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/medium-assignments": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/medium-assignments/{assignment_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/effective-mediums": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/subjects": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/subjects/{subject_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/curriculum-offerings": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/curriculum-offerings/{offering_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/curriculum-offerings/{offering_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/subject-groups": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/subject-groups/{group_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/subject-groups/{group_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/subject-groups/{group_id}/items": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/subject-groups/{group_id}/items/{item_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/working-patterns": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/working-patterns/{pattern_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/working-patterns/{pattern_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/working-patterns/{pattern_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/working-patterns/{pattern_id}/void-historical": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/shifts": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/shifts/{shift_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/shifts/{shift_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/shifts/{shift_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/shifts/{shift_id}/void-historical": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/working-day-resolution": {"GET"},
        "/api/v1/organizations/{organization_id}/campuses/{campus_id}/buildings": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/campuses/{campus_id}/buildings/{building_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/campuses/{campus_id}/buildings/{building_id}/floors": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/campuses/{campus_id}/buildings/{building_id}/floors/{floor_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/campuses/{campus_id}/facilities": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/campuses/{campus_id}/facilities/{facility_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/campus-associations": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/campus-associations/{association_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/campus-associations/{association_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/facility-associations": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/facility-associations/{association_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/facility-associations/{association_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/capacity-plans": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/capacity-plans/{plan_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/capacity-plans/{plan_id}/submit": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/capacity-plans/{plan_id}/approve": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/capacity-plans/{plan_id}/reject": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/capacity-plans/{plan_id}/revise": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/capacity-plans/{plan_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/capacity-resolution": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-rollovers/preview": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-rollovers": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-rollovers/{run_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/bulk-master-data/entities": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/bulk-master-data/templates/{entity_type}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/bulk-master-data/import/preview": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/bulk-master-data/import/execute": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/bulk-master-data/imports/{batch_id}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/bulk-master-data/export/{entity_type}": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/readiness": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/governing-principals/{assignment_id}/revoke": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/members/{membership_id}/remove": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-boards": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-templates/{template_id}/versions": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/from-template": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/archive": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-years": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-years/{year_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-years/{year_id}/lifecycle": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-years/{year_id}/terms": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-years/{year_id}/terms/{term_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-years/{year_id}/calendar-entries": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-years/{year_id}/calendar-entries/{entry_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-departments": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-departments/{department_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/streams": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/streams/{stream_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/levels": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/levels/{level_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/classes": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/classes/{class_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/sections": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/sections/{section_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-progression-rules": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-progression-rules/{rule_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-progression-rules/{rule_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-progression-rules/preview": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/lifecycle": {"POST"},
        "/api/v1/organizations/{organization_id}/policy-definitions": {"GET"},
        "/api/v1/organizations/{organization_id}/policies": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/policies/{version_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/policies/{version_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/policies/{version_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/policies/resolve": {"GET"},
        "/api/v1/organizations/{organization_id}/school-settings": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/school-settings/{setting_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/school-settings/resolve": {"GET"},
        "/api/v1/organizations/{organization_id}/approval-policy-rules": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/approval-policy-rules/{rule_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/approval-policy-rules/{rule_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/approval-policy-rules/resolve": {"GET"},
        "/api/v1/organizations/{organization_id}/legal-entity": {"GET"},
        "/api/v1/organizations/{organization_id}/trust-documents": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/trust-branding": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/trust-branding/identity": {"GET"},
        "/api/v1/organizations/{organization_id}/trust-branding/logo": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/trust-branding/logo/versions": {"GET"},
        "/api/v1/organizations/{organization_id}/trust-branding/{profile_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/trust-branding/{profile_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/trust-branding/{profile_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/branding/effective": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/branding/effective/logo": {"GET"},
        "/api/v1/organizations/{organization_id}/trust-templates": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/trust-templates/product-templates": {"GET"},
        "/api/v1/organizations/{organization_id}/trust-templates/adoptions": {"GET"},
        "/api/v1/organizations/{organization_id}/trust-templates/{template_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/trust-templates/{template_id}/versions": {"POST"},
        "/api/v1/organizations/{organization_id}/trust-templates/{template_id}/versions/{version_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/trust-templates/{template_id}/versions/{version_id}/publish": {"POST"},
        "/api/v1/organizations/{organization_id}/trust-templates/{template_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/trust-templates": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/trust-templates/preview": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/trust-templates/adopt": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/trust-templates/adoptions": {"GET"},
        "/api/v1/organizations/{organization_id}/trust-documents/options": {"GET"},
        "/api/v1/organizations/{organization_id}/trust-documents/{document_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/trust-documents/{document_id}/versions": {"POST"},
        "/api/v1/organizations/{organization_id}/trust-documents/{document_id}/renewals": {"POST"},
        "/api/v1/organizations/{organization_id}/trust-documents/{document_id}/download": {"GET"},
        "/api/v1/organizations/{organization_id}/trust-documents/{document_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/trust-documents/{document_id}/links": {"POST"},
        "/api/v1/organizations/{organization_id}/governance-register/options": {"GET"},
        "/api/v1/organizations/{organization_id}/governance-register/overview": {"GET"},
        "/api/v1/organizations/{organization_id}/governance-register/bodies": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/governance-register/bodies/{body_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/governance-register/bodies/{body_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/governance-register/members": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/governance-register/members/{person_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/governance-register/appointments": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/governance-register/appointments/{appointment_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/governance-register/appointments/{appointment_id}/end": {"POST"},
        "/api/v1/organizations/{organization_id}/governance-register/appointments/{appointment_id}/cancel": {"POST"},
        "/api/v1/organizations/{organization_id}/legal-entity/entity-types": {"GET"},
        "/api/v1/organizations/{organization_id}/legal-entity/revisions": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/legal-entity/verify": {"POST"},
        "/api/v1/organizations/{organization_id}/legal-entity/identifiers": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/legal-entity/identifiers/{identifier_id}/verify": {"POST"},
        "/api/v1/organizations/{organization_id}/legal-entity/identifiers/{identifier_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/regulatory-profile": {"GET", "PUT"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/regulatory-profile/verify": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/regulatory-identifiers": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/regulatory-identifiers/{identifier_id}/verify": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/regulatory-identifiers/{identifier_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/affiliations": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/affiliations/{affiliation_id}/activate": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/affiliations/{affiliation_id}/renew": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/affiliations/{affiliation_id}/verify": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/affiliations/{affiliation_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/committees": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/committees/{body_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/committee-people": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/committees/{body_id}/appointments": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/committees/{body_id}/appointments/{appointment_id}/end": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/branding-profiles/{profile_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/facility-associations/{association_id}/end": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/academic-configs/{config_id}/campus-associations/{association_id}/end": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/documents/{document_id}/retire": {"POST"},
        "/api/v1/platform/approvals": {"GET"},
        "/api/v1/platform/audit-events": {"GET"},
        "/api/v1/platform/audit-events/summary": {"GET"},
        "/api/v1/platform/audit-events/{event_id}": {"GET"},
        "/api/v1/platform/emergency-suspensions": {"GET", "POST"},
        "/api/v1/platform/emergency-suspensions/overdue": {"GET"},
        "/api/v1/platform/emergency-suspensions/{suspension_id}": {"GET"},
        "/api/v1/platform/emergency-suspensions/{suspension_id}/reviews": {"POST"},
        "/api/v1/platform/metrics": {"GET"},
        "/api/v1/platform/operator-invitations": {"GET", "POST"},
        "/api/v1/platform/operator-invitations/accept": {"POST"},
        "/api/v1/platform/operator-invitations/{invitation_id}": {"GET"},
        "/api/v1/platform/operator-invitations/{invitation_id}/resend": {"POST"},
        "/api/v1/platform/operator-invitations/{invitation_id}/retry-delivery": {"POST"},
        "/api/v1/platform/operator-invitations/{invitation_id}/revoke": {"POST"},
        "/api/v1/platform/operators": {"GET"},
        "/api/v1/platform/operators/{user_id}/activate": {"POST"},
        "/api/v1/platform/operators/{user_id}/recovery-reset": {"POST"},
        "/api/v1/platform/operators/{user_id}/recovery-status": {"GET"},
        "/api/v1/platform/operators/{user_id}/roles": {"GET"},
        "/api/v1/platform/operators/{user_id}/roles/grant": {"POST"},
        "/api/v1/platform/operators/{user_id}/roles/revoke": {"POST"},
        "/api/v1/platform/operators/{user_id}/suspend": {"POST"},
        "/api/v1/platform/organizations": {"GET"},
        "/api/v1/platform/organizations/{organization_id}": {"GET"},
        "/api/v1/platform/organizations/{organization_id}/administrator-invitations": {"GET"},
        "/api/v1/platform/recovery-cases": {"GET", "POST"},
        "/api/v1/platform/recovery-cases/{case_id}": {"GET"},
        "/api/v1/platform/recovery-cases/{case_id}/decisions": {"POST"},
        "/api/v1/platform/recovery-cases/{case_id}/execute": {"POST"},
        "/api/v1/platform/roles": {"GET"},
        "/api/v1/organizations/{organization_id}/role-templates": {"GET"},
        "/api/v1/organizations/{organization_id}/role-templates/{template_code}": {"GET"},
        "/api/v1/organizations/{organization_id}/role-templates/{template_code}/copy": {"POST"},
        "/api/v1/organizations/{organization_id}/roles/{role_id}/copy": {"POST"},
        "/api/v1/organizations/{organization_id}/roles/{role_id}/impact-preview": {"POST"},
        "/api/v1/organizations/{organization_id}/members/{membership_id}/permission-overrides": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/members/{membership_id}/permission-overrides/{override_id}": {"PATCH"},
        "/api/v1/organizations/{organization_id}/members/{membership_id}/permission-overrides/{override_id}/revoke": {"POST"},
        "/api/v1/organizations/{organization_id}/members/{membership_id}/effective-access": {"GET"},
        "/api/v1/organizations/{organization_id}/sod-rules": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/sod-rules/{rule_id}/retire": {"POST"},
        "/api/v1/organizations/{organization_id}/delegations": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/delegations/{delegation_id}/revoke": {"POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/acting-authority": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/acting-authority/{delegation_id}/revoke": {"POST"},
        "/api/v1/organizations/{organization_id}/approval-delegations": {"GET", "POST"},
        "/api/v1/organizations/{organization_id}/approval-delegations/{delegation_id}/revoke": {"POST"},
        "/api/v1/organizations/{organization_id}/authorization-audit": {"GET"},
        "/api/v1/organizations/{organization_id}/members/{membership_id}/effective-access-inventory": {"GET"},
        "/api/v1/organizations/{organization_id}/module-entitlements": {"GET"},
        "/api/v1/platform/modules": {"GET"},
        "/api/v1/platform/organizations/{organization_id}/entitlements": {"GET", "POST"},
        "/api/v1/platform/organizations/{organization_id}/entitlements/{entitlement_id}": {"PATCH"},
        "/api/v1/platform/organizations/{organization_id}/entitlements/{entitlement_id}/revoke": {"POST"},
        "/api/v1/platform/schools": {"GET"},
        "/api/v1/platform/schools/{school_id}": {"GET"},
        "/api/v1/platform/security-events": {"GET"},
        "/api/v1/platform/security-alerts": {"GET"},
        "/api/v1/platform/authentication-maintenance": {"GET"},
        "/api/v1/platform/support-grants": {"GET"},
    }
    assert openapi_paths == {
        *((path, frozenset(methods)) for path, methods in approved_additions.items()),
        ("/api/v1/health", frozenset({"GET"})),
        ("/api/v1/auth/login", frozenset({"GET"})),
        ("/api/v1/auth/login/csrf", frozenset({"GET"})),
        ("/api/v1/auth/login/username", frozenset({"POST"})),
        ("/api/v1/auth/login/password", frozenset({"POST"})),
        ("/api/v1/auth/login/email/otp", frozenset({"POST"})),
        ("/api/v1/auth/login/email/verify", frozenset({"POST"})),
        ("/api/v1/auth/login/mobile/otp", frozenset({"POST"})),
        ("/api/v1/auth/login/mobile/verify", frozenset({"POST"})),
        ("/api/v1/auth/callback", frozenset({"POST"})),
        ("/api/v1/auth/session", frozenset({"GET"})),
        ("/api/v1/auth/csrf", frozenset({"GET"})),
        ("/api/v1/auth/me", frozenset({"GET"})),
        ("/api/v1/auth/logout", frozenset({"POST"})),
        ("/api/v1/auth/username-availability", frozenset({"POST"})),
        ("/api/v1/auth/register/username", frozenset({"POST"})),
        ("/api/v1/auth/register/email", frozenset({"POST"})),
        ("/api/v1/auth/register/email/otp", frozenset({"POST"})),
        ("/api/v1/auth/register/email/verify", frozenset({"POST"})),
        ("/api/v1/auth/register/mobile", frozenset({"POST"})),
        ("/api/v1/auth/register/mobile/otp", frozenset({"POST"})),
        ("/api/v1/auth/register/mobile/verify", frozenset({"POST"})),
        ("/api/v1/auth/password/forgot", frozenset({"POST"})),
        ("/api/v1/auth/password/reset", frozenset({"POST"})),
        ("/api/v1/auth/activation/start", frozenset({"POST"})),
        ("/api/v1/auth/activation/complete", frozenset({"POST"})),
        ("/api/v1/auth/password/recovery/verify", frozenset({"POST"})),
        ("/api/v1/auth/recovery/assisted/request", frozenset({"POST"})),
        ("/api/v1/auth/recovery/assisted/complete", frozenset({"POST"})),
        ("/api/v1/auth/recovery/assisted/discard", frozenset({"POST"})),
        ("/api/v1/auth/recovery/assisted/current", frozenset({"GET"})),
        ("/api/v1/auth/capabilities", frozenset({"GET"})),
        ("/api/v1/organizations/{organization_id}/recovery-cases/{case_number}/verify", frozenset({"POST"})),
        ("/api/v1/organizations/{organization_id}/recovery-cases/{case_number}/approve", frozenset({"POST"})),
        ("/api/v1/organizations/{organization_id}/recovery-cases/{case_number}/cancel", frozenset({"POST"})),
        ("/api/v1/platform/recovery-cases/{case_number}/approve", frozenset({"POST"})),
        ("/api/v1/organizations/{organization_id}/recovery-cases", frozenset({"GET"})),
        ("/api/v1/organizations/{organization_id}/recovery-cases/{case_number}", frozenset({"GET"})),
        ("/api/v1/platform/assisted-recovery-cases", frozenset({"GET"})),
        ("/api/v1/platform/assisted-recovery-cases/{case_number}/cancel", frozenset({"POST"})),
        ("/api/v1/platform/assisted-recovery-cases/{case_number}", frozenset({"GET"})),
        ("/api/v1/invitations/{invitation_id}/mobile-code", frozenset({"POST"})),
        ("/api/v1/auth/contacts", frozenset({"GET"})),
        ("/api/v1/auth/contacts/email/link", frozenset({"POST"})),
        ("/api/v1/auth/contacts/email/verify", frozenset({"POST"})),
        ("/api/v1/auth/contacts/mobile/link", frozenset({"POST"})),
        ("/api/v1/auth/contacts/mobile/verify", frozenset({"POST"})),
        ("/api/v1/invitations/check", frozenset({"POST"})),
        ("/api/v1/invitations/accept", frozenset({"POST"})),
        ("/api/v1/invitations/mine", frozenset({"GET"})),
        ("/api/v1/invitations/{invitation_id}/accept", frozenset({"POST"})),
        ("/api/v1/auth/reauthenticate", frozenset({"POST"})),
        ("/api/v1/auth/reauthenticate/otp", frozenset({"POST"})),
        ("/api/v1/auth/password/change", frozenset({"POST"})),
        ("/api/v1/auth/sessions", frozenset({"GET"})),
        ("/api/v1/auth/sessions/{session_id}/revoke", frozenset({"POST"})),
        ("/api/v1/organizations", frozenset({"GET", "POST"})),
        ("/api/v1/organizations/standalone-school", frozenset({"POST"})),
        ("/api/v1/organizations/{organization_id}", frozenset({"GET", "PATCH"})),
        ("/api/v1/organizations/{organization_id}/support-grants", frozenset({"GET", "POST"})),
        (
            "/api/v1/organizations/{organization_id}/support-grants/{grant_id}/revoke",
            frozenset({"POST"}),
        ),
        ("/api/v1/organizations/{organization_id}/approvals", frozenset({"GET", "POST"})),
        ("/api/v1/organizations/{organization_id}/approvals/types", frozenset({"GET"})),
        ("/api/v1/organizations/{organization_id}/schools", frozenset({"GET", "POST"})),
        ("/api/v1/organizations/{organization_id}/approvals/{request_id}", frozenset({"GET"})),
        (
            "/api/v1/organizations/{organization_id}/approvals/{request_id}/approve",
            frozenset({"POST"}),
        ),
        (
            "/api/v1/organizations/{organization_id}/approvals/{request_id}/reject",
            frozenset({"POST"}),
        ),
        (
            "/api/v1/organizations/{organization_id}/approvals/{request_id}/cancel",
            frozenset({"POST"}),
        ),
        ("/api/v1/organizations/{organization_id}/deactivate", frozenset({"POST"})),
        ("/api/v1/organizations/{organization_id}/activate", frozenset({"POST"})),
        ("/api/v1/organizations/{organization_id}/super-admins", frozenset({"GET"})),
        ("/api/v1/organizations/{organization_id}/super-admins/first", frozenset({"POST"})),
        ("/api/v1/organizations/{organization_id}/super-admins/invitations", frozenset({"GET", "POST"})),
        (
            "/api/v1/organizations/{organization_id}/super-admins/invitations/{invitation_id}/revoke",
            frozenset({"POST"}),
        ),
        (
            "/api/v1/organizations/{organization_id}/super-admins/{assignment_id}/revoke",
            frozenset({"POST"}),
        ),
        ("/api/v1/organizations/{organization_id}/members", frozenset({"GET"})),
        ("/api/v1/organizations/{organization_id}/members/invitations", frozenset({"GET", "POST"})),
        (
            "/api/v1/organizations/{organization_id}/members/invitations/{invitation_id}/revoke",
            frozenset({"POST"}),
        ),
        (
            "/api/v1/organizations/{organization_id}/members/invitations/{invitation_id}/notify",
            frozenset({"POST"}),
        ),
        ("/api/v1/organizations/{organization_id}/members/{membership_id}", frozenset({"GET"})),
        ("/api/v1/organizations/{organization_id}/members/{membership_id}/revoke", frozenset({"POST"})),
        # RBAC-FE-REMEDIATION-001
        ("/api/v1/organizations/{organization_id}/members/{membership_id}/suspend", frozenset({"POST"})),
        ("/api/v1/organizations/{organization_id}/members/{membership_id}/restore", frozenset({"POST"})),
        ("/api/v1/organizations/{organization_id}/members/{membership_id}/removal-impact", frozenset({"GET"})),
        ("/api/v1/organizations/{organization_id}/permissions", frozenset({"GET"})),
        ("/api/v1/organizations/{organization_id}/roles", frozenset({"GET", "POST"})),
        ("/api/v1/organizations/{organization_id}/roles/{role_id}", frozenset({"GET", "PATCH"})),
        ("/api/v1/organizations/{organization_id}/role-assignments", frozenset({"GET", "POST"})),
        (
            "/api/v1/organizations/{organization_id}/role-assignments/{assignment_id}/revoke",
            frozenset({"POST"}),
        ),
        # PRIVACY-LEGAL-001-BE
        ("/api/v1/legal/documents", frozenset({"GET"})),
        ("/api/v1/legal/documents/{document_code}", frozenset({"GET"})),
        ("/api/v1/legal/documents/{document_code}/versions", frozenset({"GET"})),
        ("/api/v1/legal/versions/{version_id}", frozenset({"GET"})),
        ("/api/v1/legal/registration-requirements", frozenset({"GET"})),
        ("/api/v1/legal/purposes", frozenset({"GET"})),
        ("/api/v1/account/legal-status", frozenset({"GET"})),
        ("/api/v1/account/legal-acceptances", frozenset({"POST"})),
        ("/api/v1/account/consents", frozenset({"GET", "POST"})),
        ("/api/v1/account/consents/history", frozenset({"GET"})),
        ("/api/v1/account/consents/{purpose_code}/withdraw", frozenset({"POST"})),
        ("/api/v1/account/privacy-requests", frozenset({"GET", "POST"})),
        ("/api/v1/account/privacy-requests/{request_id}", frozenset({"GET"})),
        ("/api/v1/account/privacy-requests/{request_id}/withdraw", frozenset({"POST"})),
        ("/api/v1/account/privacy-requests/{request_id}/reply", frozenset({"POST"})),
        ("/api/v1/organizations/{organization_id}/privacy-requests", frozenset({"GET"})),
        (
            "/api/v1/organizations/{organization_id}/privacy-requests/{request_id}",
            frozenset({"GET"}),
        ),
        (
            "/api/v1/organizations/{organization_id}/privacy-requests/{request_id}/transition",
            frozenset({"POST"}),
        ),
        ("/api/v1/platform/legal/documents", frozenset({"GET"})),
        ("/api/v1/platform/legal/documents/{document_code}/versions", frozenset({"POST"})),
        ("/api/v1/platform/legal/versions/{version_id}", frozenset({"GET"})),
        ("/api/v1/platform/legal/versions/{version_id}/discard", frozenset({"POST"})),
        ("/api/v1/platform/legal/versions/{version_id}/publish", frozenset({"POST"})),
        ("/api/v1/platform/privacy-requests", frozenset({"GET"})),
        ("/api/v1/platform/privacy-requests/{request_id}", frozenset({"GET"})),
        ("/api/v1/platform/privacy-requests/{request_id}/transition", frozenset({"POST"})),
    }
    profile_path = "/api/v1/auth/me/profile"
    protected = {
        (path, method)
        for path, methods in openapi_paths
        if path == profile_path or path.startswith(("/api/v1/organizations", "/api/v1/platform/"))
        for method in methods
    }
    authenticated = set()
    for router in (account_access.router, organizations.router, rbac_overrides.router, rbac_delegations.router, academics.router, extended_academics.router, academic_planning.router, facilities.router, foundation_ops.router, policies.router, governance.router, legal_entity.router, trust_documents.router, trust_governance.router, trust_branding.router, trust_branding.school_router, trust_templates.router, trust_templates.school_router, operations.router, compliance.school_router, compliance.trust_router, platform.router, legal.tenant_router, legal.platform_router, entitlements.tenant_router, entitlements.platform_router, auth_router, students.router, student_academic_ops.router, student_lifecycle.router, student_governance.router, student_reporting.router, teaching_assignments.router, teacher_views.router):
        for route in router.routes:
            if not isinstance(route, APIRoute):
                continue
            path = "/api/v1" + route.path
            for method in route.methods:
                operation = (path, method)
                if operation in protected:
                    deps = {dep.call for dep in route.dependant.dependencies}
                    assert require_authenticated_session in deps, operation
                    authenticated.add(operation)
    assert authenticated == protected

    client = TestClient(app)
    for path, methods in approved_additions.items():
        concrete_path = re.sub(r"\{[^}]+}", "1", path)
        for method in methods:
            response = client.request(method, concrete_path)
            assert response.status_code == 401, (method, path, response.status_code)
