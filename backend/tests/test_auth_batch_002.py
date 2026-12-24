"""AUTH-BATCH-002: AUTH-026 to AUTH-029. Synthetic data, controlled adapters only."""

from __future__ import annotations

import dataclasses
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError


from app.audit import repository as audit_repository
from app.audit.denials import LIMITER, record_auth_security_event, record_refusal
from app.audit.models import DENIED, PlatformAuditEvent, PlatformSecurityEvent
from app.authn import account_security, csrf, maintenance, otp
from app.authn.config import SecurityConfigurationError, validate_production_security_config
from app.authn.models import (
    AuthSession,
    EmailOtpChallenge,
    EmailRegistrationIntent,
    MobileOtpChallenge,
    MobileRegistrationIntent,
)
from app.authn import service as authn_service
from app.authn.valkey_limiter import ValkeyRateLimiterBackend

from app.db.columns import UTC_NOW
from app.db.session import get_authority_session, get_session
from app.errors import AccessDenied, InvalidInput
from app.platform import service as platform_service
from app.main import build_production_app, create_app
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_auth_batch_001 import NoticeEmail, Stack, act, login, pre, signed_in
from tests.test_security_foundation_001 import _client_as

integration = pytest.mark.integration
database = pytest.mark.usefixtures("clean_organizations")

CSRF = "c" * 20 + "-Qx7-unique-value-001"
OTP = "o" * 20 + "-Zk3-unique-value-002"


def strict(monkeypatch, **overrides) -> None:
    values = {"SCHOOL_ERP_ENV": "production", "SCHOOL_ERP_CSRF_SECRET": CSRF, "SCHOOL_ERP_OTP_SECRET": OTP}
    for name, value in (values | overrides).items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("SCHOOL_ERP_COOKIE_SECURE", raising=False)


# --- AUTH-026 ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"SCHOOL_ERP_OTP_SECRET": CSRF},
        {"SCHOOL_ERP_DB_APP_PASSWORD": CSRF},
        {"SCHOOL_ERP_DB_APP_PASSWORD": "d" * 40, "SCHOOL_ERP_DB_AUTHORITY_PASSWORD": "d" * 40},
        {"SCHOOL_ERP_DB_APP_USER": "one", "SCHOOL_ERP_DB_MIGRATOR_USER": "one"},
        {"SCHOOL_ERP_TURNSTILE_SECRET_KEY": OTP},
        {"SCHOOL_ERP_CSRF_SECRET": ""},
        {"SCHOOL_ERP_OTP_SECRET": "changeme" * 5},
    ],
)
def test_strict_startup_refuses_weak_or_shared_secrets(monkeypatch, overrides) -> None:
    strict(monkeypatch, **overrides)
    with pytest.raises(SecurityConfigurationError) as refused:
        validate_production_security_config()
    assert CSRF not in str(refused.value) and OTP not in str(refused.value)


def test_strict_startup_refuses_a_per_process_limiter_and_open_valkey(monkeypatch) -> None:
    strict(monkeypatch)
    assert validate_production_security_config().csrf_secret_configured
    monkeypatch.setenv(
        "SCHOOL_ERP_RATE_LIMITER_FACTORY", "app.authn.abuse:InMemorySharedRateLimiterBackend"
    )
    with pytest.raises(SecurityConfigurationError, match="per-process"):
        build_production_app()
    for env in ({"SCHOOL_ERP_VALKEY_HOST": "127.0.0.1"}, {"SCHOOL_ERP_VALKEY_URL": "redis://127.0.0.1:1/0"}):
        with pytest.raises(SecurityConfigurationError, match="password|PASSWORD"):
            ValkeyRateLimiterBackend.from_env(env | {"SCHOOL_ERP_ENV": "production"}, verify_connection=False)


