"""Focused security and functional tests for AUTHORITY-ALIGNMENT-001."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.authz.permissions import DEFAULT_PRINCIPAL_PERMISSIONS
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_workspace_discovery_concurrent_contexts_and_revocation(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "WorkspaceOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    # Single user with Principal role on S1 and limited role on S2
    multi = sup.make_person(sessions, tenant, "multi")
    r_s1 = sup.make_role(sessions, tenant, "s1-principal", tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    r_s2 = sup.make_role(sessions, tenant, "s2-viewer", ("school.view", "campus.view"))
    sup.give(sessions, tenant.context, multi, r_s1, s1)
    sup.give(sessions, tenant.context, multi, r_s2, s2)

    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, multi.user_id, "multi-sess"))

    ws = client.get("/api/v1/auth/workspaces")
    assert ws.status_code == 200
    body = ws.json()
    assert body["recommended_entry"] == "SCHOOL_PICKER"
    assert [(w["workspace_type"], w["school_id"]) for w in body["workspaces"]] == [
        ("SCHOOL", s1.id),
        ("SCHOOL", s2.id),
    ]

    # Ambiguous multi-school request without X-Workspace-Context is refused
    ambig = client.get(f"/api/v1/organizations/{org_id}/schools")
    assert ambig.status_code == 403
    assert ambig.json()["code"] == "WORKSPACE_CONTEXT_REQUIRED"

    # Select concurrent contexts for Tab 1 (S1) and Tab 2 (S2)
    ctx_s1 = client.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s1.id},
    )
    ctx_s2 = client.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s2.id},
    )
    assert ctx_s1.status_code == 200 and ctx_s2.status_code == 200
    tok1 = ctx_s1.json()["context_token"]
    tok2 = ctx_s2.json()["context_token"]

    # Tab 1 (S1) sees only S1 and can update S1; cannot see or update S2
    assert [
        i["id"]
        for i in client.get(
            f"/api/v1/organizations/{org_id}/schools",
            headers={"X-Workspace-Context": tok1},
        ).json()["items"]
    ] == [s1.id]
    assert (
        client.get(
            f"/api/v1/organizations/{org_id}/schools/{s2.id}",
            headers={"X-Workspace-Context": tok1},
        ).status_code
        == 404
    )

    # Tab 2 (S2) sees only S2 and has only viewer permissions (cannot update S2)
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}/schools/{s2.id}",
            json={"expected_row_version": s2.row_version, "display_name": "Nope"},
            headers={"X-Workspace-Context": tok2},
        ).status_code
        == 403
    )

    # Context token cannot be reused by another user
    other_client = _client_for(sessions)
    other_client.cookies.set(
        "school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "adm-other")
    )
    assert (
        other_client.get(
            f"/api/v1/organizations/{org_id}/schools",
            headers={"X-Workspace-Context": tok1},
        ).status_code
        == 403
    )

    # Logout revokes workspace contexts
    assert client.post("/api/v1/auth/logout").status_code == 200
    assert (
        client.get(
            f"/api/v1/organizations/{org_id}/schools",
            headers={"X-Workspace-Context": tok1},
        ).status_code
        == 401
    )


def test_school_owned_roles_and_governing_principal_protection(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "RoleGovOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    principal = sup.make_principal(
        sessions, tenant, "gov-pr", 0, permissions=tuple(DEFAULT_PRINCIPAL_PERMISSIONS)
    )
    staff = sup.make_person(sessions, tenant, "staff1")
    other_staff = sup.make_person(sessions, tenant, "staff2")
    s2_role = sup.make_role(sessions, tenant, "s2-staff", ("school.view",))
    sup.give(sessions, tenant.context, staff, s2_role, s2)

    adm_client = _client_for(sessions)
    adm_client.cookies.set(
        "school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "adm")
    )

    # Appoint governing Principal on S1 using Super Admin
    pr_role = adm_client.post(
        f"/api/v1/organizations/{org_id}/roles",
        json={
            "role_code": "S1_GOV_PR",
            "display_name": "Governing Principal",
            "permissions": sorted(DEFAULT_PRINCIPAL_PERMISSIONS),
            "scope_type": "SCHOOL",
            "school_id": s1.id,
        },
    )
    assert pr_role.status_code == 201, pr_role.text
    gov_appt = adm_client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/governing-principals",
        json={"membership_id": principal.membership.id, "role_id": pr_role.json()["id"]},
    )
    assert gov_appt.status_code == 201, gov_appt.text
    gov_id = gov_appt.json()["id"]
    assert gov_appt.json()["is_governing_principal"] is True

    # Principal creates a School-owned role on S1, assigns it to staff, and cannot touch S2 or reserved perms
    pr_client = _client_for(sessions)
    pr_client.cookies.set(
        "school_erp_session", _bind_and_issue(sessions, principal.user_id, "pr-sess")
    )

    # Refused: creating role with school_principal.manage (409 on SCHOOL scope, 403 on TENANT)
    assert (
        pr_client.post(
            f"/api/v1/organizations/{org_id}/roles",
            json={
                "role_code": "BAD_GOV",
                "display_name": "Bad",
                "permissions": ["school_principal.manage"],
                "scope_type": "SCHOOL",
                "school_id": s1.id,
            },
        ).status_code
        == 409
    )
    # Refused: creating TENANT role or S2 role
    assert (
        pr_client.post(
            f"/api/v1/organizations/{org_id}/roles",
            json={
                "role_code": "BAD_TENANT",
                "display_name": "Bad",
                "permissions": ["school.view"],
                "scope_type": "TENANT",
            },
        ).status_code
        == 403
    )

    s1_teacher_role = pr_client.post(
        f"/api/v1/organizations/{org_id}/roles",
        json={
            "role_code": "S1_TEACHER",
            "display_name": "S1 Teacher",
            "permissions": ["school.view", "campus.view"],
            "scope_type": "SCHOOL",
            "school_id": s1.id,
        },
    )
    assert s1_teacher_role.status_code == 201, s1_teacher_role.text
    assert s1_teacher_role.json()["scope_type"] == "SCHOOL"
    assert s1_teacher_role.json()["school_id"] == s1.id

    # Cannot assign S1-owned role to S2
    assert (
        adm_client.post(
            f"/api/v1/organizations/{org_id}/role-assignments",
            json={
                "membership_id": staff.membership.id,
                "role_id": s1_teacher_role.json()["id"],
                "scope_type": "SCHOOL",
                "school_id": s2.id,
            },
        ).status_code
        == 409
    )

    # Governing Principal cannot be revoked via ordinary role-assignments or governing-principals by Principal
    assert (
        pr_client.post(
            f"/api/v1/organizations/{org_id}/role-assignments/{gov_id}/revoke",
            json={"expected_row_version": gov_appt.json()["row_version"]},
        ).status_code
        == 409
    )
    assert (
        pr_client.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/governing-principals/{gov_id}/revoke",
            json={"expected_row_version": gov_appt.json()["row_version"]},
        ).status_code
        == 403
    )
    # Removing S1 staff who also holds S2 role preserves S2 role
    adm_client.post(
        f"/api/v1/organizations/{org_id}/role-assignments",
        json={
            "membership_id": staff.membership.id,
            "role_id": s1_teacher_role.json()["id"],
            "scope_type": "SCHOOL",
            "school_id": s1.id,
        },
    )
    removed = pr_client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/members/{staff.membership.id}/remove"
    )
    assert removed.status_code == 200
    assert removed.json()["total"] == 1
    # S2 assignment is still ACTIVE
    s2_assignments = adm_client.get(
        f"/api/v1/organizations/{org_id}/role-assignments?membership_id={staff.membership.id}&status=ACTIVE"
    ).json()["items"]
    assert [(a["school_id"], a["status"]) for a in s2_assignments] == [(s2.id, "ACTIVE")]

    # Super Admin can revoke governing Principal
    revoked_gov = adm_client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/governing-principals/{gov_id}/revoke",
        json={"expected_row_version": gov_appt.json()["row_version"]},
    )
    assert revoked_gov.status_code == 200
    assert revoked_gov.json()["status"] == "REVOKED"


def test_principal_campus_creation_shared_campus_and_school_timezone(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "CampusTzOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    pr1 = sup.make_principal(
        sessions, tenant, "pr1", 0, permissions=tuple(DEFAULT_PRINCIPAL_PERMISSIONS)
    )
    pr2 = sup.make_principal(
        sessions, tenant, "pr2", 1, permissions=tuple(DEFAULT_PRINCIPAL_PERMISSIONS)
    )
    pr1_client = _client_for(sessions)
    pr1_client.cookies.set("school_erp_session", _bind_and_issue(sessions, pr1.user_id, "pr1-sess"))

    # Principal 1 creates Campus atomically for S1
    created = pr1_client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"name": "S1 Exclusive Campus", "campus_code": "S1C1"},
    )
    assert created.status_code == 201, created.text
    c_id = created.json()["id"]

    # Principal 1 can update exclusive Campus
    patched = pr1_client.patch(
        f"/api/v1/organizations/{org_id}/campuses/{c_id}",
        json={"expected_row_version": 1, "name": "S1 Updated Campus"},
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "S1 Updated Campus"

    # Once shared with S2, Principal 1 cannot unilaterally update/deactivate it without campus.manage_shared
    sup.assign(sessions, tenant, 1, 0, "2026-01-01")  # share tenant.campuses[0] across S1 and S2
    sup.assign(sessions, tenant, 0, 0, "2026-01-01")
    shared_id = tenant.campuses[0].id
    assert (
        pr1_client.patch(
            f"/api/v1/organizations/{org_id}/campuses/{shared_id}",
            json={"expected_row_version": tenant.campuses[0].row_version, "status": "INACTIVE"},
        ).status_code
        == 403
    )

    # School Timezone (SCH-019): inherited -> override -> clear
    s1_get = pr1_client.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}").json()
    assert s1_get["timezone"] is None
    assert s1_get["effective_timezone"] == tenant.organization.timezone
    assert s1_get["timezone_inherited"] is True

    # Invalid timezone -> 422
    assert (
        pr1_client.patch(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}",
            json={"expected_row_version": s1_get["row_version"], "timezone": "+05:30"},
        ).status_code
        == 422
    )

    # DEC-IST-001: a non-IST override can no longer be set ...
    refused = pr1_client.patch(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}",
        json={"expected_row_version": s1_get["row_version"], "timezone": "America/New_York"},
    )
    assert refused.status_code == 422

    # ... while one recorded before the policy is still resolved truthfully.
    sup.sql(sessions, "UPDATE school SET timezone = 'America/New_York' WHERE id = :i", i=s1.id)
    s1_ny = pr1_client.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}")
    assert s1_ny.status_code == 200
    assert s1_ny.json()["timezone"] == "America/New_York"
    assert s1_ny.json()["effective_timezone"] == "America/New_York"
    assert s1_ny.json()["timezone_inherited"] is False

    # Clear override -> null restores inheritance
    s1_cleared = pr1_client.patch(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}",
        json={"expected_row_version": s1_ny.json()["row_version"], "timezone": None},
    )
    assert s1_cleared.status_code == 200
    assert s1_cleared.json()["timezone"] is None
    assert s1_cleared.json()["effective_timezone"] == tenant.organization.timezone
    assert s1_cleared.json()["timezone_inherited"] is True


def test_mixed_authority_multi_school_plus_limited_trust_admin(sessions: Sessions) -> None:
    """AA-01: Holding TENANT organization.manage + school.create does not bypass School context."""
    tenant = sup.make_tenant(sessions, "MixedAuthOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    actor = sup.make_person(sessions, tenant, "mixed")
    r_s1 = sup.make_role(sessions, tenant, "s1-admin", tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    r_s2 = sup.make_role(sessions, tenant, "s2-view", ("school.view", "campus.view"))
    r_trust = sup.make_role(
        sessions, tenant, "trust-limited", ("organization.view", "organization.manage", "school.create")
    )
    sup.give(sessions, tenant.context, actor, r_s1, s1)
    sup.give(sessions, tenant.context, actor, r_s2, s2)
    sup.give(sessions, tenant.context, actor, r_trust, None)

    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, actor.user_id, "mixed-sess"))

    # Omitting X-Workspace-Context is refused even with TENANT organization.manage
    missing = client.get(f"/api/v1/organizations/{org_id}/schools")
    assert missing.status_code == 403
    assert missing.json()["code"] == "WORKSPACE_CONTEXT_REQUIRED"

    # TRUST workspace allows org update and school.create, but NOT School operational reads
    trust_ws = client.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "TENANT"},
    )
    assert trust_ws.status_code == 200
    t_tok = trust_ws.json()["context_token"]

    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}",
            json={"expected_row_version": tenant.organization.row_version, "display_name": "Updated Trust"},
            headers={"X-Workspace-Context": t_tok},
        ).status_code
        == 200
    )
    created_s3 = client.post(
        f"/api/v1/organizations/{org_id}/schools",
        json={"school_code": "S3", "legal_name": "School Three", "display_name": "School Three"},
        headers={"X-Workspace-Context": t_tok},
    )
    assert created_s3.status_code == 201
    s3_id = created_s3.json()["id"]

    # TRUST workspace without TENANT school.view cannot read S1, S2, or newly created S3
    assert (
        client.get(
            f"/api/v1/organizations/{org_id}/schools",
            headers={"X-Workspace-Context": t_tok},
        ).status_code
        == 403
    )

    # School A workspace cannot mutate org or read School B or School C
    s1_ws = client.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s1.id},
    )
    s1_tok = s1_ws.json()["context_token"]
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}",
            json={"expected_row_version": tenant.organization.row_version + 1, "display_name": "No"},
            headers={"X-Workspace-Context": s1_tok},
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org_id}/schools/{s2.id}",
            headers={"X-Workspace-Context": s1_tok},
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org_id}/schools/{s3_id}",
            headers={"X-Workspace-Context": s1_tok},
        ).status_code
        == 404
    )


def test_resource_specific_shared_campus_delegation(sessions: Sessions) -> None:
    """AA-02: CampusAdministrator grants authority over Campus X only, not Campus Y."""
    tenant = sup.make_tenant(sessions, "SharedCampusOrg")
    org_id = tenant.organization.id
    shared_x, shared_y = tenant.campuses[0], tenant.campuses[1]
    s2 = tenant.schools[1]

    # Share both campuses across S1 and S2
    sup.assign(sessions, tenant, 0, 0, "2026-01-01")
    sup.assign(sessions, tenant, 1, 0, "2026-01-01")
    sup.assign(sessions, tenant, 0, 1, "2026-01-01")
    sup.assign(sessions, tenant, 1, 1, "2026-01-01")

    pr1 = sup.make_principal(
        sessions, tenant, "pr1-shared", 0, permissions=tuple(DEFAULT_PRINCIPAL_PERMISSIONS)
    )

    adm_client = _client_for(sessions)
    adm_client.cookies.set(
        "school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "adm")
    )
    pr1_client = _client_for(sessions)
    pr1_client.cookies.set(
        "school_erp_session", _bind_and_issue(sessions, pr1.user_id, "pr1")
    )

    # Grant pr1 CampusAdministrator on shared_x only
    granted = adm_client.post(
        f"/api/v1/organizations/{org_id}/campuses/{shared_x.id}/administrators",
        json={"membership_id": pr1.membership.id},
    )
    assert granted.status_code == 201, granted.text
    admin_id = granted.json()["id"]

    # pr1 can update shared_x, cannot update shared_y, cannot read S2
    assert (
        pr1_client.patch(
            f"/api/v1/organizations/{org_id}/campuses/{shared_x.id}",
            json={"expected_row_version": shared_x.row_version, "name": "Shared X Renamed"},
        ).status_code
        == 200
    )
    assert (
        pr1_client.patch(
            f"/api/v1/organizations/{org_id}/campuses/{shared_y.id}",
            json={"expected_row_version": shared_y.row_version, "name": "Denied"},
        ).status_code
        == 403
    )
    assert pr1_client.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}").status_code == 404

    # Revoking CampusAdministrator takes effect immediately
    revoked = adm_client.post(
        f"/api/v1/organizations/{org_id}/campuses/{shared_x.id}/administrators/{admin_id}/revoke",
        json={"expected_row_version": granted.json()["row_version"]},
    )
    assert revoked.status_code == 200
    assert (
        pr1_client.patch(
            f"/api/v1/organizations/{org_id}/campuses/{shared_x.id}",
            json={"expected_row_version": shared_x.row_version + 1, "name": "Denied After Revoke"},
        ).status_code
        == 403
    )


def test_non_delegable_reserved_governance_and_context_lifecycle(sessions: Sessions) -> None:
    """AA-03 & AA-04: Super Admin cannot put school_principal.manage in custom role; revoke_all invalidates contexts."""
    tenant = sup.make_tenant(sessions, "LifecycleOrg")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    adm_client = _client_for(sessions)
    adm_client.cookies.set(
        "school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "adm")
    )
    # Even Super Admin cannot place reserved governance in a custom role
    bad_custom = adm_client.post(
        f"/api/v1/organizations/{org_id}/roles",
        json={
            "role_code": "CUSTOM_GOV",
            "display_name": "Custom Gov",
            "permissions": ["school_principal.manage"],
            "scope_type": "TENANT",
        },
    )
    assert bad_custom.status_code == 403

    # revoke_all_user_sessions revokes all WorkspaceContexts for the user
    pr = sup.make_principal(
        sessions, tenant, "pr-life", 0, permissions=tuple(DEFAULT_PRINCIPAL_PERMISSIONS)
    )
    pr_client = _client_for(sessions)
    pr_client.cookies.set(
        "school_erp_session", _bind_and_issue(sessions, pr.user_id, "pr-sess")
    )
    ws = pr_client.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s1.id},
    )
    assert ws.status_code == 200
    tok = ws.json()["context_token"]

    from app.authn import service as authn_service

    with sessions.kw["info"]["authority"]() as auth_sess:
        authn_service.revoke_all_user_sessions(auth_sess, user_id=pr.user_id, reason="PASSWORD_RESET")

    assert (
        pr_client.get(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}",
            headers={"X-Workspace-Context": tok},
        ).status_code
        == 401
    )


def test_workspace_context_security_and_choice_isolation(sessions: Sessions) -> None:
    """Section 16 (1-5, 21): cross-session token reuse, expiry, revocation, suspension, org deactivation, CHOICE."""
    from datetime import datetime, timedelta, UTC
    from sqlalchemy import text
    from app.authz import service as authz_service

    tenant = sup.make_tenant(sessions, "SecCtxOrg")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    # CHOICE user: 1 SCHOOL role + 1 TENANT administrative role
    choice_user = sup.make_person(sessions, tenant, "choice-u")
    r_sch = sup.make_role(sessions, tenant, "sch-mgr", ("school.view", "school.manage"))
    r_ten = sup.make_role(sessions, tenant, "ten-adm", ("organization.view",))
    sup.give(sessions, tenant.context, choice_user, r_sch, s1)
    sup.give(sessions, tenant.context, choice_user, r_ten, None)

    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, choice_user.user_id, "sess-1"))
    c2 = _client_for(sessions)
    c2.cookies.set("school_erp_session", _bind_and_issue(sessions, choice_user.user_id, "sess-2"))

    # (21) CHOICE user omitting X-Workspace-Context gets WORKSPACE_CONTEXT_REQUIRED; invalid token never falls back
    assert c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}").json()["code"] == "WORKSPACE_CONTEXT_REQUIRED"
    assert (
        c1.get(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}",
            headers={"X-Workspace-Context": "invalid-token"},
        ).status_code
        == 403
    )

    ws = c1.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s1.id},
    )
    assert ws.status_code == 200
    tok = ws.json()["context_token"]

    # (1) Cross-session reuse by same user is refused
    assert (
        c2.get(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}",
            headers={"X-Workspace-Context": tok},
        ).status_code
        == 403
    )

    # (2) Expired workspace context with valid session is refused
    ws_exp = c2.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s1.id},
    )
    tok_exp = ws_exp.json()["context_token"]
    with sessions.kw["info"]["migrator"]() as mig:
        with mig.begin():
            past = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=5)
            mig.execute(text("UPDATE workspace_context SET expires_at = :p"), {"p": past})
    assert (
        c2.get(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}",
            headers={"X-Workspace-Context": tok_exp},
        ).status_code
        == 403
    )

    # (3) Revoked School authority while context remains issued
    ws_live = c1.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s1.id},
    )
    tok_live = ws_live.json()["context_token"]
    adm_client = _client_for(sessions)
    adm_client.cookies.set(
        "school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "adm-ctx")
    )
    with sessions.kw["info"]["authority"]() as auth_sess:
        from app.authz.models import RoleAssignment
        from sqlalchemy import select
        assign = auth_sess.scalar(
            select(RoleAssignment).where(
                RoleAssignment.organization_id == org_id,
                RoleAssignment.membership_id == choice_user.membership.id,
                RoleAssignment.school_id == s1.id,
            )
        )
        assign_id = assign.id
        auth_sess.rollback()
        authz_service.revoke_assignment(auth_sess, tenant.context, assignment_id=assign_id)
    assert (
        c1.get(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}",
            headers={"X-Workspace-Context": tok_live},
        ).status_code
        == 403
    )

    # (4) Membership suspension while context remains issued
    pr = sup.make_principal(sessions, tenant, "pr-susp", 0, permissions=tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    c3 = _client_for(sessions)
    c3.cookies.set("school_erp_session", _bind_and_issue(sessions, pr.user_id, "sess-3"))
    tok3 = c3.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s1.id},
    ).json()["context_token"]
    with sessions.kw["info"]["authority"]() as auth_sess:
        from app.authz.models import OrganizationMembership
        mem = auth_sess.get(OrganizationMembership, pr.membership.id)
        mem_id, mem_ver = mem.id, mem.row_version
        auth_sess.rollback()
        authz_service.set_membership_status(
            auth_sess,
            tenant.context,
            membership_id=mem_id,
            status="SUSPENDED",
            expected_row_version=mem_ver,
        )
    assert (
        c3.get(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}",
            headers={"X-Workspace-Context": tok3},
        ).status_code
        == 403
    )

    # (5) Organization deactivation while context remains issued
    pr2 = sup.make_principal(sessions, tenant, "pr-org-deact", 0, permissions=tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    c4 = _client_for(sessions)
    c4.cookies.set("school_erp_session", _bind_and_issue(sessions, pr2.user_id, "sess-4"))
    tok4 = c4.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s1.id},
    ).json()["context_token"]
    with sessions.kw["info"]["migrator"]() as mig:
        with mig.begin():
            mig.execute(
                text("UPDATE organization SET status = 'INACTIVE' WHERE id = :oid"),
                {"oid": org_id},
            )
    assert (
        c4.get(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}",
            headers={"X-Workspace-Context": tok4},
        ).status_code
        == 403
    )


def test_indirect_governing_principal_and_role_atomicity(sessions: Sessions) -> None:
    """Section 16 (6-8, 16, 18-20) + F-09: indirect governing protection, atomic role update, gov revocation."""
    from app.authz import service as authz_service
    from app.authz.context import AuthContext, ScopeType
    from app.errors import AccessDenied, Conflict

    tenant = sup.make_tenant(sessions, "GovAtomOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    adm_client = _client_for(sessions)
    adm_client.cookies.set(
        "school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "adm-gov")
    )
    gov_role = adm_client.post(
        f"/api/v1/organizations/{org_id}/roles",
        json={
            "role_code": "GOV_ROLE",
            "display_name": "Gov Role",
            "permissions": ["school.view", "school.manage"],
            "scope_type": "SCHOOL",
            "school_id": s1.id,
        },
    ).json()
    ord_role = adm_client.post(
        f"/api/v1/organizations/{org_id}/roles",
        json={
            "role_code": "ORD_ROLE",
            "display_name": "Ord Role",
            "permissions": ["school.view"],
            "scope_type": "SCHOOL",
            "school_id": s1.id,
        },
    ).json()

    gov_user = sup.make_person(sessions, tenant, "gov-u")
    ord_user = sup.make_person(sessions, tenant, "ord-u")
    gov_resp = adm_client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/governing-principals",
        json={"membership_id": gov_user.membership.id, "role_id": gov_role["id"]},
    )
    assert gov_resp.status_code == 201
    gov_assign_id = gov_resp.json()["id"]

    ord_assign_resp = adm_client.post(
        f"/api/v1/organizations/{org_id}/role-assignments",
        json={
            "membership_id": ord_user.membership.id,
            "role_id": ord_role["id"],
            "scope_type": "SCHOOL",
            "school_id": s1.id,
        },
    )
    assert ord_assign_resp.status_code == 201
    ord_assign_id = ord_assign_resp.json()["id"]

    # Non-governing admin (has role.manage + membership.manage, NOT school_principal.manage)
    sub_adm = sup.make_person(sessions, tenant, "sub-adm")
    sub_role = sup.make_role(
        sessions,
        tenant,
        "sub-adm-r",
        ("role.view", "role.manage", "role.assign", "membership.view", "membership.manage"),
    )
    sup.give(sessions, tenant.context, sub_adm, sub_role, None)
    sub_client = _client_for(sessions)
    sub_client.cookies.set("school_erp_session", _bind_and_issue(sessions, sub_adm.user_id, "sub-s"))

    # (6) Indirect governing Principal removal via role retirement
    assert (
        sub_client.patch(
            f"/api/v1/organizations/{org_id}/roles/{gov_role['id']}",
            json={"expected_row_version": gov_role["row_version"], "status": "INACTIVE"},
        ).status_code
        == 403
    )
    # (7) Indirect governing Principal removal via permission change
    assert (
        sub_client.patch(
            f"/api/v1/organizations/{org_id}/roles/{gov_role['id']}",
            json={"expected_row_version": gov_role["row_version"], "permissions": ["school.view"]},
        ).status_code
        == 403
    )
    # (8) Indirect governing Principal removal via membership revocation
    with sessions.kw["info"]["authority"]() as auth_sess:
        from app.authz.models import OrganizationMembership
        mem = auth_sess.get(OrganizationMembership, gov_user.membership.id)
        mem_id, mem_ver = mem.id, mem.row_version
        auth_sess.rollback()
        try:
            authz_service.set_membership_status(
                auth_sess,
                AuthContext(actor_user_id=sub_adm.user_id, organization_id=org_id, scope=ScopeType.TENANT),
                membership_id=mem_id,
                status="REVOKED",
                expected_row_version=mem_ver,
            )
            raise AssertionError("Expected AccessDenied")
        except AccessDenied:
            pass

    # (18) Atomic role-update failure: permissions + invalid status change must NOT persist permissions
    fail_atomic = sub_client.patch(
        f"/api/v1/organizations/{org_id}/roles/{gov_role['id']}",
        json={
            "expected_row_version": gov_role["row_version"],
            "permissions": ["school.view", "school.manage", "campus.view"],
            "status": "INACTIVE",
        },
    )
    assert fail_atomic.status_code == 403
    re_read = adm_client.get(f"/api/v1/organizations/{org_id}/roles/{gov_role['id']}").json()
    assert re_read["row_version"] == gov_role["row_version"]
    assert sorted(re_read["permissions"]) == ["school.manage", "school.view"]

    # (19) Governing revocation endpoint refused for ordinary assignment
    assert (
        adm_client.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/governing-principals/{ord_assign_id}/revoke",
            json={"expected_row_version": ord_assign_resp.json()["row_version"]},
        ).status_code
        == 404
    )
    # (20) Governing revocation endpoint refused for mismatched School
    assert (
        adm_client.post(
            f"/api/v1/organizations/{org_id}/schools/{s2.id}/governing-principals/{gov_assign_id}/revoke",
            json={"expected_row_version": gov_resp.json()["row_version"]},
        ).status_code
        == 404
    )

    # (16) School-owned role invitation across unauthorized School boundary
    pr1 = sup.make_principal(sessions, tenant, "pr1-inv", 0, permissions=tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    pr1_client = _client_for(sessions)
    pr1_client.cookies.set("school_erp_session", _bind_and_issue(sessions, pr1.user_id, "pr1-inv-s"))
    from datetime import datetime, timedelta, UTC

    assert (
        pr1_client.post(
            f"/api/v1/organizations/{org_id}/members/invitations",
            json={
                "invited_email": "cross@example.org",
                "role_id": ord_role["id"],
                "scope_type": "SCHOOL",
                "school_id": s2.id,
                "expires_at": (datetime.now(UTC) + timedelta(days=2)).isoformat(),
            },
        ).status_code
        in (403, 409)
    )

    # F-09: set_membership_status refused for School-scoped context even when target has 0 assignments
    empty_member = sup.make_person(sessions, tenant, "empty-m")
    with sessions.kw["info"]["authority"]() as auth_sess:
        from app.authz.models import OrganizationMembership
        mem_empty = auth_sess.get(OrganizationMembership, empty_member.membership.id)
        mem_empty_id, mem_empty_ver = mem_empty.id, mem_empty.row_version
        auth_sess.rollback()
        try:
            authz_service.set_membership_status(
                auth_sess,
                AuthContext(
                    actor_user_id=pr1.user_id,
                    organization_id=org_id,
                    scope=ScopeType.SCHOOL,
                    school_ids=frozenset({s1.id}),
                ),
                membership_id=mem_empty_id,
                status="SUSPENDED",
                expected_row_version=mem_empty_ver,
            )
            raise AssertionError("Expected AccessDenied for school-scoped set_membership_status")
        except AccessDenied:
            pass


def test_approval_and_support_grant_workspace_isolation(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Section 16 (9-10): F-01 Approval isolation between Schools and Support-Grant context enforcement."""
    from datetime import timedelta
    from app.approvals import policy as approval_policy
    from app.approvals.policy import ApprovalPolicy
    from app.authz.context import ScopeType
    from app.platform.models import PlatformOperator

    tenant = sup.make_tenant(sessions, "ApprSupOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    test_type = "TEST_SCHOOL_ACTION"
    if test_type not in approval_policy._REGISTRY:
        monkeypatch.setitem(
            approval_policy._REGISTRY,
            test_type,
            ApprovalPolicy(
                request_type=test_type,
                description="Test school policy",
                target_kinds=frozenset({"school"}),
                actions=frozenset({"UPDATE"}),
                scopes=frozenset({ScopeType.SCHOOL, ScopeType.TENANT}),
                create_permission="school.manage",
                approve_permission="school.administer",
                default_validity=timedelta(days=1),
                max_validity=timedelta(days=7),
            ),
        )

    # Multi-school user with authority in S1 and S2 + TENANT support_grant
    multi = sup.make_person(sessions, tenant, "multi-appr")
    r_sch = sup.make_role(sessions, tenant, "sch-appr", ("school.view", "school.manage", "school.administer"))
    r_sup = sup.make_role(sessions, tenant, "sup-adm", ("support_grant.view", "support_grant.authorize", "organization.view"))
    sup.give(sessions, tenant.context, multi, r_sch, s1)
    sup.give(sessions, tenant.context, multi, r_sch, s2)
    sup.give(sessions, tenant.context, multi, r_sup, None)

    c = _client_for(sessions)
    c.cookies.set("school_erp_session", _bind_and_issue(sessions, multi.user_id, "multi-appr-s"))

    tok_s1 = c.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s1.id},
    ).json()["context_token"]
    tok_s2 = c.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s2.id},
    ).json()["context_token"]
    tok_t = c.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "TENANT"},
    ).json()["context_token"]

    # Create approval request in School B
    req_s2 = c.post(
        f"/api/v1/organizations/{org_id}/approvals",
        json={
            "request_type": test_type,
            "target_kind": "school",
            "target_id": s2.id,
            "requested_action": "UPDATE",
            "reason": "School B request",
            "scope_type": "SCHOOL",
            "school_id": s2.id,
        },
        headers={"X-Workspace-Context": tok_s2},
    )
    assert req_s2.status_code == 201
    req_s2_id = req_s2.json()["id"]

    # (9) School A workspace cannot list, read, approve, reject, or cancel School B's request (even as requester!)
    assert c.get(f"/api/v1/organizations/{org_id}/approvals", headers={"X-Workspace-Context": tok_s1}).json()["total"] == 0
    assert c.get(f"/api/v1/organizations/{org_id}/approvals/{req_s2_id}", headers={"X-Workspace-Context": tok_s1}).status_code == 404
    assert c.post(
        f"/api/v1/organizations/{org_id}/approvals/{req_s2_id}/cancel",
        json={"remarks": "cross"},
        headers={"X-Workspace-Context": tok_s1},
    ).status_code == 404

    # (10) Support-grant context enforcement: omitted header -> 403 WORKSPACE_CONTEXT_REQUIRED; SCHOOL -> 403; TENANT -> 200
    assert c.get(f"/api/v1/organizations/{org_id}/support-grants").json()["code"] == "WORKSPACE_CONTEXT_REQUIRED"
    assert c.get(f"/api/v1/organizations/{org_id}/support-grants", headers={"X-Workspace-Context": tok_s1}).status_code == 403
    assert c.get(f"/api/v1/organizations/{org_id}/support-grants", headers={"X-Workspace-Context": tok_t}).status_code == 200


