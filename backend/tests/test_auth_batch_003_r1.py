"""AUTH-BATCH-003-R1. Synthetic data and controlled adapters only; nothing is sent."""

from __future__ import annotations

import logging
import time
from datetime import UTC, timedelta
from uuid import uuid4

import pytest

from app.audit import denials
from app.authn import accounts, assisted_recovery, outbox, outbox_worker
from app.authn import service as authn_service
from app.authn.abuse import InMemorySharedRateLimiterBackend
from app.authn.account_security import _execution_identity, revoke_account_sessions
from app.authn.config import _reused_secrets
from app.authn.contracts import EmailDeliveryResult
from app.authz.context import AuthContext, PlatformContext, ScopeType
from app.errors import AccessDenied, Conflict, InvalidInput
from app.organizations import members
from app.platform import admin as platform_admin
from app.platform import invitations as operator_invitations
from app.platform.models import OWNER, SECURITY
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_auth_batch_001 import NEW_PASSWORD, NoticeEmail, Stack, login, pre
from tests.test_auth_batch_003 import Mail, _activate, _invite, _make_due, _staff, graph

class OperatorMail(Mail):
    def __init__(self) -> None:
        super().__init__()
        self.operator_tokens: list[str] = []

    def send_operator_invitation(self, *, email, invitation_token, expires_in_seconds):
        self.operator_tokens.append(invitation_token)
        return EmailDeliveryResult(status="SENT")


integration = pytest.mark.integration
database = pytest.mark.usefixtures("clean_organizations")

_SHARED = "shared-secret-value-that-is-32-characters-long"


# --- Batch 2 findings ---------------------------------------------------------------


def test_a_valkey_url_password_cannot_reuse_another_secret() -> None:
    env = {"SCHOOL_ERP_CSRF_SECRET": "pa:ss@" + _SHARED}
    encoded = f"rediss://:pa%3Ass%40{_SHARED}@cache.invalid:6379/0"
    found = _reused_secrets(env | {"SCHOOL_ERP_VALKEY_URL": encoded})
    assert any("SCHOOL_ERP_VALKEY_URL must differ" in p for p in found)
    assert _SHARED not in " ".join(found)
    assert _reused_secrets(env | {"SCHOOL_ERP_VALKEY_URL": "rediss://:its-own@cache.invalid/0"}) == []
    for ambiguous in (
        {"SCHOOL_ERP_VALKEY_URL": "rediss://:a@cache.invalid/0", "SCHOOL_ERP_VALKEY_PASSWORD": "b"},
        {"SCHOOL_ERP_VALKEY_URL": f"rediss://cache.invalid/0?password={_SHARED}"},
    ):
        found = _reused_secrets(env | ambiguous)
        assert found and _SHARED not in " ".join(found)


def test_the_operator_identity_comes_from_the_os_not_the_environment(monkeypatch) -> None:
    for name in ("USERNAME", "USER", "LOGNAME", "LNAME"):
        monkeypatch.setenv(name, "typed.by.caller")
    identity = _execution_identity()
    assert identity["os_user"] and identity["os_user"] != "typed.by.caller"


class _NoBind:
    def get_bind(self):
        raise RuntimeError("no database")


def test_a_refusal_survives_a_session_that_cannot_record_it() -> None:
    context = AuthContext(actor_user_id=1, organization_id=1, scope=ScopeType.TENANT)
    denials.record_refusal(_NoBind(), context, "school.view", "NOT_PERMITTED")
    denials.record_auth_security_event(
        _NoBind(), action_code="auth.test", outcome="DENIED", reason_code="TEST"
    )


@integration
@database
def test_a_malformed_incident_reference_is_refused_and_audited_as_invalid(sessions: Sessions) -> None:
    stack = Stack(sessions)
    uid = stack.account()
    bad = "not an incident; <script>"
    with pytest.raises(InvalidInput):
        sup.run(sessions, revoke_account_sessions, user_id=uid, incident=bad)
    rows = sup.sql(
        sessions,
        "SELECT outcome, changes_json FROM platform_audit_event WHERE action_code"
        " = 'auth_session.emergency_revoke_account'",
    )
    assert [r[0] for r in rows] == ["DENIED"]
    assert "INVALID" in str(rows) and "script" not in str(rows)


# --- Shared mail limits -------------------------------------------------------------


class _Down(InMemorySharedRateLimiterBackend):
    def is_limited(self, *args, **kwargs):
        raise ConnectionError("limiter down")


def _send(adapter, to: str):
    return adapter.send_otp(email=to, otp_code="123456", purpose="LOGIN", expires_in_seconds=300)


def _shared(backend, **overrides):
    adapter, transport = graph(202, **overrides)
    from app.authn.email_graph import GraphEmailDeliveryAdapter

    return GraphEmailDeliveryAdapter(adapter._config, transport, limiter=backend), transport


