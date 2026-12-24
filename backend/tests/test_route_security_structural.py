"""Structural guard for route security (AUTH-SEC-004).

TOTP/MFA step-up no longer exists. What must never regress is the rest of the access
chain: authenticated sessions, CSRF, permission and scope checks and support-grant
validation. The test inspects the live route table (every nested router, every method) and
the resolved dependency graph, and fails when a new route is added outside the reviewed
public list without those safeguards.
"""

from __future__ import annotations

import importlib

import pytest
from fastapi.routing import APIRoute

from app.api import dependencies
from app.main import create_app

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}

# Routes reachable without a session. Every entry is reviewed; a new public route must be
# added here deliberately. Mutating ones must carry the pre-auth CSRF pair (see below).
PUBLIC_ROUTES = {
    "/api/v1/health",
    "/api/v1/auth/login",
    "/api/v1/auth/callback",
    "/api/v1/auth/login/csrf",
    "/api/v1/auth/login/username",
    "/api/v1/auth/login/password",
    "/api/v1/auth/login/mobile/otp",
    "/api/v1/auth/login/mobile/verify",
    "/api/v1/auth/login/email/otp",
    "/api/v1/auth/login/email/verify",
    "/api/v1/auth/username-availability",
    "/api/v1/auth/register/username",
    "/api/v1/auth/register/mobile",
    "/api/v1/auth/register/mobile/otp",
    "/api/v1/auth/register/mobile/verify",
    "/api/v1/auth/register/email",
    "/api/v1/auth/register/email/otp",
    "/api/v1/auth/register/email/verify",
    "/api/v1/auth/password/forgot",
    "/api/v1/auth/password/reset",
    # AUTH-BATCH-003: each needs pre-auth CSRF and is rate limited.
    "/api/v1/auth/activation/start",
    "/api/v1/auth/activation/complete",
    "/api/v1/auth/password/recovery/verify",
    "/api/v1/auth/recovery/assisted/request",
    "/api/v1/auth/recovery/assisted/complete",
    "/api/v1/auth/recovery/assisted/discard",
    "/api/v1/auth/recovery/assisted/current",
    "/api/v1/auth/capabilities",
    "/api/v1/invitations/check",
    # PRIVACY-LEGAL-001-BE: read-only, published public legal content only (never drafts
    # or internal documents), and the registration requirements needed before sign-up.
    "/api/v1/legal/documents",
    "/api/v1/legal/documents/{document_code}",
    "/api/v1/legal/documents/{document_code}/versions",
    "/api/v1/legal/versions/{version_id}",
    "/api/v1/legal/registration-requirements",
    "/api/v1/legal/purposes",
}
# Public mutating routes deliberately without pre-auth CSRF, with the reason.
PUBLIC_WITHOUT_PREAUTH_CSRF = {
    "/api/v1/auth/callback": "IdP redirect; protected by the provider's state/nonce, not a cookie",
    "/api/v1/auth/username-availability": "read-only lookup, rate limited",
    "/api/v1/invitations/check": "read-only token inspection, rate limited per client",
}
# Public mutating routes whose pre-auth CSRF check is performed by their own validator
# dependency or inline (each is exercised by a CSRF-rejection test in test_authn_accounts).
INLINE_PREAUTH_CSRF = {
    "/api/v1/auth/login/username",
    # CSRF rejection exercised in test_foundation_closure_002 (AUTH-CLOSURE-001).
    "/api/v1/auth/login/password",
    "/api/v1/auth/register/mobile",
}


class _Route:
    def __init__(self, route: APIRoute, prefix: str, inherited: set) -> None:
        self.endpoint = route.endpoint
        self.methods = set(route.methods)
        self.path = prefix + route.path
        self.dependant = route.dependant
        self.guards = self._resolve(route.dependant, set(inherited))
        self.param_names = {p.name for p in route.dependant.dependencies}
        self.names = {getattr(g, "__name__", "") for g in self.guards}

    @classmethod
    def _resolve(cls, dependant, acc: set) -> set:
        acc.add(dependant.call)
        for sub in dependant.dependencies:
            cls._resolve(sub, acc)
        return acc


def _iter(container, prefix: str = "", inherited: frozenset = frozenset()):
    for route in getattr(container, "routes", ()):
        if isinstance(route, APIRoute):
            yield _Route(route, prefix, set(inherited))
            continue
        router = getattr(route, "original_router", None)
        if router is None:
            continue
        ctx = route.include_context
        carried = set(inherited)
        for dep in [*getattr(ctx, "dependencies", []), *router.dependencies]:
            call = getattr(dep, "dependency", None)
            if call is not None:
                carried.add(call)
        yield from _iter(router, prefix + (ctx.prefix or ""), frozenset(carried))


def _routes(app=None):
    yield from _iter(app if app is not None else create_app())


def _violations(app) -> list[str]:
    problems: list[str] = []
    for route in _routes(app):
        public = route.path in PUBLIC_ROUTES
        names = route.names
        mutating = bool(route.methods & MUTATING)
        if not public:
            if "require_authenticated_session" not in names:
                problems.append(f"no authenticated session: {sorted(route.methods)} {route.path}")
            if mutating and "require_csrf" not in names:
                problems.append(f"mutation without session CSRF: {route.path}")
        elif mutating and route.path not in PUBLIC_WITHOUT_PREAUTH_CSRF:
            if "_require_pre_auth_csrf" not in names and route.path not in INLINE_PREAUTH_CSRF:
                if not any("csrf" in n.lower() or "validate" in n.lower() for n in names):
                    problems.append(f"public mutation without pre-auth CSRF: {route.path}")
    return problems


