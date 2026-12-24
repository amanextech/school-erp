"""AUTH-BATCH-003: AUTH-032 to AUTH-034. Synthetic data and controlled adapters only.

Nothing here sends a message: the Microsoft Graph adapter is driven through a fake transport.
"""

from __future__ import annotations

import base64
import json
from datetime import UTC, timedelta
from email import message_from_bytes

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.authn import accounts, assisted_recovery, outbox, outbox_worker
from app.authn.config import SecurityConfigurationError
from app.authn.contracts import EmailDeliveryResult
from app.authn.email_graph import GraphEmailDeliveryAdapter, load_graph_config
from app.authn import service as authn_service
from app.authn import otp
from app.authz.context import ScopeType
from app.errors import Conflict
from app.main import create_app
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_auth_batch_001 import (
    NEW_PASSWORD,
    PASSWORD,
    NoticeEmail,
    Stack,
    act,
    login,
    pre,
    signed_in,
)

integration = pytest.mark.integration
database = pytest.mark.usefixtures("clean_organizations")

TENANT_ID = "11111111-1111-4111-8111-111111111111"
CLIENT_ID = "22222222-2222-4222-8222-222222222222"
GRAPH_ENV = {
    "SCHOOL_ERP_MAIL_TRANSPORT": "graph",
    "SCHOOL_ERP_GRAPH_TENANT_ID": TENANT_ID,
    "SCHOOL_ERP_GRAPH_CLIENT_ID": CLIENT_ID,
    "SCHOOL_ERP_GRAPH_CLIENT_SECRET": "synthetic-secret-value-not-real",
    "SCHOOL_ERP_MAIL_FROM": "no-reply@synthetic.example.com",
    "SCHOOL_ERP_PUBLIC_WEB_URL": "https://erp.synthetic.example.com",
    "SCHOOL_ERP_MAIL_ALLOWED_RECIPIENTS": "@synthetic.example.com",
}


class Graph:
    """A fake transport: records requests and answers with the queued statuses."""

    def __init__(self, *statuses) -> None:
        self.statuses = list(statuses) or [202]
        self.requests: list[tuple[str, bytes, dict]] = []
        self.tokens = 0

    def __call__(self, url, body, headers, timeout):
        if "oauth2" in url:
            self.tokens += 1
            return 200, json.dumps({"access_token": f"t{self.tokens}", "expires_in": 3600}).encode()
        self.requests.append((url, body, dict(headers)))
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        if isinstance(status, Exception):
            raise status
        return status, b""


def graph(*statuses, **overrides):
    transport = Graph(*statuses)
    return GraphEmailDeliveryAdapter(load_graph_config(GRAPH_ENV | overrides), transport), transport


# --- AUTH-032 ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"SCHOOL_ERP_GRAPH_CLIENT_SECRET": ""},
        {"SCHOOL_ERP_GRAPH_TENANT_ID": "not-a-uuid"},
        {"SCHOOL_ERP_PUBLIC_WEB_URL": "http://erp.synthetic.example.com"},
        {"SCHOOL_ERP_MAIL_FROM": "two words"},
        {"SCHOOL_ERP_MAIL_ALLOWED_RECIPIENTS": ""},
        {"SCHOOL_ERP_MAIL_TRANSPORT": "smtp"},
    ],
)
def test_a_partial_or_unsafe_mail_configuration_fails_closed(overrides) -> None:
    with pytest.raises(SecurityConfigurationError) as refused:
        load_graph_config(GRAPH_ENV | overrides)
    assert GRAPH_ENV["SCHOOL_ERP_GRAPH_CLIENT_SECRET"] not in str(refused.value)
    assert load_graph_config({}) is None