def test_two_instances_count_against_one_limit_without_storing_addresses() -> None:
    backend = InMemorySharedRateLimiterBackend()
    one, first = _shared(backend, SCHOOL_ERP_MAIL_MAX_PER_RECIPIENT_HOUR="2")
    two, second = _shared(backend, SCHOOL_ERP_MAIL_MAX_PER_RECIPIENT_HOUR="2")
    person = "limit@synthetic.example.com"
    assert [_send(one, person).status, _send(two, person).status] == ["SENT", "SENT"]
    assert _send(two, person).error_code == "SEND_LIMIT"
    assert _send(one, "other@synthetic.example.com").status == "SENT"
    assert len(first.requests) + len(second.requests) == 3
    assert backend._buckets and not any("@" in key for key in backend._buckets)

    one, _ = _shared(backend, SCHOOL_ERP_MAIL_MAX_PER_MINUTE="3")
    assert _send(one, "fourth@synthetic.example.com").error_code == "SEND_LIMIT"


def test_nothing_is_sent_while_the_shared_limiter_is_unavailable() -> None:
    adapter, transport = _shared(_Down())
    result = _send(adapter, "down@synthetic.example.com")
    assert (result.status, result.error_code) == ("TEMPORARY_FAILURE", "LIMIT_UNAVAILABLE")
    assert transport.requests == [] and transport.tokens == 0


# --- Delivery reliability -----------------------------------------------------------


@integration
@database
def test_a_registration_response_leaves_before_the_provider_is_called(sessions: Sessions) -> None:
    stack = Stack(sessions)
    order: list[str] = []

    class Slow(NoticeEmail):
        def send_otp(self, **kwargs):
            order.append("provider")
            return super().send_otp(**kwargs)

    stack.app.state.email_delivery_adapter = Slow()

    async def recording(scope, receive, send):
        async def tap(message):
            if message["type"] == "http.response.body" and not message.get("more_body"):
                order.append("response")
            await send(message)

        await stack.app(scope, receive, tap)

    from fastapi.testclient import TestClient

    client = TestClient(recording, base_url="https://testserver")
    begun = pre(client, "/register/email", {
        "first_name": "New", "last_name": "Person", "email": "slow@synthetic.example.com",
    })
    assert begun.status_code in (200, 201, 202), begun.text
    order.clear()
    asked = pre(client, "/register/email/otp", {"intent_token": begun.json()["intent_token"]})
    assert asked.status_code == 202, asked.text
    assert order.index("provider") > order.index("response")


@integration
@database
def test_the_worker_recovers_an_abandoned_send_and_two_workers_send_once(
    sessions: Sessions,
) -> None:
    stack = Stack(sessions)
    mail = NoticeEmail()
    with stack.authority() as s, s.begin():
        outbox.enqueue(s, kind="SECURITY_NOTICE", channel="EMAIL", event="PASSWORD_RESET",
                       destination="worker@synthetic.example.com")
    # As a stopped process would leave it: claimed, never marked, lease expired.
    sup.sql(sessions, "UPDATE transactional_outbox SET status = 'SENDING', attempts = 1")
    _make_due(sessions)
    stop = outbox_worker.start_worker(stack.authority, lambda: (mail, None), interval=0.05)
    other = outbox_worker.start_worker(stack.authority, lambda: (mail, None), interval=0.05)
    try:
        deadline = time.monotonic() + 10
        while not mail.notices and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(0.3)
    finally:
        stop.set()
        other.set()
    assert mail.notices == [("worker@synthetic.example.com", "PASSWORD_RESET")]
    assert sup.sql(sessions, "SELECT status, attempts FROM transactional_outbox") == [("SENT", 2)]