def test_rotating_secrets_retires_what_the_old_ones_protected(monkeypatch) -> None:
    monkeypatch.setenv("SCHOOL_ERP_CSRF_SECRET", CSRF)
    monkeypatch.setenv("SCHOOL_ERP_OTP_SECRET", OTP)
    token, _ = csrf.issue_csrf_token(7)
    args = {"purpose": "LOGIN", "mobile_number": "+919876500001", "salt": "s", "otp_code": "123456"}
    digest = otp.compute_otp_hmac(**args)
    assert csrf.verify_csrf_token(token, 7) and otp.verify_otp_hmac(expected_hmac=digest, **args)
    monkeypatch.setenv("SCHOOL_ERP_CSRF_SECRET", CSRF + "-next")
    monkeypatch.setenv("SCHOOL_ERP_OTP_SECRET", OTP + "-next")
    assert not csrf.verify_csrf_token(token, 7)
    assert not otp.verify_otp_hmac(expected_hmac=digest, **args)
    assert csrf.verify_csrf_token(csrf.issue_csrf_token(7)[0], 7)


def test_an_outstanding_code_survives_a_process_restart(monkeypatch) -> None:
    monkeypatch.setenv("SCHOOL_ERP_OTP_SECRET", OTP)
    args = "purpose='LOGIN', mobile_number='+919876500001', salt='s', otp_code='123456'"
    program = f"from app.authn import otp; print(otp.compute_otp_hmac({args}).hex())"
    again = subprocess.run(
        [sys.executable, "-c", program],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=True,
    )
    here = otp.compute_otp_hmac(
        purpose="LOGIN", mobile_number="+919876500001", salt="s", otp_code="123456"
    )
    assert again.stdout.strip() == here.hex()


# --- AUTH-027 ----------------------------------------------------------------------


def test_an_unreachable_database_is_a_retryable_503(monkeypatch) -> None:
    app = create_app()

    def down():
        raise OperationalError("SELECT 1", {}, Exception(2003, "Can't connect to db-host"))
        yield

    for dependency in (get_session, get_authority_session):
        app.dependency_overrides[dependency] = down
    client = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
    client.cookies.set("school_erp_session", "x" * 43)
    response = client.get("/api/v1/auth/session")
    assert (response.status_code, response.json()["code"]) == (503, "SERVICE_UNAVAILABLE")
    assert response.json()["correlation_id"] and "db-host" not in response.text


@integration
@database
def test_failed_delivery_allows_a_replacement_and_keeps_secrets_out(sessions: Sessions, caplog) -> None:
    stack = Stack(sessions)
    stack.account()

    class Broken(NoticeEmail):
        def send_otp(self, **kwargs):
            self.sent.append(kwargs)
            raise TimeoutError("provider timed out")

    working = stack.app.state.email_delivery_adapter
    broken = Broken()
    stack.app.state.email_delivery_adapter = broken
    body = {"email": "old@synthetic.example.com"}
    first = pre(stack.client(), "/login/email/otp", body)
    assert first.status_code == 202, first.text
    code = str(broken.sent[-1]["otp_code"])
    assert code not in first.text and code not in caplog.text
    assert pre(stack.client(), "/login/email/verify", body | {"otp_code": code}).status_code == 401

    stack.app.state.email_delivery_adapter = working
    assert pre(stack.client(), "/login/email/otp", body).status_code == 202
    replacement = str(working.sent[-1]["otp_code"])
    assert pre(stack.client(), "/login/email/verify", body | {"otp_code": replacement}).status_code == 200
    # A retry of the consumed code creates no second session.
    with stack.authority() as s:
        before = s.scalar(select(func.count(AuthSession.id)))
    assert pre(stack.client(), "/login/email/verify", body | {"otp_code": replacement}).status_code == 401
    with stack.authority() as s:
        assert s.scalar(select(func.count(AuthSession.id))) == before


@integration
@database
def test_concurrent_current_user_requests_stay_healthy(sessions: Sessions) -> None:
    """RISK-002: repeated concurrent ``/auth/me`` while further sessions are being created."""
    stack = Stack(sessions)
    tenant = sup.make_tenant(sessions, "CU")
    clients = [_client_as(sessions, tenant.admin.user_id) for _ in range(8)]

    def hammer(client) -> list[int]:
        return [client.get("/api/v1/auth/me").status_code for _ in range(25)]

    def churn() -> None:
        for _ in range(10):
            _client_as(sessions, tenant.admin.user_id).get("/api/v1/auth/me")

    with ThreadPoolExecutor(9) as pool:
        background = pool.submit(churn)
        results = [code for codes in pool.map(hammer, clients) for code in codes]
        background.result()
    assert len(results) == 200 and set(results) == {200}, sorted(set(results))


