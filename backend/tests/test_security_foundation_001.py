"""SECURITY-FOUNDATION-001 integration tests (MariaDB, disposable database only).

SEC-BOT-001   Turnstile on the real authentication flows (controlled Siteverify double):
              legitimate journeys still work, refusals change nothing, rate limits remain.
SEC-DATA-001  HTTP-level tenant and school isolation across two independent Trusts with
              several schools each; support-grant, revocation and platform-operator limits;
              injection-shaped inputs handled as data.

All people, organizations and inputs are synthetic.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from app.authn import service as authn
from app.authn.turnstile import TOKEN_HEADER, TurnstileConfig
from app.authz.context import ScopeType
from app.authz.models import UserAccount
from app.db.session import get_authority_session, get_session
from app.main import create_app
from app.organizations.models import Organization
from app.platform import admin as platform_admin
from app.platform import support as support_service
from app.platform.models import SUPPORT
from tests import org_support as sup
from tests.authn_support import FakeIdentityAdapter
from tests.org_support import Sessions

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

PASSWORD = "Synthetic Security Passphrase 2026"
SECRET = "0x4AAAAAAAsyntheticSecretValueForTests000"  # synthetic; never a real credential


class Siteverify:
    """Controlled Siteverify double: answers for the expected hostname and given action."""

    def __init__(self) -> None:
        self.actions: dict[str, str] = {}
        self.calls = 0

    def issue(self, action: str) -> str:
        token = f"synthetic-{action}-{uuid4().hex}"
        self.actions[token] = action
        return token

    def __call__(self, _url: str, body: bytes, _timeout: float):
        self.calls += 1
        from urllib.parse import parse_qs

        token = parse_qs(body.decode())["response"][0]
        action = self.actions.get(token)
        if action is None:
            reply = {"success": False, "error-codes": ["invalid-input-response"]}
        else:
            reply = {"success": True, "hostname": "erp.example.com", "action": action, "error-codes": []}
        return 200, json.dumps(reply).encode()


def _overrides(app, sessions: Sessions) -> None:
    authority_factory = sessions.kw["info"]["authority"]

    def _session():
        with sessions() as s:
            yield s

    def _authority():
        with authority_factory() as s:
            yield s

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_authority_session] = _authority


def _bot_client(sessions: Sessions, verify: Siteverify) -> TestClient:
    config = TurnstileConfig(
        enabled=True, secret_key=SECRET, expected_hostnames=frozenset({"erp.example.com"})
    )
    app = create_app(turnstile_config=config, turnstile_transport=verify)
    _overrides(app, sessions)
    return TestClient(app, base_url="https://testserver")


class _CsrfClient(TestClient):
    def request(self, method: str, url: str, **kwargs):
        if method.upper() in {"POST", "PATCH", "PUT", "DELETE"} and self.cookies.get("school_erp_session"):
            headers = dict(kwargs.get("headers") or {})
            if "X-CSRF-Token" not in headers:
                token = super().request("GET", "/api/v1/auth/csrf")
                if token.status_code == 200:
                    headers["X-CSRF-Token"] = token.json()["csrf_token"]
            kwargs["headers"] = headers
        return super().request(method, url, **kwargs)


def _client_as(sessions: Sessions, user_id: int) -> TestClient:
    """A signed-in client for ``user_id`` (session issued through the real service)."""
    adapter = FakeIdentityAdapter()
    identity = adapter.verify_credential(f"sub:sec-{user_id}-{uuid4().hex[:6]}")
    with sessions.kw["info"]["authority"]() as s:
        authn.bind_external_identity(s, user_id=user_id, issuer=identity.issuer, subject=identity.subject)
    with sessions.kw["info"]["authority"]() as s:
        _session, token = authn.issue_session_for_verified_identity(s, identity)
    app = create_app()
    _overrides(app, sessions)
    client = _CsrfClient(app, base_url="https://testserver")
    client.cookies.set("school_erp_session", token)
    return client


def _public(client: TestClient, path: str, body: dict, bot: str | None = None):
    csrf = client.get("/api/v1/auth/login/csrf").json()["csrf_token"]
    headers = {"X-CSRF-Token": csrf}
    if bot:
        headers[TOKEN_HEADER] = bot
    return client.post(path, json=body, headers=headers)


def _users_named(sessions: Sessions, username: str) -> int:
    with sessions() as s:
        return s.scalar(select(func.count()).select_from(UserAccount).where(UserAccount.username == username))


# =========================================================================== SEC-BOT-001


def test_bot_checked_registration_and_sign_in_work_end_to_end(sessions: Sessions) -> None:
    verify = Siteverify()
    client = _bot_client(sessions, verify)
    username = f"sec{uuid4().hex[:8]}"
    body = {"first_name": "Asha", "last_name": "Rao", "username": username,
            "password": PASSWORD, "password_confirmation": PASSWORD}

    refused = _public(client, "/api/v1/auth/register/username", body)
    assert refused.status_code == 403 and refused.json()["code"] == "BOT_CHECK_REQUIRED"
    assert _users_named(sessions, username) == 0  # nothing was created

    wrong = _public(client, "/api/v1/auth/register/username", body, verify.issue("login"))
    assert wrong.status_code == 403 and wrong.json()["code"] == "BOT_CHECK_FAILED"
    assert _users_named(sessions, username) == 0

    created = _public(client, "/api/v1/auth/register/username", body, verify.issue("register"))
    assert created.status_code == 201, created.text
    assert "school_erp_session" not in created.cookies  # registration never signs in

    login = {"identifier_type": "username", "identifier": username, "password": PASSWORD}
    assert _public(client, "/api/v1/auth/login/password", login).json()["code"] == "BOT_CHECK_REQUIRED"
    ok = _public(client, "/api/v1/auth/login/password", login, verify.issue("login"))
    assert ok.status_code == 200, ok.text
    assert client.cookies.get("school_erp_session")
    assert client.get("/api/v1/auth/me").status_code == 200


def test_a_used_token_cannot_be_replayed_on_a_real_sign_in(sessions: Sessions) -> None:
    verify = Siteverify()
    client = _bot_client(sessions, verify)
    username = f"sec{uuid4().hex[:8]}"
    _public(client, "/api/v1/auth/register/username",
            {"first_name": "Asha", "last_name": "Rao", "username": username,
             "password": PASSWORD, "password_confirmation": PASSWORD}, verify.issue("register"))
    token = verify.issue("login")
    login = {"identifier_type": "username", "identifier": username, "password": PASSWORD}
    assert _public(client, "/api/v1/auth/login/password", login, token).status_code == 200
    replay = _public(client, "/api/v1/auth/login/password", login, token)
    assert replay.status_code == 403 and replay.json()["code"] == "BOT_CHECK_FAILED"


def test_existing_login_rate_limit_still_applies_with_valid_bot_tokens(sessions: Sessions) -> None:
    verify = Siteverify()
    client = _bot_client(sessions, verify)
    username = f"sec{uuid4().hex[:8]}"
    _public(client, "/api/v1/auth/register/username",
            {"first_name": "Asha", "last_name": "Rao", "username": username,
             "password": PASSWORD, "password_confirmation": PASSWORD}, verify.issue("register"))
    wrong = {"identifier_type": "username", "identifier": username, "password": "Not The Passphrase 2026"}
    codes = [
        _public(client, "/api/v1/auth/login/password", wrong, verify.issue("login")).status_code
        for _ in range(6)
    ]
    assert codes[:5] == [401] * 5
    assert codes[5] == 429
    # Even the right password is refused while the account's failure limit is spent.
    right = {**wrong, "password": PASSWORD}
    assert _public(client, "/api/v1/auth/login/password", right, verify.issue("login")).status_code == 429


def test_bot_checked_recovery_and_login_code_keep_their_generic_answers(sessions: Sessions, monkeypatch) -> None:
    monkeypatch.setenv("SCHOOL_ERP_DELIVERY_CAPTURE", "memory")
    verify = Siteverify()
    client = _bot_client(sessions, verify)
    forgot = _public(client, "/api/v1/auth/password/forgot", {"identifier": "nobody-synthetic"},
                     verify.issue("password_recovery"))
    assert forgot.status_code == 202
    code = _public(client, "/api/v1/auth/login/email/otp", {"email": "nobody@synthetic.example"},
                   verify.issue("login"))
    assert code.status_code == 202 and code.json()["status"] == "OTP_REQUESTED"
    # Verifying a code is not challenged again (same journey), and stays uniform.
    verify_code = _public(client, "/api/v1/auth/login/email/verify",
                          {"email": "nobody@synthetic.example", "otp_code": "000000"})
    assert verify_code.status_code == 401 and verify_code.json()["code"] == "INVALID_CREDENTIALS"


# =========================================================================== SEC-DATA-001


@pytest.fixture
def two_trusts(sessions: Sessions):
    """Trust A and Trust B, two schools each, a principal at A's first school only."""
    a = sup.make_tenant(sessions, "A")
    b = sup.make_tenant(sessions, "B")
    principal = sup.make_principal(sessions, a, "principal", 0)
    return a, b, principal


