"""Focused tests for AUTH-001 User Accounts Foundation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError

from argon2 import PasswordHasher, Type

from app.audit.denials import RateLimiter
from app.audit.models import PlatformAuditEvent, PlatformSecurityEvent
from app.authn import accounts as authn_accounts
from app.authn import accounts as acct_service
from app.authn import service as authn
from app.authn.models import (
    AuthSession,
    ContactLinkChallenge,
    EmailOtpChallenge,
    EmailRegistrationIntent,
    MobileOtpChallenge,
    MobileRegistrationIntent,
    PasswordCredential,
    PasswordRecoveryToken,
)
from app.authn.passwords import needs_rehash, verify_password
from app.authz.context import PlatformContext, ScopeType
from app.authz.models import OrganizationMembership, RoleAssignment, UserAccount
from app.db.session import get_authority_session, get_session
from app.errors import (
    AccessDenied,
    ConcurrentUpdate,
    Conflict,
    InvalidInput,
    LastAdministrator,
    NotFound,
)
from app.main import create_app
from app.organizations import members as member_service
from app.organizations.repository import list_authorized_organizations
from app.platform import emergency as emergency_service
from app.platform.models import PlatformOperator, PlatformRoleAssignment
from tests import org_support as sup
from tests.audit_support import writes_failing
from tests.authn_support import (
    FakeEmailDeliveryAdapter,
    FakeIdentityAdapter,
    FakeSmsDeliveryAdapter,
)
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
    reg = _csrf_post(
        client,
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
    dup = _csrf_post(
        client,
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
    ok2 = _csrf_post(
        client,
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
    limited = _csrf_post(
        client,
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
    assert session_body["auth_method"] == "PASSWORD"
    assert "mfa_verified" not in session_body and "mfa_enrolled" not in session_body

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
        body_without_cid = {k: v for k, v in resp.json().items() if k != "correlation_id"}
        assert resp.json()["correlation_id"]
        assert body_without_cid == expected_error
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
    # OWNER-ACTIVATION-001: a password-credentialed operator holds no platform authority
    # until an email address is verified.
    assert op_me["platform_activation_pending"] is True
    assert op_me["platform_roles"] == []
    sup.sql(
        sessions,
        "UPDATE user_account SET login_email = 'plat.admin@synthetic.example', "
        "email_verified_at = UTC_TIMESTAMP(6) WHERE id = :uid",
        uid=op_user.id,
    )
    op_me = op_client.get("/api/v1/auth/me").json()
    assert op_me["platform_activation_pending"] is False
    assert op_me["platform_roles"] == ["PLATFORM_OWNER"]
    assert op_me["memberships"] == []


def test_mobile_registration_pending_intent_privacy_concurrency_and_rate_limit(
    sessions: Sessions,
) -> None:
    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    app.state.mobile_register_limiter = RateLimiter(window=300, per_key=4, per_actor=4, total=50)
    client = TestClient(app, base_url="https://testserver")

    # CSRF is required for unauthenticated mobile registration.
    no_csrf = client.post(
        "/api/v1/auth/register/mobile",
        json={"first_name": "Aarav", "last_name": "Patel", "mobile_number": "9876543210"},
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["code"] == "CSRF_INVALID"

    def _register_mobile(payload: dict[str, object], headers: dict[str, str] | None = None):
        csrf_tok = client.get("/api/v1/auth/login/csrf").json()["csrf_token"]
        return client.post(
            "/api/v1/auth/register/mobile",
            json=payload,
            headers={"X-CSRF-Token": csrf_tok, **(headers or {})},
        )

    # Valid Indian mobile number -> 202 PENDING_OTP, no session, no UserAccount created.
    r1 = _register_mobile(
        {"first_name": "Aarav", "last_name": "Patel", "mobile_number": "098765 43210"}
    )
    assert r1.status_code == 202
    assert r1.headers.get("cache-control") == "no-store"
    assert "school_erp_session" not in r1.headers.get("set-cookie", "")
    body1 = r1.json()
    assert body1["registration_status"] == "PENDING_OTP"
    assert body1["next_step"] == "OTP_VERIFICATION_REQUIRED"
    assert body1["otp_available"] is False
    assert body1["masked_mobile"] == "+91******3210"
    assert body1["intent_token"]

    with sessions() as s:
        assert (
            s.scalar(
                select(func.count(UserAccount.id)).where(
                    UserAccount.mobile_number == "+919876543210"
                )
            )
            == 0
        )
        intents = list(
            s.scalars(
                select(MobileRegistrationIntent).where(
                    MobileRegistrationIntent.mobile_number == "+919876543210"
                )
            )
        )
        assert len(intents) == 1
        assert intents[0].status == "PENDING_OTP"
        assert intents[0].intent_token_hash != body1["intent_token"].encode("utf-8")
        evt = s.scalar(
            select(PlatformAuditEvent).where(
                PlatformAuditEvent.action_code == "mobile_registration.intent_created",
                PlatformAuditEvent.subject_id == intents[0].id,
            )
        )
        assert evt is not None
        assert "9876543210" not in str(evt.changes_json)

    # International E.164 normalization works.
    r_intl = _register_mobile(
        {"first_name": "Maya", "last_name": "Shah", "mobile_number": "+44 7911 123456"}
    )
    assert r_intl.status_code == 202
    assert r_intl.json()["masked_mobile"] == "+44******3456"

    # Invalid mobile number -> 422.
    r_bad = _register_mobile(
        {"first_name": "Bad", "last_name": "Num", "mobile_number": "+91 22 2200 1234"}
    )
    assert r_bad.status_code == 422

    # Unverified intent cannot be completed without a valid issued OTP.
    with pytest.raises(AccessDenied):
        with sessions.kw["info"]["authority"]() as s:
            acct_service.complete_mobile_registration(
                s, intent_token=body1["intent_token"], otp_code="123456"
            )

    # Existing verified mobile account: DB uniqueness enforced & registration returns privacy-safe 202
    # without disclosing, overwriting, or creating a duplicate account.
    existing = sup.run(sessions, acct_service.create_user_account)
    sup.sql(
        sessions,
        "UPDATE user_account SET mobile_number = '+919811122233', mobile_verified_at = UTC_TIMESTAMP(6) WHERE id = :uid",
        uid=existing.id,
    )
    other = sup.run(sessions, acct_service.create_user_account)
    with pytest.raises(IntegrityError):
        sup.sql(
            sessions,
            "UPDATE user_account SET mobile_number = '+919811122233', mobile_verified_at = UTC_TIMESTAMP(6) WHERE id = :uid",
            uid=other.id,
        )

    r_existing = _register_mobile(
        {"first_name": "Attacker", "last_name": "Probe", "mobile_number": "+91 98111 22233"}
    )
    assert r_existing.status_code == 202
    assert r_existing.json()["registration_status"] == "PENDING_OTP"
    assert r_existing.json()["masked_mobile"] == "+91******2233"
    with sessions() as s:
        assert (
            s.scalar(
                select(func.count(UserAccount.id)).where(
                    UserAccount.verified_mobile == "+919811122233"
                )
            )
            == 1
        )
        # AUTH-BATCH-001: an intent is kept, so the code request answers exactly as for a new
        # contact (no enumeration). No code exists or is ever delivered for it.
        assert (
            s.scalar(
                select(func.count(MobileRegistrationIntent.id)).where(
                    MobileRegistrationIntent.mobile_number == "+919811122233"
                )
            )
            == 1
        )
        assert (
            s.scalar(
                select(func.count(MobileOtpChallenge.id)).where(MobileOtpChallenge.mobile_number == "+919811122233")
            )
            == 0
        )

    # Concurrent pending registrations for the same unverified number succeed safely without creating UserAccount.
    barrier = Barrier(2)

    def _race_mobile() -> str:
        barrier.wait(timeout=5)
        try:
            res = sup.run(
                sessions,
                acct_service.begin_mobile_registration,
                first_name="Race",
                last_name="Mobile",
                mobile_number="+919822233344",
            )
            return res["registration_status"]
        except ConcurrentUpdate:
            return "CONCURRENT_UPDATE"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: _race_mobile(), range(2)))
    assert all(r in {"PENDING_OTP", "CONCURRENT_UPDATE"} for r in results)
    assert "PENDING_OTP" in results

    # Rate limit enforcement (ignoring spoofed X-Forwarded-For) -> 429 + Retry-After.
    limited = _register_mobile(
        {"first_name": "Rate", "last_name": "Limit", "mobile_number": "9876543210"},
        headers={"X-Forwarded-For": "203.0.113.50"},
    )
    assert limited.status_code == 429
    assert limited.json()["code"] == "RATE_LIMITED"
    assert limited.headers.get("retry-after") == "300"


def _csrf_post(client: TestClient, url: str, json=None, headers=None):
    """POST with the pre-auth CSRF cookie/header pair (public mutations)."""
    token = client.get("/api/v1/auth/login/csrf").json()["csrf_token"]
    return client.post(url, json=json, headers={**(headers or {}), "X-CSRF-Token": token})


def _post_with_pre_auth_csrf(client: TestClient, url: str, payload: dict[str, object]):
    csrf_tok = client.get("/api/v1/auth/login/csrf").json()["csrf_token"]
    return client.post(url, json=payload, headers={"X-CSRF-Token": csrf_tok})


def test_mobile_otp_registration_completion_expiry_attempts_cooldown_replay_and_concurrency(
    sessions: Sessions,
) -> None:
    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    app.state.mobile_register_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    app.state.mobile_otp_issue_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    app.state.mobile_otp_verify_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    client = TestClient(app, base_url="https://testserver")

    reg = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/mobile",
        {"first_name": "Diya", "last_name": "Patel", "mobile_number": "9876501234"},
    )
    assert reg.status_code == 202
    intent_token = reg.json()["intent_token"]

    # Production fail-closed when no SMS adapter is configured.
    no_provider = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/mobile/otp", {"intent_token": intent_token}
    )
    assert no_provider.status_code == 503
    assert no_provider.json()["code"] == "SMS_PROVIDER_NOT_CONFIGURED"

    sms = FakeSmsDeliveryAdapter()
    app.state.sms_delivery_adapter = sms

    # Delivery failure rolls back cleanly without persisting a PENDING challenge.
    for fail_status in ("REJECTED", "TEMPORARY_FAILURE", "TIMEOUT"):
        sms.next_status = fail_status
        fail_resp = _post_with_pre_auth_csrf(
            client, "/api/v1/auth/register/mobile/otp", {"intent_token": intent_token}
        )
        # AUTH-BATCH-003 (M-1): sent after the response, so the failure is not reported.
        assert fail_resp.status_code == 202
    with sessions() as s:
        assert (
            s.scalar(
                select(func.count(MobileOtpChallenge.id)).where(
                    MobileOtpChallenge.status == "PENDING"
                )
            )
            == 0
        )

    sms.next_status = "SENT"
    otp_resp = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/mobile/otp", {"intent_token": intent_token}
    )
    assert otp_resp.status_code == 202
    assert otp_resp.json()["status"] == "OTP_SENT"
    assert otp_resp.json()["masked_mobile"] == "+91******1234"
    assert len(sms.sent) == 1
    first_otp = str(sms.sent[0]["otp_code"])
    assert first_otp not in otp_resp.text

    # Resend within cooldown -> 429 OTP_COOLDOWN + Retry-After.
    cooldown_resp = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/mobile/otp", {"intent_token": intent_token}
    )
    assert cooldown_resp.status_code == 429
    assert cooldown_resp.json()["code"] == "OTP_COOLDOWN"
    assert int(cooldown_resp.headers["retry-after"]) >= 1

    # Supersession after cooldown expires: old OTP becomes invalid, new OTP works.
    sup.sql(
        sessions,
        "UPDATE mobile_otp_challenge SET resend_available_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 5 SECOND)",
    )
    otp_resp2 = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/mobile/otp", {"intent_token": intent_token}
    )
    assert otp_resp2.status_code == 202
    second_otp = str(sms.sent[1]["otp_code"])
    with sessions() as s:
        statuses = [
            st
            for st in s.scalars(
                select(MobileOtpChallenge.status).order_by(MobileOtpChallenge.id)
            )
            if st != "EXPIRED"
        ]
        assert statuses == ["SUPERSEDED", "PENDING"]

    # Old superseded OTP is rejected.
    bad_old = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/mobile/verify",
        {"intent_token": intent_token, "otp_code": first_otp},
    )
    assert bad_old.status_code == 401
    assert bad_old.json()["code"] == "INVALID_OTP"

    # Purpose confusion: registration OTP cannot be used on mobile login verify.
    purpose_conf = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/login/mobile/verify",
        {"mobile_number": "9876501234", "otp_code": second_otp},
    )
    assert purpose_conf.status_code == 401

    # Verify with valid OTP -> 201 Created, verified UserAccount, zero sessions/memberships.
    ok = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/mobile/verify",
        {"intent_token": intent_token, "otp_code": second_otp},
    )
    assert ok.status_code == 201
    assert "school_erp_session" not in ok.headers.get("set-cookie", "")
    ok_body = ok.json()
    assert ok_body["mobile_verified"] is True
    assert ok_body["registration_status"] == "REGISTERED"
    assert ok_body["account_status"] == "ACTIVE"
    uid = ok_body["user_id"]

    with sessions() as s:
        acc = s.get(UserAccount, uid)
        assert acc is not None
        assert acc.mobile_number == "+919876501234"
        assert acc.mobile_verified_at is not None
        assert acc.verified_mobile == "+919876501234"
        assert (
            s.scalar(
                select(func.count(OrganizationMembership.id)).where(
                    OrganizationMembership.user_id == uid
                )
            )
            == 0
        )
        assert (
            s.scalar(select(func.count(AuthSession.id)).where(AuthSession.user_id == uid)) == 0
        )
        evt = s.scalar(
            select(PlatformAuditEvent).where(
                PlatformAuditEvent.action_code == "user_account.registered_mobile",
                PlatformAuditEvent.subject_id == uid,
            )
        )
        assert evt is not None
        assert "9876501234" not in str(evt.changes_json)
        assert second_otp not in str(evt.changes_json)

    # Replay with consumed OTP is rejected.
    replay = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/mobile/verify",
        {"intent_token": intent_token, "otp_code": second_otp},
    )
    assert replay.status_code == 401

    # Max attempts lock & expiry & concurrent verification.
    reg2 = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/mobile",
        {"first_name": "Rohan", "last_name": "Mehta", "mobile_number": "9876509999"},
    )
    tok2 = reg2.json()["intent_token"]
    assert _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/mobile/otp", {"intent_token": tok2}
    ).status_code == 202
    rohan_otp = str(sms.sent[-1]["otp_code"])
    wrong_otp = "000000" if rohan_otp != "000000" else "999999"
    for _ in range(5):
        r_wrong = _post_with_pre_auth_csrf(
            client,
            "/api/v1/auth/register/mobile/verify",
            {"intent_token": tok2, "otp_code": wrong_otp},
        )
        assert r_wrong.status_code == 401
    # Even the correct OTP fails once locked at 5 attempts.
    locked_resp = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/mobile/verify",
        {"intent_token": tok2, "otp_code": rohan_otp},
    )
    assert locked_resp.status_code == 401

    # Expired OTP rejection.
    reg3 = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/mobile",
        {"first_name": "Exp", "last_name": "User", "mobile_number": "9876508888"},
    )
    tok3 = reg3.json()["intent_token"]
    assert _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/mobile/otp", {"intent_token": tok3}
    ).status_code == 202
    exp_otp = str(sms.sent[-1]["otp_code"])
    sup.sql(
        sessions,
        "UPDATE mobile_otp_challenge"
        " SET created_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 10 MINUTE),"
        " expires_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 10 SECOND)"
        " WHERE mobile_number = '+919876508888'",
    )
    assert (
        _post_with_pre_auth_csrf(
            client,
            "/api/v1/auth/register/mobile/verify",
            {"intent_token": tok3, "otp_code": exp_otp},
        ).status_code
        == 401
    )

    # Concurrent verification: only one succeeds, only one UserAccount created.
    reg4 = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/mobile",
        {"first_name": "Conc", "last_name": "User", "mobile_number": "9876507777"},
    )
    tok4 = reg4.json()["intent_token"]
    assert _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/mobile/otp", {"intent_token": tok4}
    ).status_code == 202
    conc_otp = str(sms.sent[-1]["otp_code"])
    barrier = Barrier(2)

    def _race_verify() -> str:
        barrier.wait(timeout=5)
        try:
            sup.run(
                sessions,
                acct_service.complete_mobile_registration,
                intent_token=tok4,
                otp_code=conc_otp,
            )
            return "CREATED"
        except (AccessDenied, ConcurrentUpdate):
            return "REJECTED"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: _race_verify(), range(2))) == ["CREATED", "REJECTED"]
    with sessions() as s:
        assert (
            s.scalar(
                select(func.count(UserAccount.id)).where(
                    UserAccount.verified_mobile == "+919876507777"
                )
            )
            == 1
        )


def test_mobile_otp_login_session_csrf_fixation_privacy_and_isolation(
    sessions: Sessions,
) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    staff_role_a = sup.make_role(sessions, tenant_a, "STAFF", ("organization.view",))

    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    app.state.mobile_register_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    app.state.mobile_otp_issue_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    app.state.login_failure_limiter = RateLimiter(window=300, per_key=4, per_actor=20, total=200)
    app.state.login_target_limiter = RateLimiter(window=300, per_key=15, per_actor=15, total=200)
    client = TestClient(app, base_url="https://testserver")

    # Fail-closed without SMS adapter.
    assert (
        _post_with_pre_auth_csrf(
            client, "/api/v1/auth/login/mobile/otp", {"mobile_number": "9876511111"}
        ).status_code
        == 503
    )

    sms = FakeSmsDeliveryAdapter()
    app.state.sms_delivery_adapter = sms

    # Register and verify a mobile user via OTP.
    reg = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/mobile",
        {"first_name": "Neha", "last_name": "Joshi", "mobile_number": "9876511111"},
    )
    tok = reg.json()["intent_token"]
    assert _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/mobile/otp", {"intent_token": tok}
    ).status_code == 202
    reg_otp = str(sms.sent[-1]["otp_code"])
    ver = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/mobile/verify", {"intent_token": tok, "otp_code": reg_otp}
    )
    assert ver.status_code == 201
    user_id = ver.json()["user_id"]

    # Give user membership in tenant_a ONLY.
    sup.sql(
        sessions,
        "UPDATE user_account SET login_email = 'neha@alpha.edu.in', email_verified_at = UTC_TIMESTAMP(6) WHERE id = :uid",
        uid=user_id,
    )
    _, inv_tok = sup.run(
        sessions,
        member_service.invite_member_for_user,
        actor_user_id=tenant_a.admin.user_id,
        organization_id=tenant_a.organization.id,
        invited_email="neha@alpha.edu.in",
        role_id=staff_role_a.id,
        scope_type=ScopeType.TENANT,
        school_id=None,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    sup.run(sessions, authn.accept_invitation, token=inv_tok, accepting_user_id=user_id)

    # Unknown mobile number -> privacy-safe 202 OTP_REQUESTED without sending SMS.
    sent_before = len(sms.sent)
    unk = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/mobile/otp", {"mobile_number": "9999900000"}
    )
    assert unk.status_code == 202
    assert unk.json()["status"] == "OTP_REQUESTED"
    assert len(sms.sent) == sent_before

    # Login OTP issuance & verification -> establishes HttpOnly session, no secret in JSON.
    otp_req = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/mobile/otp", {"mobile_number": "+91 98765 11111"}
    )
    assert otp_req.status_code == 202
    assert len(sms.sent) == sent_before + 1
    login_otp = str(sms.sent[-1]["otp_code"])

    # CSRF is required on /login/mobile/verify.
    assert (
        client.post(
            "/api/v1/auth/login/mobile/verify",
            json={"mobile_number": "9876511111", "otp_code": login_otp},
        ).status_code
        == 403
    )

    login_resp = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/login/mobile/verify",
        {"mobile_number": "9876511111", "otp_code": login_otp, "next": "/home"},
    )
    assert login_resp.status_code == 200
    set_cookie = login_resp.headers.get("set-cookie", "")
    assert "school_erp_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Secure" in set_cookie
    cookie_tok = client.cookies.get("school_erp_session")
    assert cookie_tok is not None and cookie_tok not in login_resp.text
    first_sid = login_resp.json()["id"]
    assert "mfa_verified" not in login_resp.json()
    assert login_resp.json()["redirect_to"] == "/home"

    # /api/v1/auth/me and tenant isolation work identically.
    me = client.get("/api/v1/auth/me").json()
    assert me["user"]["mobile_number"] == "+919876511111"
    assert me["user"]["mobile_verified"] is True
    assert client.get(f"/api/v1/organizations/{tenant_a.organization.id}").status_code == 200
    assert client.get(f"/api/v1/organizations/{tenant_b.organization.id}").status_code == 403

    # Session fixation: re-authenticating revokes prior session.
    sup.sql(
        sessions,
        "UPDATE mobile_otp_challenge SET resend_available_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 5 SECOND)"
        " WHERE mobile_number = '+919876511111'",
    )
    assert (
        _post_with_pre_auth_csrf(
            client, "/api/v1/auth/login/mobile/otp", {"mobile_number": "9876511111"}
        ).status_code
        == 202
    )
    login_otp2 = str(sms.sent[-1]["otp_code"])
    relogin = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/login/mobile/verify",
        {"mobile_number": "9876511111", "otp_code": login_otp2},
    )
    assert relogin.status_code == 200
    assert relogin.json()["id"] != first_sid
    with sessions() as s:
        assert s.get(AuthSession, first_sid).status == "REVOKED"

    # Logout works.
    auth_csrf = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": auth_csrf}).status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401

    # Suspended user cannot receive SMS or log in.
    guard_ctx = sup.security_operator(sessions)
    sup.suspend_account(
        sessions, guard_ctx, tenant_a.organization.id, user_id, reason="Suspended mobile user"
    )
    sent_before_susp = len(sms.sent)
    susp_otp_req = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/mobile/otp", {"mobile_number": "9876511111"}
    )
    assert susp_otp_req.status_code == 202
    assert len(sms.sent) == sent_before_susp

    # Rate limit on login verify failures -> 429 + Retry-After, and audit logs redact PII/OTP.
    for _ in range(4):
        r_fail = _post_with_pre_auth_csrf(
            client,
            "/api/v1/auth/login/mobile/verify",
            {"mobile_number": "9876511111", "otp_code": "123456"},
        )
        assert r_fail.status_code == 401
    r_429 = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/login/mobile/verify",
        {"mobile_number": "9876511111", "otp_code": "123456"},
    )
    assert r_429.status_code == 429
    assert r_429.headers.get("retry-after") == "300"

    with sessions() as s:
        sec = list(
            s.scalars(
                select(PlatformSecurityEvent).where(
                    PlatformSecurityEvent.action_code == "auth.login.mobile",
                    PlatformSecurityEvent.outcome == "DENIED",
                )
            )
        )
        assert len(sec) >= 1
        assert all(e.reason_code == "INVALID_CREDENTIALS" and e.actor_id is None for e in sec)


def test_email_registration_pending_intent_privacy_concurrency_and_rate_limit(
    sessions: Sessions,
) -> None:
    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    app.state.email_register_limiter = RateLimiter(window=300, per_key=4, per_actor=4, total=50)
    client = TestClient(app, base_url="https://testserver")

    # Pre-auth CSRF is required.
    no_csrf = client.post(
        "/api/v1/auth/register/email",
        json={"first_name": "Priya", "last_name": "Patel", "email": "priya@example.com"},
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["code"] == "CSRF_INVALID"

    def _register_email(payload: dict[str, object], headers: dict[str, str] | None = None):
        csrf_tok = client.get("/api/v1/auth/login/csrf").json()["csrf_token"]
        return client.post(
            "/api/v1/auth/register/email",
            json=payload,
            headers={"X-CSRF-Token": csrf_tok, **(headers or {})},
        )

    # Personal email & school email both accepted in PENDING_OTP state; no UserAccount/session created.
    r1 = _register_email(
        {
            "first_name": "Priya",
            "last_name": "Patel",
            "email": "  Priya.Patel+reg@Example.COM ",
        }
    )
    assert r1.status_code == 202
    assert r1.headers.get("cache-control") == "no-store"
    assert "school_erp_session" not in r1.headers.get("set-cookie", "")
    body1 = r1.json()
    assert body1["registration_status"] == "PENDING_OTP"
    assert body1["next_step"] == "OTP_VERIFICATION_REQUIRED"
    assert body1["otp_available"] is False
    assert body1["masked_email"] == "p***g@example.com"
    assert body1["intent_token"]

    with sessions() as s:
        assert (
            s.scalar(
                select(func.count(UserAccount.id)).where(
                    UserAccount.login_email == "priya.patel+reg@example.com"
                )
            )
            == 0
        )
        intents = list(
            s.scalars(
                select(EmailRegistrationIntent).where(
                    EmailRegistrationIntent.email == "priya.patel+reg@example.com"
                )
            )
        )
        assert len(intents) == 1
        assert intents[0].status == "PENDING_OTP"
        assert intents[0].intent_token_hash != body1["intent_token"].encode("utf-8")
        evt = s.scalar(
            select(PlatformAuditEvent).where(
                PlatformAuditEvent.action_code == "email_registration.intent_created",
                PlatformAuditEvent.subject_id == intents[0].id,
            )
        )
        assert evt is not None
        assert "priya.patel+reg@example.com" not in str(evt.changes_json)

    r_school = _register_email(
        {"first_name": "Principal", "last_name": "Shah", "email": "principal@school.edu.in"}
    )
    assert r_school.status_code == 202
    assert r_school.json()["masked_email"] == "p***l@school.edu.in"

    # Malformed email -> 422.
    assert (
        _register_email(
            {"first_name": "Bad", "last_name": "Email", "email": "not-an-email"}
        ).status_code
        == 422
    )

    # AUTH-009 completion is explicitly blocked until email OTP is implemented.
    with pytest.raises(AccessDenied):
        with sessions.kw["info"]["authority"]() as s:
            acct_service.complete_email_registration(
                s, intent_token=body1["intent_token"], otp_code="123456"
            )

    # Existing verified email (e.g. Trust admin) is protected and undisclosed.
    existing_acc = sup.run(
        sessions,
        acct_service.create_user_account,
        login_email="verified.admin@emailorg.edu.in",
        email_verified=True,
    )
    r_existing = _register_email(
        {
            "first_name": "Attacker",
            "last_name": "Probe",
            "email": existing_acc.login_email.upper(),
        }
    )
    assert r_existing.status_code == 202
    assert r_existing.json()["registration_status"] == "PENDING_OTP"
    with sessions() as s:
        assert (
            s.scalar(
                select(func.count(UserAccount.id)).where(
                    UserAccount.verified_email == "verified.admin@emailorg.edu.in"
                )
            )
            == 1
        )
        # AUTH-BATCH-001: an intent is kept, so the code request answers exactly as for a new
        # contact (no enumeration). No code exists or is ever delivered for it.
        assert (
            s.scalar(
                select(func.count(EmailRegistrationIntent.id)).where(
                    EmailRegistrationIntent.email == "verified.admin@emailorg.edu.in"
                )
            )
            == 1
        )
        assert (
            s.scalar(
                select(func.count(EmailOtpChallenge.id)).where(EmailOtpChallenge.email == "verified.admin@emailorg.edu.in")
            )
            == 0
        )

    # Concurrent pending registrations for the same unverified email succeed safely without UserAccount.
    barrier = Barrier(2)

    def _race_email() -> str:
        barrier.wait(timeout=5)
        try:
            res = sup.run(
                sessions,
                acct_service.begin_email_registration,
                first_name="Race",
                last_name="Email",
                email="race.email@example.com",
            )
            return res["registration_status"]
        except ConcurrentUpdate:
            return "CONCURRENT_UPDATE"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: _race_email(), range(2)))
    assert all(r in {"PENDING_OTP", "CONCURRENT_UPDATE"} for r in results)
    assert "PENDING_OTP" in results

    # Rate limit enforcement (ignoring spoofed X-Forwarded-For) -> 429 + Retry-After.
    limited = _register_email(
        {"first_name": "Rate", "last_name": "Limit", "email": "rate@example.com"},
        headers={"X-Forwarded-For": "203.0.113.55"},
    )
    assert limited.status_code == 429
    assert limited.json()["code"] == "RATE_LIMITED"
    assert limited.headers.get("retry-after") == "300"


def test_email_otp_registration_completion_expiry_attempts_cooldown_replay_and_concurrency(
    sessions: Sessions,
) -> None:
    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    app.state.email_register_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    app.state.email_otp_issue_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    app.state.email_otp_verify_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    client = TestClient(app, base_url="https://testserver")

    reg = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/email",
        {
            "first_name": "Kavita",
            "last_name": "Patel",
            "email": "  Kavita.Patel+erp@School.Edu.In ",
        },
    )
    assert reg.status_code == 202
    intent_token = reg.json()["intent_token"]

    # Production fail-closed when no email adapter is configured.
    no_provider = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/email/otp", {"intent_token": intent_token}
    )
    assert no_provider.status_code == 503
    assert no_provider.json()["code"] == "EMAIL_PROVIDER_NOT_CONFIGURED"

    email_adapter = FakeEmailDeliveryAdapter()
    app.state.email_delivery_adapter = email_adapter

    # Delivery failures roll back cleanly without leaving a PENDING challenge.
    for fail_status in ("REJECTED", "TEMPORARY_FAILURE", "TIMEOUT"):
        email_adapter.next_status = fail_status
        fail_resp = _post_with_pre_auth_csrf(
            client, "/api/v1/auth/register/email/otp", {"intent_token": intent_token}
        )
        # AUTH-BATCH-003 (M-1): sent after the response, so the failure is not reported.
        assert fail_resp.status_code == 202
    with sessions() as s:
        assert (
            s.scalar(
                select(func.count(EmailOtpChallenge.id)).where(
                    EmailOtpChallenge.status == "PENDING"
                )
            )
            == 0
        )

    email_adapter.next_status = "SENT"
    otp_resp = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/email/otp", {"intent_token": intent_token}
    )
    assert otp_resp.status_code == 202
    assert otp_resp.json()["status"] == "OTP_SENT"
    assert otp_resp.json()["masked_email"] == "k***p@school.edu.in"
    first_otp = str(email_adapter.sent[0]["otp_code"])
    assert first_otp not in otp_resp.text

    # Resend cooldown -> 429 OTP_COOLDOWN + Retry-After.
    cooldown_resp = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/email/otp", {"intent_token": intent_token}
    )
    assert cooldown_resp.status_code == 429
    assert cooldown_resp.json()["code"] == "OTP_COOLDOWN"
    assert int(cooldown_resp.headers["retry-after"]) >= 1

    # Supersession after cooldown expires.
    sup.sql(
        sessions,
        "UPDATE email_otp_challenge SET resend_available_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 5 SECOND)",
    )
    otp_resp2 = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/email/otp", {"intent_token": intent_token}
    )
    assert otp_resp2.status_code == 202
    second_otp = str(email_adapter.sent[1]["otp_code"])
    with sessions() as s:
        statuses = [
            st
            for st in s.scalars(select(EmailOtpChallenge.status).order_by(EmailOtpChallenge.id))
            if st != "EXPIRED"
        ]
        assert statuses == ["SUPERSEDED", "PENDING"]

    # Old superseded OTP is rejected; purpose confusion (login with reg OTP) is rejected.
    assert (
        _post_with_pre_auth_csrf(
            client,
            "/api/v1/auth/register/email/verify",
            {"intent_token": intent_token, "otp_code": first_otp},
        ).status_code
        == 401
    )
    assert (
        _post_with_pre_auth_csrf(
            client,
            "/api/v1/auth/login/email/verify",
            {"email": "kavita.patel+erp@school.edu.in", "otp_code": second_otp},
        ).status_code
        == 401
    )

    # Verify with valid OTP -> 201 Created, verified UserAccount, zero sessions/memberships.
    ok = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/email/verify",
        {"intent_token": intent_token, "otp_code": second_otp},
    )
    assert ok.status_code == 201
    assert "school_erp_session" not in ok.headers.get("set-cookie", "")
    ok_body = ok.json()
    assert ok_body["email_verified"] is True
    assert ok_body["registration_status"] == "REGISTERED"
    uid = ok_body["user_id"]

    with sessions() as s:
        acc = s.get(UserAccount, uid)
        assert acc is not None
        assert acc.login_email == "kavita.patel+erp@school.edu.in"
        assert acc.email_verified_at is not None
        assert acc.verified_email == "kavita.patel+erp@school.edu.in"
        assert (
            s.scalar(
                select(func.count(OrganizationMembership.id)).where(
                    OrganizationMembership.user_id == uid
                )
            )
            == 0
        )
        assert (
            s.scalar(select(func.count(AuthSession.id)).where(AuthSession.user_id == uid)) == 0
        )
        evt = s.scalar(
            select(PlatformAuditEvent).where(
                PlatformAuditEvent.action_code == "user_account.registered_email",
                PlatformAuditEvent.subject_id == uid,
            )
        )
        assert evt is not None
        assert "kavita.patel+erp@school.edu.in" not in str(evt.changes_json)
        assert second_otp not in str(evt.changes_json)

    # Replay with consumed OTP is rejected.
    assert (
        _post_with_pre_auth_csrf(
            client,
            "/api/v1/auth/register/email/verify",
            {"intent_token": intent_token, "otp_code": second_otp},
        ).status_code
        == 401
    )

    # Max attempts lock & expiry & concurrent verification.
    reg2 = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/email",
        {"first_name": "Max", "last_name": "Attempts", "email": "max@school.edu.in"},
    )
    tok2 = reg2.json()["intent_token"]
    assert _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/email/otp", {"intent_token": tok2}
    ).status_code == 202
    max_otp = str(email_adapter.sent[-1]["otp_code"])
    wrong_otp = "000000" if max_otp != "000000" else "999999"
    for _ in range(5):
        assert (
            _post_with_pre_auth_csrf(
                client,
                "/api/v1/auth/register/email/verify",
                {"intent_token": tok2, "otp_code": wrong_otp},
            ).status_code
            == 401
        )
    assert (
        _post_with_pre_auth_csrf(
            client,
            "/api/v1/auth/register/email/verify",
            {"intent_token": tok2, "otp_code": max_otp},
        ).status_code
        == 401
    )

    # Expired OTP & expired intent rejection.
    reg3 = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/email",
        {"first_name": "Exp", "last_name": "Email", "email": "exp@school.edu.in"},
    )
    tok3 = reg3.json()["intent_token"]
    assert _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/email/otp", {"intent_token": tok3}
    ).status_code == 202
    exp_otp = str(email_adapter.sent[-1]["otp_code"])
    sup.sql(
        sessions,
        "UPDATE email_otp_challenge"
        " SET created_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 10 MINUTE),"
        " expires_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 10 SECOND)"
        " WHERE email = 'exp@school.edu.in'",
    )
    assert (
        _post_with_pre_auth_csrf(
            client,
            "/api/v1/auth/register/email/verify",
            {"intent_token": tok3, "otp_code": exp_otp},
        ).status_code
        == 401
    )

    # Concurrent verification: only one succeeds, only one UserAccount created.
    reg4 = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/email",
        {"first_name": "Conc", "last_name": "Email", "email": "conc@school.edu.in"},
    )
    tok4 = reg4.json()["intent_token"]
    assert _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/email/otp", {"intent_token": tok4}
    ).status_code == 202
    conc_otp = str(email_adapter.sent[-1]["otp_code"])
    barrier = Barrier(2)

    def _race_verify() -> str:
        barrier.wait(timeout=5)
        try:
            sup.run(
                sessions,
                acct_service.complete_email_registration,
                intent_token=tok4,
                otp_code=conc_otp,
            )
            return "CREATED"
        except (AccessDenied, ConcurrentUpdate):
            return "REJECTED"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: _race_verify(), range(2))) == ["CREATED", "REJECTED"]
    with sessions() as s:
        assert (
            s.scalar(
                select(func.count(UserAccount.id)).where(
                    UserAccount.verified_email == "conc@school.edu.in"
                )
            )
            == 1
        )


def test_email_otp_login_session_csrf_fixation_privacy_and_isolation(
    sessions: Sessions,
) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    staff_role_a = sup.make_role(sessions, tenant_a, "STAFF", ("organization.view",))

    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    app.state.email_register_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    app.state.email_otp_issue_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    app.state.login_failure_limiter = RateLimiter(window=300, per_key=4, per_actor=20, total=200)
    app.state.login_target_limiter = RateLimiter(window=300, per_key=15, per_actor=15, total=200)
    client = TestClient(app, base_url="https://testserver")

    # Fail-closed without email adapter.
    assert (
        _post_with_pre_auth_csrf(
            client, "/api/v1/auth/login/email/otp", {"email": "meera@school.edu.in"}
        ).status_code
        == 503
    )

    email_adapter = FakeEmailDeliveryAdapter()
    app.state.email_delivery_adapter = email_adapter

    # Register and verify email user via OTP.
    reg = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/email",
        {"first_name": "Meera", "last_name": "Desai", "email": "meera@school.edu.in"},
    )
    tok = reg.json()["intent_token"]
    assert _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/email/otp", {"intent_token": tok}
    ).status_code == 202
    reg_otp = str(email_adapter.sent[-1]["otp_code"])
    ver = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/register/email/verify", {"intent_token": tok, "otp_code": reg_otp}
    )
    assert ver.status_code == 201
    user_id = ver.json()["user_id"]

    # Give membership in tenant_a ONLY via Trust invitation.
    _, inv_tok = sup.run(
        sessions,
        member_service.invite_member_for_user,
        actor_user_id=tenant_a.admin.user_id,
        organization_id=tenant_a.organization.id,
        invited_email="meera@school.edu.in",
        role_id=staff_role_a.id,
        scope_type=ScopeType.TENANT,
        school_id=None,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    sup.run(sessions, authn.accept_invitation, token=inv_tok, accepting_user_id=user_id)

    # Unknown email -> privacy-safe 202 OTP_REQUESTED without sending email.
    sent_before = len(email_adapter.sent)
    unk = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/email/otp", {"email": "unknown@school.edu.in"}
    )
    assert unk.status_code == 202
    assert unk.json()["status"] == "OTP_REQUESTED"
    assert len(email_adapter.sent) == sent_before

    # Login OTP issuance & verification -> establishes HttpOnly session, no secret in JSON.
    otp_req = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/email/otp", {"email": "MEERA@School.Edu.In"}
    )
    assert otp_req.status_code == 202
    assert len(email_adapter.sent) == sent_before + 1
    login_otp = str(email_adapter.sent[-1]["otp_code"])

    # CSRF is required on /login/email/verify.
    assert (
        client.post(
            "/api/v1/auth/login/email/verify",
            json={"email": "meera@school.edu.in", "otp_code": login_otp},
        ).status_code
        == 403
    )

    login_resp = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/login/email/verify",
        {"email": "meera@school.edu.in", "otp_code": login_otp, "next": "/dashboard"},
    )
    assert login_resp.status_code == 200
    set_cookie = login_resp.headers.get("set-cookie", "")
    assert "school_erp_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Secure" in set_cookie
    cookie_tok = client.cookies.get("school_erp_session")
    assert cookie_tok is not None and cookie_tok not in login_resp.text
    first_sid = login_resp.json()["id"]
    assert "mfa_verified" not in login_resp.json()
    assert login_resp.json()["redirect_to"] == "/dashboard"

    # /api/v1/auth/me and tenant isolation work identically.
    me = client.get("/api/v1/auth/me").json()
    assert me["user"]["login_email"] == "meera@school.edu.in"
    assert me["user"]["email_verified"] is True
    assert client.get(f"/api/v1/organizations/{tenant_a.organization.id}").status_code == 200
    assert client.get(f"/api/v1/organizations/{tenant_b.organization.id}").status_code == 403

    # Session fixation: re-authenticating revokes prior session.
    sup.sql(
        sessions,
        "UPDATE email_otp_challenge SET resend_available_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 5 SECOND)"
        " WHERE email = 'meera@school.edu.in'",
    )
    assert (
        _post_with_pre_auth_csrf(
            client, "/api/v1/auth/login/email/otp", {"email": "meera@school.edu.in"}
        ).status_code
        == 202
    )
    login_otp2 = str(email_adapter.sent[-1]["otp_code"])
    relogin = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/login/email/verify",
        {"email": "meera@school.edu.in", "otp_code": login_otp2},
    )
    assert relogin.status_code == 200
    assert relogin.json()["id"] != first_sid
    with sessions() as s:
        assert s.get(AuthSession, first_sid).status == "REVOKED"

    # Logout works.
    auth_csrf = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": auth_csrf}).status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401

    # Suspended user cannot receive email or log in.
    guard_ctx = sup.security_operator(sessions)
    sup.suspend_account(
        sessions, guard_ctx, tenant_a.organization.id, user_id, reason="Suspended email user"
    )
    sent_before_susp = len(email_adapter.sent)
    susp_otp_req = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/email/otp", {"email": "meera@school.edu.in"}
    )
    assert susp_otp_req.status_code == 202
    assert len(email_adapter.sent) == sent_before_susp

    # Rate limit on login verify failures -> 429 + Retry-After, and audit logs redact PII/OTP.
    for _ in range(4):
        r_fail = _post_with_pre_auth_csrf(
            client,
            "/api/v1/auth/login/email/verify",
            {"email": "meera@school.edu.in", "otp_code": "123456"},
        )
        assert r_fail.status_code == 401
    r_429 = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/login/email/verify",
        {"email": "meera@school.edu.in", "otp_code": "123456"},
    )
    assert r_429.status_code == 429
    assert r_429.headers.get("retry-after") == "300"

    with sessions() as s:
        sec = list(
            s.scalars(
                select(PlatformSecurityEvent).where(
                    PlatformSecurityEvent.action_code == "auth.login.email",
                    PlatformSecurityEvent.outcome == "DENIED",
                )
            )
        )
        assert len(sec) >= 1
        assert all(e.reason_code == "INVALID_CREDENTIALS" and e.actor_id is None for e in sec)


def test_password_recovery_eligibility_tokens_reset_revocation_and_security(
    sessions: Sessions, monkeypatch,
) -> None:
    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    app.state.login_failure_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    app.state.login_target_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    app.state.password_forgot_limiter = RateLimiter(window=300, per_key=10, per_actor=20, total=200)
    app.state.password_reset_limiter = RateLimiter(window=300, per_key=5, per_actor=20, total=200)
    client = TestClient(app, base_url="https://testserver")

    # CSRF required on both /password/forgot and /password/reset.
    assert (
        client.post("/api/v1/auth/password/forgot", json={"identifier": "anyone@school.edu.in"}).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/auth/password/reset",
            json={
                "token": "x" * 32,
                "new_password": "new passphrase 2026",
                "new_password_confirmation": "new passphrase 2026",
            },
        ).status_code
        == 403
    )

    # Fail-closed 503 when no delivery provider is configured.
    no_prov = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/password/forgot", {"identifier": "priya@school.edu.in"}
    )
    assert no_prov.status_code == 503
    assert no_prov.json()["code"] == "RECOVERY_PROVIDER_NOT_CONFIGURED"

    email_adapter = FakeEmailDeliveryAdapter()
    sms_adapter = FakeSmsDeliveryAdapter()
    app.state.email_delivery_adapter = email_adapter
    app.state.sms_delivery_adapter = sms_adapter

    old_pw = "Initial Passphrase 2026 " + ("a" * 20)
    # 1. Username + verified email user.
    email_user = sup.run(
        sessions,
        acct_service.register_username_password_account,
        first_name="Priya",
        last_name="Patel",
        username="priya.rec",
        password=old_pw,
    )
    sup.sql(
        sessions,
        "UPDATE user_account SET login_email = 'priya.rec@school.edu.in', email_verified_at = UTC_TIMESTAMP(6) WHERE id = :uid",
        uid=email_user.id,
    )

    # 2. Username + verified mobile only (no email) user.
    mobile_user = sup.run(
        sessions,
        acct_service.register_username_password_account,
        first_name="Arjun",
        last_name="Mehta",
        username="arjun.rec",
        password=old_pw,
    )
    sup.sql(
        sessions,
        "UPDATE user_account SET mobile_number = '+919876540001', mobile_verified_at = UTC_TIMESTAMP(6) WHERE id = :uid",
        uid=mobile_user.id,
    )

    # 3. Username-only user (neither verified email nor verified mobile).
    username_only = sup.run(
        sessions,
        acct_service.register_username_password_account,
        first_name="Only",
        last_name="Username",
        username="only.user",
        password=old_pw,
    )

    # 4. Suspended user with verified email.
    susp_tenant = sup.make_tenant(sessions, "RecSusp")
    susp_user = sup.run(
        sessions,
        acct_service.register_username_password_account,
        first_name="Susp",
        last_name="User",
        username="susp.rec",
        password=old_pw,
    )
    sup.sql(
        sessions,
        "UPDATE user_account SET login_email = 'susp@school.edu.in', email_verified_at = UTC_TIMESTAMP(6) WHERE id = :uid",
        uid=susp_user.id,
    )
    sup.sql(
        sessions,
        "INSERT INTO organization_membership (organization_id, user_id, membership_status, row_version)"
        " VALUES (:org, :uid, 'ACTIVE', 1)",
        org=susp_tenant.organization.id,
        uid=susp_user.id,
    )
    guard_ctx = sup.security_operator(sessions)
    sup.suspend_account(sessions, guard_ctx, susp_tenant.organization.id, susp_user.id)

    # Unknown, suspended, and username-only accounts all return privacy-safe 202 without sending.
    for ident in ("nobody@school.edu.in", "susp@school.edu.in", "only.user"):
        r = _post_with_pre_auth_csrf(client, "/api/v1/auth/password/forgot", {"identifier": ident})
        assert r.status_code == 202
        assert r.json()["status"] == "RECOVERY_REQUESTED"
    assert len(email_adapter.recovery_sent) == 0
    assert len(sms_adapter.recovery_sent) == 0
    with sessions() as s:
        assert (
            s.scalar(
                select(func.count(PasswordRecoveryToken.id)).where(
                    PasswordRecoveryToken.user_id == username_only.id
                )
            )
            == 0
        )

    # Delivery failure rolls back cleanly without persisting a PENDING recovery token
    # and returns the same privacy-neutral 202 response to prevent account enumeration (F-02).
    email_adapter.next_status = "TEMPORARY_FAILURE"
    fail_del = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/password/forgot", {"identifier": "priya.rec@school.edu.in"}
    )
    assert fail_del.status_code == 202
    with sessions() as s:
        assert s.scalar(
            select(func.count(PasswordRecoveryToken.id)).where(
                PasswordRecoveryToken.status == "PENDING"
            )
        ) == 0
    email_adapter.next_status = "SENT"

    # Log email_user in first so we can verify session revocation upon reset.
    login_before = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/login/username",
        {"username": "priya.rec", "password": old_pw},
    )
    assert login_before.status_code == 200
    pre_reset_session_id = login_before.json()["id"]
    assert client.get("/api/v1/auth/me").status_code == 200

    # Request recovery for email_user -> 202, token stored hashed, never in response JSON.
    forgot_ok = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/password/forgot", {"identifier": "PRIYA.REC@School.Edu.In"}
    )
    assert forgot_ok.status_code == 202
    assert len(email_adapter.recovery_sent) == 1
    tok1 = str(email_adapter.recovery_sent[0]["reset_token"])
    assert tok1 not in forgot_ok.text

    # Duplicate request during 60s cooldown is suppressed without sending another email.
    forgot_dup = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/password/forgot", {"identifier": "priya.rec"}
    )
    assert forgot_dup.status_code == 202
    assert len(email_adapter.recovery_sent) == 1

    # Supersession after cooldown expires: tok1 becomes SUPERSEDED, tok2 is PENDING.
    sup.sql(
        sessions,
        "UPDATE password_recovery_token SET cooldown_until = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 5 SECOND)",
    )
    forgot_ok2 = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/password/forgot", {"identifier": "priya.rec"}
    )
    assert forgot_ok2.status_code == 202
    assert len(email_adapter.recovery_sent) == 2
    tok2 = str(email_adapter.recovery_sent[1]["reset_token"])

    # Invalid new password per AUTH-010 -> 422, token NOT consumed.
    weak_reset = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/password/reset",
        {
            "token": tok2,
            "new_password": "password1234",
            "new_password_confirmation": "password1234",
        },
    )
    assert weak_reset.status_code == 422

    # Superseded tok1 is rejected.
    superseded_reset = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/password/reset",
        {
            "token": tok1,
            "new_password": "Valid New Passphrase 2026!",
            "new_password_confirmation": "Valid New Passphrase 2026!",
        },
    )
    assert superseded_reset.status_code == 401

    # Valid reset with tok2 -> 200, updates password, consumes token, revokes active sessions, no auto-login.
    new_pw = "Fresh Secure Passphrase 2026!"
    reset_ok = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/password/reset",
        {
            "token": tok2,
            "new_password": new_pw,
            "new_password_confirmation": new_pw,
        },
    )
    assert reset_ok.status_code == 200
    assert reset_ok.json()["status"] == "PASSWORD_RESET"
    assert "school_erp_session" not in reset_ok.headers.get("set-cookie", "")

    with sessions() as s:
        assert s.get(AuthSession, pre_reset_session_id).status == "REVOKED"
        assert s.get(AuthSession, pre_reset_session_id).revocation_reason == "PASSWORD_RESET"
        cred = s.scalar(
            select(PasswordCredential).where(PasswordCredential.user_id == email_user.id)
        )
        assert cred is not None and verify_password(cred.password_hash, new_pw) is True
        evt = s.scalar(
            select(PlatformAuditEvent).where(
                PlatformAuditEvent.action_code == "password_credential.reset",
                PlatformAuditEvent.subject_id == cred.id,
            )
        )
        assert evt is not None
        assert new_pw not in str(evt.changes_json)
        assert tok2 not in str(evt.changes_json)

    # Pre-reset session is now invalid on /auth/me; old password fails; new password succeeds.
    assert client.get("/api/v1/auth/me").status_code == 401
    assert (
        _post_with_pre_auth_csrf(
            client, "/api/v1/auth/login/username", {"username": "priya.rec", "password": old_pw}
        ).status_code
        == 401
    )
    assert (
        _post_with_pre_auth_csrf(
            client, "/api/v1/auth/login/username", {"username": "priya.rec", "password": new_pw}
        ).status_code
        == 200
    )

    # Replay of consumed tok2 fails.
    assert (
        _post_with_pre_auth_csrf(
            client,
            "/api/v1/auth/password/reset",
            {
                "token": tok2,
                "new_password": "Another Passphrase 2026!",
                "new_password_confirmation": "Another Passphrase 2026!",
            },
        ).status_code
        == 401
    )

    # Verified-mobile-only: the number alone sends nothing. With a continuity signal stood in,
    # the SMS link and its concurrent reset race behave as before.
    withheld = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/password/forgot", {"identifier": "+91 98765 40001"}
    )
    assert withheld.status_code == 202 and sms_adapter.recovery_sent == []
    monkeypatch.setattr(acct_service, "_mobile_continuity_proven", lambda *_: True)
    assert (
        _post_with_pre_auth_csrf(
            client, "/api/v1/auth/password/forgot", {"identifier": "+91 98765 40001"}
        ).status_code
        == 202
    )
    assert len(sms_adapter.recovery_sent) == 1
    mob_tok = str(sms_adapter.recovery_sent[0]["reset_token"])

    barrier = Barrier(2)

    def _race_reset() -> str:
        barrier.wait(timeout=5)
        try:
            sup.run(
                sessions,
                acct_service.reset_password_with_token,
                token=mob_tok,
                new_password="Concurrent Mobile Reset 2026!",
            )
            return "RESET"
        except (AccessDenied, ConcurrentUpdate):
            return "REJECTED"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: _race_reset(), range(2))) == ["REJECTED", "RESET"]

    # Expired token rejection + rate limit on /password/reset.
    sup.sql(
        sessions,
        "UPDATE password_recovery_token SET cooldown_until = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 5 SECOND)",
    )
    assert (
        _post_with_pre_auth_csrf(
            client, "/api/v1/auth/password/forgot", {"identifier": "priya.rec@school.edu.in"}
        ).status_code
        == 202
    )
    exp_tok = str(email_adapter.recovery_sent[-1]["reset_token"])
    sup.sql(
        sessions,
        "UPDATE password_recovery_token"
        " SET created_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 40 MINUTE),"
        " expires_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 5 MINUTE)"
        " WHERE user_id = :uid AND status = 'PENDING'",
        uid=email_user.id,
    )
    assert (
        _post_with_pre_auth_csrf(
            client,
            "/api/v1/auth/password/reset",
            {
                "token": exp_tok,
                "new_password": "Valid New Passphrase 2026!",
                "new_password_confirmation": "Valid New Passphrase 2026!",
            },
        ).status_code
        == 401
    )

    # Rate limiting on /password/reset -> 429 + Retry-After.
    app.state.password_reset_limiter.reset()
    for _ in range(5):
        assert (
            _post_with_pre_auth_csrf(
                client,
                "/api/v1/auth/password/reset",
                {
                    "token": "z" * 32,
                    "new_password": "Valid New Passphrase 2026!",
                    "new_password_confirmation": "Valid New Passphrase 2026!",
                },
            ).status_code
            == 401
        )
    r_429 = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/password/reset",
        {
            "token": "z" * 32,
            "new_password": "Valid New Passphrase 2026!",
            "new_password_confirmation": "Valid New Passphrase 2026!",
        },
    )
    assert r_429.status_code == 429
    assert r_429.headers.get("retry-after") == "300"


def test_auth018_020_021_contact_linking_and_hardening(
    sessions: Sessions,
) -> None:
    from app.authn.proxy import TrustedProxyConfig

    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    app.state.login_failure_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    app.state.login_target_limiter = RateLimiter(window=300, per_key=20, per_actor=20, total=200)
    app.state.credential_ip_limiter = RateLimiter(window=300, per_key=5, per_actor=20, total=200)
    app.state.contact_link_limiter = RateLimiter(window=300, per_key=10, per_actor=20, total=200)
    email_adapter = FakeEmailDeliveryAdapter()
    sms_adapter = FakeSmsDeliveryAdapter()
    app.state.email_delivery_adapter = email_adapter
    app.state.sms_delivery_adapter = sms_adapter
    client = TestClient(app, base_url="https://testserver")

    pw = "Strong Auth019 Passphrase 2026!"
    user = sup.run(
        sessions,
        acct_service.register_username_password_account,
        first_name="Nidhi",
        last_name="Patel",
        username="nidhi.patel",
        password=pw,
    )

    # Log in -> AUTH-018 records SUCCESS PlatformSecurityEvent.
    login_resp = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/username", {"username": "nidhi.patel", "password": pw}
    )
    assert login_resp.status_code == 200
    with sessions() as s:
        ok_evt = s.scalar(
            select(PlatformSecurityEvent).where(
                PlatformSecurityEvent.action_code == "auth.login.username",
                PlatformSecurityEvent.outcome == "SUCCESS",
                PlatformSecurityEvent.actor_id == user.id,
            )
        )
        assert ok_evt is not None
        assert ok_evt.reason_code == "PASSWORD_VERIFIED"

    csrf_tok = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    auth_hdrs = {"X-CSRF-Token": csrf_tok}

    # AUTH-020: Link verified email and verified mobile to the same UserAccount.
    # Duplicate verified email owned by another account is rejected (409) without merging.
    other = sup.run(
        sessions,
        acct_service.create_user_account,
        login_email="taken@school.edu.in",
        email_verified=True,
    )
    assert other.id != user.id
    dup_link = client.post(
        "/api/v1/auth/contacts/email/link",
        json={"email": "taken@school.edu.in"},
        headers=auth_hdrs,
    )
    # AUTH-BATCH-001-R1 (US6): a conflict is reported only after control of the contact is
    # proved, so the request itself succeeds and the verification is refused.
    assert dup_link.status_code == 202
    dup_verify = client.post(
        "/api/v1/auth/contacts/email/verify",
        json={"email": "taken@school.edu.in", "otp_code": str(email_adapter.sent[-1]["otp_code"])},
        headers=auth_hdrs,
    )
    assert dup_verify.status_code == 409

    link_email = client.post(
        "/api/v1/auth/contacts/email/link",
        json={"email": "nidhi.linked@school.edu.in"},
        headers=auth_hdrs,
    )
    assert link_email.status_code == 202
    email_otp = str(email_adapter.sent[-1]["otp_code"])
    ver_email = client.post(
        "/api/v1/auth/contacts/email/verify",
        json={"email": "nidhi.linked@school.edu.in", "otp_code": email_otp},
        headers=auth_hdrs,
    )
    assert ver_email.status_code == 200
    assert ver_email.json()["has_verified_email"] is True
    assert ver_email.json()["masked_email"] == "n***d@school.edu.in"

    link_mob = client.post(
        "/api/v1/auth/contacts/mobile/link",
        json={"mobile_number": "9876541122"},
        headers=auth_hdrs,
    )
    assert link_mob.status_code == 202
    mob_otp = str(sms_adapter.sent[-1]["otp_code"])
    ver_mob = client.post(
        "/api/v1/auth/contacts/mobile/verify",
        json={"mobile_number": "9876541122", "otp_code": mob_otp},
        headers=auth_hdrs,
    )
    assert ver_mob.status_code == 200
    assert ver_mob.json()["has_verified_mobile"] is True
    assert ver_mob.json()["masked_mobile"] == "+91******1122"

    # Zero automatic memberships/roles granted from linking.
    with sessions() as s:
        assert (
            s.scalar(
                select(func.count(OrganizationMembership.id)).where(
                    OrganizationMembership.user_id == user.id
                )
            )
            == 0
        )

    # AUTH-021: SharedRateLimiter outage fails closed with 503 RATE_LIMITER_UNAVAILABLE.
    from app.authn.abuse import SharedRateLimiter

    class _OutageBackend:
        def is_limited(self, bucket_key: str, *, limit: int, window_seconds: float) -> bool:
            raise ConnectionError("Down")

        def increment(self, bucket_key: str, *, limit: int, window_seconds: float) -> bool:
            raise ConnectionError("Down")

    app.state.login_failure_limiter = SharedRateLimiter(namespace="test", backend=_OutageBackend())
    outage_resp = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/username", {"username": "nidhi.patel", "password": pw}
    )
    assert outage_resp.status_code == 503
    assert outage_resp.json()["code"] == "RATE_LIMITER_UNAVAILABLE"

    # Restore trusted proxy config check.
    app.state.trusted_proxy_config = TrustedProxyConfig(trusted_networks=())


def test_auth_sec_001_closure_regressions(sessions: Sessions) -> None:
    """Verify F-02, F-03, F-05, F-07, F-08, F-09, F-10, and Priority 3 contracts."""
    from datetime import timedelta

    from app.authn.abuse import SharedRateLimiter
    from app.authn.models import AuthSession
    from app.authz.models import UserAccount
    from app.db.columns import UTC_NOW

    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    sms = FakeSmsDeliveryAdapter()
    email_adapter = FakeEmailDeliveryAdapter()
    app.state.sms_delivery_adapter = sms
    app.state.email_delivery_adapter = email_adapter
    app.state.login_failure_limiter = SharedRateLimiter(namespace="sec_lf", per_key=20, per_actor=20)
    app.state.login_target_limiter = SharedRateLimiter(namespace="sec_lt", per_key=30, per_actor=30)
    app.state.email_otp_issue_limiter = SharedRateLimiter(namespace="sec_eoi", per_key=20, per_actor=20)
    app.state.mobile_otp_issue_limiter = SharedRateLimiter(namespace="sec_moi", per_key=20, per_actor=20)
    app.state.password_forgot_limiter = SharedRateLimiter(namespace="sec_pf", per_key=20, per_actor=20)
    app.state.credential_ip_limiter = SharedRateLimiter(namespace="sec_cred", per_key=3, per_actor=20)
    app.state.contact_link_limiter = SharedRateLimiter(namespace="sec_cl", per_key=20, per_actor=20)
    client = TestClient(app, base_url="https://testserver")

    # F-08: Validation errors return uniform ErrorResponse and redact sensitive inputs.
    bad_val = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/login/username",
        {"username": "", "password": "SuperSecretPassword!123"},
    )
    assert bad_val.status_code == 422
    body_val = bad_val.json()
    assert body_val["code"] == "VALIDATION_ERROR"
    assert "SuperSecretPassword!123" not in str(body_val)

    # F-07: Stale/expired session cookie does not block public username-availability or registration.
    client.cookies.set("school_erp_session", "stale-expired-cookie-value")
    avail = client.post("/api/v1/auth/username-availability", json={"username": "sec001.user"})
    assert avail.status_code == 200
    assert avail.json()["available"] is True

    pw = "AutumnMapleRiver!2026"
    reg = _csrf_post(
        client,
        "/api/v1/auth/register/username",
        json={
            "first_name": "Sec",
            "last_name": "User",
            "username": "sec001.user",
            "password": pw,
            "password_confirmation": pw,
        },
    )
    assert reg.status_code == 201
    user_id = reg.json()["user_id"]
    client.cookies.clear()

    # F-02: Known vs unknown login OTP and password forgot are indistinguishable on cooldown & failure.
    with sessions.kw["info"]["authority"]() as s:
        with s.begin():
            now = s.scalar(select(UTC_NOW))
            acc = s.get(UserAccount, user_id)
            assert acc is not None
            acc.login_email = "sec001@school.edu.in"
            acc.email_verified_at = now
            acc.mobile_number = "+919876543299"
            acc.mobile_verified_at = now

    known_1 = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/email/otp", {"email": "sec001@school.edu.in"}
    )
    known_2 = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/email/otp", {"email": "sec001@school.edu.in"}
    )
    unknown_1 = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/email/otp", {"email": "nobody.sec001@school.edu.in"}
    )
    assert known_1.status_code == 202
    assert known_2.status_code == 202
    assert unknown_1.status_code == 202
    assert known_2.json()["status"] == unknown_1.json()["status"]

    email_adapter.next_status = "TEMPORARY_FAILURE"
    known_fail = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/password/forgot", {"identifier": "sec001@school.edu.in"}
    )
    unknown_fail = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/password/forgot", {"identifier": "nobody.sec001@school.edu.in"}
    )
    assert known_fail.status_code == 202
    assert unknown_fail.status_code == 202
    assert known_fail.json() == unknown_fail.json()
    email_adapter.next_status = "SENT"

    # Log in two sessions to test Priority 3 session listing, revocation, reauth, password change, F-09, F-05.
    login_a = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/username", {"username": "sec001.user", "password": pw}
    )
    assert login_a.status_code == 200
    cookie_a = client.cookies.get("school_erp_session")
    assert cookie_a is not None
    sess_a_id = login_a.json()["id"]

    client.cookies.clear()
    login_b = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/username", {"username": "sec001.user", "password": pw}
    )
    assert login_b.status_code == 200
    sess_b_id = login_b.json()["id"]
    csrf_b = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    hdr_b = {"X-CSRF-Token": csrf_b}

    # Priority 3: list sessions & revoke other session.
    sess_list = client.get("/api/v1/auth/sessions")
    assert sess_list.status_code == 200
    assert sess_list.json()["total"] == 2
    rev_other = client.post(f"/api/v1/auth/sessions/{sess_a_id}/revoke", headers=hdr_b)
    assert rev_other.status_code == 200
    assert rev_other.json()["status"] == "REVOKED"

    # Priority 3: reauthenticate with password.
    reauth_bad = client.post(
        "/api/v1/auth/reauthenticate", json={"password": "WrongPassword!123"}, headers=hdr_b
    )
    assert reauth_bad.status_code == 403
    reauth_ok = client.post("/api/v1/auth/reauthenticate", json={"password": pw}, headers=hdr_b)
    assert reauth_ok.status_code == 200

    # F-10: Contact-link OTP resend enforces 60s cooldown.
    with sessions.kw["info"]["authority"]() as s:
        with s.begin():
            acc = s.get(UserAccount, user_id)
            assert acc is not None
            acc.email_verified_at = None
            acc.login_email = None
    link_1 = client.post(
        "/api/v1/auth/contacts/email/link",
        json={"email": "newlink@school.edu.in"},
        headers=hdr_b,
    )
    assert link_1.status_code == 202
    link_2 = client.post(
        "/api/v1/auth/contacts/email/link",
        json={"email": "newlink@school.edu.in"},
        headers=hdr_b,
    )
    assert link_2.status_code == 429
    assert link_2.json()["code"] == "OTP_COOLDOWN"

    # Priority 3: Authenticated password change enforces AUTH-010 and succeeds.
    new_pw = "WinterCedarValley!2026"
    pw_chg_bad = client.post(
        "/api/v1/auth/password/change",
        json={
            "current_password": "WrongPassword!123",
            "new_password": new_pw,
            "new_password_confirmation": new_pw,
        },
        headers=hdr_b,
    )
    assert pw_chg_bad.status_code == 403
    pw_chg_ok = client.post(
        "/api/v1/auth/password/change",
        json={
            "current_password": pw,
            "new_password": new_pw,
            "new_password_confirmation": new_pw,
        },
        headers=hdr_b,
    )
    assert pw_chg_ok.status_code == 200
    assert pw_chg_ok.json()["status"] == "password_changed"


def test_auth_sec_002_reauth_session_list_and_recovery_invalidation(sessions: Sessions) -> None:
    """N-1 (persisted reauth), N-2 (recovery tokens die on password change), N-3 (session list)."""
    from datetime import timedelta

    from app.authn.models import AuthSession, PasswordRecoveryToken
    from app.authz.models import UserAccount
    from app.db.columns import UTC_NOW

    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    email_adapter = FakeEmailDeliveryAdapter()
    app.state.email_delivery_adapter = email_adapter
    client = TestClient(app, base_url="https://testserver")

    pw = "AutumnMapleRiver!2026"
    reg = _csrf_post(
        client,
        "/api/v1/auth/register/username",
        json={
            "first_name": "Rea",
            "last_name": "Uth",
            "username": "rea.uth",
            "password": pw,
            "password_confirmation": pw,
        },
    )
    assert reg.status_code == 201
    user_id = reg.json()["user_id"]
    with authority_factory() as s, s.begin():
        acc = s.get(UserAccount, user_id)
        acc.login_email = "rea.uth@school.edu.in"
        acc.email_verified_at = s.scalar(select(UTC_NOW))

    login = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/username", {"username": "rea.uth", "password": pw}
    )
    assert login.status_code == 200
    sid = login.json()["id"]
    assert login.json()["auth_method"] == "PASSWORD"
    hdr = {"X-CSRF-Token": client.get("/api/v1/auth/csrf").json()["csrf_token"]}

    # N-3: list reports the real method, never a hard-coded one.
    listed = client.get("/api/v1/auth/sessions").json()["items"]
    assert [i["auth_method"] for i in listed] == ["PASSWORD"]

    # N-1: reauthentication is persisted in the database and surfaces in the API.
    with authority_factory() as s:
        assert s.get(AuthSession, sid).last_reauthenticated_at is None
    ok = client.post("/api/v1/auth/reauthenticate", json={"password": pw}, headers=hdr)
    assert ok.status_code == 200 and ok.json()["reauth_fresh"] is True
    with authority_factory() as s:
        stored = s.get(AuthSession, sid).last_reauthenticated_at
        assert stored is not None and stored >= s.get(AuthSession, sid).issued_at
    seen = client.get("/api/v1/auth/session").json()
    assert seen["reauth_fresh"] is True and seen["reauthenticated_at"] is not None
    assert seen["reauth_expires_at"] is not None

    # N-2: a recovery token issued before a password change cannot be used afterwards.
    forgot = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/password/forgot", {"identifier": "rea.uth@school.edu.in"}
    )
    assert forgot.status_code == 202
    token = str(email_adapter.recovery_sent[-1]["reset_token"])
    new_pw = "WinterCedarValley!2026"
    changed = client.post(
        "/api/v1/auth/password/change",
        json={
            "current_password": pw,
            "new_password": new_pw,
            "new_password_confirmation": new_pw,
        },
        headers=hdr,
    )
    assert changed.status_code == 200
    with authority_factory() as s:
        statuses = {r.status for r in s.scalars(select(PasswordRecoveryToken))}
        assert "PENDING" not in statuses
    client.cookies.clear()
    stale = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/password/reset",
        {
            "token": token,
            "new_password": "Another Secure Passphrase 2026!",
            "new_password_confirmation": "Another Secure Passphrase 2026!",
        },
    )
    assert stale.status_code == 401

    # N-3: repeated revoke is idempotent and reports it truthfully.
    relog = _post_with_pre_auth_csrf(
        client, "/api/v1/auth/login/username", {"username": "rea.uth", "password": new_pw}
    )
    assert relog.status_code == 200
    h2 = {"X-CSRF-Token": client.get("/api/v1/auth/csrf").json()["csrf_token"]}
    first = client.post(f"/api/v1/auth/sessions/{sid}/revoke", headers=h2)
    again = client.post(f"/api/v1/auth/sessions/{sid}/revoke", headers=h2)
    assert first.status_code == again.status_code == 200
    assert again.json()["already_revoked"] is True


def test_auth_sec_004_otp_only_account_reauthenticates_without_totp(sessions: Sessions) -> None:
    """Accounts with no password prove identity again through a code to their verified contact."""
    from app.authn.models import AuthSession

    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]
    app.dependency_overrides[get_session] = lambda: (yield from _iter_session(sessions))
    app.dependency_overrides[get_authority_session] = lambda: (
        yield from _iter_session(authority_factory)
    )
    sms = FakeSmsDeliveryAdapter()
    email_adapter = FakeEmailDeliveryAdapter()
    app.state.sms_delivery_adapter = sms
    app.state.email_delivery_adapter = email_adapter
    for name in ("mobile_register_limiter", "mobile_otp_issue_limiter", "mobile_otp_verify_limiter"):
        setattr(app.state, name, RateLimiter(window=300, per_key=30, per_actor=30, total=300))
    app.state.contact_link_limiter = RateLimiter(window=300, per_key=30, per_actor=30, total=300)
    client = TestClient(app, base_url="https://testserver")

    reg = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/mobile",
        {"first_name": "Otp", "last_name": "Only", "mobile_number": "9876522222"},
    )
    tok = reg.json()["intent_token"]
    _post_with_pre_auth_csrf(client, "/api/v1/auth/register/mobile/otp", {"intent_token": tok})
    verified = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/register/mobile/verify",
        {"intent_token": tok, "otp_code": str(sms.sent[-1]["otp_code"])},
    )
    assert verified.status_code == 201

    _post_with_pre_auth_csrf(client, "/api/v1/auth/login/mobile/otp", {"mobile_number": "9876522222"})
    login = _post_with_pre_auth_csrf(
        client,
        "/api/v1/auth/login/mobile/verify",
        {"mobile_number": "9876522222", "otp_code": str(sms.sent[-1]["otp_code"])},
    )
    assert login.status_code == 200 and login.json()["auth_method"] == "MOBILE_OTP"
    sid = login.json()["id"]
    hdr = {"X-CSRF-Token": client.get("/api/v1/auth/csrf").json()["csrf_token"]}

    # No password exists: the password route says so explicitly; there is no TOTP route at all.
    no_pw = client.post("/api/v1/auth/reauthenticate", json={"password": "x" * 14}, headers=hdr)
    assert no_pw.status_code == 403 and no_pw.json()["code"] == "REAUTH_PASSWORD_UNAVAILABLE"
    assert client.post("/api/v1/auth/mfa/totp/enroll", headers=hdr).status_code == 404
    assert client.get("/api/v1/auth/mfa/status").json()["code"] == "NOT_FOUND"

    # Exactly one proof is accepted.
    both = client.post(
        "/api/v1/auth/reauthenticate",
        json={"password": "x" * 14, "otp_channel": "SMS", "otp_code": "123456"},
        headers=hdr,
    )
    assert both.status_code == 422

    # Email is not verified for this account: refused, nothing sent.
    no_email = client.post("/api/v1/auth/reauthenticate/otp", json={"channel": "EMAIL"}, headers=hdr)
    assert no_email.status_code == 403
    assert no_email.json()["code"] == "REAUTH_CONTACT_UNAVAILABLE"
    assert email_adapter.sent == []

    # A code goes only to the account's own verified mobile; the client supplies no destination.
    before = len(sms.sent)
    asked = client.post("/api/v1/auth/reauthenticate/otp", json={"channel": "SMS"}, headers=hdr)
    assert asked.status_code == 202 and asked.json()["status"] == "OTP_REQUESTED"
    assert len(sms.sent) == before + 1 and sms.sent[-1]["mobile_number"] == "+919876522222"
    assert client.post(
        "/api/v1/auth/reauthenticate/otp", json={"channel": "SMS"}, headers=hdr
    ).status_code == 429  # resend cooldown

    wrong = client.post(
        "/api/v1/auth/reauthenticate",
        json={"otp_channel": "SMS", "otp_code": "000000"},
        headers=hdr,
    )
    assert wrong.status_code == 403 and wrong.json()["code"] == "INVALID_OTP"
    with authority_factory() as s:
        assert s.get(AuthSession, sid).last_reauthenticated_at is None

    right = client.post(
        "/api/v1/auth/reauthenticate",
        json={"otp_channel": "SMS", "otp_code": str(sms.sent[-1]["otp_code"])},
        headers=hdr,
    )
    assert right.status_code == 200 and right.json()["reauth_fresh"] is True
    with authority_factory() as s:
        assert s.get(AuthSession, sid).last_reauthenticated_at is not None
    replay = client.post(
        "/api/v1/auth/reauthenticate",
        json={"otp_channel": "SMS", "otp_code": str(sms.sent[-1]["otp_code"])},
        headers=hdr,
    )
    assert replay.status_code == 403  # single use
