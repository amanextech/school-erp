"""AUTH-BATCH-001: AUTH-022 to AUTH-025 against a disposable database.

Accounts are synthetic and arranged directly; every behaviour under test goes through the
HTTP API or the service that the API calls.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.audit.denials import RateLimiter
from app.audit.models import PlatformAuditEvent, PlatformSecurityEvent
from app.authn import accounts, account_security
from app.authn.contracts import SecurityNoticeResult
from app.authn.models import AuthSession, EmailOtpChallenge, PasswordCredential
from app.authn.passwords import hash_password
from app.authz.models import OrganizationMembership, UserAccount, WorkspaceContext
from app.db.columns import UTC_NOW
from app.db.session import get_authority_session, get_session
from app.errors import AccessDenied, ServiceError
from app.main import create_app
from tests import org_support as sup
from tests.authn_support import FakeEmailDeliveryAdapter, FakeSmsDeliveryAdapter
from app.platform.models import EmergencySuspension
from tests.org_support import Sessions
from tests.test_security_foundation_001 import _client_as

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

PASSWORD = "Synthetic-Passphrase-41!"
NEW_PASSWORD = "Quiet-Harbour-Lantern-77!"


class NoticeEmail(FakeEmailDeliveryAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.notices: list[tuple[str, str]] = []

    def send_security_notice(self, *, destination: str, notice: str) -> SecurityNoticeResult:
        self.notices.append((destination, notice))
        return SecurityNoticeResult(status="SENT")


class NoticeSms(FakeSmsDeliveryAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.notices: list[tuple[str, str]] = []

    def send_security_notice(self, *, destination: str, notice: str) -> SecurityNoticeResult:
        self.notices.append((destination, notice))
        return SecurityNoticeResult(status="SENT")


class Stack:
    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions
        self.authority = sessions.kw["info"]["authority"]
        self.app = create_app()
        for dependency, factory in (
            (get_session, sessions),
            (get_authority_session, self.authority),
        ):
            self.app.dependency_overrides[dependency] = _provider(factory)
        self.email = NoticeEmail()
        self.sms = NoticeSms()
        self.app.state.email_delivery_adapter = self.email
        self.app.state.sms_delivery_adapter = self.sms
        for name in [n for n in vars(self.app.state)["_state"] if n.endswith("_limiter")]:
            setattr(self.app.state, name, RateLimiter(window=300, per_key=60, per_actor=200, total=2000))

    def client(self) -> TestClient:
        return TestClient(self.app, base_url="https://testserver")

    def account(
        self,
        *,
        username: str | None = "synthetic.user",
        email: str | None = "old@synthetic.example.com",
        mobile: str | None = "+919876500001",
        password: bool = True,
    ) -> int:
        with self.authority() as s, s.begin():
            now = s.scalar(select(UTC_NOW))
            user = UserAccount(
                first_name="Synthetic",
                last_name="Person",
                username=username,
                login_email=email,
                email_verified_at=now if email else None,
                mobile_number=mobile,
                mobile_verified_at=now if mobile else None,
                account_status="ACTIVE",
            )
            s.add(user)
            s.flush()
            if password:
                s.add(
                    PasswordCredential(
                        user_id=user.id,
                        password_hash=hash_password(PASSWORD),
                        algorithm="argon2id",
                        password_updated_at=now,
                    )
                )
            return user.id

    def age(self, migrator_engine, session_id: int, *, evidence_minutes=0, idle_minutes=0) -> None:
        from sqlalchemy import text

        with migrator_engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE auth_session SET"
                    " issued_at = issued_at - INTERVAL :e MINUTE,"
                    " last_reauthenticated_at = last_reauthenticated_at - INTERVAL :e MINUTE,"
                    " last_activity_at = last_activity_at - INTERVAL :i MINUTE"
                    " WHERE id = :id"
                ),
                {"e": evidence_minutes, "i": idle_minutes, "id": session_id},
            )


def _provider(factory):
    def provide():
        with factory() as s:
            yield s

    return provide


def pre(client: TestClient, url: str, body: dict):
    token = client.get("/api/v1/auth/login/csrf").json()["csrf_token"]
    return client.post(f"/api/v1/auth{url}", json=body, headers={"X-CSRF-Token": token})


def act(client: TestClient, url: str, body: dict | None = None):
    token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    return client.post(f"/api/v1/auth{url}", json=body, headers={"X-CSRF-Token": token})


def login(client: TestClient, identifier="synthetic.user", password=PASSWORD, kind="username"):
    return pre(
        client,
        "/login/password",
        {"identifier_type": kind, "identifier": identifier, "password": password},
    )


def signed_in(stack: Stack) -> tuple[TestClient, int]:
    client = stack.client()
    response = login(client)
    assert response.status_code == 200, response.text
    return client, response.json()["id"]


def recovery_token(stack: Stack, identifier: str, **extra) -> str:
    response = pre(stack.client(), "/password/forgot", {"identifier": identifier, **extra})
    assert response.status_code == 202, response.text
    outbox = stack.sms if extra.get("channel") == "SMS" else stack.email
    return str(outbox.recovery_sent[-1]["reset_token"])


def reset_status(stack: Stack, token: str) -> int:
    return pre(
        stack.client(),
        "/password/reset",
        {"token": token, "new_password": NEW_PASSWORD, "new_password_confirmation": NEW_PASSWORD},
    ).status_code


# --- AUTH-022 ----------------------------------------------------------------------


def test_replacing_a_contact_retires_the_old_one_everywhere(sessions: Sessions) -> None:
    stack = Stack(sessions)
    uid = stack.account()
    me, my_sid = signed_in(stack)
    other, _ = signed_in(stack)
    for kind, identifier in (("email", "old@synthetic.example.com"), ("mobile", "9876500001")):
        assert login(stack.client(), identifier, kind=kind).status_code == 200
    token = recovery_token(stack, "old@synthetic.example.com")
    pre(stack.client(), "/login/email/otp", {"email": "old@synthetic.example.com"})
    old_code = str(stack.email.sent[-1]["otp_code"])

    body = {"email": "new@synthetic.example.com"}
    assert act(me, "/contacts/email/link", body).status_code == 409  # replacing is explicit
    assert act(me, "/contacts/email/link", body | {"replace": True}).status_code == 202
    code = str(stack.email.sent[-1]["otp_code"])
    # Not trusted before verification.
    assert login(stack.client(), "new@synthetic.example.com", kind="email").status_code == 401
    done = act(me, "/contacts/email/verify", body | {"otp_code": code, "replace": True})
    assert done.status_code == 200, done.text

    assert other.get("/api/v1/auth/me").status_code == 401
    assert me.get("/api/v1/auth/me").status_code == 200
    assert login(stack.client(), "old@synthetic.example.com", kind="email").status_code == 401
    assert login(stack.client(), "new@synthetic.example.com", kind="email").status_code == 200
    stale = pre(
        stack.client(),
        "/login/email/verify",
        {"email": "old@synthetic.example.com", "otp_code": old_code},
    )
    assert stale.status_code == 401
    before = len(stack.email.sent)
    pre(stack.client(), "/login/email/otp", {"email": "old@synthetic.example.com"})
    assert len(stack.email.sent) == before
    assert reset_status(stack, token) == 401

    assert sorted(stack.email.notices) == [
        ("new@synthetic.example.com", "EMAIL_CHANGED"),
        ("old@synthetic.example.com", "EMAIL_CHANGED"),
    ]
    assert stack.sms.notices == [("+919876500001", "EMAIL_CHANGED")]
    with stack.authority() as s:
        events = set(
            s.scalars(
                select(PlatformAuditEvent.action_code).where(
                    PlatformAuditEvent.action_code.like("%security_notification%")
                    | PlatformAuditEvent.action_code.like("%email_replaced%")
                )
            )
        )
        assert {
            "user_account.email_replaced",
            "security_notification.generated",
            "security_notification.sent",
        } <= events
        assert s.get(UserAccount, uid).login_email == "new@synthetic.example.com"


def test_removal_needs_another_way_in_and_retires_the_contact(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account(username=None, email=None, password=False)
    client = stack.client()
    pre(client, "/login/mobile/otp", {"mobile_number": "9876500001"})
    assert pre(
        client,
        "/login/mobile/verify",
        {"mobile_number": "9876500001", "otp_code": str(stack.sms.sent[-1]["otp_code"])},
    ).status_code == 200
    only = act(client, "/contacts/mobile/remove")
    assert (only.status_code, only.json()["code"]) == (409, "CONTACT_REMOVAL_WOULD_LOCK_OUT")

    assert act(client, "/contacts/email/link", {"email": "second@synthetic.example.com"}).status_code == 202
    assert act(
        client,
        "/contacts/email/verify",
        {"email": "second@synthetic.example.com", "otp_code": str(stack.email.sent[-1]["otp_code"])},
    ).status_code == 200
    # An email now exists, so the SMS sign-in no longer counts as recent proof.
    held = act(client, "/contacts/mobile/remove")
    assert (held.status_code, held.json()["code"]) == (403, "REAUTHENTICATION_REQUIRED")
    assert act(client, "/reauthenticate/otp", {"channel": "EMAIL"}).status_code == 202
    proof = {"otp_channel": "EMAIL", "otp_code": str(stack.email.sent[-1]["otp_code"])}
    assert act(client, "/reauthenticate", proof).status_code == 200
    removed = act(client, "/contacts/mobile/remove")
    assert removed.status_code == 200, removed.text
    assert removed.json()["has_verified_mobile"] is False
    sent = len(stack.sms.sent)
    pre(stack.client(), "/login/mobile/otp", {"mobile_number": "9876500001"})
    assert len(stack.sms.sent) == sent
    assert ("+919876500001", "MOBILE_REMOVED") in stack.sms.notices


def test_queued_delivery_for_a_retired_contact_is_never_sent(
    sessions: Sessions, monkeypatch
) -> None:
    # SMS recovery is withheld until number continuity can be shown; stand in for that here.
    monkeypatch.setattr(accounts, "_mobile_continuity_proven", lambda *_: True)
    stack = Stack(sessions)
    stack.account(email=None)  # with a verified email, recovery would not use SMS
    with stack.authority() as s:
        _, pending_code = accounts.issue_mobile_login_otp(s, mobile_number="9876500001")
    with stack.authority() as s:
        _, pending_link = accounts.request_password_recovery(
            s, identifier="9876500001", email_adapter=stack.email, sms_adapter=stack.sms, channel="SMS"
        )
    assert pending_code is not None and pending_link is not None
    client, _ = signed_in(stack)
    assert act(client, "/contacts/mobile/remove").status_code == 200

    with stack.authority() as s:
        assert not accounts.dispatch_login_otp_delivery(s, pending=pending_code, sms_adapter=stack.sms)
    with stack.authority() as s:
        assert not accounts.dispatch_password_recovery_delivery(
            s, pending=pending_link, sms_adapter=stack.sms
        )
    assert stack.sms.sent == [] and stack.sms.recovery_sent == []
    with stack.authority() as s, pytest.raises(AccessDenied):
        accounts.authenticate_mobile_otp(s, mobile_number="9876500001", otp_code=pending_code.otp_code)


def _race(stack: Stack, calls) -> list[str]:
    barrier = Barrier(len(calls))

    def run(call):
        with stack.authority() as s:
            barrier.wait(timeout=10)
            try:
                call(s)
                return "OK"
            except ServiceError as error:
                return error.reason

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


def test_concurrent_verification_of_one_contact_succeeds_exactly_once(sessions: Sessions) -> None:
    stack = Stack(sessions)
    ids = [
        stack.account(username=f"racer.{n}", email=None, mobile=f"+9198765000{n}0") for n in (1, 2)
    ]
    calls = []
    for n, uid in zip((1, 2), ids):
        client = stack.client()
        assert login(client, f"racer.{n}").status_code == 200
        assert act(client, "/contacts/email/link", {"email": "shared@synthetic.example.com"}).status_code == 202
        code = str(stack.email.sent[-1]["otp_code"])
        with stack.authority() as s:
            auth_session = s.scalar(select(AuthSession).where(AuthSession.user_id == uid))
        calls.append(
            lambda s, a=auth_session, c=code: accounts.verify_contact_link(
                s, auth_session=a, channel="EMAIL", target="shared@synthetic.example.com", otp_code=c
            )
        )
    results = _race(stack, calls)
    assert results.count("OK") == 1, results
    with stack.authority() as s:
        owners = s.scalar(
            select(func.count(UserAccount.id)).where(
                UserAccount.verified_email == "shared@synthetic.example.com"
            )
        )
    assert owners == 1


def test_one_code_cannot_be_consumed_twice_concurrently(sessions: Sessions) -> None:
    stack = Stack(sessions)
    uid = stack.account()
    client, sid = signed_in(stack)
    assert act(client, "/reauthenticate/otp", {"channel": "EMAIL"}).status_code == 202
    code = str(stack.email.sent[-1]["otp_code"])
    with stack.authority() as s:
        auth_session = s.get(AuthSession, sid)

    def consume(s):
        accounts.reauthenticate_session(
            s, auth_session=auth_session, otp_channel="EMAIL", otp_code=code
        )

    results = _race(stack, [consume, consume])
    assert results.count("OK") == 1, (uid, results)


# --- AUTH-023 ----------------------------------------------------------------------


def test_stale_proof_blocks_sensitive_operations_without_partial_change(
    sessions: Sessions, migrator_engine
) -> None:
    stack = Stack(sessions)
    uid = stack.account()
    client, sid = signed_in(stack)
    _, other_sid = signed_in(stack)
    assert act(client, "/contacts/email/link", {"email": "n@synthetic.example.com", "replace": True}).status_code == 202
    code = str(stack.email.sent[-1]["otp_code"])
    stack.age(migrator_engine, sid, evidence_minutes=16)

    attempts = (
        ("/contacts/email/link", {"email": "x@synthetic.example.com", "replace": True}),
        ("/contacts/email/verify", {"email": "n@synthetic.example.com", "otp_code": code, "replace": True}),
        ("/contacts/mobile/remove", None),
        (f"/sessions/{other_sid}/revoke", None),
    )
    for url, body in attempts:
        refused = act(client, url, body)
        assert (refused.status_code, refused.json()["code"]) == (403, "REAUTHENTICATION_REQUIRED"), url
    with stack.authority() as s:
        account = s.get(UserAccount, uid)
        assert (account.login_email, account.mobile_number) == ("old@synthetic.example.com", "+919876500001")
        assert s.get(AuthSession, other_sid).status == "ACTIVE"

    assert act(client, "/reauthenticate", {"password": PASSWORD}).status_code == 200
    assert act(client, f"/sessions/{other_sid}/revoke").status_code == 200


def test_each_code_works_only_for_its_purpose_and_session(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account()
    client, sid = signed_in(stack)
    second, _ = signed_in(stack)

    def reauth(who, code):
        return act(who, "/reauthenticate", {"otp_channel": "EMAIL", "otp_code": code})

    pre(stack.client(), "/login/email/otp", {"email": "old@synthetic.example.com"})
    login_code = str(stack.email.sent[-1]["otp_code"])
    assert reauth(client, login_code).json()["code"] == "INVALID_OTP"

    assert act(client, "/password/change/otp", {"channel": "EMAIL"}).status_code == 202
    change_code = str(stack.email.sent[-1]["otp_code"])
    assert stack.email.sent[-1]["purpose"] == "PASSWORD_CHANGE"
    assert reauth(client, change_code).json()["code"] == "INVALID_OTP"

    assert act(client, "/reauthenticate/otp", {"channel": "EMAIL"}).status_code == 202
    reauth_code = str(stack.email.sent[-1]["otp_code"])
    assert stack.email.sent[-1]["purpose"] == "REAUTH"
    assert reauth(second, reauth_code).json()["code"] == "INVALID_OTP"
    crossed = pre(
        stack.client(),
        "/login/email/verify",
        {"email": "old@synthetic.example.com", "otp_code": reauth_code},
    )
    assert crossed.status_code == 401
    assert act(
        client,
        "/password/change",
        {
            "otp_channel": "EMAIL",
            "otp_code": reauth_code,
            "new_password": NEW_PASSWORD,
            "new_password_confirmation": NEW_PASSWORD,
        },
    ).json()["code"] == "INVALID_OTP"
    assert reauth(client, reauth_code).status_code == 200
    with stack.authority() as s:
        bound = s.scalars(
            select(EmailOtpChallenge.session_id).where(EmailOtpChallenge.purpose == "REAUTH")
        ).all()
    assert bound == [sid]


def test_password_change_by_code_is_atomic_and_revokes_the_rest(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account()
    client, _ = signed_in(stack)
    other, _ = signed_in(stack)
    token = recovery_token(stack, "old@synthetic.example.com")
    assert act(client, "/password/change/otp", {"channel": "EMAIL"}).status_code == 202
    code = str(stack.email.sent[-1]["otp_code"])

    def change(new: str):
        return act(
            client,
            "/password/change",
            {
                "otp_channel": "EMAIL",
                "otp_code": code,
                "new_password": new,
                "new_password_confirmation": new,
            },
        )

    assert change("short").status_code == 422  # policy refusal keeps the code unspent
    assert other.get("/api/v1/auth/me").status_code == 200
    changed = change(NEW_PASSWORD)
    assert changed.status_code == 200, changed.text
    assert other.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 200
    assert login(stack.client()).status_code == 401
    assert login(stack.client(), password=NEW_PASSWORD).status_code == 200
    assert reset_status(stack, token) == 401
    assert ("old@synthetic.example.com", "PASSWORD_CHANGED") in stack.email.notices
    assert change(PASSWORD).json()["code"] == "INVALID_OTP"  # single use


# --- AUTH-024 ----------------------------------------------------------------------


def test_cookie_attributes_fixation_and_logout(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account()
    client = stack.client()
    client.cookies.set("school_erp_session", "attacker-chosen-value")
    first = login(client)
    header = next(
        h for h in first.headers.get_list("set-cookie") if h.startswith("school_erp_session=")
    )
    token = header.split(";")[0].split("=", 1)[1]
    lowered = header.lower()
    for part in ("httponly", "secure", "samesite=lax", "path=/"):
        assert part in lowered
    assert "domain=" not in lowered
    assert token != "attacker-chosen-value" and token not in first.text
    assert first.headers["cache-control"] == "no-store"

    client.cookies.clear()
    client.cookies.set("school_erp_session", token)
    second = login(client)
    assert second.json()["id"] != first.json()["id"]
    replayed = stack.client()
    replayed.cookies.set("school_erp_session", token)
    assert replayed.get("/api/v1/auth/me").status_code == 401  # prior session ended

    client.cookies.clear()
    current = login(client)
    live = client.cookies.get("school_erp_session")
    assert current.status_code == 200
    assert act(client, "/logout").status_code == 200
    replayed.cookies.clear()
    replayed.cookies.set("school_erp_session", live)
    refused = replayed.get("/api/v1/auth/me")
    assert refused.status_code == 401
    assert "no-store" in refused.headers["cache-control"]


@pytest.mark.parametrize("operation", ["logout", "revoke_other", "password_change"])
def test_first_request_after_idle_minutes_can_end_sessions(
    sessions: Sessions, migrator_engine, operation
) -> None:
    stack = Stack(sessions)
    stack.account()
    client, sid = signed_in(stack)
    other, other_sid = signed_in(stack)
    token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    stack.age(migrator_engine, sid, idle_minutes=2)
    url, body = {
        "logout": ("/logout", None),
        "revoke_other": (f"/sessions/{other_sid}/revoke", None),
        "password_change": (
            "/password/change",
            {
                "current_password": PASSWORD,
                "new_password": NEW_PASSWORD,
                "new_password_confirmation": NEW_PASSWORD,
            },
        ),
    }[operation]
    response = client.post(f"/api/v1/auth{url}", json=body, headers={"X-CSRF-Token": token})
    assert response.status_code == 200, response.text
    if operation != "logout":
        assert other.get("/api/v1/auth/me").status_code == 401


def test_ending_sessions_also_ends_workspace_tokens(sessions: Sessions) -> None:
    stack = Stack(sessions)
    tenant = sup.make_tenant(sessions, "AW")
    stack.account()
    with stack.authority() as s, s.begin():
        uid = tenant.admin.user_id
        user = s.get(UserAccount, uid)
        now = s.scalar(select(UTC_NOW))
        user.username = "tenant.admin"
        s.add(
            PasswordCredential(
                user_id=uid,
                password_hash=hash_password(PASSWORD),
                algorithm="argon2id",
                password_updated_at=now,
            )
        )
    client = stack.client()
    assert login(client, "tenant.admin").status_code == 200
    chosen = act(client, "/workspaces/select", {"organization_id": tenant.organization.id, "scope_type": "TENANT"})
    assert chosen.status_code in (200, 201), chosen.text
    with stack.authority() as s, s.begin():
        now = s.scalar(select(UTC_NOW))
        assert account_security.end_sessions(s, user_id=uid, reason="CONTACT_CHANGED", now=now) == 1
    with stack.authority() as s:
        states = s.scalars(select(WorkspaceContext.status).where(WorkspaceContext.user_id == uid)).all()
    assert states and "ACTIVE" not in states


def _member(stack: Stack, sessions: Sessions):
    tenant = sup.make_tenant(sessions, "SU")
    uid = stack.account()
    with stack.authority() as s, s.begin():
        s.add(
            OrganizationMembership(
                organization_id=tenant.organization.id,
                user_id=uid,
                membership_status="ACTIVE",
                joined_at=s.scalar(select(UTC_NOW)),
            )
        )
    return tenant, uid


def test_release_restores_sign_in_but_no_earlier_credential(sessions: Sessions, migrator_engine) -> None:
    stack = Stack(sessions)
    tenant, uid = _member(stack, sessions)
    guard, reviewer = sup.security_operator(sessions), sup.security_operator(sessions)
    with stack.authority() as s:
        membership = s.scalar(select(OrganizationMembership).where(OrganizationMembership.user_id == uid))
    role = sup.make_role(sessions, tenant, "auditor", ["audit.view"])
    sup.give(sessions, tenant.context, sup.Person(membership, None), role)
    client, sid = signed_in(stack)
    selected = act(
        client, "/workspaces/select", {"scope_type": "TENANT", "organization_id": tenant.organization.id}
    )
    assert selected.status_code == 200, selected.text
    token = recovery_token(stack, "old@synthetic.example.com")

    suspension = sup.suspend_account(sessions, guard, tenant.organization.id, uid)
    assert client.get("/api/v1/auth/me").status_code == 401
    assert login(stack.client()).status_code == 401
    # A session left open, as one suspended before this rule was: release ends it too.
    from sqlalchemy import text

    with migrator_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE auth_session SET status='ACTIVE', revoked_at=NULL, revocation_reason=NULL"
                " WHERE id = :id"
            ),
            {"id": sid},
        )
    sup.review(sessions, reviewer, suspension, "RELEASE")

    assert client.get("/api/v1/auth/me").status_code == 401
    assert reset_status(stack, token) == 401
    with stack.authority() as s:
        assert not s.scalar(
            select(func.count())
            .select_from(WorkspaceContext)
            .where(WorkspaceContext.user_id == uid, WorkspaceContext.status == "ACTIVE")
        )
    assert login(stack.client()).status_code == 200


def test_lifting_and_recovery_need_fresh_proof_but_suspending_does_not(
    sessions: Sessions, migrator_engine
) -> None:
    stack = Stack(sessions)
    tenant, uid = _member(stack, sessions)
    guard, reviewer = sup.security_operator(sessions), sup.security_operator(sessions)
    first = _client_as(sessions, guard.actor_user_id)
    second = _client_as(sessions, reviewer.actor_user_id)
    _age_all(migrator_engine, guard.actor_user_id, reviewer.actor_user_id)

    made = act_platform(
        first,
        "/emergency-suspensions",
        {
            "organization_id": tenant.organization.id,
            "user_id": uid,
            "incident_reference": "INC-R1",
            "reason": "Synthetic: credentials reported stolen",
        },
    )
    assert made.status_code == 201, made.text
    reviews = f"/emergency-suspensions/{made.json()['id']}/reviews"
    lift = {"outcome": "RELEASE", "reason": "Synthetic: verified"}
    for url, body in (
        (reviews, lift),
        (
            "/recovery-cases",
            {
                "organization_id": tenant.organization.id,
                "suspension_id": made.json()["id"],
                "case_reference": "REC-R1",
                "justification": "Synthetic",
                "outcome": "RESTORE_ADMINISTRATOR",
            },
        ),
        ("/recovery-cases/1/decisions", {"decision": "APPROVED", "reason": "Synthetic"}),
        (
            "/recovery-cases/1/execute",
            {"identity_evidence_reference": "EV-1", "reason": "Synthetic"},
        ),
    ):
        refused = act_platform(second, url, body)
        assert (refused.status_code, refused.json()["code"]) == (403, "REAUTHENTICATION_REQUIRED"), url
    with stack.authority() as s:
        assert s.scalar(select(EmergencySuspension.status)) == "ACTIVE"
        assert s.scalar(
            select(func.count())
            .select_from(PlatformSecurityEvent)
            .where(PlatformSecurityEvent.action_code == "auth.step_up")
        )
    released = act_platform(_client_as(sessions, reviewer.actor_user_id), reviews, lift)
    assert released.status_code == 201, released.text


def act_platform(client: TestClient, url: str, body: dict):
    token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    return client.post(f"/api/v1/platform{url}", json=body, headers={"X-CSRF-Token": token})


def _age_all(migrator_engine, *user_ids: int) -> None:
    from sqlalchemy import text

    with migrator_engine.begin() as conn:
        for user_id in user_ids:
            conn.execute(
                text(
                    "UPDATE auth_session SET issued_at = issued_at - INTERVAL 16 MINUTE,"
                    " last_reauthenticated_at = last_reauthenticated_at - INTERVAL 16 MINUTE"
                    " WHERE user_id = :u"
                ),
                {"u": user_id},
            )


# --- AUTH-BATCH-001-R1: mobile possession and contact conflicts --------------------


def sms_sign_in(stack: Stack) -> TestClient:
    client = stack.client()
    pre(client, "/login/mobile/otp", {"mobile_number": "9876500001"})
    code = str(stack.sms.sent[-1]["otp_code"])
    done = pre(client, "/login/mobile/verify", {"mobile_number": "9876500001", "otp_code": code})
    assert done.status_code == 200, done.text
    assert done.json()["reauth_fresh"] is False
    return client


def test_possession_of_the_number_alone_cannot_take_over_an_account(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account()
    client = sms_sign_in(stack)
    assert client.get("/api/v1/auth/session").json()["reauth_fresh"] is False
    held = act(client, "/contacts/email/link", {"email": "thief@synthetic.example.com", "replace": True})
    assert (held.status_code, held.json()["code"]) == (403, "REAUTHENTICATION_REQUIRED")
    for url in ("/reauthenticate/otp", "/password/change/otp"):
        refused = act(client, url, {"channel": "SMS"})
        assert (refused.status_code, refused.json()["code"]) == (403, "STRONGER_PROOF_REQUIRED"), url
    proof = {"otp_channel": "SMS", "otp_code": "000000"}
    assert act(client, "/reauthenticate", proof).json()["code"] == "STRONGER_PROOF_REQUIRED"

    # Recovery asked for by SMS is neither sent to the number nor redirected to email.
    pre(stack.client(), "/password/forgot", {"identifier": "9876500001", "channel": "SMS"})
    assert stack.sms.recovery_sent == [] and stack.email.recovery_sent == []
    # The password is independent proof and unlocks the operation.
    assert act(client, "/reauthenticate", {"password": PASSWORD}).status_code == 200
    body = {"email": "mine@synthetic.example.com", "replace": True}
    assert act(client, "/contacts/email/link", body).status_code == 202


def test_sms_proof_is_off_in_strict_environments(sessions: Sessions, monkeypatch) -> None:
    from app.authn.config import mobile_otp_enabled

    for name, enabled in (("production", False), ("staging", False), ("test", True)):
        monkeypatch.setenv("SCHOOL_ERP_ENV", name)
        assert mobile_otp_enabled() is enabled
    monkeypatch.undo()

    stack = Stack(sessions)
    stack.account()
    with stack.authority() as s:
        _, pending = accounts.issue_mobile_login_otp(s, mobile_number="9876500001")
    monkeypatch.setattr("app.api.auth.mobile_otp_enabled", lambda: False)
    monkeypatch.setattr("app.authn.otp.mobile_otp_enabled", lambda: False)
    asked = pre(stack.client(), "/login/mobile/otp", {"mobile_number": "9876500001"})
    assert asked.status_code == 503, asked.text
    used = pre(
        stack.client(), "/login/mobile/verify", {"mobile_number": "9876500001", "otp_code": pending.otp_code}
    )
    assert used.status_code == 401
    pre(stack.client(), "/password/forgot", {"identifier": "9876500001", "channel": "SMS"})
    assert stack.sms.sent == [] and stack.sms.recovery_sent == []


def test_a_contact_conflict_is_told_only_after_control_is_proved(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account()
    other = stack.account(username="other.person", email="taken@synthetic.example.com", mobile=None)
    client, _ = signed_in(stack)
    body = {"email": "taken@synthetic.example.com", "replace": True}
    assert act(client, "/contacts/email/link", body).status_code == 202
    code = str(stack.email.sent[-1]["otp_code"])
    wrong = act(client, "/contacts/email/verify", body | {"otp_code": "000000" if code != "000000" else "111111"})
    assert wrong.status_code != 409
    refused = act(client, "/contacts/email/verify", body | {"otp_code": code})
    assert refused.status_code == 409
    assert refused.json()["message"] == accounts.CONTACT_CONFLICT
    assert act(client, "/contacts/email/verify", body | {"otp_code": code}).status_code != 409
    with stack.authority() as s:
        assert s.get(UserAccount, other).login_email == "taken@synthetic.example.com"
        mine = s.scalar(select(UserAccount).where(UserAccount.username == "synthetic.user"))
        assert mine.login_email == "old@synthetic.example.com"


# --- AUTH-025 ----------------------------------------------------------------------


def test_registration_does_not_reveal_an_existing_contact(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account()
    for url, outbox, field, existing, fresh in (
        ("/register/email", stack.email, "email", "old@synthetic.example.com", "free@synthetic.example.com"),
        ("/register/mobile", stack.sms, "mobile_number", "9876500001", "9876500009"),
    ):
        shapes = []
        for value in (existing, fresh):
            client = stack.client()
            begun = pre(client, url, {"first_name": "A", "last_name": "B", field: value})
            token = begun.json()["intent_token"]
            before = len(outbox.sent)
            sent = pre(client, f"{url}/otp", {"intent_token": token})
            again = pre(client, f"{url}/otp", {"intent_token": token})
            wrong = pre(client, f"{url}/verify", {"intent_token": token, "otp_code": "000000"})
            body = sent.json()
            shapes.append(
                (
                    begun.status_code,
                    sorted(begun.json()),
                    sent.status_code,
                    sorted(body),
                    all(v is not None for v in body.values()),
                    again.status_code,
                    wrong.status_code,
                    wrong.json()["code"],
                )
            )
            assert len(outbox.sent) - before == (0 if value == existing else 1)
        assert shapes[0] == shapes[1], url


def test_recovery_uses_the_chosen_verified_channel_and_stays_generic(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account(email=None)
    known = pre(stack.client(), "/password/forgot", {"identifier": "synthetic.user", "channel": "SMS"})
    unknown = pre(stack.client(), "/password/forgot", {"identifier": "nobody.here", "channel": "SMS"})
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    # The number alone proves no continuity, so nothing is sent anywhere.
    assert stack.sms.recovery_sent == [] and stack.email.recovery_sent == []


def test_invitation_checks_are_rate_limited(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.app.state.invitation_check_limiter = RateLimiter(window=300, per_key=3, per_actor=3, total=50)
    client = stack.client()
    codes = [
        client.post("/api/v1/invitations/check", json={"token": "t" * 40}).status_code
        for _ in range(5)
    ]
    assert codes[:3] == [404, 404, 404] and codes[-1] == 429
