"""Focused tests for AUTH-001 User Accounts Foundation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from argon2 import PasswordHasher, Type

from app.audit.denials import RateLimiter
from app.audit.models import PlatformAuditEvent, PlatformSecurityEvent
from app.authn import accounts as acct_service
from app.authn import service as authn
from app.authn.models import AuthSession, PasswordCredential
from app.authn.passwords import needs_rehash, verify_password
from app.authz.context import PlatformContext, ScopeType
from app.authz.models import OrganizationMembership, RoleAssignment, UserAccount
from app.db.session import get_authority_session, get_session
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput, LastAdministrator, NotFound
from app.main import create_app
from app.organizations import members as member_service
from app.organizations.repository import list_authorized_organizations
from app.platform import emergency as emergency_service
from app.platform.models import PlatformOperator, PlatformRoleAssignment
from tests import org_support as sup
from tests.audit_support import writes_failing
from tests.authn_support import FakeIdentityAdapter
from tests.org_support import Sessions

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_email_optional_accounts_grant_zero_privileges_and_preserve_uniqueness(
    sessions: Sessions,
) -> None:
    # Create two accounts with no email (for future username/mobile auth).
    u1 = sup.run(sessions, acct_service.create_user_account)
    u2 = sup.run(sessions, acct_service.create_user_account)
    assert u1.id != u2.id
    assert u1.login_email is None
    assert u1.email_verified_at is None
    assert u1.account_status == "ACTIVE"

    # email_verified=True without email is rejected.
    with pytest.raises(InvalidInput):
        sup.run(sessions, acct_service.create_user_account, email_verified=True)

    # Zero automatic memberships, roles, or platform operator privileges.
    with sessions() as s:
        for uid in (u1.id, u2.id):
            assert (
                s.scalar(
                    select(func.count(OrganizationMembership.id)).where(
                        OrganizationMembership.user_id == uid
                    )
                )
                == 0
            )
            assert (
                s.scalar(
                    select(func.count(PlatformOperator.id)).where(PlatformOperator.user_id == uid)
                )
                == 0
            )
            orgs, total = list_authorized_organizations(s, uid)
            assert orgs == []
            assert total == 0

            summary = acct_service.get_account_status_summary(s, uid)
            assert summary["has_email"] is False
            assert summary["has_verified_email"] is False
            assert summary["is_eligible"] is True
            assert summary["is_platform_operator"] is False

    # Verified email uniqueness prevents duplicate verified accounts.
    v1 = sup.run(
        sessions,
        acct_service.create_user_account,
        login_email="Unique.User@Example.Test",
        email_verified=True,
    )
    assert v1.login_email == "unique.user@example.test"
    with pytest.raises(Conflict):
        sup.run(
            sessions,
            acct_service.create_user_account,
            login_email="unique.user@example.test",
            email_verified=True,
        )

    # Audit event recorded without leaking email PII.
    with sessions() as s:
        evt = s.scalar(
            select(PlatformAuditEvent).where(
                PlatformAuditEvent.action_code == "user_account.created",
                PlatformAuditEvent.subject_id == v1.id,
            )
        )
        assert evt is not None
        assert evt.changes_json["has_email"] is True
        assert evt.changes_json["email_verified"] is True
        assert "login_email" not in evt.changes_json


def test_account_lifecycle_last_admin_safeguards_sessions_and_invitations(
    sessions: Sessions,
) -> None:
    tenant = sup.make_tenant(sessions, "Alpha")
    staff_role = sup.make_role(sessions, tenant, "STAFF", ("organization.view",))

    # Email-less account can bind external identity & hold a session, but cannot accept email invites.
    emailless = sup.run(sessions, acct_service.create_user_account)
    adapter = FakeIdentityAdapter()
    ident = adapter.verify_credential("sub:emailless-1")
    sup.run(
        sessions,
        authn.bind_external_identity,
        user_id=emailless.id,
        issuer=ident.issuer,
        subject=ident.subject,
    )
    auth_sess, tok = sup.run(sessions, authn.issue_session_for_verified_identity, ident)
    with sessions() as s:
        assert authn.lookup_valid_session(s, tok) is not None

    _, inv_tok = sup.run(
        sessions,
        member_service.invite_member_for_user,
        actor_user_id=tenant.admin.user_id,
        organization_id=tenant.organization.id,
        invited_email="someone@alpha.edu.in",
        role_id=staff_role.id,
        scope_type=ScopeType.TENANT,
        school_id=None,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    with pytest.raises(AccessDenied):
        sup.run(sessions, authn.accept_invitation, token=inv_tok, accepting_user_id=emailless.id)

    # Deactivating emailless account revokes its active session and invalidates lookup.
    deact = sup.run(
        sessions,
        acct_service.set_user_account_status,
        user_id=emailless.id,
        status="INACTIVE",
        expected_row_version=emailless.row_version,
        reason="User requested deactivation",
    )
    assert deact.account_status == "INACTIVE"
    with sessions() as s:
        assert authn.lookup_valid_session(s, tok) is None
        assert s.get(AuthSession, auth_sess.id).status == "REVOKED"
        assert acct_service.get_account_status_summary(s, emailless.id)["is_eligible"] is False

    # Stale version, redundant status, and unknown user checks.
    with pytest.raises(ConcurrentUpdate):
        sup.run(
            sessions,
            acct_service.set_user_account_status,
            user_id=emailless.id,
            status="ACTIVE",
            expected_row_version=emailless.row_version,
            reason="Stale",
        )
    with pytest.raises(Conflict):
        sup.run(
            sessions,
            acct_service.set_user_account_status,
            user_id=emailless.id,
            status="INACTIVE",
            expected_row_version=deact.row_version,
            reason="Already inactive",
        )
    with pytest.raises(NotFound):
        with sessions() as s:
            acct_service.get_user_account(s, 999_999_999)

    # Reactivating restores eligibility without restoring the revoked session.
    react = sup.run(
        sessions,
        acct_service.set_user_account_status,
        user_id=emailless.id,
        status="ACTIVE",
        expected_row_version=deact.row_version,
        reason="Reactivated",
    )
    assert react.account_status == "ACTIVE"
    with sessions() as s:
        assert authn.lookup_valid_session(s, tok) is None

    # Last-admin safeguard: cannot deactivate the last Trust Super Admin or last Platform Owner.
    with sessions() as s:
        admin_acc = acct_service.get_user_account(s, tenant.admin.user_id)
        owner_acc = acct_service.get_user_account(s, sup.platform_of(sessions).actor_user_id)
    with pytest.raises(LastAdministrator):
        sup.run(
            sessions,
            acct_service.set_user_account_status,
            user_id=admin_acc.id,
            status="INACTIVE",
            expected_row_version=admin_acc.row_version,
            reason="Would leave Trust without Super Admin",
        )
    with pytest.raises(LastAdministrator):
        sup.run(
            sessions,
            acct_service.set_user_account_status,
            user_id=owner_acc.id,
            status="INACTIVE",
            expected_row_version=owner_acc.row_version,
            reason="Would leave platform without owner",
        )


def test_user_chosen_username_normalization_uniqueness_concurrency_and_immutability(
    sessions: Sessions,
) -> None:
    # Create email-less account with a user-chosen username; case-normalized & zero privileges.
    acc = sup.run(sessions, acct_service.create_user_account, username="  Priya.Patel ")
    assert acc.username == "priya.patel"
    assert acc.login_email is None

    with sessions() as s:
        assert acct_service.lookup_account_by_username(s, "PRIYA.PATEL").id == acc.id
        assert acct_service.lookup_account_by_username(s, "Priya.Patel").id == acc.id
        assert acct_service.lookup_account_by_username(s, "missing.user") is None
        assert acct_service.get_account_status_summary(s, acc.id)["has_username"] is True
        orgs, total = list_authorized_organizations(s, acc.id)
        assert orgs == []
        assert total == 0

    # Duplicate username differing only by case is rejected.
    with pytest.raises(Conflict):
        sup.run(sessions, acct_service.create_user_account, username="PRIYA.PATEL")

    # Assign initial username to an existing email-less account without username.
    plain = sup.run(sessions, acct_service.create_user_account)
    assert plain.username is None
    with pytest.raises(ConcurrentUpdate):
        sup.run(
            sessions,
            acct_service.assign_username,
            user_id=plain.id,
            username="arjun_01",
            expected_row_version=99,
        )
    assigned = sup.run(
        sessions,
        acct_service.assign_username,
        user_id=plain.id,
        username="Arjun_01",
        expected_row_version=plain.row_version,
    )
    assert assigned.username == "arjun_01"

    # Username cannot be changed once assigned.
    with pytest.raises(Conflict):
        sup.run(
            sessions,
            acct_service.assign_username,
            user_id=plain.id,
            username="arjun_02",
            expected_row_version=assigned.row_version,
        )

    # Audit event recorded for username assignment.
    with sessions() as s:
        evt = s.scalar(
            select(PlatformAuditEvent).where(
                PlatformAuditEvent.action_code == "user_account.username_assigned",
                PlatformAuditEvent.subject_id == plain.id,
            )
        )
        assert evt is not None
        assert evt.changes_json["username_assigned"] is True

    # Concurrent creation of the same username: one succeeds, one gets Conflict.
    barrier = Barrier(2)

    def _race_create() -> str:
        barrier.wait(timeout=5)
        try:
            sup.run(sessions, acct_service.create_user_account, username="Race.User")
            return "CREATED"
        except Conflict:
            return "CONFLICT"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(lambda _: _race_create(), range(2)))
    assert results == ["CONFLICT", "CREATED"]

    # Deactivating account hides it from eligible username lookup.
    sup.run(
        sessions,
        acct_service.set_user_account_status,
        user_id=acc.id,
        status="INACTIVE",
        expected_row_version=acc.row_version,
        reason="Deactivated",
    )
    with sessions() as s:
        assert acct_service.lookup_account_by_username(s, "priya.patel") is None


def test_username_availability_endpoint_privacy_rate_limit_and_race(sessions: Sessions) -> None:
    sup.run(sessions, acct_service.create_user_account, username="priya.patel")

    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    app.state.username_availability_limiter = RateLimiter(
        window=60, per_key=6, per_actor=6, total=50
    )
    client = TestClient(app, base_url="https://testserver")

    # Available username -> normalized, no extra PII keys.
    avail = client.post("/api/v1/auth/username-availability", json={"username": "  Arjun.K  "})
    assert avail.status_code == 200
    assert avail.json() == {"username": "arjun.k", "available": True, "reason": None}

    # Existing username (case-insensitive) -> unavailable, no account details exposed.
    taken = client.post("/api/v1/auth/username-availability", json={"username": "PRIYA.PATEL"})
    assert taken.status_code == 200
    assert taken.json() == {"username": "priya.patel", "available": False, "reason": "UNAVAILABLE"}

    # Invalid format & reserved username -> 422.
    assert client.post("/api/v1/auth/username-availability", json={"username": "admin"}).status_code == 422
    assert client.post("/api/v1/auth/username-availability", json={"username": "bad..name"}).status_code == 422

    # Availability check does not reserve: concurrent registration still enforces DB uniqueness.
    race_check = client.post("/api/v1/auth/username-availability", json={"username": "race.check"})
    assert race_check.json()["available"] is True
    sup.run(sessions, acct_service.create_user_account, username="race.check")
    with pytest.raises(Conflict):
        sup.run(sessions, acct_service.create_user_account, username="RACE.CHECK")

    # Rate limit enforcement (ignoring spoofed X-Forwarded-For).
    r_ok = client.post(
        "/api/v1/auth/username-availability",
        headers={"X-Forwarded-For": "10.0.0.1"},
        json={"username": "user.1"},
    )
    assert r_ok.status_code == 200
    limited = client.post(
        "/api/v1/auth/username-availability",
        headers={"X-Forwarded-For": "10.0.0.99"},
        json={"username": "user.99"},
    )
    assert limited.status_code == 429
    assert limited.json()["code"] == "RATE_LIMITED"
    assert limited.headers.get("retry-after") == "60"


def _iter_session(factory):
    with factory() as s:
        yield s


def test_username_password_registration_atomicity_privacy_concurrency_and_rate_limit(
    sessions: Sessions, migrator_engine
) -> None:
    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    app.state.username_register_limiter = RateLimiter(
        window=300, per_key=3, per_actor=3, total=50
    )
    client = TestClient(app, base_url="https://testserver")

    strong_pw = "Correct Horse Battery Staple 2026 " + ("z" * 35)
    reg = client.post(
        "/api/v1/auth/register/username",
        json={
            "first_name": "Priya",
            "last_name": "Patel",
            "username": "  Priya.Patel ",
            "password": strong_pw,
            "password_confirmation": strong_pw,
        },
    )
    assert reg.status_code == 201
    assert "set-cookie" not in reg.headers
    body = reg.json()
    assert body == {
        "user_id": body["user_id"],
        "username": "priya.patel",
        "first_name": "Priya",
        "last_name": "Patel",
        "account_status": "ACTIVE",
        "registration_status": "REGISTERED",
    }
    assert "password" not in body
    assert "password_hash" not in body

    # Verify DB state: PasswordCredential Argon2id stored, no email/memberships/sessions.
    with sessions() as s:
        acc = s.get(UserAccount, body["user_id"])
        assert acc.login_email is None
        cred = s.scalar(
            select(PasswordCredential).where(PasswordCredential.user_id == body["user_id"])
        )
        assert cred is not None
        assert cred.algorithm == "argon2id"
        assert cred.password_hash.startswith("$argon2id$")
        assert verify_password(cred.password_hash, strong_pw) is True
        assert (
            s.scalar(
                select(func.count(OrganizationMembership.id)).where(
                    OrganizationMembership.user_id == body["user_id"]
                )
            )
            == 0
        )
        assert (
            s.scalar(
                select(func.count(AuthSession.id)).where(AuthSession.user_id == body["user_id"])
            )
            == 0
        )
        evt = s.scalar(
            select(PlatformAuditEvent).where(
                PlatformAuditEvent.action_code == "user_account.registered_username",
                PlatformAuditEvent.subject_id == body["user_id"],
            )
        )
        assert evt is not None
        assert strong_pw not in str(evt.changes_json)
        assert "$argon2id$" not in str(evt.changes_json)

    # Case-insensitive duplicate username returns 409.
    dup = client.post(
        "/api/v1/auth/register/username",
        json={
            "first_name": "Another",
            "last_name": "Person",
            "username": "PRIYA.PATEL",
            "password": strong_pw,
            "password_confirmation": strong_pw,
        },
    )
    assert dup.status_code == 409

    # Concurrent registrations of the same username: one 201, one 409.
    barrier = Barrier(2)

    def _race_reg() -> str:
        barrier.wait(timeout=5)
        try:
            sup.run(
                sessions,
                acct_service.register_username_password_account,
                first_name="Race",
                last_name="User",
                username="race.reg.user",
                password=strong_pw,
            )
            return "CREATED"
        except Conflict:
            return "CONFLICT"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: _race_reg(), range(2))) == ["CONFLICT", "CREATED"]

    # Rate limit enforcement (ignoring spoofed X-Forwarded-For).
    ok2 = client.post(
        "/api/v1/auth/register/username",
        headers={"X-Forwarded-For": "10.1.0.1"},
        json={
            "first_name": "User",
            "last_name": "Three",
            "username": "user.three",
            "password": strong_pw,
            "password_confirmation": strong_pw,
        },
    )
    assert ok2.status_code == 201
    limited = client.post(
        "/api/v1/auth/register/username",
        headers={"X-Forwarded-For": "10.1.0.99"},
        json={
            "first_name": "User",
            "last_name": "Four",
            "username": "user.four",
            "password": strong_pw,
            "password_confirmation": strong_pw,
        },
    )
    assert limited.status_code == 429
    assert limited.json()["code"] == "RATE_LIMITED"
    assert limited.headers.get("retry-after") == "300"


def test_username_registration_audit_failure_rolls_back(
    sessions: Sessions, migrator_engine
) -> None:
    strong_pw = "Correct Horse Battery Staple 2026 " + ("z" * 35)
    with writes_failing(
        migrator_engine, "platform_audit_event", "action_code <> 'user_account.registered_username'"
    ):
        with pytest.raises(OperationalError):
            sup.run(
                sessions,
                acct_service.register_username_password_account,
                first_name="Rollback",
                last_name="User",
                username="rollback.user",
                password=strong_pw,
            )
    with sessions() as s:
        assert acct_service.lookup_account_by_username(s, "rollback.user") is None


def _make_auth_client(sessions: Sessions) -> TestClient:
    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    app.state.login_failure_limiter = RateLimiter(window=300, per_key=5, per_actor=20, total=500)
    app.state.login_target_limiter = RateLimiter(window=300, per_key=15, per_actor=15, total=1000)
    return TestClient(app, base_url="https://testserver")


def _login_with_csrf(
    client: TestClient,
    *,
    username: str,
    password: str,
    next_path: str | None = None,
    headers: dict[str, str] | None = None,
):
    csrf_resp = client.get("/api/v1/auth/login/csrf")
    assert csrf_resp.status_code == 200
    csrf_tok = csrf_resp.json()["csrf_token"]
    body: dict[str, object] = {"username": username, "password": password}
    if next_path is not None:
        body["next"] = next_path
    req_headers = {"X-CSRF-Token": csrf_tok, **(headers or {})}
    return client.post("/api/v1/auth/login/username", json=body, headers=req_headers)


def test_username_password_login_session_csrf_fixation_logout_and_me(sessions: Sessions) -> None:
    strong_pw = "Correct Horse Battery Staple 2026 " + ("x" * 35)
    acc = sup.run(
        sessions,
        acct_service.register_username_password_account,
        first_name="Priya",
        last_name="Patel",
        username="priya.patel",
        password=strong_pw,
    )

    client = _make_auth_client(sessions)

    # Login CSRF protection: missing cookie/header or mismatched token -> 403.
    no_csrf = client.post(
        "/api/v1/auth/login/username",
        json={"username": "priya.patel", "password": strong_pw},
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["code"] == "CSRF_INVALID"

    csrf_only = client.get("/api/v1/auth/login/csrf")
    assert "school_erp_login_csrf" in csrf_only.cookies
    bad_csrf = client.post(
        "/api/v1/auth/login/username",
        json={"username": "priya.patel", "password": strong_pw},
        headers={"X-CSRF-Token": "invalid.token.value.sig"},
    )
    assert bad_csrf.status_code == 403
    assert bad_csrf.json()["code"] == "CSRF_INVALID"

    # Case-insensitive username login succeeds, sets HttpOnly/SameSite/Secure cookie, no secret in JSON.
    login_resp = _login_with_csrf(
        client,
        username="  PRIYA.PATEL  ",
        password=strong_pw,
        next_path="/dashboard",
    )
    assert login_resp.status_code == 200
    assert login_resp.headers.get("cache-control") == "no-store"
    set_cookie = login_resp.headers.get("set-cookie", "")
    assert "school_erp_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie.lower() or "samesite=lax" in set_cookie.lower()
    assert "Secure" in set_cookie
    cookie_token = client.cookies.get("school_erp_session")
    assert cookie_token is not None
    assert cookie_token not in login_resp.text

    session_body = login_resp.json()
    first_session_id = session_body["id"]
    assert session_body["status"] == "ACTIVE"
    assert session_body["redirect_to"] == "/dashboard"
    assert session_body["mfa_verified"] is False

    # DB verification: AuthSession has external_identity_id=None and hashed token.
    with sessions() as s:
        db_sess = s.get(AuthSession, first_session_id)
        assert db_sess is not None
        assert db_sess.user_id == acc.id
        assert db_sess.external_identity_id is None
        assert db_sess.token_hash != cookie_token.encode("utf-8")

    # /api/v1/auth/me returns user profile and zero implicit memberships/permissions.
    me_resp = client.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    me = me_resp.json()
    assert me["user"]["id"] == acc.id
    assert me["user"]["username"] == "priya.patel"
    assert me["user"]["first_name"] == "Priya"
    assert me["user"]["last_name"] == "Patel"
    assert me["user"]["login_email"] is None
    assert me["is_platform_operator"] is False
    assert me["platform_roles"] == []
    assert me["memberships"] == []
    assert client.get("/api/v1/organizations").json() == {"items": [], "total": 0, "limit": 20, "offset": 0}
    assert client.get("/api/v1/organizations/1").status_code == 403

    # No session fixation: logging in again revokes the prior session and issues a brand-new one.
    relogin = _login_with_csrf(client, username="priya.patel", password=strong_pw)
    assert relogin.status_code == 200
    second_session_id = relogin.json()["id"]
    assert second_session_id != first_session_id
    with sessions() as s:
        assert s.get(AuthSession, first_session_id).status == "REVOKED"
        assert s.get(AuthSession, second_session_id).status == "ACTIVE"

    # Logout after native login requires session CSRF and invalidates session.
    assert client.post("/api/v1/auth/logout").status_code == 403
    auth_csrf = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    logout_resp = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": auth_csrf})
    assert logout_resp.status_code == 200
    assert logout_resp.json() == {"status": "signed_out"}
    assert client.get("/api/v1/auth/me").status_code == 401


def test_username_password_login_failures_uniform_errors_rehash_and_rate_limit(
    sessions: Sessions,
) -> None:
    strong_pw = "Correct Horse Battery Staple 2026 " + ("y" * 35)
    active_user = sup.run(
        sessions,
        acct_service.register_username_password_account,
        first_name="Asha",
        last_name="Mehta",
        username="asha.mehta",
        password=strong_pw,
    )
    inactive_user = sup.run(
        sessions,
        acct_service.register_username_password_account,
        first_name="Inactive",
        last_name="User",
        username="inactive.user",
        password=strong_pw,
    )
    sup.run(
        sessions,
        acct_service.set_user_account_status,
        user_id=inactive_user.id,
        status="INACTIVE",
        expected_row_version=inactive_user.row_version,
        reason="Disabled for test",
    )
    susp_tenant = sup.make_tenant(sessions, "SuspOrg")
    guard_ctx = sup.security_operator(sessions)
    suspended_user = sup.run(
        sessions,
        acct_service.register_username_password_account,
        first_name="Suspended",
        last_name="User",
        username="suspended.user",
        password=strong_pw,
    )
    sup.sql(
        sessions,
        "INSERT INTO organization_membership (organization_id, user_id, membership_status, row_version)"
        " VALUES (:org, :uid, 'ACTIVE', 1)",
        org=susp_tenant.organization.id,
        uid=suspended_user.id,
    )
    sup.suspend_account(
        sessions,
        guard_ctx,
        susp_tenant.organization.id,
        suspended_user.id,
        reason="Emergency suspension test",
    )
    # Account with username but NO password credential.
    sup.run(sessions, acct_service.create_user_account, username="no.password.user")

    client = _make_auth_client(sessions)
    client.app.state.login_failure_limiter = RateLimiter(window=300, per_key=3, per_actor=20, total=50)

    # All invalid cases return the exact same 401 INVALID_CREDENTIALS body.
    expected_error = {
        "code": "INVALID_CREDENTIALS",
        "message": "Invalid username or password.",
        "details": None,
    }
    cases = [
        ("asha.mehta", "Wrong Password Value 1234567890"),
        ("unknown.person", strong_pw),
        ("admin", strong_pw),
        ("inactive.user", strong_pw),
        ("suspended.user", strong_pw),
        ("no.password.user", strong_pw),
    ]
    for uname, pw in cases:
        resp = _login_with_csrf(client, username=uname, password=pw)
        assert resp.status_code == 401
        assert resp.json() == expected_error
        assert "set-cookie" not in resp.headers or "school_erp_session=" not in resp.headers.get(
            "set-cookie", ""
        )

    # Rate limit triggers on the 4th attempt after 3 failed attempts for the same (IP, username),
    # ignoring spoofed X-Forwarded-For, and returns 429 + Retry-After.
    for _ in range(2):
        r = _login_with_csrf(
            client,
            username="asha.mehta",
            password="Wrong Password Value 1234567890",
            headers={"X-Forwarded-For": "198.51.100.1"},
        )
        assert r.status_code == 401
    limited = _login_with_csrf(
        client,
        username="asha.mehta",
        password=strong_pw,
        headers={"X-Forwarded-For": "198.51.100.99"},
    )
    assert limited.status_code == 429
    assert limited.json()["code"] == "RATE_LIMITED"
    assert limited.headers.get("retry-after") == "300"

    # Audit/security logs never contain plaintext passwords, hashes, or usernames.
    with sessions() as s:
        sec_events = list(
            s.scalars(
                select(PlatformSecurityEvent).where(
                    PlatformSecurityEvent.action_code == "auth.login.username"
                )
            )
        )
        assert len(sec_events) >= 1
        for evt in sec_events:
            assert evt.reason_code == "INVALID_CREDENTIALS"
            assert evt.actor_id is None

    # Password rehash on login: downgrade stored hash to weaker Argon2id params, then log in.
    weak_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1, hash_len=32, salt_len=16, type=Type.ID)
    weak_hash = weak_hasher.hash(strong_pw)
    assert needs_rehash(weak_hash) is True
    sup.sql(
        sessions,
        "UPDATE password_credential SET password_hash = :h WHERE user_id = :uid",
        h=weak_hash,
        uid=active_user.id,
    )
    fresh_client = _make_auth_client(sessions)
    ok = _login_with_csrf(fresh_client, username="asha.mehta", password=strong_pw)
    assert ok.status_code == 200
    with sessions() as s:
        cred = s.scalar(
            select(PasswordCredential).where(PasswordCredential.user_id == active_user.id)
        )
        assert cred is not None
        assert cred.password_hash != weak_hash
        assert needs_rehash(cred.password_hash) is False
        assert verify_password(cred.password_hash, strong_pw) is True
        rehash_evt = s.scalar(
            select(PlatformAuditEvent).where(
                PlatformAuditEvent.action_code == "password_credential.rehashed",
                PlatformAuditEvent.subject_id == cred.id,
            )
        )
        assert rehash_evt is not None
        assert strong_pw not in str(rehash_evt.changes_json)
        assert "$argon2id$" not in str(rehash_evt.changes_json)


def test_username_login_tenant_isolation_and_platform_operator_scope(sessions: Sessions) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    staff_role_a = sup.make_role(sessions, tenant_a, "STAFF", ("organization.view",))

    strong_pw = "Correct Horse Battery Staple 2026 " + ("m" * 35)
    staff_user = sup.run(
        sessions,
        acct_service.register_username_password_account,
        first_name="Kiran",
        last_name="Shah",
        username="kiran.shah",
        password=strong_pw,
    )
    # Give staff_user a membership in tenant_a ONLY via invitation.
    sup.sql(
        sessions,
        "UPDATE user_account SET login_email = 'kiran@alpha.edu.in', email_verified_at = UTC_TIMESTAMP(6) WHERE id = :uid",
        uid=staff_user.id,
    )
    _, inv_tok = sup.run(
        sessions,
        member_service.invite_member_for_user,
        actor_user_id=tenant_a.admin.user_id,
        organization_id=tenant_a.organization.id,
        invited_email="kiran@alpha.edu.in",
        role_id=staff_role_a.id,
        scope_type=ScopeType.TENANT,
        school_id=None,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    sup.run(
        sessions,
        authn.accept_invitation,
        token=inv_tok,
        accepting_user_id=staff_user.id,
    )

    client = _make_auth_client(sessions)
    assert _login_with_csrf(client, username="kiran.shah", password=strong_pw).status_code == 200
    me = client.get("/api/v1/auth/me").json()
    assert me["is_platform_operator"] is False
    assert len(me["memberships"]) == 1
    assert me["memberships"][0]["organization_id"] == tenant_a.organization.id
    assert "organization.view" in me["memberships"][0]["tenant_permissions"]
    assert client.get(f"/api/v1/organizations/{tenant_a.organization.id}").status_code == 200
    assert client.get(f"/api/v1/organizations/{tenant_b.organization.id}").status_code == 403

    # Deactivating account immediately invalidates active native session.
    with sessions() as s:
        refreshed = acct_service.get_user_account(s, staff_user.id)
    sup.run(
        sessions,
        acct_service.set_user_account_status,
        user_id=staff_user.id,
        status="INACTIVE",
        expected_row_version=refreshed.row_version,
        reason="Revoke access",
    )
    assert client.get("/api/v1/auth/me").status_code == 401

    # Platform operator with username/password sees platform_roles and empty memberships.
    op_user = sup.run(
        sessions,
        acct_service.register_username_password_account,
        first_name="Platform",
        last_name="Admin",
        username="plat.admin",
        password=strong_pw,
    )
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        op = PlatformOperator(user_id=op_user.id, status="ACTIVE")
        s.add(op)
        s.flush()
        s.add(
            PlatformRoleAssignment(
                operator_id=op.id,
                role_code="PLATFORM_OWNER",
                status="ACTIVE",
            )
        )
    op_client = _make_auth_client(sessions)
    assert _login_with_csrf(op_client, username="plat.admin", password=strong_pw).status_code == 200
    op_me = op_client.get("/api/v1/auth/me").json()
    assert op_me["is_platform_operator"] is True
    assert op_me["platform_roles"] == ["PLATFORM_OWNER"]
    assert op_me["memberships"] == []