def _absent(client: TestClient, path: str):
    r = client.get(path)
    return r.status_code, r.json().get("code")


def test_a_trustee_cannot_read_another_trusts_records(sessions: Sessions, two_trusts) -> None:
    a, b, _ = two_trusts
    trustee = _client_as(sessions, a.admin.user_id)
    missing = 2_000_000_000
    for suffix in ("", "/schools", "/members", "/roles", "/role-assignments", "/super-admins",
                   "/support-grants", "/approvals", f"/schools/{b.schools[0].id}"):
        theirs = trustee.get(f"/api/v1/organizations/{b.organization.id}{suffix}")
        assert theirs.status_code in (403, 404), (suffix, theirs.status_code)
        # Non-disclosure: another Trust's record looks the same as one that does not exist.
        assert (theirs.status_code, theirs.json()["code"]) == _absent(
            trustee, f"/api/v1/organizations/{missing}{suffix}"
        ), suffix
        assert "Trust B" not in theirs.text and "School B" not in theirs.text
    listed = trustee.get("/api/v1/organizations").json()
    assert [o["id"] for o in listed["items"]] == [a.organization.id]
    # A's own school, addressed under B's organization id, is refused too.
    assert trustee.get(f"/api/v1/organizations/{b.organization.id}/schools/{a.schools[0].id}").status_code in (403, 404)