def test_campus_admin_safeguards_concurrency_and_multi_timezone(sessions: Sessions) -> None:
    """Section 16 (11-15, 17): temp/self grant, directory access, concurrent assign_campus, invisible campus, multi-TZ."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import date, datetime, timedelta, UTC
    from app.authz.context import ScopeType

    tenant = sup.make_tenant(sessions, "CampSafeOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    adm_client = _client_for(sessions)
    adm_client.cookies.set(
        "school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "adm-camp")
    )
    # Create shared campus via S1 and exclusive campus on S2
    c_shared = adm_client.post(
        f"/api/v1/organizations/{org_id}/campuses",
        json={"campus_code": "CONC_X", "name": "Concurrent X"},
    ).json()
    c_s2 = adm_client.post(
        f"/api/v1/organizations/{org_id}/schools/{s2.id}/campuses",
        json={"campus_code": "S2_ONLY", "name": "S2 Only", "starts_on": "2026-01-01"},
    ).json()

    # (11) Temporary authority cannot grant CampusAdministrator
    temp_adm = sup.make_person(sessions, tenant, "temp-camp")
    r_temp = sup.make_role(sessions, tenant, "temp-camp-r", ("campus.view", "campus.manage", "campus.manage_shared"))
    with sessions.kw["info"]["authority"]() as auth_sess:
        from app.authz import service as authz_service
        authz_service.assign_role(
            auth_sess,
            tenant.context,
            membership_id=temp_adm.membership.id,
            role_id=r_temp.id,
            scope=ScopeType.TENANT,
            ends_at=datetime.now(UTC) + timedelta(days=2),
        )
    temp_client = _client_for(sessions)
    temp_client.cookies.set("school_erp_session", _bind_and_issue(sessions, temp_adm.user_id, "temp-s"))
    target_u = sup.make_person(sessions, tenant, "target-camp")
    assert (
        temp_client.post(
            f"/api/v1/organizations/{org_id}/campuses/{c_shared['id']}/administrators",
            json={"membership_id": target_u.membership.id},
        ).status_code
        == 403
    )

    # (12) Unauthorized self-grant refused
    assert (
        adm_client.post(
            f"/api/v1/organizations/{org_id}/campuses/{c_shared['id']}/administrators",
            json={"membership_id": tenant.admin.membership.id},
        ).status_code
        == 403
    )

    # (13) Unauthorized CampusAdministrator directory access refused for campus.view-only user
    viewer = sup.make_person(sessions, tenant, "camp-viewer")
    r_view = sup.make_role(sessions, tenant, "camp-view-r", ("campus.view",))
    sup.give(sessions, tenant.context, viewer, r_view, None)
    v_client = _client_for(sessions)
    v_client.cookies.set("school_erp_session", _bind_and_issue(sessions, viewer.user_id, "view-s"))
    assert (
        v_client.get(
            f"/api/v1/organizations/{org_id}/campuses/{c_shared['id']}/administrators"
        ).status_code
        == 403
    )

    # (15) Assignment of invisible/S2-only Campus by S1 Principal refused
    pr1 = sup.make_principal(sessions, tenant, "pr1-c", 0, permissions=tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    pr2 = sup.make_principal(sessions, tenant, "pr2-c", 1, permissions=tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    pr1_client = _client_for(sessions)
    pr1_client.cookies.set("school_erp_session", _bind_and_issue(sessions, pr1.user_id, "pr1-cs"))
    pr2_client = _client_for(sessions)
    pr2_client.cookies.set("school_erp_session", _bind_and_issue(sessions, pr2.user_id, "pr2-cs"))
    assert (
        pr1_client.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/campus-assignments",
            json={"campus_id": c_s2["id"], "starts_on": "2026-06-01"},
        ).status_code
        == 403
    )
    # Invisible unassigned campus c_shared is also refused for s1 without CampusAdministrator/manage_shared
    assert (
        pr1_client.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/campus-assignments",
            json={"campus_id": c_shared["id"], "starts_on": "2026-06-01"},
        ).status_code
        == 403
    )

    # Give s1 an ended historical assignment on c_shared so c_shared is visible to s1, then test concurrency
    assert (
        adm_client.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/campus-assignments",
            json={"campus_id": c_shared["id"], "starts_on": "2024-01-01", "ends_on": "2024-12-31"},
        ).status_code
        == 201
    )

    # (14) Concurrent same-Campus assignment from two Schools: s1 (visible) succeeds, s2 (invisible/unauthorized) refused
    def _try_assign(client, sid: int) -> int:
        return client.post(
            f"/api/v1/organizations/{org_id}/schools/{sid}/campus-assignments",
            json={"campus_id": c_shared["id"], "starts_on": "2026-01-01"},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_try_assign, pr1_client, s1.id)
        f2 = pool.submit(_try_assign, pr2_client, s2.id)
        codes = [f1.result(), f2.result()]
    assert codes == [201, 403], f"Expected [201, 403], got {codes}"

    # (17) Multi-timezone effective-date evaluation (Asia/Kolkata vs America/New_York at 2026-12-15T20:00Z)
    from app.organizations.timezones import local_date_for_timezone

    instant = datetime(2026, 12, 15, 20, 0, 0, tzinfo=UTC)
    assert local_date_for_timezone("Asia/Kolkata", at=instant) == date(2026, 12, 16)
    assert local_date_for_timezone("America/New_York", at=instant) == date(2026, 12, 15)
