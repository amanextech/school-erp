"""RBAC-DB-BE-REMEDIATION-001-R1: the five platform entitlement operations (NEW-01) over HTTP."""

from __future__ import annotations

import pytest
from org_support import Sessions, make_tenant, sql
from test_privacy_legal_001 import _operator
from test_trust_api import _bind_and_issue, _client_for

pytestmark = pytest.mark.integration


def _as(sessions, user_id: int, tag: str, *, csrf: bool = True):
    client = _client_for(sessions, auto_csrf=csrf)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, user_id, tag))
    return client


def _calls(client, org: int, entitlement: int = 1, version: int = 1):
    base = f"/api/v1/platform/organizations/{org}/entitlements"
    return {
        "modules": lambda: client.get("/api/v1/platform/modules"),
        "list": lambda: client.get(base),
        "grant": lambda: client.post(base, json={"module_code": "STUDENT_MANAGEMENT", "scope_type": "TENANT",
                                                 "reason": "subscribed"}),
        "amend": lambda: client.patch(f"{base}/{entitlement}", json={"expected_row_version": version,
                                                                     "reason": "renewal"}),
        "revoke": lambda: client.post(f"{base}/{entitlement}/revoke", json={
            "expected_row_version": version, "target_status": "RESTRICTED", "reason": "hold"}),
    }


def _rows(sessions, org: int):
    return sql(sessions, "SELECT id, status, row_version, ends_at FROM organization_module_entitlement"
                         " WHERE organization_id = :o ORDER BY id", o=org)


def test_platform_owner_performs_all_five_operations(sessions: Sessions):
    tenant, other = make_tenant(sessions, "P1"), make_tenant(sessions, "P2")
    org = tenant.organization.id
    owner = _as(sessions, _operator(sessions, "PLATFORM_OWNER"), "p-owner")
    calls = _calls(owner, org)
    assert calls["modules"]().status_code == 200
    assert calls["list"]().json() == {"items": [], "total": 0}
    granted = calls["grant"]()
    assert granted.status_code == 201, granted.text
    row = granted.json()
    assert (row["organization_id"], row["status"], row["row_version"]) == (org, "ACTIVE", 1)
    # An entitlement is only reachable under the Trust that holds it.
    assert _calls(owner, other.organization.id, row["id"])["revoke"]().status_code == 404
    amended = _calls(owner, org, row["id"], 1)["amend"]()
    assert amended.status_code == 200, amended.text
    version = amended.json()["row_version"]
    assert _calls(owner, org, row["id"], version + 5)["revoke"]().status_code == 409
    revoked = _calls(owner, org, row["id"], version)["revoke"]()
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["status"] == "RESTRICTED"
    assert calls["list"]().json()["total"] == 1
    events = [r[0] for r in sql(sessions, "SELECT action_code FROM platform_audit_event"
                                         " WHERE organization_id = :o ORDER BY id", o=org)]
    assert [e for e in events if e.startswith("module_entitlement.")][:2] == [
        "module_entitlement.granted", "module_entitlement.amended"]
    assert len([e for e in events if e.startswith("module_entitlement.")]) == 3, events


@pytest.mark.parametrize("who", ["PLATFORM_SUPPORT", "PLATFORM_SECURITY", "trust_administrator"])
def test_others_are_refused_and_nothing_changes(sessions: Sessions, who):
    tenant = make_tenant(sessions, f"P{who[-6:]}")
    org = tenant.organization.id
    owner = _as(sessions, _operator(sessions, "PLATFORM_OWNER"), "p-owner2")
    row = _calls(owner, org)["grant"]().json()
    before = _rows(sessions, org)
    user = tenant.admin.user_id if who == "trust_administrator" else _operator(sessions, who)
    client = _as(sessions, user, "p-other")
    for name, call in _calls(client, org, row["id"], row["row_version"]).items():
        response = call()
        assert response.status_code == 403, (name, response.status_code, response.text)
    assert _rows(sessions, org) == before


def test_session_and_csrf_are_required(sessions: Sessions):
    tenant = make_tenant(sessions, "P3")
    org = tenant.organization.id
    operator = _operator(sessions, "PLATFORM_OWNER")
    row = _calls(_as(sessions, operator, "p-owner3"), org)["grant"]().json()
    before = _rows(sessions, org)
    anonymous = _client_for(sessions)
    for name, call in _calls(anonymous, org, row["id"], row["row_version"]).items():
        assert call().status_code == 401, name
    anonymous.cookies.set("school_erp_session", "not-a-session")
    assert _calls(anonymous, org)["list"]().status_code == 401
    bare = _as(sessions, operator, "p-owner3b", csrf=False)
    calls = _calls(bare, org, row["id"], row["row_version"])
    assert calls["list"]().status_code == 200, "safe methods need no token"
    for name in ("grant", "amend", "revoke"):
        response = calls[name]()
        assert response.status_code == 403 and "CSRF" in response.text, (name, response.text)
    assert _rows(sessions, org) == before