@integration
@database
@pytest.mark.parametrize(
    "channel, start, verify, body, send",
    [
        ("email", "/login/email/otp", "/login/email/verify", {"email": "old@synthetic.example.com"}, "send_otp"),
        ("sms", "/login/mobile/otp", "/login/mobile/verify", {"mobile_number": "9876500001"}, "send_otp"),
    ],
)
def test_permanent_and_delayed_delivery(sessions: Sessions, channel, start, verify, body, send) -> None:
    stack = Stack(sessions)
    stack.account()
    adapter = getattr(stack, channel)
    working = getattr(adapter, send)
    codes: list[str] = []

    def permanent(**kwargs):
        codes.append(str(kwargs["otp_code"]))
        return dataclasses.replace(working(**kwargs), status="FAILED")

    def delayed(**kwargs):
        codes.append(str(kwargs["otp_code"]))
        time.sleep(0.5)
        return working(**kwargs)

    setattr(adapter, send, permanent)
    assert pre(stack.client(), start, body).status_code == 202
    assert pre(stack.client(), verify, body | {"otp_code": codes[-1]}).status_code == 401
    setattr(adapter, send, delayed)
    assert pre(stack.client(), start, body).status_code == 202
    assert pre(stack.client(), verify, body | {"otp_code": codes[-1]}).status_code == 200


# --- AUTH-028 ----------------------------------------------------------------------


def events(stack: Stack, action: str) -> int:
    with stack.authority() as s:
        return s.scalar(
            select(func.count(PlatformSecurityEvent.id)).where(PlatformSecurityEvent.action_code == action)
        )


@integration
@database
def test_refusals_are_recorded_without_secrets_and_raise_alerts(
    sessions: Sessions, migrator_engine
) -> None:
    stack = Stack(sessions)
    uid = stack.account()
    client, sid = signed_in(stack)
    stack.age(migrator_engine, sid, evidence_minutes=20)
    assert act(client, "/contacts/email/link", {"email": "n@synthetic.example.com"}).status_code == 403
    assert events(stack, "auth.step_up") == 1

    stack.age(migrator_engine, sid, evidence_minutes=-20)
    wrong = {"email": "n@synthetic.example.com", "otp_code": "000000"}
    assert act(client, "/contacts/email/verify", wrong).status_code == 401
    assert events(stack, "auth.contacts.email.verify") == 1

    stack.app.state.credential_account_limiter.per_key = 0
    limited = act(client, "/reauthenticate", {"password": "Wrong-Synthetic-Password-9!"})
    assert limited.status_code == 429, limited.text
    assert events(stack, "auth.rate_limited.reauthenticate") == 1

    for _ in range(6):
        with stack.authority() as s:
            record_auth_security_event(
                s, action_code="auth.step_up", outcome=DENIED,
                reason_code="REAUTHENTICATION_REQUIRED", actor_type="USER", actor_id=uid, category="AUTH",
            )
    guard = sup.security_operator(sessions)
    alerts = _client_as(sessions, guard.actor_user_id).get("/api/v1/platform/security-alerts")
    assert alerts.status_code == 200, alerts.text
    mine = [a for a in alerts.json()["items"] if a["alert"] == "STEP_UP_REFUSALS"]
    assert [a["user_id"] for a in mine] == [uid] and mine[0]["count"] >= 5
    assert "Synthetic-Password" not in alerts.text

    tenant = sup.make_tenant(sessions, "AL")
    outsider = _client_as(sessions, tenant.admin.user_id)
    for url in ("/api/v1/platform/security-alerts", "/api/v1/platform/authentication-maintenance"):
        assert outsider.get(url).status_code == 403
        assert stack.client().get(url).status_code == 401


