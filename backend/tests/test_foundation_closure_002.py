"""FOUNDATION-CLOSURE-002 integration tests (MariaDB, disposable database only).

AUTH-CLOSURE-001  unified password sign-in (username / verified email / verified mobile)
AUTH-CLOSURE-002  capture-only delivery adapters driving OTP, contact and recovery flows
OWNER-ACTIVATION-001  one-time owner credential setup, email-verification gate, and
                      session revocation on operator deactivation / role revocation
"""

from __future__ import annotations

import logging
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.authn import accounts as acct
from app.authn.models import AuthSession, PasswordCredential
from app.authz.models import UserAccount
from app.db.session import get_authority_session, get_session
from app.errors import Conflict, InvalidInput, LastAdministrator, NotFound
from app.main import create_app
from app.platform import admin as platform_admin
from app.platform.models import SUPPORT
from tests import org_support as sup
from tests.org_support import Sessions

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

PASSWORD = "Synthetic Closure Passphrase 2026"
NEW_PASSWORD = "Another Synthetic Passphrase 2027"


# --------------------------------------------------------------------------- helpers


def _client(sessions: Sessions, monkeypatch: pytest.MonkeyPatch, *, capture: bool = True) -> TestClient:
    if capture:
        monkeypatch.setenv("SCHOOL_ERP_DELIVERY_CAPTURE", "memory")
    else:
        monkeypatch.delenv("SCHOOL_ERP_DELIVERY_CAPTURE", raising=False)
    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]

    def _override_session():
        with sessions() as s:
            yield s

    def _override_authority():
        with authority_factory() as s:
            yield s

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_authority_session] = _override_authority
    return TestClient(app, base_url="https://testserver")


def _outbox(client: TestClient):
    return client.app.state.delivery_capture_outbox


def _public_post(client: TestClient, path: str, body: dict):
    token = client.get("/api/v1/auth/login/csrf").json()["csrf_token"]
    return client.post(path, json=body, headers={"X-CSRF-Token": token})


def _session_post(client: TestClient, path: str, body: dict | None = None):
    token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    return client.post(path, json=body or {}, headers={"X-CSRF-Token": token})


def _password_login(client: TestClient, kind: str, identifier: str, password: str = PASSWORD):
    return _public_post(
        client,
        "/api/v1/auth/login/password",
        {"identifier_type": kind, "identifier": identifier, "password": password},
    )


def _account(sessions: Sessions, username: str) -> int:
    return sup.run(
        sessions,
        acct.register_username_password_account,
        first_name="Asha",
        last_name="Rao",
        username=username,
        password=PASSWORD,
    ).id


def _verify_email(sessions: Sessions, user_id: int, email: str) -> None:
    sup.sql(
        sessions,
        "UPDATE user_account SET login_email = :e, email_verified_at = UTC_TIMESTAMP(6) WHERE id = :i",
        e=email,
        i=user_id,
    )


def _verify_mobile(sessions: Sessions, user_id: int, mobile: str) -> None:
    sup.sql(
        sessions,
        "UPDATE user_account SET mobile_number = :m, mobile_verified_at = UTC_TIMESTAMP(6) WHERE id = :i",
        m=mobile,
        i=user_id,
    )


def _migrator(sessions: Sessions):
    return sessions.kw["info"]["migrator"]


def _active_sessions(sessions: Sessions, user_id: int) -> int:
    with sessions() as s:
        return len(
            s.scalars(
                select(AuthSession.id).where(
                    AuthSession.user_id == user_id, AuthSession.status == "ACTIVE"
                )
            ).all()
        )


# ------------------------------------------------------------ AUTH-CLOSURE-001