def test_a_trustee_cannot_change_another_trust(sessions: Sessions, two_trusts) -> None:
    a, b, _ = two_trusts
    trustee = _client_as(sessions, a.admin.user_id)
    r = trustee.patch(f"/api/v1/organizations/{b.organization.id}",
                      json={"display_name": "Taken over", "expected_row_version": 1})
    assert r.status_code in (403, 404)
    r = trustee.post(f"/api/v1/organizations/{b.organization.id}/schools",
                     json={"school_code": "X9", "legal_name": "Injected School", "display_name": "Injected"})
    assert r.status_code in (403, 404)
    with sessions() as s:
        assert s.get(Organization, b.organization.id).display_name == "Trust B"


def test_a_principal_sees_only_the_assigned_school(sessions: Sessions, two_trusts) -> None:
    a, _, principal = two_trusts
    client = _client_as(sessions, principal.user_id)
    listed = client.get(f"/api/v1/organizations/{a.organization.id}/schools")
    assert listed.status_code == 200
    assert [s["id"] for s in listed.json()["items"]] == [a.schools[0].id]
    other = client.get(f"/api/v1/organizations/{a.organization.id}/schools/{a.schools[1].id}")
    assert (other.status_code, other.json()["code"]) == _absent(
        client, f"/api/v1/organizations/{a.organization.id}/schools/2000000000"
    )
    assert "School A2" not in other.text