@integration
@database
@pytest.mark.parametrize("how", ["timer", "explicit"])
def test_a_burst_reaches_its_threshold_without_a_further_request(
    sessions: Sessions, monkeypatch, how
) -> None:
    stack = Stack(sessions)
    monkeypatch.setattr(LIMITER, "flush_seconds", 0.3 if how == "timer" else 600)
    LIMITER.reset()
    for _ in range(50):  # anonymous refusals: only ten are written at once
        with stack.authority() as s:
            record_auth_security_event(
                s, action_code="auth.login.email", outcome=DENIED, reason_code="INVALID_OTP"
            )
    assert events(stack, "auth.login.email") == 10
    guard = sup.security_operator(sessions)
    if how == "timer":
        time.sleep(1.0)
    else:
        assert LIMITER.flush() == 1
    found = _client_as(sessions, guard.actor_user_id).get("/api/v1/platform/security-alerts").json()
    assert [a["count"] for a in found["items"] if a["alert"] == "SIGN_IN_FAILURES"] == [50]
    assert events(stack, "auth.login.email") == 11  # one aggregate row, not forty
    assert login(stack.client(), "nobody.here").status_code in (401, 403)  # no state change
    LIMITER.reset()


@integration
@database
def test_events_belong_only_to_the_institution_that_authorized_them(sessions: Sessions) -> None:
    LIMITER.reset()
    one = sup.make_tenant(sessions, "IA")
    user_id = one.admin.user_id
    other = sup.make_organization(sessions, "IB")
    invitation = sup.run(
        sessions,
        platform_service.appoint_first_administrator,
        sup.platform_of(sessions),
        organization_id=other.id,
        login_email=f"admin@org{one.organization.id}.test",
    )
    sup.run(
        sessions,
        authn_service.accept_invitation_by_id,
        invitation_id=invitation.id,
        accepting_user_id=user_id,
    )
    stranger = sup.make_tenant(sessions, "IC")
    here = sup.tenant_context(one.organization.id, user_id)
    there = sup.tenant_context(other.id, user_id)
    with sessions() as s:
        record_refusal(s, here, "probe.here", "FORBIDDEN")
        record_refusal(s, there, "probe.there", "FORBIDDEN")
        record_refusal(
            s, sup.tenant_context(one.organization.id, stranger.admin.user_id), "probe.forged", "FORBIDDEN"
        )
    with sessions.kw["info"]["authority"]() as s:
        record_auth_security_event(
            s, action_code="probe.global", outcome=DENIED, reason_code="X",
            actor_type="USER", actor_id=user_id,
        )

    def seen(context) -> set[str]:
        rows = sup.run(sessions, audit_repository.list_security_events, context, limit=200)
        return {r.action_code for r in rows if r.action_code.startswith("probe.")}

    assert seen(here) == {"probe.here"}
    assert seen(there) == {"probe.there"}
    with pytest.raises(AccessDenied):
        seen(sup.tenant_context(one.organization.id, stranger.admin.user_id))
    refused = _client_as(sessions, user_id).get("/api/v1/platform/security-events")
    assert refused.status_code == 403


@integration
@database
def test_emergency_revocation_drill(sessions: Sessions) -> None:
    stack = Stack(sessions)
    first = stack.account()
    stack.account(username="other.person", email="other@synthetic.example.com", mobile=None)
    mine = [signed_in(stack)[0] for _ in range(3)]
    theirs = stack.client()
    assert login(theirs, "other.person").status_code == 200

    with stack.authority() as s:
        started = time.perf_counter()
        one = account_security.revoke_account_sessions(s, user_id=first, incident="INC-DRILL-1")
        one_seconds = time.perf_counter() - started
    assert one["sessions_revoked"] == 3
    assert {c.get("/api/v1/auth/me").status_code for c in mine} == {401}
    assert theirs.get("/api/v1/auth/me").status_code == 200

    with stack.authority() as s:
        started = time.perf_counter()
        everyone = account_security.end_all_sessions(s, incident="INC-DRILL-2")
        all_seconds = time.perf_counter() - started
    assert everyone["sessions_revoked"] >= 1
    assert theirs.get("/api/v1/auth/me").status_code == 401
    with stack.authority() as s:
        assert not s.scalar(select(func.count(AuthSession.id)).where(AuthSession.status == "ACTIVE"))
    assert login(stack.client()).status_code == 200
    print(f"DRILL account={one_seconds:.3f}s all={all_seconds:.3f}s {everyone}")


