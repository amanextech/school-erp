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

    from app.api import legal, organizations, platform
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
        "/api/v1/auth/me/profile": {"PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}": {"GET", "PATCH"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/campuses": {"GET"},
        "/api/v1/organizations/{organization_id}/schools/{school_id}/campuses/{campus_id}": {"GET"},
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
        "/api/v1/platform/schools": {"GET"},
        "/api/v1/platform/schools/{school_id}": {"GET"},
        "/api/v1/platform/security-events": {"GET"},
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
        ("/api/v1/organizations/{organization_id}/members/{membership_id}", frozenset({"GET"})),
        ("/api/v1/organizations/{organization_id}/members/{membership_id}/revoke", frozenset({"POST"})),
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
    for router in (organizations.router, platform.router, legal.tenant_router, legal.platform_router, auth_router):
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