def test_graph_sends_text_and_html_once_and_classifies_outcomes() -> None:
    adapter, transport = graph(202)
    sent = adapter.send_otp(
        email="person@synthetic.example.com", otp_code="482913", purpose="LOGIN",
        expires_in_seconds=300,
    )
    assert sent.status == "SENT"
    url, body, headers = transport.requests[0]
    assert url.startswith("https://graph.microsoft.com/v1.0/users/no-reply%40synthetic")
    mime = message_from_bytes(base64.b64decode(body))
    parts = {p.get_content_type(): p.get_payload(decode=True).decode() for p in mime.walk()
             if not p.is_multipart()}
    assert set(parts) == {"text/plain", "text/html"}
    assert all("482913" in value and "VEENAKSHARA" in value for value in parts.values())
    assert "482913" not in repr(sent) and "482913" not in repr(load_graph_config(GRAPH_ENV))

    for status, expected in (
        (429, "TEMPORARY_FAILURE"), (503, "TEMPORARY_FAILURE"), (400, "REJECTED"),
        (TimeoutError(), "TIMEOUT"),
    ):
        adapter, transport = graph(status)
        result = adapter.send_password_recovery(
            email="person@synthetic.example.com", reset_token="tok", expires_in_seconds=1800
        )
        assert result.status == expected and len(transport.requests) == 1  # no blind resend

    adapter, transport = graph(401, 202)  # an expired token is refreshed exactly once
    assert adapter.send_security_notice(
        destination="person@synthetic.example.com", notice="PASSWORD_CHANGED"
    ).status == "SENT"
    assert (transport.tokens, len(transport.requests)) == (2, 2)


def test_recipient_restriction_injection_and_send_limits() -> None:
    adapter, transport = graph(202, SCHOOL_ERP_MAIL_MAX_PER_RECIPIENT_HOUR="2")

    def send(address):
        return adapter.send_security_notice(destination=address, notice="PASSWORD_CHANGED").status

    assert send("someone@real-domain.example.org") == "REJECTED"
    assert send("a@synthetic.example.com\r\nBcc: x@synthetic.example.com") == "REJECTED"
    one = "person@synthetic.example.com"
    assert [send(one), send(one)] == ["SENT", "SENT"]
    assert send(one) == "TEMPORARY_FAILURE"  # per recipient
    assert len(transport.requests) == 2
    link = base64.b64decode(transport.requests[0][1]).decode()
    assert "erp.synthetic.example.com" in link


class Flaky(NoticeEmail):
    def __init__(self, *statuses: str) -> None:
        super().__init__()
        self.statuses = list(statuses)

    def send_security_notice(self, *, destination, notice):
        status = self.statuses.pop(0) if self.statuses else "SENT"
        if status == "SENT":
            return super().send_security_notice(destination=destination, notice=notice)
        return EmailDeliveryResult(status=status)


def _rows(stack: Stack) -> list:
    return sup.sql(stack.sessions, "SELECT status, attempts, kind FROM transactional_outbox ORDER BY id")


def _make_due(sessions: Sessions) -> None:
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        s.execute(text("UPDATE transactional_outbox SET next_attempt_at = UTC_TIMESTAMP(6)"))


def _drain(stack: Stack, adapter):
    return sup.run(stack.sessions, outbox.drain, email_adapter=adapter, sms_adapter=None)



def _held(response) -> dict:
    """The answer plus what only the device's HttpOnly cookie carries."""
    cookie = response.cookies["school_erp_recovery"]
    return response.json() | {"cookie": cookie, "device_secret": cookie.split(".")[2]}


def _holding(stack, case: dict):
    client = stack.client()
    client.cookies.set("school_erp_recovery", case["cookie"])
    return client