@integration
@database
def test_the_operator_command_revokes_only_when_confirmed(sessions: Sessions, capsys) -> None:
    from app.platform import cli

    stack = Stack(sessions)
    uid = stack.account()
    client, _ = signed_in(stack)
    fields = {"command": "revoke-all-sessions", "confirm": "yes", "user_id": uid, "incident": "INC-7"}
    args = type("Args", (), fields)()
    with sessions.kw["info"]["migrator"]() as s:
        assert cli._revoke(s, args) == 1
    assert client.get("/api/v1/auth/me").status_code == 200
    args.confirm = "REVOKE-ALL-SESSIONS"
    with sessions.kw["info"]["migrator"]() as s:
        assert cli._revoke(s, args) == 0
    assert client.get("/api/v1/auth/me").status_code == 401
    assert "synthetic" not in capsys.readouterr().out
    refused, done = revocations(stack, account_security.REVOKE_ALL_ACTION)
    assert (refused.outcome, done.outcome) == ("DENIED", "SUCCESS")
    assert done.changes_json["sessions_revoked"] == 1 and done.changes_json["scope"] == "PLATFORM"
    assert done.changes_json["incident_reference"] == "INC-7"
    assert done.changes_json["os_user"] and done.changes_json["database_user"]


def revocations(stack: Stack, action: str) -> list[PlatformAuditEvent]:
    with stack.authority() as s:
        return list(
            s.scalars(
                select(PlatformAuditEvent)
                .where(PlatformAuditEvent.action_code == action)
                .order_by(PlatformAuditEvent.id)
            )
        )


@integration
@database
@pytest.mark.parametrize("broken", ["supersede_recovery_tokens", "record_success"])
def test_revocation_and_its_record_succeed_or_fail_together(
    sessions: Sessions, monkeypatch, broken
) -> None:
    stack = Stack(sessions)
    uid = stack.account()
    client, _ = signed_in(stack)
    real = account_security.record_revocation_attempt

    def fail(*args, **kwargs):
        if broken != "record_success" or kwargs.get("outcome") == "SUCCESS":
            raise RuntimeError("synthetic failure")
        return real(*args, **kwargs)

    name = "record_revocation_attempt" if broken == "record_success" else broken
    monkeypatch.setattr(account_security, name, fail)
    with stack.authority() as s, pytest.raises(RuntimeError):
        account_security.revoke_account_sessions(s, user_id=uid, incident="INC-8")
    assert client.get("/api/v1/auth/me").status_code == 200
    records = revocations(stack, account_security.REVOKE_ACCOUNT_ACTION)
    assert [r.outcome for r in records] == ["DENIED"] and records[0].subject_id == uid
    with stack.authority() as s, pytest.raises(InvalidInput):
        account_security.revoke_account_sessions(s, user_id=uid, incident="Jane Doe asked")


# --- AUTH-029 ----------------------------------------------------------------------