def test_a_school_scoped_user_cannot_gain_trust_wide_privileges(sessions: Sessions, two_trusts) -> None:
    a, _, principal = two_trusts
    client = _client_as(sessions, principal.user_id)
    # An ordinary Trust-wide role the principal must not be able to give themselves.
    trust_wide = sup.make_role(sessions, a, "TRUST_WIDE_MANAGER", ("role.manage", "membership.manage"))
    super_admin = sup.administrator_role(sessions, a)
    refused_super = client.post(f"/api/v1/organizations/{a.organization.id}/role-assignments",
                                json={"membership_id": principal.membership.id, "role_id": super_admin.id,
                                      "scope_type": "TENANT"})
    assert refused_super.status_code in (403, 404, 409), refused_super.text  # never granted
    attempts = [
        client.post(f"/api/v1/organizations/{a.organization.id}/role-assignments",
                    json={"membership_id": principal.membership.id, "role_id": trust_wide.id,
                          "scope_type": "TENANT"}),
        client.post(f"/api/v1/organizations/{a.organization.id}/roles",
                    json={"role_code": "SELF_ESCALATE", "display_name": "Escalate",
                          "permissions": ["role.manage", "membership.manage"]}),
        client.patch(f"/api/v1/organizations/{a.organization.id}",
                     json={"display_name": "Renamed", "expected_row_version": 1}),
        client.post(f"/api/v1/organizations/{a.organization.id}/schools",
                    json={"school_code": "S9", "legal_name": "New School", "display_name": "New"}),
    ]
    for r in attempts:
        assert r.status_code in (403, 404, 422), r.text
        assert r.status_code != 422 or r.json()["code"] == "VALIDATION_ERROR"
    with sessions() as s:
        roles = sup.sql(sessions, "SELECT COUNT(*) FROM role WHERE role_code = 'SELF_ESCALATE'")
    assert roles[0][0] == 0
    me = client.get("/api/v1/auth/me").json()
    membership = next(m for m in me["memberships"] if m["organization_id"] == a.organization.id)
    assert membership["tenant_permissions"] == []


def test_tenant_users_cannot_use_platform_administration(sessions: Sessions, two_trusts) -> None:
    a, _, principal = two_trusts
    for user_id in (a.admin.user_id, principal.user_id):
        client = _client_as(sessions, user_id)
        assert client.get("/api/v1/auth/me").json()["platform_roles"] == []
        created = client.post("/api/v1/organizations",
                              json={"legal_name": "Rogue Trust", "display_name": "Rogue", "timezone": "Asia/Kolkata"})
        assert created.status_code in (403, 404)
        assert client.post(f"/api/v1/organizations/{a.organization.id}/deactivate",
                           json={"reason": "synthetic"}).status_code in (403, 404, 422)
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(Organization).where(Organization.display_name == "Rogue")) == 0


@pytest.fixture
def operator(sessions: Sessions, migrator_engine: Engine) -> int:
    migrator = sessionmaker(migrator_engine, expire_on_commit=False)
    person = sup.run(migrator, platform_admin.add_operator, login_email="sec-support@platform.test", role_code=SUPPORT)
    sup.verify_operator_email(sessions, person.user_id)
    return person.user_id


def _grant(sessions: Sessions, tenant, operator_id: int, **changes):
    values = {
        "operator_user_id": operator_id,
        "reason": "Synthetic ticket: check the organization record",
        "actions": ["organization.view"],
        "scope": ScopeType.TENANT,
        "expires_at": datetime.now(UTC) + timedelta(hours=2),
        "correlation_id": str(uuid4()),
    } | changes
    return sup.run(sessions, support_service.authorize_support, tenant.context, **values)


def test_a_platform_operator_has_no_unrestricted_customer_access(
    sessions: Sessions, two_trusts, operator: int
) -> None:
    a, b, _ = two_trusts
    client = _client_as(sessions, operator)
    me = client.get("/api/v1/auth/me").json()
    assert me["is_platform_operator"] and me["memberships"] == []
    for path in (f"/api/v1/organizations/{a.organization.id}",
                 f"/api/v1/organizations/{a.organization.id}/schools",
                 f"/api/v1/organizations/{a.organization.id}/members"):
        assert client.get(path).status_code in (403, 404), path

    grant = _grant(sessions, a, operator)
    ok = client.get(f"/api/v1/organizations/{a.organization.id}", headers={"X-Support-Grant-Id": str(grant.id)})
    assert ok.status_code == 200
    # The grant opens exactly its organization and action, nothing else.
    assert client.get(f"/api/v1/organizations/{b.organization.id}",
                      headers={"X-Support-Grant-Id": str(grant.id)}).status_code in (403, 404)
    assert client.get(f"/api/v1/organizations/{a.organization.id}/members",
                      headers={"X-Support-Grant-Id": str(grant.id)}).status_code in (403, 404)