@integration
@database
def test_notices_survive_an_interrupted_send_and_retry_within_bounds(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account(mobile=None)

    def queue() -> None:
        with stack.authority() as s, s.begin():
            outbox.enqueue(
                s, kind="SECURITY_NOTICE", channel="EMAIL", event="PASSWORD_CHANGED",
                destination="old@synthetic.example.com",
            )

    queue()
    flaky = Flaky("TEMPORARY_FAILURE", "TIMEOUT")
    for expected in ("PENDING", "PENDING", "SENT"):
        _make_due(sessions)
        _drain(stack, flaky)
        assert _rows(stack)[-1][0] == expected
    assert len(flaky.notices) == 1 and _drain(stack, flaky) == {"sent": 0, "not_sent": 0}

    queue()  # a process that died mid-send leaves SENDING; the lease lapses and it is retried
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        s.execute(text("UPDATE transactional_outbox SET status = 'SENDING' WHERE status = 'PENDING'"))
    _make_due(sessions)
    assert _drain(stack, flaky)["sent"] == 1

    queue()
    for _ in range(outbox.MAX_ATTEMPTS + 1):
        _make_due(sessions)
        _drain(stack, Flaky(*["TEMPORARY_FAILURE"] * 9))
    assert _rows(stack)[-1][:2] == ("FAILED", outbox.MAX_ATTEMPTS)
    queue()
    _make_due(sessions)
    _drain(stack, Flaky("REJECTED"))
    assert _rows(stack)[-1][:2] == ("FAILED", 1)  # permanent: not retried


@integration
@database
def test_a_password_change_records_its_notice_with_no_secret(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account()
    me, _ = signed_in(stack)
    changed = act(me, "/password/change", {
        "current_password": PASSWORD, "new_password": NEW_PASSWORD,
        "new_password_confirmation": NEW_PASSWORD,
    })
    assert changed.status_code == 200, changed.text
    stored = sup.sql(sessions, "SELECT * FROM transactional_outbox")
    assert stored and PASSWORD not in str(stored) and NEW_PASSWORD not in str(stored)
    assert stack.email.notices and {r[0] for r in _rows(stack) if r[2] == "SECURITY_NOTICE"}


@integration
@database
def test_registration_codes_are_sent_after_the_response(sessions: Sessions) -> None:
    stack = Stack(sessions)
    begun = pre(stack.client(), "/register/email", {
        "first_name": "New", "last_name": "Person", "email": "new@synthetic.example.com",
    })
    assert begun.status_code in (201, 202), begun.text
    stack.email.raise_on_send = TimeoutError("provider is slow")
    response = pre(stack.client(), "/register/email/otp", {"intent_token": begun.json()["intent_token"]})
    assert response.status_code == 202, response.text  # the failure is not visible to the caller
    assert sup.sql(sessions, "SELECT status FROM email_otp_challenge")[-1][0] == "EXPIRED"


# --- AUTH-033 ----------------------------------------------------------------------


class Mail(NoticeEmail):
    def __init__(self) -> None:
        super().__init__()
        self.activations: list[dict] = []

    def send_activation(self, *, email, activation_token, otp_code, expires_in_seconds):
        self.activations.append({"email": email, "token": activation_token, "code": otp_code})
        return EmailDeliveryResult(status="SENT")


def _invite(sessions: Sessions, tenant, email: str):
    role = sup.make_role(sessions, tenant, f"invited-{email.split('@')[0]}", ["school.view"])
    with sessions.kw["info"]["migrator"]() as s:
        now = s.scalar(text("SELECT UTC_TIMESTAMP(6)"))
    invitation, _token = sup.run(
        sessions, authn_service.create_invitation, tenant.context, invited_email=email,
        role_id=role.id, scope_type=ScopeType.TENANT, expires_at=now.replace(tzinfo=UTC) + timedelta(days=2),
    )
    return invitation


def _activate(stack: Stack, **proof):
    body = {
        "first_name": "Invited", "last_name": "Teacher", "password": NEW_PASSWORD,
        "password_confirmation": NEW_PASSWORD,
    }
    return pre(stack.client(), "/activation/complete", body | proof)


@integration
@database
def test_activation_is_single_use_and_bound_to_the_invited_address(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.app.state.email_delivery_adapter = mail = Mail()
    tenant = sup.make_tenant(sessions, "act")
    address = "invitee@synthetic.example.com"
    invitation = _invite(sessions, tenant, address)
    _drain(stack, mail)
    assert (address, "INVITATION") in mail.notices

    unknown = pre(stack.client(), "/activation/start", {"email": "nobody@synthetic.example.com"})
    started = pre(stack.client(), "/activation/start", {"email": address})
    assert (unknown.status_code, unknown.json()) == (started.status_code, started.json())
    assert [a["email"] for a in mail.activations] == [address]
    proof = mail.activations[-1]

    assert _activate(stack, email="nobody@synthetic.example.com", otp_code=proof["code"]).status_code == 401
    assert _activate(stack, token=proof["token"] + "x").status_code == 401
    outcomes = sup.race([lambda: _ok(_activate(stack, token=proof["token"]))] * 2)
    assert outcomes.count("saved") == 1
    assert sup.sql(
        sessions, "SELECT COUNT(*) FROM user_account WHERE verified_email = :e", e=address
    )[0][0] == 1
    assert _activate(stack, email=address, otp_code=proof["code"]).status_code == 401  # consumed
    # Activation grants nothing by itself; the existing acceptance does.
    client = stack.client()
    assert login(client, address, NEW_PASSWORD, "email").status_code == 200
    assert client.get("/api/v1/auth/me").json()["memberships"] == []
    assert invitation.id
    # An existing account can never be re-activated (no recovery through invitations).
    before = len(mail.activations)
    pre(stack.client(), "/activation/start", {"email": address})
    assert len(mail.activations) == before


def _ok(response) -> None:
    assert response.status_code == 201, response.text


@integration
@database
def test_revoked_invitations_and_guessed_codes_are_refused(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.app.state.email_delivery_adapter = mail = Mail()
    tenant = sup.make_tenant(sessions, "rev")
    first = "locked@synthetic.example.com"
    _invite(sessions, tenant, first)
    pre(stack.client(), "/activation/start", {"email": first})
    good = mail.activations[-1]["code"]
    wrong = "000000" if good != "000000" else "111111"
    for _ in range(5):
        assert _activate(stack, email=first, otp_code=wrong).status_code == 401
    assert _activate(stack, email=first, otp_code=good).status_code == 401  # locked

    second = "revoked@synthetic.example.com"
    invitation = _invite(sessions, tenant, second)
    pre(stack.client(), "/activation/start", {"email": second})
    sup.run(sessions, authn_service.revoke_invitation, tenant.context, invitation_id=invitation.id)
    assert _activate(stack, token=mail.activations[-1]["token"]).status_code == 401
    _make_due(sessions)
    before = list(mail.notices)
    _drain(stack, mail)
    assert (second, "INVITATION") not in mail.notices[len(before):]


# --- AUTH-034 ----------------------------------------------------------------------


@integration
@database
def test_recovery_by_code_grants_only_a_new_password_once(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account(mobile=None)
    me, _ = signed_in(stack)
    address = "old@synthetic.example.com"
    asked = pre(stack.client(), "/password/forgot", {"identifier": address, "method": "CODE"})
    assert asked.status_code == 202
    sent = stack.email.sent[-1]
    assert sent["purpose"] == "PASSWORD_RESET"
    code = str(sent["otp_code"])
    wrong = "000000" if code != "000000" else "111111"

    def verify(value):
        return pre(stack.client(), "/password/recovery/verify", {"identifier": address, "otp_code": value})

    assert verify(wrong).status_code == 401
    proved = verify(code)
    assert proved.status_code == 200 and "set-cookie" not in proved.headers  # no session
    assert verify(code).status_code == 401  # the code works once
    token = proved.json()["reset_token"]
    body = {"token": token, "new_password": NEW_PASSWORD, "new_password_confirmation": NEW_PASSWORD}
    assert pre(stack.client(), "/password/reset", body).status_code == 200
    assert pre(stack.client(), "/password/reset", body).status_code == 401
    assert me.get("/api/v1/auth/me").status_code == 401


@integration
@database
def test_a_number_alone_never_recovers_an_account(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account(email=None, mobile="+919876500009")
    ask = {"identifier": "9876500009"}
    assert pre(stack.client(), "/password/forgot", ask).status_code == 202
    assert stack.sms.recovery_sent == []


@integration
@database
def test_switching_sms_off_refuses_codes_and_links_already_issued(
    sessions: Sessions, monkeypatch
) -> None:
    # Stand in for a continuity signal so that a link exists to be refused.
    monkeypatch.setattr(accounts, "_mobile_continuity_proven", lambda *_: True)
    stack = Stack(sessions)
    stack.account(email=None, mobile="+919876500008")
    me, _ = signed_in(stack)
    pre(stack.client(), "/password/forgot", {"identifier": "9876500008"})
    token = str(stack.sms.recovery_sent[-1]["reset_token"])
    assert act(me, "/contacts/mobile/link", {"mobile_number": "+919876500007", "replace": True}).status_code == 202
    code = str(stack.sms.sent[-1]["otp_code"])
    for module in (accounts, otp):
        monkeypatch.setattr(module, "mobile_otp_enabled", lambda: False)
    verify = {"mobile_number": "+919876500007", "otp_code": code, "replace": True}
    assert act(me, "/contacts/mobile/verify", verify).status_code == 401
    body = {"token": token, "new_password": NEW_PASSWORD, "new_password_confirmation": NEW_PASSWORD}
    assert pre(stack.client(), "/password/reset", body).status_code == 401


@integration
@database
def test_only_usable_verification_methods_are_listed(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account()
    me, _ = signed_in(stack)
    listed = me.get("/api/v1/auth/contacts").json()
    assert listed["reauthentication_methods"] == ["PASSWORD", "EMAIL_OTP"]
    assert listed["password_change_methods"] == ["CURRENT_PASSWORD", "EMAIL_OTP"]


def _staff(stack: Stack, sessions: Sessions, person, name: str):
    """Give a tenant member a password sign-in."""
    from app.authn.passwords import hash_password

    with sessions.kw["info"]["migrator"]() as s, s.begin():
        s.execute(text("UPDATE user_account SET username = :n WHERE id = :i"),
                  {"n": name, "i": person.user_id})
        s.execute(text(
            "INSERT INTO password_credential (user_id, password_hash, algorithm,"
            " password_updated_at, row_version) VALUES (:i, :h, 'argon2id', UTC_TIMESTAMP(6), 1)"
        ), {"i": person.user_id, "h": hash_password(PASSWORD)})
    client = stack.client()
    assert login(client, name).status_code == 200
    return client


@integration
@database
def test_assisted_recovery_needs_two_people_and_the_original_device(
    sessions: Sessions, monkeypatch
) -> None:
    stack = Stack(sessions)
    tenant = sup.make_tenant(sessions, "arc")
    org = tenant.organization.id
    first = sup.make_principal(sessions, tenant, "head1", 0, permissions=["account_recovery.manage"])
    second = sup.make_principal(sessions, tenant, "head2", 0, permissions=["account_recovery.manage"])
    outsider = sup.make_principal(sessions, tenant, "other", 1, permissions=["account_recovery.manage"])
    subject = sup.make_principal(sessions, tenant, "staff", 0, permissions=["school.view"])
    one = _staff(stack, sessions, first, "head.one")
    two = _staff(stack, sessions, second, "head.two")
    three = _staff(stack, sessions, outsider, "head.three")
    _staff(stack, sessions, subject, "staff.member")
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        s.execute(text("UPDATE user_account SET email_verified_at = NULL, login_email = NULL WHERE id = :i"),
                  {"i": subject.user_id})

    ask = {"identifier": "staff.member"}
    assert pre(stack.client(), "/recovery/assisted/request", ask).status_code == 404  # disabled
    monkeypatch.setenv(assisted_recovery.ENABLED_VAR, "true")
    asked = pre(stack.client(), "/recovery/assisted/request", ask)
    unknown = pre(stack.client(), "/recovery/assisted/request", {"identifier": "no.such.user"})
    assert set(unknown.json()) == set(asked.json()) == {"case_number", "expires_at"}
    flags = asked.headers["set-cookie"].lower()
    assert "httponly" in flags and "samesite=strict" in flags
    assert "path=/api/v1/auth/recovery/assisted" in flags
    case = _held(asked)
    assert case["device_secret"] not in asked.text
    # The same answer whether or not a case was stored behind the cookie.
    for answer in (case, _held(unknown)):
        seen = _holding(stack, answer).get("/api/v1/auth/recovery/assisted/current")
        assert seen.json()["case_number"] == answer["case_number"]

    def staff(client, action, body=None, organization=org, number=None):
        token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
        return client.post(
            f"/api/v1/organizations/{organization}/recovery-cases/"
            f"{number or case['case_number']}/{action}",
            json=body, headers={"X-CSRF-Token": token},
        )

    me = {"membership_id": subject.membership.id}
    evidence = {
        "identity_method": "IN_PERSON_PHOTO_ID", "evidence_reference": "REG-2026/17", **me,
    }
    device = {
        "case_number": case["case_number"],
        "new_password": NEW_PASSWORD, "new_password_confirmation": NEW_PASSWORD,
    }
    assert staff(three, "verify", evidence).status_code == 403  # another school
    # Verifying someone else's identity never opens this account.
    impostor = evidence | {"membership_id": outsider.membership.id}
    assert staff(one, "verify", impostor).status_code == 403
    assert staff(one, "verify", evidence).status_code == 200
    assert pre(_holding(stack, case), "/recovery/assisted/complete", device).status_code == 401
    assert staff(one, "approve", me).status_code == 403  # separation of duties
    assert staff(two, "approve", {"membership_id": first.membership.id}).status_code == 403
    assert staff(two, "approve", me).status_code == 200
    # Knowing the case number is not enough: without the cookie, or with another secret.
    assert pre(stack.client(), "/recovery/assisted/complete", device).status_code == 401
    number, stamp, _ = case["cookie"].split(".")
    forged = case | {"cookie": f"{number}.{stamp}.{'x' * 43}"}
    assert pre(_holding(stack, forged), "/recovery/assisted/complete", device).status_code == 401
    done = pre(_holding(stack, case), "/recovery/assisted/complete", device)
    assert done.status_code == 200, done.text
    assert 'school_erp_recovery=""' in done.headers["set-cookie"]
    assert pre(_holding(stack, case), "/recovery/assisted/complete", device).status_code == 401
    assert login(stack.client(), "staff.member", NEW_PASSWORD).status_code == 200
    audit = sup.sql(sessions, "SELECT action_code, changes_json FROM platform_audit_event "
                              "WHERE action_code LIKE 'account_recovery.%'")
    assert {row[0] for row in audit} >= {
        "account_recovery.requested", "account_recovery.identity_verified",
        "account_recovery.approved", "account_recovery.completed",
    }
    assert case["device_secret"] not in str(audit)

    again = _held(pre(stack.client(), "/recovery/assisted/request", ask))
    assert pre(_holding(stack, again), "/recovery/assisted/discard", {}).status_code == 200
    status = sup.sql(sessions, "SELECT status FROM account_recovery_case "
                               f"WHERE case_number = '{again['case_number']}'")
    assert [row[0] for row in status] == ["CANCELLED"]


# --- Resend, alerts and wiring ------------------------------------------------------


@integration
@database
def test_an_invitation_notice_is_resent_only_after_the_cooldown(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "res")
    invitation = _invite(sessions, tenant, "again@synthetic.example.com")

    def resend():
        return sup.run(
            sessions, authn_service.resend_invitation_notice, tenant.context,
            invitation_id=invitation.id,
        )

    with pytest.raises(Conflict):
        resend()
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        s.execute(text("UPDATE transactional_outbox SET created_at = created_at - INTERVAL 1 HOUR"))
    resend()
    count = "SELECT COUNT(*) FROM transactional_outbox WHERE dedupe_key LIKE :k"
    assert sup.sql(sessions, count, k=f"invitation:{invitation.id}:%")[0][0] == 2


@integration
@database
def test_crossed_alerts_are_mailed_once_to_operators_without_detail(sessions: Sessions) -> None:
    stack = Stack(sessions)
    operator = sup.security_operator(sessions)
    sup.verify_operator_email(sessions, operator.actor_user_id)
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        for _ in range(20):
            s.execute(text(
                "INSERT INTO platform_security_event (category, reason_code, actor_type,"
                " action_code, outcome, correlation_id, suppressed_before) VALUES"
                " ('AUTH', 'RATE_LIMITED', 'UNKNOWN', 'auth.rate_limited.login', 'DENIED',"
                " UUID(), 0)"
            ))
    assert sup.run(sessions, outbox_worker.enqueue_security_alerts) >= 1
    assert sup.run(sessions, outbox_worker.enqueue_security_alerts) == 0  # once an hour
    mail = NoticeEmail()
    _drain(stack, mail)
    assert mail.notices and {event for _to, event in mail.notices} == {"SECURITY_ALERT"}


def test_configured_live_mail_is_wired_and_never_alongside_capture(monkeypatch) -> None:
    for name, value in GRAPH_ENV.items():
        monkeypatch.setenv(name, value)
    app = create_app()
    assert isinstance(app.state.email_delivery_adapter, GraphEmailDeliveryAdapter)


def test_capabilities_follow_the_delivery_adapters() -> None:
    """AUTH-PASS-003: a channel with no sender is reported unavailable, and nothing else."""
    app = create_app()
    client = TestClient(app, base_url="https://testserver")
    app.state.email_delivery_adapter = None
    app.state.sms_delivery_adapter = None
    body = client.get("/api/v1/auth/capabilities").json()
    assert set(body) == {"email_codes", "mobile_codes", "sms_recovery", "assisted_recovery"}
    assert (body["email_codes"], body["mobile_codes"], body["sms_recovery"]) == (False, False, False)