@integration
@database
def test_a_lost_recovery_code_is_replaced_and_the_old_one_dies(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account(mobile=None)
    address = "old@synthetic.example.com"

    def ask():
        with stack.authority() as s:
            return accounts.request_password_recovery(
                s, identifier=address, email_adapter=stack.email, method="CODE"
            )[1]

    lost = ask()  # never dispatched, as when the process stops
    assert lost is not None and ask() is None  # cooldown
    sup.sql(sessions, "UPDATE password_recovery_token SET cooldown_until = created_at")
    replacement = ask()

    def verify(pending):
        with stack.authority() as s:
            return accounts.verify_recovery_code(
                s, identifier=address, otp_code=pending.reset_token
            )

    with pytest.raises(AccessDenied):
        verify(lost)
    assert verify(replacement)


# --- Recovery channel ---------------------------------------------------------------


@integration
@database
def test_the_chosen_recovery_channel_is_used_or_nothing_is(sessions: Sessions) -> None:
    stack = Stack(sessions)
    stack.account(username="dual.person", email="dual@synthetic.example.com", mobile="+919876500021")
    stack.account(username="mobile.only", email=None, mobile="+919876500022")
    stack.account(username="email.only", email="solo@synthetic.example.com", mobile=None)
    stack.account(username="no.contact", email=None, mobile=None)
    gone = stack.account(username="gone.person", email="gone@synthetic.example.com", mobile=None)
    sup.sql(sessions, "UPDATE user_account SET account_status = 'INACTIVE' WHERE id = :i", i=gone)

    stack.account(username="unproven.person", email="unproven@synthetic.example.com", mobile=None)
    sup.sql(sessions, "UPDATE user_account SET email_verified_at = NULL WHERE username = 'unproven.person'")
    tenant = sup.make_tenant(sessions, "sus")
    held = sup.make_principal(sessions, tenant, "held", 0, permissions=["school.view"])
    sup.suspend_account(sessions, sup.security_operator(sessions), tenant.organization.id, held.user_id)
    held_email = sup.sql(sessions, "SELECT login_email FROM user_account WHERE id = :i", i=held.user_id)[0][0]
    sup.sql(sessions, "UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :i",
            i=held.user_id)

    cases = [
        ("unproven.person", "EMAIL", 0), (held_email, "EMAIL", 0),
        ("dual.person", "SMS", 0), ("mobile.only", "SMS", 0), ("mobile.only", None, 0),
        ("mobile.only", "EMAIL", 0), ("email.only", "SMS", 0), ("no.contact", "EMAIL", 0),
        ("gone.person", "EMAIL", 0), ("nobody.here", "EMAIL", 0),
        ("dual.person", "EMAIL", 1), ("email.only", None, 1),
    ]
    answers = set()
    for identifier, channel, expected in cases:
        before = len(stack.email.recovery_sent)
        body = {"identifier": identifier} | ({"channel": channel} if channel else {})
        answer = pre(stack.client(), "/password/forgot", body)
        answers.add((answer.status_code, answer.text))
        assert len(stack.email.recovery_sent) - before == expected, (identifier, channel)
    assert len(answers) == 1 and stack.sms.recovery_sent == []


# --- Mobile-only staff onboarding ---------------------------------------------------


def _expiry(sessions: Sessions):
    return sup.sql(sessions, "SELECT UTC_TIMESTAMP(6)")[0][0].replace(tzinfo=UTC) + timedelta(days=2)


def _invite_mobile(stack: Stack, sessions: Sessions, tenant, mobile: str, **changes):
    role = sup.make_role(sessions, tenant, f"m-{uuid4().hex[:8]}", ["school.view"])
    request = {
        "actor_user_id": tenant.admin.user_id, "organization_id": tenant.organization.id,
        "invited_mobile": mobile, "role_id": role.id, "scope_type": ScopeType.SCHOOL,
        "school_id": tenant.schools[0].id, "expires_at": _expiry(sessions),
    } | changes
    with stack.authority() as s:
        return members.invite_member_for_user(s, **request)[0]


def _invitations(client, path: str, body: dict | None = None):
    token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    return client.post(f"/api/v1/invitations/{path}", json=body, headers={"X-CSRF-Token": token})


@integration
@database
def test_a_staff_member_without_email_joins_by_mobile(sessions: Sessions) -> None:
    stack = Stack(sessions)
    tenant = sup.make_tenant(sessions, "mob")
    number = "+919876500031"
    with pytest.raises(Conflict):  # only school staff roles
        _invite_mobile(stack, sessions, tenant, number, scope_type=ScopeType.TENANT, school_id=None)
    invitation = _invite_mobile(stack, sessions, tenant, number)
    assert invitation.invited_email is None and invitation.invited_mobile == number
    _drain_sms(stack)
    assert stack.sms.notices == [(number, "INVITATION")]

    asked = pre(stack.client(), "/activation/start", {"mobile_number": number})
    assert asked.status_code == 202, asked.text
    code = str(stack.sms.sent[-1]["otp_code"])
    assert stack.sms.sent[-1]["purpose"] == "ACTIVATION"
    wrong = "000000" if code != "000000" else "111111"
    assert _activate(stack, mobile_number=number, otp_code=wrong).status_code == 401
    assert _activate(stack, mobile_number=number, otp_code=code).status_code == 201
    assert _activate(stack, mobile_number=number, otp_code=code).status_code == 401

    client = stack.client()
    assert login(client, number, NEW_PASSWORD, kind="mobile").status_code == 200
    mine = client.get("/api/v1/invitations/mine").json()["items"]
    assert [(i["id"], i["requires_mobile_code"]) for i in mine] == [(invitation.id, True)]
    # Before a fresh code, nothing that names the institution, the role or the school.
    for field in ("organization_id", "organization_name", "role_name", "scope_type", "school_id"):
        assert mine[0][field] is None, field
    members_of = "SELECT COUNT(*) FROM organization_membership WHERE organization_id = :o"
    before = sup.sql(sessions, members_of, o=tenant.organization.id)[0][0]  # activation joins nothing
    path = _accept_path(stack)
    assert _invitations(client, path.format(invitation.id)).status_code == 403  # no code
    assert _invitations(client, f"{invitation.id}/mobile-code").status_code == 202
    sent = str(stack.sms.sent[-1]["otp_code"])
    assert stack.sms.sent[-1]["purpose"] == "INVITATION"
    bad = "000000" if sent != "000000" else "111111"
    assert _invitations(client, path.format(invitation.id), {"mobile_code": bad}).status_code == 403
    hidden = _invitations(client, f"{invitation.id}/mobile-code", {"mobile_code": bad})
    assert hidden.status_code == 403 and "School" not in hidden.text
    shown = _invitations(client, f"{invitation.id}/mobile-code", {"mobile_code": sent})
    assert shown.status_code == 200, shown.text
    assert shown.json()["organization_name"] and shown.json()["school_id"] == tenant.schools[0].id
    done = _invitations(client, path.format(invitation.id), {"mobile_code": sent})
    assert done.status_code == 200, done.text
    assert _invitations(client, path.format(invitation.id), {"mobile_code": sent}).status_code == 403
    assert done.json()["school_id"] == tenant.schools[0].id
    assert sup.sql(sessions, members_of, o=tenant.organization.id)[0][0] == before + 1


def _accept_path(stack: Stack) -> str:
    """The existing accept-by-id route, read from the published contract."""
    paths = stack.app.openapi()["paths"]
    found = [
        p for p in paths
        if p.startswith("/api/v1/invitations/{invitation_id}/") and p.endswith("accept")
    ]
    return found[0].removeprefix("/api/v1/invitations/").replace("{invitation_id}", "{}")


def _drain_sms(stack: Stack) -> None:
    with stack.authority() as s:
        outbox.drain(s, email_adapter=stack.email, sms_adapter=stack.sms)


@integration
@database
def test_a_number_already_on_an_account_gets_no_activation_and_no_ownership(
    sessions: Sessions,
) -> None:
    stack = Stack(sessions)
    tenant = sup.make_tenant(sessions, "rec")
    number = "+919876500032"
    stack.account(username="former.owner", email=None, mobile=number)
    invitation = _invite_mobile(stack, sessions, tenant, number)
    assert pre(stack.client(), "/activation/start", {"mobile_number": number}).status_code == 202
    assert stack.sms.sent == []
    # The account that still lists the number cannot accept without receiving a code there.
    client = stack.client()
    assert login(client, "former.owner").status_code == 200
    listed = client.get("/api/v1/invitations/mine").json()["items"]
    assert all(i["organization_name"] is None and i["role_name"] is None for i in listed)
    guess = {"mobile_code": "123456"}
    assert _invitations(client, f"{invitation.id}/mobile-code", guess).status_code == 403
    path = _accept_path(stack).format(invitation.id)
    assert _invitations(client, path).status_code == 403
    assert _invitations(client, path, {"mobile_code": "123456"}).status_code == 403
    assert sup.sql(sessions, "SELECT status FROM user_invitation")[-1][0] == "PENDING"


@integration
@database
def test_mobile_onboarding_is_off_wherever_sms_is_off(sessions: Sessions, monkeypatch) -> None:
    stack = Stack(sessions)
    tenant = sup.make_tenant(sessions, "off")
    number = "+919876500033"
    _invite_mobile(stack, sessions, tenant, number)
    pre(stack.client(), "/activation/start", {"mobile_number": number})
    code = str(stack.sms.sent[-1]["otp_code"])
    for target in (
        "app.authn.service.mobile_otp_enabled", "app.authn.activation.mobile_otp_enabled",
        "app.api.auth.mobile_otp_enabled", "app.authn.otp.mobile_otp_enabled",
    ):
        monkeypatch.setattr(target, lambda: False)
    assert _activate(stack, mobile_number=number, otp_code=code).status_code == 401
    assert pre(stack.client(), "/activation/start", {"mobile_number": number}).status_code == 503
    with pytest.raises(Conflict):
        _invite_mobile(stack, sessions, tenant, "+919876500034")


# --- Activation: expiry, operators, purpose isolation, confidentiality --------------


@integration
@database
def test_activation_expires_leaks_nothing_and_is_not_a_reset_credential(
    sessions: Sessions, caplog
) -> None:
    stack = Stack(sessions)
    mail = stack.app.state.email_delivery_adapter = Mail()
    tenant = sup.make_tenant(sessions, "exp")
    address = "late@synthetic.example.com"
    _invite(sessions, tenant, address)
    with caplog.at_level(logging.DEBUG):
        pre(stack.client(), "/activation/start", {"email": address})
        sent = mail.activations[-1]
        reset = {"token": sent["token"], "new_password": NEW_PASSWORD,
                 "new_password_confirmation": NEW_PASSWORD}
        assert pre(stack.client(), "/password/reset", reset).status_code == 401
        sup.sql(sessions, "UPDATE account_activation SET expires_at = UTC_TIMESTAMP(6)"
                          " - INTERVAL 1 SECOND, code_expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND")
        assert _activate(stack, token=sent["token"]).status_code == 401
        assert _activate(stack, email=address, otp_code=sent["code"]).status_code == 401
    audit = str(sup.sql(sessions, "SELECT action_code, changes_json FROM platform_audit_event"))
    for secret in (sent["token"], sent["code"], NEW_PASSWORD):
        assert secret not in caplog.text and secret not in audit


@integration
@database
def test_an_invited_platform_operator_activates_then_accepts(sessions: Sessions) -> None:
    stack = Stack(sessions)
    mail = stack.app.state.email_delivery_adapter = OperatorMail()
    address = "new.operator@synthetic.example.com"
    token = _operator_invitation(stack, sessions, mail, address)
    pre(stack.client(), "/activation/start", {"email": address})
    assert mail.activations, "no activation for the invited operator"
    assert _activate(stack, token=mail.activations[-1]["token"]).status_code == 201
    held = "SELECT COUNT(*) FROM platform_operator o JOIN user_account u ON u.id = o.user_id WHERE u.login_email = :e"
    assert sup.sql(sessions, held, e=address)[0][0] == 0  # activation grants no platform role
    client = stack.client()
    assert login(client, address, NEW_PASSWORD, kind="email").status_code == 200
    csrf = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    accepted = client.post(
        _operator_accept_path(stack), json={"token": token}, headers={"X-CSRF-Token": csrf}
    )
    assert accepted.status_code in (200, 201), accepted.text
    assert sup.sql(sessions, held, e=address)[0][0] == 1


def _operator_invitation(stack, sessions, mail, address: str) -> str:
    """An effective Platform Owner invites; the token is read from the captured email."""
    owner = sup.run(
        sessions.kw["info"]["migrator"], platform_admin.add_operator,
        login_email=f"owner-{uuid4().hex[:8]}@platform.test", role_code=OWNER,
    )
    sup.verify_operator_email(sessions, owner.user_id)
    with stack.authority() as s:
        operator_invitations.issue_operator_invitation(
            s, PlatformContext(actor_user_id=owner.user_id), email=address, roles=[SECURITY],
            email_adapter=mail,
        )
    return mail.operator_tokens[-1]


def _operator_accept_path(stack: Stack) -> str:
    paths = stack.app.openapi()["paths"]
    return next(p for p in paths if p.endswith("/operator-invitations/accept"))


# --- Assisted recovery --------------------------------------------------------------


def _staff_get(client, path: str):
    return client.get(f"/api/v1/{path}")


def _staff_post(client, path: str, body: dict | None = None):
    token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    return client.post(f"/api/v1/{path}", json=body, headers={"X-CSRF-Token": token})


def _held(response) -> dict:
    """The answer plus what only the device's HttpOnly cookie carries."""
    cookie = response.cookies["school_erp_recovery"]
    return response.json() | {"cookie": cookie, "device_secret": cookie.split(".")[2]}


def _holding(stack, case: dict):
    client = stack.client()
    client.cookies.set("school_erp_recovery", case["cookie"])
    return client


def _device(case: dict, **extra) -> dict:
    return {
        "case_number": case["case_number"],
        "new_password": NEW_PASSWORD, "new_password_confirmation": NEW_PASSWORD,
    } | extra


def _evidence(person) -> dict:
    return {
        "membership_id": person.membership.id, "identity_method": "EMPLOYMENT_RECORD",
        "evidence_reference": "HR-77",
    }


def _no_contact(sessions: Sessions, person) -> None:
    sup.sql(sessions, "UPDATE user_account SET email_verified_at = NULL, login_email = NULL"
                      " WHERE id = :i", i=person.user_id)


@integration
@database
def test_only_the_recovery_permission_opens_cases_and_platform_covers_privileged_ones(
    sessions: Sessions, monkeypatch
) -> None:
    monkeypatch.setenv(assisted_recovery.ENABLED_VAR, "true")
    stack = Stack(sessions)
    tenant = sup.make_tenant(sessions, "plat")
    org = tenant.organization.id
    manager = sup.make_principal(sessions, tenant, "mgr", 0, permissions=[
        "membership.manage", "membership.invite_school"])
    officer = sup.make_principal(sessions, tenant, "officer", 0, permissions=["account_recovery.manage"])
    elsewhere = sup.make_principal(sessions, tenant, "away", 1, permissions=["account_recovery.manage"])
    subject = sup.make_principal(sessions, tenant, "wide", 0, permissions=["school.view"])
    mgr = _staff(stack, sessions, manager, "the.manager")
    off = _staff(stack, sessions, officer, "the.officer")
    away = _staff(stack, sessions, elsewhere, "the.outsider")
    trust = _staff(stack, sessions, tenant.admin, "trust.admin")
    # The subject also belongs to a second institution, so only the platform may approve.
    other = sup.make_tenant(sessions, "plat2")
    sup.sql(sessions, "INSERT INTO organization_membership (organization_id, user_id,"
                      " membership_status, joined_at, row_version) VALUES (:o, :u, 'ACTIVE',"
                      " UTC_TIMESTAMP(6), 1)", o=other.organization.id, u=subject.user_id)
    sup.sql(sessions, "UPDATE user_account SET username = 'the.subject' WHERE id = :i", i=subject.user_id)
    _no_contact(sessions, subject)
    case = _held(pre(stack.client(), "/recovery/assisted/request", {"identifier": "the.subject"}))
    base = f"organizations/{org}/recovery-cases"
    one = f"{base}/{case['case_number']}"

    assert _staff_get(mgr, base).status_code == 403  # membership rights are not enough
    assert _staff_post(mgr, f"{one}/verify", _evidence(subject)).status_code == 403
    # A school holder never acts on an account that belongs to two institutions.
    assert _staff_get(off, base).json()["items"] == []
    assert _staff_get(off, one).status_code == 404
    assert _staff_post(off, f"{one}/verify", _evidence(subject)).status_code == 403
    assert _staff_get(away, base).json()["items"] == []
    listed = _staff_get(trust, base).json()["items"]
    assert [(c["membership_id"], c["platform_approval_required"]) for c in listed] == [
        (subject.membership.id, True)]
    assert _staff_post(trust, f"{one}/verify", _evidence(subject)).status_code == 200
    detail = _staff_get(trust, one).json()
    assert detail["evidence_reference"] == "HR-77" and "device_secret" not in str(detail)

    operator = sup.security_operator(sessions)
    _sign_in_operator(stack, sessions, operator, "sec.operator")
    sec = stack.client()
    assert login(sec, "sec.operator").status_code == 200
    assert _staff_get(mgr, "platform/assisted-recovery-cases").status_code == 403
    waiting = _staff_get(sec, "platform/assisted-recovery-cases").json()["items"]
    assert [c["membership_id"] for c in waiting] == [subject.membership.id]
    assert _staff_get(sec, f"platform/assisted-recovery-cases/{case['case_number']}").status_code == 200
    approve = f"platform/recovery-cases/{case['case_number']}/approve"
    assert _staff_post(sec, approve, {"membership_id": officer.membership.id}).status_code == 403
    assert _staff_post(sec, approve, {"membership_id": subject.membership.id}).status_code == 200
    assert pre(_holding(stack, case), "/recovery/assisted/complete", _device(case)).status_code == 200
    actions = {r[0] for r in sup.sql(sessions, "SELECT action_code FROM platform_audit_event"
                                              " WHERE action_code LIKE 'account_recovery.%'")}
    assert "account_recovery.action_refused" in actions and "account_recovery.approved" in actions


def _sign_in_operator(stack, sessions, operator, name: str) -> None:
    from app.authn.passwords import hash_password

    sup.sql(sessions, "UPDATE user_account SET username = :n WHERE id = :i",
            n=name, i=operator.actor_user_id)
    from tests.test_auth_batch_001 import PASSWORD

    sup.sql(sessions, "INSERT INTO password_credential (user_id, password_hash, algorithm,"
                      " password_updated_at, row_version) VALUES (:i, :h, 'argon2id',"
                      " UTC_TIMESTAMP(6), 1)", i=operator.actor_user_id, h=hash_password(PASSWORD))


@integration
@database
def test_recovery_without_a_username_expires_cancels_and_completes_once(
    sessions: Sessions, monkeypatch
) -> None:
    monkeypatch.setenv(assisted_recovery.ENABLED_VAR, "true")
    stack = Stack(sessions)
    tenant = sup.make_tenant(sessions, "nou")
    org = tenant.organization.id
    subject = sup.make_principal(sessions, tenant, "plain", 0, permissions=["school.view"])
    first = _staff(stack, sessions, sup.make_principal(
        sessions, tenant, "a", 0, permissions=["account_recovery.manage"]), "officer.a")
    second = _staff(stack, sessions, sup.make_principal(
        sessions, tenant, "b", 0, permissions=["account_recovery.manage"]), "officer.b")
    email = sup.sql(sessions, "SELECT login_email FROM user_account WHERE id = :i", i=subject.user_id)[0][0]
    sup.sql(sessions, "UPDATE user_account SET email_verified_at = NULL, username = NULL WHERE id = :i",
            i=subject.user_id)

    def request():
        return _held(pre(stack.client(), "/recovery/assisted/request", {"identifier": email}))

    def path(case, action):
        return f"organizations/{org}/recovery-cases/{case['case_number']}/{action}"

    def approve(case):
        assert _staff_post(first, path(case, "verify"), _evidence(subject)).status_code == 200
        assert _staff_post(second, path(case, "approve"),
                           {"membership_id": subject.membership.id}).status_code == 200

    def complete(case, **extra):
        return pre(_holding(stack, case), "/recovery/assisted/complete", _device(case, **extra))

    cancelled = request()
    assert _staff_post(first, path(cancelled, "cancel")).status_code == 200
    assert _staff_post(first, path(cancelled, "verify"), _evidence(subject)).status_code == 404

    expired = request()
    approve(expired)
    sup.sql(sessions, "UPDATE account_recovery_case SET expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND"
                      " WHERE case_number = :c", c=expired["case_number"])
    assert complete(expired, username="chosen.name").status_code == 401

    # A stale session may not act, whatever it holds.
    stale = request()
    sup.sql(sessions, "UPDATE auth_session SET issued_at = issued_at - INTERVAL 1 HOUR,"
                      " last_reauthenticated_at = NULL")
    assert _staff_post(first, path(stale, "verify"), _evidence(subject)).status_code in (401, 403)
    sup.sql(sessions, "UPDATE auth_session SET last_reauthenticated_at = UTC_TIMESTAMP(6)")

    case, sibling = stale, request()
    approve(case)
    assert complete(case).status_code == 422  # no other way to sign in: choose a username
    outcomes = sup.race([
        lambda: _complete_service(stack, case) for _ in range(2)
    ])
    assert outcomes.count("saved") == 1, outcomes
    assert login(stack.client(), "chosen.name", NEW_PASSWORD).status_code == 200
    left = dict(sup.sql(sessions, "SELECT case_number, status FROM account_recovery_case"))
    assert left[case["case_number"]] == "COMPLETED" and left[sibling["case_number"]] == "CANCELLED"


def _complete_service(stack: Stack, case: dict) -> None:
    with stack.authority() as s:
        assisted_recovery.complete_case(
            s, case_number=case["case_number"], device_secret=case["device_secret"],
            new_password=NEW_PASSWORD, username="chosen.name",
        )


@integration
@database
def test_only_a_member_administrator_may_resend_an_invitation_notice(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "who")
    invitation = _invite(sessions, tenant, "again@synthetic.example.com")
    bystander = sup.make_principal(sessions, tenant, "viewer", 0, permissions=["school.view"])
    sup.sql(sessions, "UPDATE transactional_outbox SET created_at = created_at - INTERVAL 1 HOUR")
    with pytest.raises(AccessDenied):
        sup.run(sessions, authn_service.resend_invitation_notice, bystander.context,
                invitation_id=invitation.id)
    count = "SELECT COUNT(*) FROM transactional_outbox WHERE dedupe_key LIKE :k"
    assert sup.sql(sessions, count, k=f"invitation:{invitation.id}:%")[0][0] == 1


# --- AUTH-PASS-001 ------------------------------------------------------------------


@integration
@database
def test_a_security_operator_can_stop_any_open_case(sessions: Sessions, monkeypatch) -> None:
    monkeypatch.setenv(assisted_recovery.ENABLED_VAR, "true")
    stack = Stack(sessions)
    tenant = sup.make_tenant(sessions, "stop")
    org = tenant.organization.id
    subject = sup.make_principal(sessions, tenant, "s", 0, permissions=["school.view"])
    officer = sup.make_principal(sessions, tenant, "o", 0, permissions=["account_recovery.manage"])
    other = sup.make_principal(sessions, tenant, "p", 0, permissions=["account_recovery.manage"])
    first = _staff(stack, sessions, officer, "stop.officer")
    _staff(stack, sessions, other, "stop.second")
    second = stack.client()
    assert login(second, "stop.second").status_code == 200
    sup.sql(sessions, "UPDATE user_account SET username = 'stop.subject' WHERE id = :i", i=subject.user_id)
    _no_contact(sessions, subject)
    operator = sup.security_operator(sessions)
    _sign_in_operator(stack, sessions, operator, "stop.operator")
    security = stack.client()
    assert login(security, "stop.operator").status_code == 200

    def request():
        return _held(pre(stack.client(), "/recovery/assisted/request", {"identifier": "stop.subject"}))

    def stop(client, case):
        return _staff_post(
            client, f"platform/assisted-recovery-cases/{case['case_number']}/cancel"
        )

    unverified = request()
    assert stop(first, unverified).status_code == 403  # an institution role is not platform
    assert stop(security, unverified).status_code == 200
    assert stop(security, unverified).status_code == 404

    approved = request()
    base = f"organizations/{org}/recovery-cases/{approved['case_number']}"
    assert _staff_post(first, f"{base}/verify", _evidence(subject)).status_code == 200
    assert _staff_post(second, f"{base}/approve",
                       {"membership_id": subject.membership.id}).status_code == 200
    waiting = _staff_get(security, "platform/assisted-recovery-cases").json()["items"]
    assert [c["status"] for c in waiting] == ["APPROVED"]
    assert stop(security, approved).status_code == 200
    assert pre(_holding(stack, approved), "/recovery/assisted/complete", _device(approved)).status_code == 401
    events = str(sup.sql(sessions, "SELECT action_code, changes_json FROM platform_audit_event"
                                   " WHERE action_code LIKE 'account_recovery.%'"))
    assert "platform" in events and approved["device_secret"] not in events


@integration
@database
def test_only_an_administrator_resends_an_administrator_invitation(sessions: Sessions) -> None:
    from app.organizations import super_admins

    stack = Stack(sessions)
    tenant = sup.make_tenant(sessions, "sa")
    with stack.authority() as s:
        invitation, _ = super_admins.invite_super_admin_for_user(
            s, actor_user_id=tenant.admin.user_id, organization_id=tenant.organization.id,
            invited_email="second.admin@synthetic.example.com", expires_at=_expiry(sessions),
        )
    clerk = sup.make_principal(sessions, tenant, "clerk", 0, permissions=["school.view"])
    role = sup.make_role(sessions, tenant, "hr", ["membership.manage", "role.assign"])
    sup.give(sessions, tenant.context, clerk, role)
    sup.sql(sessions, "UPDATE transactional_outbox SET created_at = created_at - INTERVAL 1 HOUR")
    with pytest.raises(AccessDenied):
        sup.run(sessions, authn_service.resend_invitation_notice, clerk.context,
                invitation_id=invitation.id)
    sup.run(sessions, authn_service.resend_invitation_notice, tenant.context,
            invitation_id=invitation.id)


@integration
@database
def test_capture_adapters_carry_the_mobile_journey(sessions: Sessions) -> None:
    from app.authn.delivery_capture import build_capture_adapters_from_env

    email, sms, box = build_capture_adapters_from_env(
        {"SCHOOL_ERP_DELIVERY_CAPTURE": "memory", "SCHOOL_ERP_ENV": "test"}
    )
    stack = Stack(sessions)
    stack.app.state.email_delivery_adapter = email
    stack.app.state.sms_delivery_adapter = sms
    tenant = sup.make_tenant(sessions, "cap")
    number = "+919876500041"
    _invite_mobile(stack, sessions, tenant, number)
    with stack.authority() as s:
        outbox.drain(s, email_adapter=email, sms_adapter=sms)
    assert pre(stack.client(), "/activation/start", {"mobile_number": number}).status_code == 202
    assert [(m.kind, m.purpose) for m in box.messages(recipient=number)] == [
        ("SECURITY_NOTICE", "INVITATION"), ("OTP", "ACTIVATION")]
    assert _activate(stack, mobile_number=number,
                     otp_code=box.latest(recipient=number).secret).status_code == 201


@integration
@database
def test_a_rate_limited_path_is_recorded_as_its_template(sessions: Sessions) -> None:
    from app.audit.denials import RateLimiter

    stack = Stack(sessions)
    stack.account()
    stack.app.state.contact_link_limiter = RateLimiter(window=300, per_key=1, per_actor=1, total=50)
    client = stack.client()
    assert login(client, "synthetic.user").status_code == 200
    codes = [_invitations(client, "424242/mobile-code").status_code for _ in range(3)]
    assert codes[-1] == 429
    events = str(sup.sql(sessions, "SELECT action_code FROM platform_security_event"
                                   " WHERE reason_code = 'RATE_LIMITED'"))
    assert "invitations/{invitation_id}/mobile-code" in events and "424242" not in events


def test_no_two_routes_answer_the_same_method_and_path() -> None:
    import importlib
    import pkgutil
    import re
    from collections import Counter

    import app.api

    routers = {}
    for info in pkgutil.iter_modules(app.api.__path__):
        module = importlib.import_module(f"app.api.{info.name}")
        for name, value in vars(module).items():
            if name.endswith("router") and hasattr(value, "routes"):
                routers[id(value)] = value
    paths = Counter(
        (method, re.sub(r"\{[^}]+\}", "{}", route.path))
        for router in routers.values()
        for route in router.routes
        for method in getattr(route, "methods", None) or []
    )
    assert len(paths) > 400 and [key for key, n in paths.items() if n > 1] == []


@pytest.mark.parametrize(
    "purpose",
    ["REGISTRATION", "LOGIN", "CONTACT_LINK", "REAUTH", "PASSWORD_CHANGE", "PASSWORD_RESET",
     "ACTIVATION", "INVITATION"],
)
def test_every_code_has_email_and_sms_wording(purpose: str) -> None:
    from app.authn import email_templates, sms_templates

    text_message = sms_templates.code_message(purpose, "482913", 600)
    assert "482913" in text_message and text_message.isascii() and len(text_message) <= 160
    assert "http" not in text_message
    if purpose not in ("ACTIVATION", "INVITATION"):  # email activates by link and by token
        message = email_templates.code_message(purpose, "482913", 600)
        assert message.subject != "VEENAKSHARA: Your verification code"
        assert "482913" in message.text and "482913" in message.html


def test_every_notice_fits_one_sms_and_names_no_one() -> None:
    from app.authn import sms_templates

    for event in ("INVITATION", "PASSWORD_RESET", "PASSWORD_CHANGED", "EMAIL_REMOVED",
                  "MOBILE_REMOVED", "EMAIL_ADDED", "EMAIL_CHANGED", "MOBILE_ADDED",
                  "MOBILE_CHANGED", "SOMETHING_NEW"):
        assert len(sms_templates.notice_message(event)) <= 160
    with pytest.raises(InvalidInput):
        sms_templates.code_message("UNKNOWN", "1", 60)
