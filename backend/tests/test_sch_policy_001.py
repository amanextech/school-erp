"""SCH-POLICY-001: DEC-IST-001 (Indian Standard Time) and DEC-SCH-001 (Trust-level School lifecycle).

Every policy check goes through HTTP. Records that pre-date the policy are arranged with direct SQL,
because no operation can create them any more.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.authz.permissions import DEFAULT_PRINCIPAL_PERMISSIONS
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

IST = "Asia/Kolkata"
API = "/api/v1/organizations"


def _signed_in(sessions: Sessions, user_id: int, label: str):
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, user_id, label))
    return client


def _zone(sessions: Sessions, table: str, row_id: int):
    return sup.sql(sessions, f"SELECT timezone FROM {table} WHERE id = :i", i=row_id)[0][0]


def _legacy(sessions: Sessions, table: str, row_id: int, zone: str = "Europe/London") -> None:
    sup.sql(sessions, f"UPDATE {table} SET timezone = :z WHERE id = :i", z=zone, i=row_id)


def _count(sessions: Sessions, table: str) -> int:
    return sup.sql(sessions, f"SELECT COUNT(*) FROM {table}")[0][0]


# ---------------------------------------------------------------- DEC-IST-001


def test_new_organizations_and_standalone_schools_are_ist_only(sessions: Sessions) -> None:
    owner = _signed_in(sessions, sup.platform_of(sessions).actor_user_id, "owner")
    trust = {"legal_name": "Policy Trust", "display_name": "Policy", "timezone": IST}

    for zone in ("Europe/London", "UTC", "Asia/Calcutta"):
        refused = owner.post(API, json={**trust, "timezone": zone}, headers={"Idempotency-Key": f"k-{zone}"})
        assert refused.status_code == 422, refused.text
        assert "Indian Standard Time" in refused.json()["message"]
    assert _count(sessions, "organization") == 0

    created = owner.post(API, json=trust, headers={"Idempotency-Key": "ok-trust"})
    assert created.status_code == 201, created.text
    assert created.json()["timezone"] == IST

    standalone = {
        "legal_name": "Policy School", "display_name": "Policy School", "timezone": "America/New_York",
        "school_code": "PS1", "contact_email": "office@policy.example",
    }
    refused = owner.post(f"{API}/standalone-school", json=standalone, headers={"Idempotency-Key": "s-bad"})
    assert refused.status_code == 422, refused.text
    assert _count(sessions, "organization") == 1 and _count(sessions, "school") == 0

    done = owner.post(
        f"{API}/standalone-school", json={**standalone, "timezone": IST},
        headers={"Idempotency-Key": f"s-{uuid4().hex}"},
    )
    assert done.status_code == 201, done.text
    assert done.json()["organization"]["timezone"] == IST
    school_id = done.json()["school"]["id"]
    assert _zone(sessions, "school", school_id) is None  # inherits, resolving to IST


def test_school_creation_and_amendments_under_ist_and_legacy_trusts(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Zone")
    org_id, school = tenant.organization.id, tenant.schools[0]
    admin = _signed_in(sessions, tenant.admin.user_id, "admin")
    base = f"{API}/{org_id}"

    new = admin.post(f"{base}/schools", json={"school_code": "N1", "legal_name": "N", "display_name": "N"})
    assert new.status_code == 201, new.text
    assert new.json()["effective_timezone"] == IST and new.json()["timezone_inherited"] is True

    version = admin.get(base).json()["row_version"]
    r = admin.patch(base, json={"expected_row_version": version, "timezone": "Europe/London"})
    assert r.status_code == 422, r.text
    r = admin.patch(
        f"{base}/schools/{school.id}",
        json={"expected_row_version": school.row_version, "timezone": "Asia/Dubai"},
    )
    assert r.status_code == 422, r.text
    assert _zone(sessions, "school", school.id) is None

    # A record that pre-dates the policy.
    _legacy(sessions, "organization", org_id)
    seen = admin.get(f"{base}/schools/{school.id}").json()
    assert seen["effective_timezone"] == "Europe/London" and seen["timezone_inherited"] is True

    before = _count(sessions, "school")
    refused = admin.post(f"{base}/schools", json={"school_code": "N2", "legal_name": "N", "display_name": "N"})
    assert refused.status_code == 409 and "Europe/London" in refused.json()["message"], refused.text
    assert _count(sessions, "school") == before
    assert _zone(sessions, "organization", org_id) == "Europe/London"  # nothing silently amended

    # Unrelated amendments are not blocked, including a form that echoes the stored zone.
    version = admin.get(base).json()["row_version"]
    r = admin.patch(base, json={"expected_row_version": version, "display_name": "Renamed", "timezone": "Europe/London"})
    assert r.status_code == 200 and r.json()["timezone"] == "Europe/London", r.text
    r = admin.patch(base, json={"expected_row_version": r.json()["row_version"], "timezone": "Asia/Dubai"})
    assert r.status_code == 422, r.text
    r = admin.patch(
        f"{base}/schools/{school.id}",
        json={"expected_row_version": school.row_version, "display_name": "Legacy renamed"},
    )
    assert r.status_code == 200, r.text
    school_version = r.json()["row_version"]

    # A School may be corrected to IST on its own, and may not go back to inheriting a non-IST zone.
    r = admin.patch(f"{base}/schools/{school.id}", json={"expected_row_version": school_version, "timezone": IST})
    assert r.status_code == 200 and r.json()["effective_timezone"] == IST, r.text
    r = admin.patch(
        f"{base}/schools/{school.id}",
        json={"expected_row_version": r.json()["row_version"], "timezone": None},
    )
    assert r.status_code == 422, r.text
    assert _zone(sessions, "school", school.id) == IST

    # Correcting the Trust is the supported way forward.
    version = admin.get(base).json()["row_version"]
    r = admin.patch(base, json={"expected_row_version": version, "timezone": IST})
    assert r.status_code == 200 and r.json()["timezone"] == IST, r.text
    again = admin.post(f"{base}/schools", json={"school_code": "N3", "legal_name": "N", "display_name": "N"})
    assert again.status_code == 201, again.text
    assert again.json()["effective_timezone"] == IST


def test_a_legacy_school_override_survives_unrelated_amendments(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Override")
    school = tenant.schools[0]
    admin = _signed_in(sessions, tenant.admin.user_id, "admin")
    url = f"{API}/{tenant.organization.id}/schools/{school.id}"
    _legacy(sessions, "school", school.id, "America/New_York")

    r = admin.patch(url, json={"expected_row_version": school.row_version, "contact_phone": "+91 79 5550 0100"})
    assert r.status_code == 200, r.text
    assert r.json()["effective_timezone"] == "America/New_York"
    # Clearing the override under an IST Trust corrects it.
    r = admin.patch(url, json={"expected_row_version": r.json()["row_version"], "timezone": None})
    assert r.status_code == 200 and r.json()["effective_timezone"] == IST, r.text


# ---------------------------------------------------------------- DEC-SCH-001


def _move(client, org_id: int, school_id: int, target: str, version: int, headers=None):
    return client.post(
        f"{API}/{org_id}/schools/{school_id}/lifecycle",
        json={"target_status": target, "reason": "policy check", "expected_row_version": version},
        headers=headers or {},
    )


def _workspace(client, org_id: int, school_id: int | None = None) -> dict:
    body = {"organization_id": org_id, "scope_type": "SCHOOL" if school_id else "TENANT"}
    if school_id:
        body["school_id"] = school_id
    r = client.post("/api/v1/auth/workspaces/select", json=body)
    assert r.status_code == 200, r.text
    return {"X-Workspace-Context": r.json()["context_token"]}


def test_only_organization_level_authority_changes_a_school_status(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Life")
    org_id, school = tenant.organization.id, tenant.schools[0]
    url = f"{API}/{org_id}/schools/{school.id}"

    def person(label, codes, at_school):
        who = sup.make_person(sessions, tenant, label)
        role = sup.make_role(sessions, tenant, f"{label}_role", codes)
        sup.give(sessions, tenant.context, who, role, school if at_school else None)
        return who

    principal = person("principal", tuple(DEFAULT_PRINCIPAL_PERMISSIONS), True)
    local_admin = person("localadmin", ("school.view", "school.administer"), True)
    reader = person("reader", ("school.view", "school.manage"), False)
    officer = person("officer", ("school.view", "school.administer"), False)
    both = person("both", ("school.view", "school.administer"), False)
    sup.give(
        sessions, tenant.context, both,
        sup.make_role(sessions, tenant, "both_school", tuple(DEFAULT_PRINCIPAL_PERMISSIONS)), school,
    )

    admin = _signed_in(sessions, tenant.admin.user_id, "admin")
    p = _signed_in(sessions, principal.user_id, "principal")
    local = _signed_in(sessions, local_admin.user_id, "local")
    r_client = _signed_in(sessions, reader.user_id, "reader")
    o = _signed_in(sessions, officer.user_id, "officer")
    b = _signed_in(sessions, both.user_id, "both")

    # School-scoped authority, with or without a School workspace, never changes the status.
    for client, headers in ((p, {}), (p, _workspace(p, org_id, school.id)), (local, {})):
        r = _move(client, org_id, school.id, "INACTIVE", school.row_version, headers)
        assert r.status_code == 403, r.text
        r = client.patch(url, json={"expected_row_version": school.row_version, "status": "INACTIVE"}, headers=headers)
        assert r.status_code == 403, r.text
    # An organization-level user without school.administer is refused too.
    assert _move(r_client, org_id, school.id, "INACTIVE", school.row_version).status_code == 403
    # Combined access: the School workspace does not carry the Trust authority.
    assert _move(b, org_id, school.id, "INACTIVE", school.row_version, _workspace(b, org_id, school.id)).status_code == 403
    # Another organization cannot reach it.
    other = sup.make_tenant(sessions, "Other")
    outsider = _signed_in(sessions, other.admin.user_id, "outsider")
    assert _move(outsider, org_id, school.id, "INACTIVE", school.row_version).status_code in (403, 404)
    assert _move(outsider, other.organization.id, school.id, "INACTIVE", school.row_version).status_code == 404
    assert admin.get(url).json()["status"] == "ACTIVE"

    # The Principal keeps the other School administration.
    r = p.patch(url, json={"expected_row_version": school.row_version, "display_name": "Principal edit"})
    assert r.status_code == 200, r.text
    r = p.patch(url, json={"expected_row_version": r.json()["row_version"], "school_code": "NEWCODE"})
    assert r.status_code == 200, r.text
    version = r.json()["row_version"]

    # Trust authority succeeds, in its Trust workspace and with a custom organization-level role.
    off = _move(o, org_id, school.id, "INACTIVE", version, _workspace(o, org_id))
    assert off.status_code == 200 and off.json()["status"] == "INACTIVE", off.text
    version = off.json()["row_version"]
    assert _move(o, org_id, school.id, "INACTIVE", version).status_code == 409  # already inactive
    assert _move(o, org_id, school.id, "ACTIVE", version - 1).status_code == 409  # stale
    for client in (p, local):
        assert _move(client, org_id, school.id, "ACTIVE", version).status_code == 403
    on = _move(b, org_id, school.id, "ACTIVE", version, _workspace(b, org_id))
    assert on.status_code == 200 and on.json()["status"] == "ACTIVE", on.text

    actions = [a for (a,) in sup.sql(
        sessions, "SELECT action_code FROM audit_event WHERE organization_id = :o", o=org_id)]
    assert "school.deactivated" in actions and "school.reactivated" in actions