def test_password_login_by_username_verified_email_and_verified_mobile(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = _account(sessions, "closure.ravi")
    _verify_email(sessions, uid, "ravi.closure@synthetic.example")
    _verify_mobile(sessions, uid, "+919876500101")
    client = _client(sessions, monkeypatch, capture=False)

    for kind, identifier in (
        ("username", "  CLOSURE.RAVI "),
        ("email", "Ravi.Closure@SYNTHETIC.example"),
        ("mobile", "+91 98765 00101"),
        ("mobile", "9876500101"),  # national form, +91 default region
    ):
        response = _password_login(client, kind, identifier)
        assert response.status_code == 200, (kind, identifier, response.json())
        assert response.json()["auth_method"] == "PASSWORD"
        assert response.headers["cache-control"] == "no-store"
        assert "school_erp_session=" in response.headers["set-cookie"]
        assert "HttpOnly" in response.headers["set-cookie"]
        me = client.get("/api/v1/auth/me")
        assert me.status_code == 200 and me.json()["user"]["id"] == uid
    # Each new login revoked the previous session (fixation defence): one remains.
    assert _active_sessions(sessions, uid) == 1

    logout = _session_post(client, "/api/v1/auth/logout")
    assert logout.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401
    assert _active_sessions(sessions, uid) == 0


def test_password_login_refuses_unverified_contacts_and_ineligible_accounts_uniformly(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    unverified = _account(sessions, "closure.unverified")
    sup.sql(
        sessions,
        "UPDATE user_account SET login_email = 'pending@synthetic.example', mobile_number = '+919876500102' WHERE id = :i",
        i=unverified,
    )
    suspended_guard = sup.security_operator(sessions)
    inactive = _account(sessions, "closure.inactive")
    sup.deactivate_account(sessions, inactive)
    # An account with a verified email but no password credential.
    no_password = sup.verified_user(sessions, "nopass@synthetic.example")
    assert no_password
    client = _client(sessions, monkeypatch, capture=False)

    attempts = [
        ("email", "pending@synthetic.example", PASSWORD),  # unverified email
        ("mobile", "+919876500102", PASSWORD),  # unverified mobile
        ("username", "closure.inactive", PASSWORD),  # inactive account
        ("email", "nopass@synthetic.example", PASSWORD),  # no password credential
        ("username", "closure.unverified", "Wrong Synthetic Password 1"),  # wrong password
        ("username", "nobody.here", PASSWORD),  # unknown username
        ("email", "nobody@synthetic.example", PASSWORD),  # unknown email
        ("mobile", "+919876500199", PASSWORD),  # unknown mobile
        ("email", "not-an-email", PASSWORD),  # invalid for its type
    ]
    bodies = []
    for kind, identifier, password in attempts:
        response = _password_login(client, kind, identifier, password)
        assert response.status_code == 401, (kind, identifier, response.json())
        body = response.json()
        bodies.append((body["code"], body["message"]))
        assert "set-cookie" not in response.headers or "school_erp_session=" not in response.headers["set-cookie"]
    # Identical refusal for every cause: no enumeration of existence, verification or state.
    assert set(bodies) == {("INVALID_CREDENTIALS", "Invalid sign-in details or password.")}
    assert suspended_guard is not None


def test_numeric_username_is_never_confused_with_a_mobile_number(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    numeric = _account(sessions, "9876500103")
    mobile_owner = _account(sessions, "closure.mobile")
    _verify_mobile(sessions, mobile_owner, "+919876500103")
    client = _client(sessions, monkeypatch, capture=False)

    as_username = _password_login(client, "username", "9876500103")
    assert as_username.status_code == 200
    assert client.get("/api/v1/auth/me").json()["user"]["id"] == numeric

    as_mobile = _password_login(client, "mobile", "9876500103")
    assert as_mobile.status_code == 200
    assert client.get("/api/v1/auth/me").json()["user"]["id"] == mobile_owner

    # identifier_type is mandatory and closed.
    missing = _public_post(
        client, "/api/v1/auth/login/password", {"identifier": "9876500103", "password": PASSWORD}
    )
    assert missing.status_code == 422
    other = _password_login(client, "phone", "9876500103")
    assert other.status_code == 422
    assert "[REDACTED]" in str(other.json()) or PASSWORD not in str(other.json())


def test_password_login_csrf_and_legacy_username_endpoint(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    _account(sessions, "closure.legacy")
    client = _client(sessions, monkeypatch, capture=False)
    no_csrf = client.post(
        "/api/v1/auth/login/password",
        json={"identifier_type": "username", "identifier": "closure.legacy", "password": PASSWORD},
    )
    assert no_csrf.status_code == 403 and no_csrf.json()["code"] == "CSRF_INVALID"
    client.get("/api/v1/auth/login/csrf")
    bad = client.post(
        "/api/v1/auth/login/password",
        json={"identifier_type": "username", "identifier": "closure.legacy", "password": PASSWORD},
        headers={"X-CSRF-Token": "forged.token.value.sig"},
    )
    assert bad.status_code == 403

    legacy = _public_post(
        client, "/api/v1/auth/login/username", {"username": "closure.legacy", "password": PASSWORD}
    )
    assert legacy.status_code == 200
    wrong = _public_post(
        client, "/api/v1/auth/login/username", {"username": "closure.legacy", "password": "nope nope nope"}
    )
    assert wrong.status_code == 401
    assert wrong.json()["message"] == "Invalid username or password."
    safe = _password_login(client, "username", "closure.legacy")
    assert safe.json()["redirect_to"] == "/"
    evil = _public_post(
        client,
        "/api/v1/auth/login/password",
        {"identifier_type": "username", "identifier": "closure.legacy", "password": PASSWORD, "next": "//evil.test"},
    )
    assert evil.status_code == 422


def test_rate_limit_is_shared_across_an_accounts_identifiers(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = _account(sessions, "closure.target")
    _verify_email(sessions, uid, "target@synthetic.example")
    _verify_mobile(sessions, uid, "+919876500104")
    client = _client(sessions, monkeypatch, capture=False)
    limiter = client.app.state.login_target_limiter
    limit = limiter.per_actor

    rotation = [("username", "closure.target"), ("email", "target@synthetic.example"), ("mobile", "+919876500104")]
    # Spread failures over three identifiers from many "IPs" (target limiter is cross-IP).
    for attempt in range(limit):
        kind, identifier = rotation[attempt % 3]
        monkeypatch.setattr("app.api.auth._client_ip", lambda request, n=attempt: f"198.51.100.{n % 250}")
        response = _password_login(client, kind, identifier, "Wrong Synthetic Password 9")
        assert response.status_code == 401, attempt
    # Every identifier of the account is now limited, including the correct password.
    for kind, identifier in rotation:
        response = _password_login(client, kind, identifier)
        assert response.status_code == 429, (kind, response.json())
        assert response.json()["code"] == "RATE_LIMITED"


def test_password_login_refuses_suspended_account(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = sup.make_tenant(sessions, "ClosureSuspend")
    person = sup.make_person(sessions, tenant, "closure-suspended")
    sup.sql(sessions, "UPDATE user_account SET username = 'closure.suspended' WHERE id = :i", i=person.user_id)
    with _migrator(sessions)() as s, s.begin():
        s.add(
            PasswordCredential(
                user_id=person.user_id,
                password_hash=acct.hash_password(PASSWORD),
                algorithm="argon2id",
                password_updated_at=s.scalar(select(acct.UTC_NOW)),
            )
        )
    client = _client(sessions, monkeypatch, capture=False)
    assert _password_login(client, "username", "closure.suspended").status_code == 200
    guard = sup.security_operator(sessions)
    sup.suspend_account(sessions, guard, tenant.organization.id, person.user_id)
    assert client.get("/api/v1/auth/me").status_code == 401
    refused = _password_login(client, "username", "closure.suspended")
    assert refused.status_code == 401 and refused.json()["code"] == "INVALID_CREDENTIALS"


# ------------------------------------------------------------ AUTH-CLOSURE-002


def test_email_and_mobile_otp_login_through_capture_adapters(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    uid = _account(sessions, "closure.otp")
    _verify_email(sessions, uid, "otp@synthetic.example")
    _verify_mobile(sessions, uid, "+919876500105")
    client = _client(sessions, monkeypatch)
    outbox = _outbox(client)

    issued = _public_post(client, "/api/v1/auth/login/email/otp", {"email": "otp@synthetic.example"})
    assert issued.status_code in (200, 202), issued.json()
    code = outbox.latest(recipient="otp@synthetic.example").secret
    assert code not in issued.text

    wrong = _public_post(
        client, "/api/v1/auth/login/email/verify", {"email": "otp@synthetic.example", "otp_code": "000000" if code != "000000" else "111111"}
    )
    assert wrong.status_code == 401
    ok = _public_post(client, "/api/v1/auth/login/email/verify", {"email": "otp@synthetic.example", "otp_code": code})
    assert ok.status_code == 200 and ok.json()["auth_method"] == "EMAIL_OTP"
    replay = _public_post(client, "/api/v1/auth/login/email/verify", {"email": "otp@synthetic.example", "otp_code": code})
    assert replay.status_code == 401

    # Resend cooldown applies.
    first = _public_post(client, "/api/v1/auth/login/mobile/otp", {"mobile_number": "+919876500105"})
    assert first.status_code in (200, 202)
    sms_code = outbox.latest(recipient="+919876500105").secret
    count_before = len(outbox.messages(recipient="+919876500105"))
    again = _public_post(client, "/api/v1/auth/login/mobile/otp", {"mobile_number": "+919876500105"})
    # Login OTP requests answer uniformly; the cooldown is enforced by sending nothing new.
    assert again.status_code in (200, 202, 429)
    assert len(outbox.messages(recipient="+919876500105")) == count_before
    ok_sms = _public_post(
        client, "/api/v1/auth/login/mobile/verify", {"mobile_number": "+919876500105", "otp_code": sms_code}
    )
    assert ok_sms.status_code == 200 and ok_sms.json()["auth_method"] == "MOBILE_OTP"

    # Unverified contact: nothing is captured and nothing can authenticate.
    sup.sql(sessions, "UPDATE user_account SET login_email = 'unv@synthetic.example' WHERE id = :i", i=_account(sessions, "closure.unv"))
    _public_post(client, "/api/v1/auth/login/email/otp", {"email": "unv@synthetic.example"})
    assert outbox.latest(recipient="unv@synthetic.example") is None

    # Captured secrets never reach ordinary logs.
    assert code not in caplog.text and sms_code not in caplog.text


def test_otp_attempt_limit_invalidates_the_code(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = _account(sessions, "closure.attempts")
    _verify_email(sessions, uid, "attempts@synthetic.example")
    client = _client(sessions, monkeypatch)
    _public_post(client, "/api/v1/auth/login/email/otp", {"email": "attempts@synthetic.example"})
    code = _outbox(client).latest(recipient="attempts@synthetic.example").secret
    wrong = "000000" if code != "000000" else "111111"
    for n in range(12):
        monkeypatch.setattr("app.api.auth._client_ip", lambda request, n=n: f"203.0.113.{n}")
        response = _public_post(
            client, "/api/v1/auth/login/email/verify", {"email": "attempts@synthetic.example", "otp_code": wrong}
        )
        assert response.status_code in (401, 429)
    monkeypatch.setattr("app.api.auth._client_ip", lambda request: "203.0.113.200")
    late = _public_post(
        client, "/api/v1/auth/login/email/verify", {"email": "attempts@synthetic.example", "otp_code": code}
    )
    # After the attempt budget is spent the genuine code no longer works.
    assert late.status_code in (401, 429)


def test_password_recovery_via_capture_resets_once_and_revokes_sessions(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = _account(sessions, "closure.recover")
    _verify_email(sessions, uid, "recover@synthetic.example")
    client = _client(sessions, monkeypatch)
    assert _password_login(client, "username", "closure.recover").status_code == 200
    assert _active_sessions(sessions, uid) == 1

    other = _client(sessions, monkeypatch)
    requested = _public_post(other, "/api/v1/auth/password/forgot", {"identifier": "recover@synthetic.example"})
    assert requested.status_code == 202
    token = _outbox(other).latest(recipient="recover@synthetic.example", kind="PASSWORD_RECOVERY").secret
    assert token not in requested.text

    bad = _public_post(
        other,
        "/api/v1/auth/password/reset",
        {"token": "x" * 40, "new_password": NEW_PASSWORD, "new_password_confirmation": NEW_PASSWORD},
    )
    assert bad.status_code in (400, 401, 403, 422)
    reset = _public_post(
        other,
        "/api/v1/auth/password/reset",
        {"token": token, "new_password": NEW_PASSWORD, "new_password_confirmation": NEW_PASSWORD},
    )
    assert reset.status_code == 200, reset.json()
    replay = _public_post(
        other,
        "/api/v1/auth/password/reset",
        {"token": token, "new_password": NEW_PASSWORD, "new_password_confirmation": NEW_PASSWORD},
    )
    assert replay.status_code in (400, 401, 403, 422)
    assert _active_sessions(sessions, uid) == 0
    assert client.get("/api/v1/auth/me").status_code == 401
    assert _password_login(other, "username", "closure.recover").status_code == 401
    assert _password_login(other, "email", "recover@synthetic.example", NEW_PASSWORD).status_code == 200

    # Unknown identifiers get the same generic answer and capture nothing.
    unknown = _public_post(other, "/api/v1/auth/password/forgot", {"identifier": "ghost@synthetic.example"})
    assert unknown.status_code == 202 and unknown.json() == requested.json()
    assert _outbox(other).latest(recipient="ghost@synthetic.example") is None


def test_missing_provider_stays_fail_closed(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = _account(sessions, "closure.noprov")
    _verify_email(sessions, uid, "noprov@synthetic.example")
    client = _client(sessions, monkeypatch, capture=False)
    response = _public_post(client, "/api/v1/auth/login/email/otp", {"email": "noprov@synthetic.example"})
    assert response.status_code == 503
    forgot = _public_post(client, "/api/v1/auth/password/forgot", {"identifier": "noprov@synthetic.example"})
    assert forgot.status_code == 503


# -------------------------------------------------------- OWNER-ACTIVATION-001


def _bootstrapped_owner(sessions: Sessions) -> int:
    """The conftest owner, given a deliverable-format synthetic login email (unverified)."""
    owner = sessions.kw["info"]["platform_owner"]
    sup.sql(
        sessions,
        "UPDATE user_account SET login_email = 'owner@synthetic.example', email_verified_at = NULL WHERE id = :i",
        i=owner,
    )
    return owner


def _activate(sessions: Sessions, user_id: int, username: str = "platform.owner", password: str = PASSWORD):
    with _migrator(sessions)() as s:
        return platform_admin.activate_owner_credentials(
            s, user_id=user_id, username=username, password=password
        )


def test_owner_activation_journey_requires_email_verification(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = _bootstrapped_owner(sessions)
    client = _client(sessions, monkeypatch)
    # Before activation the owner cannot sign in at all.
    assert _password_login(client, "username", "platform.owner").status_code == 401

    _activate(sessions, owner)
    with sessions() as s:
        account = s.get(UserAccount, owner)
        assert account.username == "platform.owner"
        assert account.email_verified_at is None  # never auto-verified
        assert s.scalar(select(PasswordCredential.algorithm).where(PasswordCredential.user_id == owner)) == "argon2id"

    assert _password_login(client, "username", "platform.owner").status_code == 200
    me = client.get("/api/v1/auth/me").json()
    assert me["is_platform_operator"] is True
    assert me["platform_activation_pending"] is True
    assert me["platform_roles"] == []
    assert me["memberships"] == []
    pending = _session_post(
        client, "/api/v1/organizations", {"legal_name": "Pending Trust", "display_name": "Pending", "timezone": "Asia/Kolkata"}
    )
    assert pending.status_code == 403 and pending.json()["code"] == "PLATFORM_ACTIVATION_PENDING"
    # Email/password does not work until the email is verified.
    assert _password_login(client, "email", "owner@synthetic.example").status_code == 401
    assert _password_login(client, "username", "platform.owner").status_code == 200

    link = _session_post(client, "/api/v1/auth/contacts/email/link", {"email": "owner@synthetic.example"})
    assert link.status_code in (200, 202), link.json()
    code = _outbox(client).latest(recipient="owner@synthetic.example").secret
    verified = _session_post(
        client, "/api/v1/auth/contacts/email/verify", {"email": "owner@synthetic.example", "otp_code": code}
    )
    assert verified.status_code == 200, verified.json()

    me = client.get("/api/v1/auth/me").json()
    assert me["platform_activation_pending"] is False
    assert me["platform_roles"] == ["PLATFORM_OWNER"]
    created = _session_post(
        client,
        "/api/v1/organizations",
        {"legal_name": "Activated Synthetic Trust", "display_name": "Activated", "timezone": "Asia/Kolkata"},
    )
    assert created.status_code == 201, created.json()
    # Platform Owner gains no tenant data access implicitly.
    org_id = created.json()["id"]
    assert client.get(f"/api/v1/organizations/{org_id}/schools").status_code == 403

    assert _password_login(client, "email", "OWNER@synthetic.example").status_code == 200


def test_owner_activation_refusals_leave_nothing_behind(sessions: Sessions) -> None:
    owner = _bootstrapped_owner(sessions)
    with pytest.raises(InvalidInput):
        _activate(sessions, owner, password="short")
    with pytest.raises(InvalidInput):
        _activate(sessions, owner, password="platform.owner and more text")  # contains username
    with pytest.raises(InvalidInput):
        _activate(sessions, owner, username="admin")  # reserved
    with sessions() as s:
        assert s.scalar(select(PasswordCredential.id).where(PasswordCredential.user_id == owner)) is None
        assert s.get(UserAccount, owner).username is None

    taken = _account(sessions, "taken.name")
    assert taken
    with pytest.raises(Conflict):
        _activate(sessions, owner, username="taken.name")

    # Ordinary accounts and non-owner operators cannot be activated (no privilege elevation).
    ordinary = _account(sessions, "closure.ordinary")
    with pytest.raises(NotFound):
        _activate(sessions, ordinary, username="closure.other")
    support = sup.run(
        _migrator(sessions), platform_admin.add_operator, login_email=f"sup-{uuid4().hex[:6]}@platform.test", role_code=SUPPORT
    )
    with pytest.raises(Conflict):
        _activate(sessions, support.user_id, username="support.person")

    _activate(sessions, owner)
    with pytest.raises(Conflict):  # one-time only
        _activate(sessions, owner, password=NEW_PASSWORD)
    with pytest.raises(Conflict):  # bootstrap is one-time too
        with _migrator(sessions)() as s:
            platform_admin.bootstrap(s, login_email="second@platform.test")
    with sessions() as s:
        assert s.scalar(select(UserAccount.id).where(UserAccount.login_email == "second@platform.test")) is None


def _verified_active_owner(sessions: Sessions) -> int:
    owner = _bootstrapped_owner(sessions)
    _activate(sessions, owner)
    _verify_email(sessions, owner, "owner@synthetic.example")
    return owner


def test_operator_deactivation_and_role_revocation_revoke_sessions(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = _verified_active_owner(sessions)
    second = sup.run(
        _migrator(sessions), platform_admin.add_operator, login_email="second.owner@synthetic.example", role_code="PLATFORM_OWNER"
    )
    with _migrator(sessions)() as s:
        platform_admin.activate_owner_credentials(s, user_id=second.user_id, username="second.owner", password=PASSWORD)
    _verify_email(sessions, second.user_id, "second.owner@synthetic.example")

    client = _client(sessions, monkeypatch, capture=False)
    assert _password_login(client, "username", "second.owner").status_code == 200
    assert client.get("/api/v1/auth/me").json()["platform_roles"] == ["PLATFORM_OWNER"]
    with _migrator(sessions)() as s:
        platform_admin.revoke_operator_role(s, user_id=second.user_id, role_code="PLATFORM_OWNER")
    assert _active_sessions(sessions, second.user_id) == 0
    assert client.get("/api/v1/auth/me").status_code == 401

    with _migrator(sessions)() as s:
        platform_admin.grant_operator_role(s, user_id=second.user_id, role_code="PLATFORM_OWNER")
    assert _password_login(client, "username", "second.owner").status_code == 200
    with _migrator(sessions)() as s:
        platform_admin.set_operator_status(s, user_id=second.user_id, status="INACTIVE")
    assert _active_sessions(sessions, second.user_id) == 0
    assert client.get("/api/v1/auth/me").status_code == 401
    # The deactivated operator may sign in but holds no platform authority.
    if _password_login(client, "username", "second.owner").status_code == 200:
        assert client.get("/api/v1/auth/me").json()["platform_roles"] == []
        assert _session_post(
            client, "/api/v1/organizations", {"legal_name": "X Trust", "display_name": "X", "timezone": "Asia/Kolkata"}
        ).status_code == 403

    # Last-active-owner protection, repeated: refusals revoke nothing.
    owner_client = _client(sessions, monkeypatch, capture=False)
    assert _password_login(owner_client, "username", "platform.owner").status_code == 200
    for _ in range(2):
        with pytest.raises(LastAdministrator):
            with _migrator(sessions)() as s:
                platform_admin.set_operator_status(s, user_id=owner, status="INACTIVE")
        with pytest.raises(LastAdministrator):
            with _migrator(sessions)() as s:
                platform_admin.revoke_operator_role(s, user_id=owner, role_code="PLATFORM_OWNER")
    assert _active_sessions(sessions, owner) == 1
    assert owner_client.get("/api/v1/auth/me").json()["platform_roles"] == ["PLATFORM_OWNER"]


def test_ordinary_user_cannot_use_platform_actions(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    _verified_active_owner(sessions)
    uid = _account(sessions, "closure.plain")
    _verify_email(sessions, uid, "plain@synthetic.example")
    client = _client(sessions, monkeypatch, capture=False)
    assert _password_login(client, "username", "closure.plain").status_code == 200
    me = client.get("/api/v1/auth/me").json()
    assert me["is_platform_operator"] is False and me["platform_roles"] == []
    for path, body in (
        ("/api/v1/organizations", {"legal_name": "Rogue Trust", "display_name": "Rogue", "timezone": "Asia/Kolkata"}),
        ("/api/v1/organizations/standalone-school", {"legal_name": "Rogue School", "display_name": "Rogue", "timezone": "Asia/Kolkata", "school_code": "RG1"}),
    ):
        token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
        response = client.post(path, json=body, headers={"X-CSRF-Token": token, "Idempotency-Key": uuid4().hex})
        assert response.status_code == 403, (path, response.json())


# ------------------------------------- FOUNDATION-CLOSURE-002 acceptance: IdP operators


def _idp_operator(sessions: Sessions, subject: str, email: str) -> int:
    """An operator with only an external identity binding: no password, no verified mobile."""
    from app.authn import service as authn_service

    operator = sup.run(_migrator(sessions), platform_admin.add_operator, login_email=email, role_code="PLATFORM_OWNER")
    with sessions.kw["info"]["authority"]() as s:
        authn_service.bind_external_identity(
            s, user_id=operator.user_id, issuer="https://idp.example.test", subject=subject
        )
        s.commit()
    with sessions() as s:
        assert s.scalar(select(PasswordCredential.id).where(PasswordCredential.user_id == operator.user_id)) is None
    return operator.user_id


def _idp_client(sessions: Sessions, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    from tests.authn_support import FakeIdentityAdapter

    client = _client(sessions, monkeypatch, capture=False)
    client.app.state.identity_provider = FakeIdentityAdapter()
    return client


def _create_trust(client: TestClient):
    return _session_post(
        client, "/api/v1/organizations", {"legal_name": "IdP Trust", "display_name": "IdP", "timezone": "Asia/Kolkata"}
    )


def test_idp_only_operator_needs_platform_verified_email_even_with_verified_idp_claim(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The provider's email_verified claim is never enough: no approved IdP contract exists."""
    uid = _idp_operator(sessions, "op-claim", "idp.owner@synthetic.example")
    client = _idp_client(sessions, monkeypatch)
    signed_in = client.post(
        "/api/v1/auth/callback",
        json={"credential": "sub:op-claim|email:idp.owner@synthetic.example|verified:1"},
    )
    assert signed_in.status_code == 200

    me = client.get("/api/v1/auth/me").json()
    assert me["is_platform_operator"] is True
    assert me["platform_activation_pending"] is True and me["platform_roles"] == []
    refused = _create_trust(client)
    assert refused.status_code == 403 and refused.json()["code"] == "PLATFORM_ACTIVATION_PENDING"
    with sessions() as s:  # the claim was not written to the account
        account = s.get(UserAccount, uid)
        assert account.email_verified_at is None and account.verified_email is None


def test_idp_only_operator_unverified_claim_or_no_email_claim_is_refused(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    _idp_operator(sessions, "op-plain", "idp.plain@synthetic.example")
    for credential in (
        "sub:op-plain|email:idp.plain@synthetic.example|verified:0",
        "sub:op-plain",
    ):
        client = _idp_client(sessions, monkeypatch)
        assert client.post("/api/v1/auth/callback", json={"credential": credential}).status_code == 200
        assert client.get("/api/v1/auth/me").json()["platform_roles"] == []
        assert _create_trust(client).json()["code"] == "PLATFORM_ACTIVATION_PENDING"


def test_idp_only_operator_gains_authority_after_platform_email_verification(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = _idp_operator(sessions, "op-verified", "idp.verified@synthetic.example")
    _verify_email(sessions, uid, "idp.verified@synthetic.example")
    client = _idp_client(sessions, monkeypatch)
    assert client.post("/api/v1/auth/callback", json={"credential": "sub:op-verified"}).status_code == 200
    me = client.get("/api/v1/auth/me").json()
    assert me["platform_activation_pending"] is False and me["platform_roles"] == ["PLATFORM_OWNER"]
    assert _create_trust(client).status_code == 201


def test_gate_fails_closed_for_every_operator_without_a_verified_email(sessions: Sessions) -> None:
    """Service layer: no sign-in method, a password, a verified mobile, or an IdP binding
    makes no difference; only a platform-verified email lifts the gate."""
    from app.authz.context import PlatformContext
    from app.errors import AccessDenied
    from app.platform.service import operator_identity_pending, require_platform_owner

    bare = sup.run(_migrator(sessions), platform_admin.add_operator, login_email="bare@synthetic.example", role_code="PLATFORM_OWNER").user_id
    mobile = sup.run(_migrator(sessions), platform_admin.add_operator, login_email="mob@synthetic.example", role_code="PLATFORM_OWNER").user_id
    _verify_mobile(sessions, mobile, "+919876500199")
    idp = _idp_operator(sessions, "op-svc", "svc@synthetic.example")

    for uid in (bare, mobile, idp):
        with sessions() as s:
            assert operator_identity_pending(s, uid) is True
            with pytest.raises(AccessDenied) as refused:
                require_platform_owner(s, PlatformContext(actor_user_id=uid))
            assert refused.value.reason == "PLATFORM_ACTIVATION_PENDING"
    with sessions() as s:
        assert operator_identity_pending(s, 0) is True  # unknown account: pending, not authority

    _verify_email(sessions, idp, "svc@synthetic.example")
    with sessions() as s:
        assert operator_identity_pending(s, idp) is False
        require_platform_owner(s, PlatformContext(actor_user_id=idp))