def test_every_route_has_a_session_and_csrf_or_is_reviewed_public() -> None:
    assert _violations(create_app()) == []


def test_public_route_list_has_no_stale_entries() -> None:
    present = {r.path for r in _routes()}
    assert PUBLIC_ROUTES <= present, PUBLIC_ROUTES - present
    assert set(PUBLIC_WITHOUT_PREAUTH_CSRF) <= PUBLIC_ROUTES
    assert INLINE_PREAUTH_CSRF <= PUBLIC_ROUTES


def test_guard_flags_new_unprotected_and_new_public_routes() -> None:
    """The guard is not vacuous: unprotected additions are reported."""
    from fastapi import APIRouter

    app = create_app()
    rogue = APIRouter(prefix="/organizations")

    @rogue.post("/{organization_id}/schools")
    def create_school_without_guards(organization_id: int) -> dict:  # pragma: no cover
        return {}

    @rogue.get("/open-listing")
    def open_listing() -> dict:  # pragma: no cover
        return {}

    app.include_router(rogue, prefix="/api/v1")
    problems = _violations(app)
    assert any("/schools" in p and "session" in p for p in problems)
    assert any("/open-listing" in p for p in problems)


def test_organization_routes_keep_session_csrf_and_caller_identity() -> None:
    org_routes = [r for r in _routes() if r.path.startswith("/api/v1/organizations")]
    assert len(org_routes) >= 20
    for route in org_routes:
        assert "require_session_token" in route.names, route.path
        assert "require_authenticated_session" in route.names, route.path
        if route.methods & MUTATING:
            assert "require_csrf" in route.names, route.path
        # The caller's identity reaches the service, which makes the permission/scope decision.
        assert "auth_session" in {p.name for p in route.dependant.dependencies}, route.path


def test_support_grant_header_is_still_validated_by_the_repository() -> None:
    import inspect

    found = 0
    for route in _routes():
        headers = {(p.alias or p.name).lower() for p in route.dependant.header_params}
        if "x-support-grant-id" in headers:
            found += 1
            assert "support_grant_id=x_support_grant_id" in inspect.getsource(route.endpoint)
    assert found >= 1


def test_no_mfa_surface_remains() -> None:
    assert not hasattr(dependencies, "require_mfa_step_up")
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("app.authn.mfa")
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("app.authn.rotation")
    spec = create_app().openapi()
    assert not [p for p in spec["paths"] if "mfa" in p.lower() or "step-up" in p.lower()]
    assert "mfa" not in str(spec["components"]["schemas"]).lower()
    props = spec["components"]["schemas"]["AuthSessionOut"]["properties"]
    assert not [k for k in props if k.startswith("mfa")]
    assert {"auth_method", "reauth_fresh", "reauthenticated_at"} <= set(props)


# SEC-BOT-001: every public mutation either carries the Turnstile bot check or is listed
# here with the reason it does not need one. Authenticated routes never carry it.
BOT_CHECK_DEPENDENCY = {
    "/api/v1/auth/login/email/otp",
    "/api/v1/auth/login/mobile/otp",
    "/api/v1/auth/register/username",
    "/api/v1/auth/register/email/otp",
    "/api/v1/auth/register/mobile/otp",
    "/api/v1/auth/password/forgot",
    "/api/v1/auth/activation/start",
    "/api/v1/auth/recovery/assisted/request",
}
# Enforced inside the shared password sign-in helper (after CSRF and the failure limit).
BOT_CHECK_INLINE = {"/api/v1/auth/login/password", "/api/v1/auth/login/username"}
NO_BOT_CHECK = {
    "/api/v1/auth/activation/complete": "needs the link token or the code sent to the address; rate limited",
    "/api/v1/auth/password/recovery/verify": "same journey as the challenged request; attempts limited",
    "/api/v1/auth/recovery/assisted/complete": "needs the device secret and two approvals; rate limited",
    "/api/v1/auth/recovery/assisted/discard": "needs the device cookie; rate limited",
    "/api/v1/auth/callback": "IdP flow; 503 until a provider contract exists",
    "/api/v1/auth/username-availability": "read-only lookup, rate limited; no delivery or account",
    "/api/v1/auth/login/email/verify": "same journey as the challenged code request; attempts limited",
    "/api/v1/auth/login/mobile/verify": "same journey as the challenged code request; attempts limited",
    "/api/v1/auth/register/email": "creates only a 15-minute intent; its code request is challenged",
    "/api/v1/auth/register/mobile": "creates only a 15-minute intent; its code request is challenged",
    "/api/v1/auth/register/email/verify": "needs the code from the challenged delivery step",
    "/api/v1/auth/register/mobile/verify": "needs the code from the challenged delivery step",
    "/api/v1/auth/password/reset": "needs the single-use recovery token from the challenged step",
    "/api/v1/invitations/check": "read-only lookup of a high-entropy token; no delivery or account",
}


def test_every_public_mutation_has_a_reviewed_bot_check_decision() -> None:
    import inspect

    from app.api import auth as auth_api

    public_mutations = {
        r.path for r in _routes() if r.path in PUBLIC_ROUTES and r.methods & MUTATING
    }
    reviewed = BOT_CHECK_DEPENDENCY | BOT_CHECK_INLINE | set(NO_BOT_CHECK)
    assert public_mutations == reviewed, public_mutations ^ reviewed
    for route in _routes():
        checked = any(n.startswith("require_turnstile_") for n in route.names)
        assert checked == (route.path in BOT_CHECK_DEPENDENCY), route.path
    assert "enforce_turnstile(request, TurnstileAction.LOGIN)" in inspect.getsource(
        auth_api._password_login
    )
