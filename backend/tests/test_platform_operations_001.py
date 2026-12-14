"""GROUP-C-PLATFORM-OPERATIONS-001 integration tests (MariaDB, disposable database only).

C1  operator profile name: self-service, administrative correction, provisioning
C2  platform organization registry      C3  platform school registry
C4  overview metrics                     C5  organization lifecycle via the registry
C6  operator directory, last owner       C7  platform audit reads and redaction
C8  support grants as the platform sees them

All people and organizations are synthetic.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from app.authz.context import ScopeType
from app.errors import InvalidInput, LastAdministrator, NotFound
from app.platform import admin as platform_admin
from app.platform import support as support_service
from app.platform.models import LEGAL_EDITOR, OWNER, SECURITY
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_security_foundation_001 import _client_as

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

REGISTRY_ORG_KEYS = {
    "id", "legal_name", "display_name", "organization_type", "status", "onboarding_status",
    "created_at", "updated_at", "row_version", "school_count",
}
DETAIL_ORG_KEYS = REGISTRY_ORG_KEYS | {
    "timezone", "contact_email", "contact_phone", "contact_address", "administrator_state", "schools",
}
SCHOOL_KEYS = {
    "id", "school_code", "legal_name", "display_name", "status", "organization_type",
    "created_at", "updated_at", "row_version", "organization",
}
OPERATOR_KEYS = {
    "user_id", "first_name", "last_name", "username", "operator_status", "account_status",
    "roles", "is_owner", "activation_state", "created_at",
}
PLATFORM_PATHS = (
    "/api/v1/platform/organizations",
    "/api/v1/platform/schools",
    "/api/v1/platform/metrics",
    "/api/v1/platform/operators",
)


def _operator(sessions: Sessions, role: str, **names) -> int:
    operator = sup.run(
        sessions.kw["info"]["migrator"],
        platform_admin.add_operator,
        login_email=f"ops-{uuid4().hex[:8]}@platform.test",
        role_code=role,
        **names,
    )
    sup.verify_operator_email(sessions, operator.user_id)
    return operator.user_id


def _owner(sessions: Sessions):
    return _client_as(sessions, sessions.kw["info"]["platform_owner"])


# --------------------------------------------------------------------------- C2 / C3


def test_owner_reads_registry_metadata_only_and_others_are_refused(sessions: Sessions) -> None:
    alpha = sup.make_tenant(sessions, "Registry Alpha")
    beta = sup.make_tenant(sessions, "Registry Beta")
    owner = _owner(sessions)

    listed = owner.get("/api/v1/platform/organizations")
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["total"] == 2 and body["status_counts"] == {"ACTIVE": 2, "INACTIVE": 0}
    by_id = {item["id"]: item for item in body["items"]}
    item = by_id[alpha.organization.id]
    assert set(item) == REGISTRY_ORG_KEYS
    assert item["school_count"] == 2 and item["row_version"] >= 1

    # Search by name, by number, literal wildcards, status filter, validation, paging.
    found = owner.get("/api/v1/platform/organizations", params={"search": "Registry Beta"}).json()
    assert [i["id"] for i in found["items"]] == [beta.organization.id]
    by_number = owner.get(
        "/api/v1/platform/organizations", params={"search": str(alpha.organization.id)}
    ).json()
    assert alpha.organization.id in [i["id"] for i in by_number["items"]]
    assert owner.get("/api/v1/platform/organizations", params={"search": "%"}).json()["total"] == 0
    assert owner.get("/api/v1/platform/organizations", params={"status": "INACTIVE"}).json()["total"] == 0
    assert owner.get("/api/v1/platform/organizations", params={"status": "DELETED"}).status_code == 422
    assert owner.get("/api/v1/platform/organizations", params={"limit": 101}).status_code == 422
    first = owner.get("/api/v1/platform/organizations", params={"limit": 1}).json()
    second = owner.get("/api/v1/platform/organizations", params={"limit": 1, "offset": 1}).json()
    assert first["total"] == second["total"] == 2
    assert first["items"][0]["id"] != second["items"][0]["id"]

    detail = owner.get(f"/api/v1/platform/organizations/{alpha.organization.id}")
    assert detail.status_code == 200
    detail = detail.json()
    assert set(detail) == DETAIL_ORG_KEYS
    assert detail["administrator_state"] == "APPOINTED"
    assert {s["school_code"] for s in detail["schools"]} == {"S1", "S2"}
    assert set(detail["schools"][0]) == {"id", "school_code", "display_name", "status"}
    assert owner.get("/api/v1/platform/organizations/999999999").status_code == 404

    schools = owner.get("/api/v1/platform/schools").json()
    assert schools["total"] == 4 and schools["status_counts"]["ACTIVE"] == 4
    assert set(schools["items"][0]) == SCHOOL_KEYS
    narrowed = owner.get(
        "/api/v1/platform/schools",
        params={"search": "S1", "organization_id": beta.organization.id},
    ).json()
    assert [s["organization"]["id"] for s in narrowed["items"]] == [beta.organization.id]
    one = owner.get(f"/api/v1/platform/schools/{alpha.schools[0].id}").json()
    assert one["organization"] == {
        "id": alpha.organization.id,
        "display_name": alpha.organization.display_name,
        "organization_type": "TRUST",
        "status": "ACTIVE",
    }

    # A tenant administrator (with every tenant permission) and a security operator
    # cannot read the platform registry; neither can an anonymous caller.
    admin = _client_as(sessions, alpha.admin.user_id)
    security = _client_as(sessions, _operator(sessions, SECURITY))
    for path in PLATFORM_PATHS:
        assert admin.get(path).status_code == 403, path
        assert security.get(path).status_code == 403, path
    assert admin.get(f"/api/v1/platform/organizations/{alpha.organization.id}").status_code == 403
    admin.cookies.clear()
    assert admin.get("/api/v1/platform/organizations").status_code == 401

    # Institutional endpoints are unchanged: the owner still has no tenant access.
    assert owner.get(f"/api/v1/organizations/{alpha.organization.id}/members").status_code in (403, 404)


# --------------------------------------------------------------------------- C4


def test_metrics_match_the_underlying_records(sessions: Sessions) -> None:
    sup.make_tenant(sessions, "Metrics Alpha")
    otp_ready = _operator(sessions, LEGAL_EDITOR)  # verified email -> OTP sign-in ready (ACTIVE)
    pending_op = sup.run(
        sessions.kw["info"]["migrator"],
        platform_admin.add_operator,
        login_email=f"pending-{uuid4().hex[:8]}@platform.test",
        role_code=LEGAL_EDITOR,
    )
    owner = _owner(sessions)
    response = owner.get("/api/v1/platform/metrics")
    assert response.status_code == 200, response.text
    m = response.json()

    def count(statement: str) -> int:
        return sup.sql(sessions, statement)[0][0]

    assert m["registered_trusts"] == count("SELECT COUNT(*) FROM organization WHERE organization_type='TRUST'")
    assert m["registered_organizations"] == count("SELECT COUNT(*) FROM organization")
    assert m["registered_schools"] == count("SELECT COUNT(*) FROM school") == 2
    assert m["pending_onboarding"] == count(
        "SELECT COUNT(*) FROM organization WHERE onboarding_status='PENDING'"
    )
    assert m["pending_operator_activation"] >= 1  # pending_op (unverified, no credentials)
    assert m["pending_actions"] == m["pending_onboarding"] + m["pending_operator_activation"]
    assert m["active_operators"] >= 2  # owner + otp_ready
    assert "PENDING" in m["pending_actions_definition"]
    assert otp_ready and pending_op


# --------------------------------------------------------------------------- C5


def test_lifecycle_uses_the_registry_version_and_refuses_stale_or_unreasoned(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Lifecycle Alpha")
    org_id = tenant.organization.id
    owner = _owner(sessions)
    record = owner.get(f"/api/v1/platform/organizations/{org_id}").json()

    no_reason = owner.post(
        f"/api/v1/organizations/{org_id}/deactivate",
        json={"expected_row_version": record["row_version"]},
    )
    assert no_reason.status_code in (400, 422)

    security = _client_as(sessions, _operator(sessions, SECURITY))
    refused = security.post(
        f"/api/v1/organizations/{org_id}/deactivate",
        json={"expected_row_version": record["row_version"], "reason": "Synthetic test"},
    )
    assert refused.status_code == 403

    done = owner.post(
        f"/api/v1/organizations/{org_id}/deactivate",
        json={"expected_row_version": record["row_version"], "reason": "Synthetic contract ended"},
    )
    assert done.status_code == 200, done.text
    stale = owner.post(
        f"/api/v1/organizations/{org_id}/activate",
        json={"expected_row_version": record["row_version"], "reason": "Synthetic stale retry"},
    )
    assert stale.status_code == 409

    fresh = owner.get(f"/api/v1/platform/organizations/{org_id}").json()
    assert fresh["status"] == "INACTIVE" and fresh["row_version"] > record["row_version"]
    counts = owner.get("/api/v1/platform/organizations").json()["status_counts"]
    assert counts["INACTIVE"] == 1
    back = owner.post(
        f"/api/v1/organizations/{org_id}/activate",
        json={"expected_row_version": fresh["row_version"], "reason": "Synthetic renewal"},
    )
    assert back.status_code == 200, back.text
    actions = {
        r[0]
        for r in sup.sql(
            sessions,
            "SELECT action_code FROM platform_audit_event WHERE subject_kind='organization' AND subject_id=:i",
            i=org_id,
        )
    }
    assert {"organization.deactivated", "organization.activated"} <= actions


# --------------------------------------------------------------------------- C6


def test_operator_directory_and_last_owner_safeguard(sessions: Sessions) -> None:
    owner_id = sessions.kw["info"]["platform_owner"]
    editor = _operator(sessions, LEGAL_EDITOR, first_name="Asha", last_name="Rao")
    owner = _owner(sessions)
    listed = owner.get("/api/v1/platform/operators")
    assert listed.status_code == 200, listed.text
    body = listed.json()
    rows = {item["user_id"]: item for item in body["items"]}
    assert set(rows[owner_id]) == OPERATOR_KEYS  # no email, mobile, hash or token
    assert rows[owner_id]["is_owner"] and rows[owner_id]["roles"] == [OWNER]
    assert rows[owner_id]["activation_state"] == "ACTIVE"
    assert rows[editor]["is_owner"] is False
    assert (rows[editor]["first_name"], rows[editor]["last_name"]) == ("Asha", "Rao")
    assert rows[editor]["activation_state"] == "ACTIVE"
    assert (
        body["active"] + body["pending"] + body["inactive"] + body["no_roles"] == body["total"]
    )

    # The last active owner can be neither demoted nor deactivated.
    migrator = sessions.kw["info"]["migrator"]
    with pytest.raises(LastAdministrator):
        sup.run(migrator, platform_admin.revoke_operator_role, user_id=owner_id, role_code=OWNER)
    with pytest.raises(LastAdministrator):
        sup.run(migrator, platform_admin.set_operator_status, user_id=owner_id, status="INACTIVE")


# --------------------------------------------------------------------------- C7


def test_audit_reads_are_platform_only_filtered_and_redacted(sessions: Sessions) -> None:
    sup.make_tenant(sessions, "Audit Alpha")
    marker = str(uuid.uuid4())
    sup.sql(
        sessions,
        "INSERT INTO platform_audit_event (actor_type, actor_id, action_code, subject_kind, subject_id,"
        " outcome, changes_json, correlation_id) VALUES ('SYSTEM', NULL, 'platform.synthetic_probe',"
        " 'platform_operator', 1, 'SUCCESS', :c, :m)",
        c='{"password_hash": "x", "nested": {"session_token": "y", "login_email": "z", "kept": 1}}',
        m=marker,
    )
    owner = _owner(sessions)
    listed = owner.get("/api/v1/platform/audit-events", params={"search": marker})
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert len(items) == 1 and items[0]["category"] == "OPERATORS"
    assert "changes" not in items[0]
    detail = owner.get(f"/api/v1/platform/audit-events/{items[0]['id']}").json()
    assert detail["changes"] == {
        "password_hash": "[redacted]",
        "nested": {"session_token": "[redacted]", "login_email": "[redacted]", "kept": 1},
    }

    # Platform events only: the total is the platform table's, never the tenant's.
    total = owner.get("/api/v1/platform/audit-events").json()["total"]
    assert total == sup.sql(sessions, "SELECT COUNT(*) FROM platform_audit_event")[0][0]
    assert sup.sql(sessions, "SELECT COUNT(*) FROM audit_event")[0][0] > 0
    orgs = owner.get("/api/v1/platform/audit-events", params={"category": "ORGANIZATIONS"}).json()
    assert orgs["total"] >= 1 and all(i["action_code"].startswith("organization.") for i in orgs["items"])
    tomorrow = (date.today() + timedelta(days=2)).isoformat()
    assert owner.get("/api/v1/platform/audit-events", params={"from": tomorrow}).json()["total"] == 0
    assert owner.get("/api/v1/platform/audit-events", params={"category": "NOPE"}).status_code == 422
    summary = owner.get("/api/v1/platform/audit-events/summary").json()
    assert summary["audit_events"] == total and summary["operator_changes"] >= 1

    # Security operators read the audit too; tenant administrators do not.
    security = _client_as(sessions, _operator(sessions, SECURITY))
    assert security.get("/api/v1/platform/audit-events").status_code == 200
    editor = _client_as(sessions, _operator(sessions, LEGAL_EDITOR))
    assert editor.get("/api/v1/platform/audit-events").status_code == 403
    # Read-only: no write method exists on the resource.
    assert owner.delete(f"/api/v1/platform/audit-events/{items[0]['id']}").status_code == 405


# --------------------------------------------------------------------------- C1


def test_profile_name_self_service_admin_correction_and_provisioning(sessions: Sessions) -> None:
    editor_id = _operator(sessions, LEGAL_EDITOR)
    other_id = _operator(sessions, LEGAL_EDITOR, first_name="Leela", last_name="Menon")
    editor = _client_as(sessions, editor_id)

    changed = editor.patch("/api/v1/auth/me/profile", json={"first_name": " Amit ", "last_name": "Kadia"})
    assert changed.status_code == 200, changed.text
    me = editor.get("/api/v1/auth/me").json()["user"]
    assert (me["first_name"], me["last_name"]) == ("Amit", "Kadia")
    event = sup.sql(
        sessions,
        "SELECT actor_type, actor_id, changes_json FROM platform_audit_event"
        " WHERE action_code='user_account.profile_name_updated' AND subject_id=:u",
        u=editor_id,
    )
    assert len(event) == 1 and event[0][0] == "PLATFORM_OPERATOR" and event[0][1] == editor_id
    assert '"to": "Amit"' in event[0][2] and '"from": null' in event[0][2]

    # Only the two names: anything else is refused, and invalid names are rejected.
    assert editor.patch(
        "/api/v1/auth/me/profile",
        json={"first_name": "Amit", "last_name": "Kadia", "username": "taken"},
    ).status_code == 422
    assert editor.patch("/api/v1/auth/me/profile", json={"first_name": "<b>", "last_name": "K"}).status_code == 422
    assert editor.patch("/api/v1/auth/me/profile", json={"first_name": "", "last_name": "K"}).status_code == 422
    roles = editor.get("/api/v1/auth/me").json()["platform_roles"]
    assert roles == [LEGAL_EDITOR]
    other = sup.sql(sessions, "SELECT first_name, last_name FROM user_account WHERE id=:u", u=other_id)
    assert tuple(other[0]) == ("Leela", "Menon")  # provisioned with names, untouched

    # Administrative correction (migration identity), audited with before and after.
    migrator = sessions.kw["info"]["migrator"]
    sup.run(migrator, platform_admin.set_operator_name, user_id=other_id, first_name="Leela", last_name="Nair")
    after = sup.sql(sessions, "SELECT last_name FROM user_account WHERE id=:u", u=other_id)
    assert after[0][0] == "Nair"
    audited = sup.sql(
        sessions,
        "SELECT changes_json FROM platform_audit_event WHERE action_code='platform.operator_name_set'"
        " AND subject_id=:u",
        u=other_id,
    )
    assert len(audited) == 1 and '"from": "Menon"' in audited[0][0]
    with pytest.raises(NotFound):
        sup.run(migrator, platform_admin.set_operator_name, user_id=999999999, first_name="A", last_name="B")
    with pytest.raises(InvalidInput):
        sup.run(migrator, platform_admin.set_operator_name, user_id=other_id, first_name="1", last_name="B")


# --------------------------------------------------------------------------- C8


def test_support_grants_are_customer_given_and_only_listed_by_the_platform(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Support Alpha")
    support_user = _operator(sessions, SECURITY)
    bystander = _operator(sessions, SECURITY)
    grant = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_user,
        reason="Synthetic configuration review",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        expires_at=datetime.now(UTC) + timedelta(hours=2),
        correlation_id=str(uuid.uuid4()),
    )

    owner = _owner(sessions).get("/api/v1/platform/support-grants")
    assert owner.status_code == 200, owner.text
    owner = owner.json()
    assert owner["scope"] == "ALL" and owner["counts"]["ACTIVE"] == 1
    item = owner["items"][0]
    assert item["id"] == grant.id and item["state"] == "ACTIVE"
    assert item["operator_user_id"] == support_user and item["actions"] == ["organization.view"]

    own = _client_as(sessions, support_user).get("/api/v1/platform/support-grants").json()
    assert own["scope"] == "OWN" and [i["id"] for i in own["items"]] == [grant.id]
    assert _client_as(sessions, bystander).get("/api/v1/platform/support-grants").json()["items"] == []
    admin = _client_as(sessions, tenant.admin.user_id)
    assert admin.get("/api/v1/platform/support-grants").status_code == 403
    # Listing grants confers nothing: the owner still cannot read the tenant.
    assert _owner(sessions).get(f"/api/v1/organizations/{tenant.organization.id}/members").status_code in (403, 404)