@integration
@database
def test_maintenance_is_safe_recorded_and_removes_details_after_thirty_days(
    sessions: Sessions, migrator_engine, monkeypatch
) -> None:
    stack = Stack(sessions)
    stack.account()
    client, sid = signed_in(stack)
    name = {"first_name": "Abandoned", "last_name": "Applicant"}
    applicant = stack.client()
    begun = pre(applicant, "/register/mobile", name | {"mobile_number": "9876511111"})
    assert begun.status_code == 202, begun.text
    sent = pre(applicant, "/register/mobile/otp", {"intent_token": begun.json()["intent_token"]})
    assert sent.status_code == 202, sent.text
    ages = {"gone": ("EXPIRED", 31), "recent": ("EXPIRED", 29), "dropped": ("CANCELLED", 31),
            "justdropped": ("CANCELLED", 1), "open": ("PENDING_OTP", -1)}
    with stack.authority() as s, s.begin():
        now = s.scalar(select(UTC_NOW))
        for label, (status, _) in ages.items():
            s.add(
                EmailRegistrationIntent(
                    intent_token_hash=label.encode().ljust(32, b"0"),
                    first_name="Abandoned",
                    last_name="Applicant",
                    email=f"{label}@synthetic.example.com",
                    status=status,
                    expires_at=now + timedelta(minutes=15),
                )
            )
    with migrator_engine.begin() as conn:
        for label, (status, days) in ages.items():
            if days > 0:
                column = "expires_at" if status == "EXPIRED" else "updated_at"
                conn.execute(
                    text(
                        "UPDATE email_registration_intent SET created_at = created_at - INTERVAL 60 DAY,"
                        " expires_at = expires_at - INTERVAL 45 DAY, updated_at = updated_at"
                        " WHERE email = :e"
                    ),
                    {"e": f"{label}@synthetic.example.com"},
                )
                conn.execute(
                    text(
                        f"UPDATE email_registration_intent SET {column} ="
                        " UTC_TIMESTAMP(6) - INTERVAL :d DAY WHERE email = :e"
                    ),
                    {"d": days, "e": f"{label}@synthetic.example.com"},
                )
        conn.execute(
            text(
                "UPDATE mobile_registration_intent SET created_at = created_at - INTERVAL 60 DAY,"
                " expires_at = expires_at - INTERVAL 31 DAY"
            )
        )
        conn.execute(
            text(
                "UPDATE mobile_otp_challenge SET created_at = created_at - INTERVAL 60 DAY,"
                " expires_at = expires_at - INTERVAL 31 DAY WHERE registration_intent_id IS NOT NULL"
            )
        )
    monkeypatch.delenv(maintenance.PII_RETENTION_VAR, raising=False)
    assert maintenance.pii_retention_days() == 30

    def run() -> dict:
        with stack.authority() as s:
            return maintenance.run_maintenance(s)

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(lambda _: run(), range(2))
    assert first["registration_details_removed"] + second["registration_details_removed"] == 3
    assert run()["registration_details_removed"] == 0
    with stack.authority() as s:
        emails = sorted(s.scalars(select(EmailRegistrationIntent.email)))
        mobile = s.scalars(select(MobileRegistrationIntent)).one()
        assert (mobile.mobile_number, mobile.first_name) == ("+00000000", "removed")
        assert mobile.legal_acceptance_json is None
        assert s.scalar(
            select(MobileOtpChallenge.mobile_number).where(
                MobileOtpChallenge.registration_intent_id == mobile.id
            )
        ) == "+00000000"
    assert emails == [
        "justdropped@synthetic.example.com",
        "open@synthetic.example.com",
        "recent@synthetic.example.com",
        "removed@invalid",
        "removed@invalid",
    ]
    assert client.get("/api/v1/auth/me").status_code == 200  # a live session is untouched

    guard = sup.security_operator(sessions)
    runs = _client_as(sessions, guard.actor_user_id).get("/api/v1/platform/authentication-maintenance")
    assert runs.status_code == 200, runs.text
    assert runs.json()["items"][0]["outcome"] == "SUCCESS"
    assert runs.json()["items"][0]["detail"].startswith("ROWS=")


@integration
@database
def test_a_failed_run_is_reported_and_the_scheduler_retries(sessions: Sessions, monkeypatch) -> None:
    stack = Stack(sessions)

    def broken(session, **kwargs):
        raise RuntimeError("secret-bearing detail")

    working = maintenance.expire_authentication_artifacts
    monkeypatch.setattr(maintenance, "expire_authentication_artifacts", broken)
    with stack.authority() as s, pytest.raises(RuntimeError):
        maintenance.run_maintenance(s)
    stop = maintenance.start_periodic_maintenance(stack.authority, 0.1)
    try:
        time.sleep(0.4)
        monkeypatch.setattr(maintenance, "expire_authentication_artifacts", working)
        time.sleep(0.6)
    finally:
        stop.set()
    guard = sup.security_operator(sessions)
    response = _client_as(sessions, guard.actor_user_id).get("/api/v1/platform/authentication-maintenance")
    runs = response.json()["items"]
    assert runs[0]["outcome"] == "SUCCESS"
    assert {r["detail"] for r in runs if r["outcome"] == "DENIED"} == {"FAILED:RuntimeError"}
    assert "secret-bearing" not in response.text


def test_maintenance_settings_refuse_nonsense(monkeypatch) -> None:
    for name, value, read in (
        (maintenance.INTERVAL_VAR, "5", maintenance.maintenance_interval_seconds),
        (maintenance.PII_RETENTION_VAR, "0", maintenance.pii_retention_days),
    ):
        monkeypatch.setenv(name, value)
        with pytest.raises(Exception, match=name):
            read()