def test_invalid_expired_or_revoked_support_grants_give_nothing(
    sessions: Sessions, two_trusts, operator: int
) -> None:
    a, _, _ = two_trusts
    client = _client_as(sessions, operator)
    path = f"/api/v1/organizations/{a.organization.id}"
    assert client.get(path, headers={"X-Support-Grant-Id": "2000000000"}).status_code in (403, 404)
    assert client.get(path, headers={"X-Support-Grant-Id": "1 OR 1=1"}).status_code == 422

    grant = _grant(sessions, a, operator)
    assert client.get(path, headers={"X-Support-Grant-Id": str(grant.id)}).status_code == 200
    sup.run(sessions, support_service.revoke_support, a.context, grant_id=grant.id)
    assert client.get(path, headers={"X-Support-Grant-Id": str(grant.id)}).status_code in (403, 404)

    expired = _grant(sessions, a, operator)
    sup.sql(sessions, "UPDATE support_access_grant SET expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 MINUTE, "
                      "starts_at = UTC_TIMESTAMP(6) - INTERVAL 2 HOUR WHERE id = :i", i=expired.id)
    assert client.get(path, headers={"X-Support-Grant-Id": str(expired.id)}).status_code in (403, 404)


def test_revoked_membership_and_role_take_effect_on_the_next_request(sessions: Sessions, two_trusts) -> None:
    a, _, principal = two_trusts
    client = _client_as(sessions, principal.user_id)
    schools = f"/api/v1/organizations/{a.organization.id}/schools"
    assert client.get(schools).status_code == 200

    trustee = _client_as(sessions, a.admin.user_id)
    assignments = trustee.get(f"/api/v1/organizations/{a.organization.id}/role-assignments",
                              params={"membership_id": principal.membership.id}).json()["items"]
    for item in assignments:
        r = trustee.post(f"/api/v1/organizations/{a.organization.id}/role-assignments/{item['id']}/revoke",
                         json={"expected_row_version": item["row_version"]})
        assert r.status_code == 200, r.text
    assert client.get(schools).status_code in (403, 404)

    member = trustee.get(f"/api/v1/organizations/{a.organization.id}/members/{principal.membership.id}").json()
    r = trustee.post(f"/api/v1/organizations/{a.organization.id}/members/{principal.membership.id}/revoke",
                     json={"expected_row_version": member["row_version"]})
    assert r.status_code == 200, r.text
    assert client.get(f"/api/v1/organizations/{a.organization.id}").status_code in (403, 404)
    assert all(m["organization_id"] != a.organization.id or m["membership_status"] != "ACTIVE"
               for m in client.get("/api/v1/auth/me").json()["memberships"])


INJECTION = [
    "' OR '1'='1",
    "1; DROP TABLE organization; --",
    "\" OR \"\"=\"",
    "ACTIVE' UNION SELECT legal_name FROM organization -- ",
    "%' OR 1=1 #",
]


@pytest.mark.parametrize("payload", INJECTION)
def test_injection_shaped_filters_are_treated_as_data(sessions: Sessions, two_trusts, payload: str) -> None:
    a, b, _ = two_trusts
    trustee = _client_as(sessions, a.admin.user_id)
    for path in (f"/api/v1/organizations/{a.organization.id}/members",
                 f"/api/v1/organizations/{a.organization.id}/role-assignments",
                 f"/api/v1/organizations/{a.organization.id}/approvals"):
        r = trustee.get(path, params={"status": payload})
        assert r.status_code in (200, 422), (path, r.status_code)
        assert "Trust B" not in r.text and "Synthetic Trust B" not in r.text
        if r.status_code == 200:
            assert r.json()["items"] == []  # no status matches the literal text
    r = trustee.get(f"/api/v1/organizations/{a.organization.id}/approvals", params={"school_id": payload})
    assert r.status_code == 422
    # The schema and the other Trust are intact.
    with sessions() as s:
        assert s.get(Organization, b.organization.id).display_name == "Trust B"


@pytest.mark.parametrize("payload", INJECTION)
def test_injection_shaped_sign_in_identifiers_get_the_uniform_refusal(sessions: Sessions, payload: str) -> None:
    app = create_app()
    _overrides(app, sessions)
    client = TestClient(app, base_url="https://testserver")
    for kind in ("username", "email", "mobile"):
        r = _public(client, "/api/v1/auth/login/password",
                    {"identifier_type": kind, "identifier": payload, "password": PASSWORD})
        assert r.status_code in (401, 429), r.text
        assert "school_erp_session" not in r.cookies
        assert "SQL" not in r.text and "syntax" not in r.text.lower()
    r = client.post("/api/v1/auth/username-availability", json={"username": payload})
    assert r.status_code in (200, 422)
    if r.status_code == 200:
        assert r.json()["available"] is False
