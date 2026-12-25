"""Focused disposable MariaDB integration tests for SCHOOL-FOUNDATION-005."""

from __future__ import annotations


import pytest
from sqlalchemy import select

from app.audit.models import AuditEvent
from app.authz.context import ScopeType
from app.authz.permissions import DEFAULT_PRINCIPAL_PERMISSIONS
from app.authz.workspaces import select_workspace_context
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_sch020_policy_precedence_overrides_and_historical_resolution(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "PolicyOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    trust_admin = sup.make_person(sessions, tenant, "trust_pol")
    t_role = sup.make_role(sessions, tenant, "trust_pol_role", ("policy.view", "policy.manage"))
    sup.give(sessions, tenant.context, trust_admin, t_role)

    p1 = sup.make_person(sessions, tenant, "p1_pol")
    p2 = sup.make_person(sessions, tenant, "p2_pol")
    s_role = sup.make_role(sessions, tenant, "school_pol_role", tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    sup.give(sessions, tenant.context, p1, s_role, s1)
    sup.give(sessions, tenant.context, p2, s_role, s2)

    ct = _client_for(sessions)
    ct.cookies.set("school_erp_session", _bind_and_issue(sessions, trust_admin.user_id, "t-sess"))
    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, p1.user_id, "p1-sess"))
    c2 = _client_for(sessions)
    c2.cookies.set("school_erp_session", _bind_and_issue(sessions, p2.user_id, "p2-sess"))

    # 1. Starter definitions seeded; SYSTEM_ONLY cannot be overridden
    defs = ct.get(f"/api/v1/organizations/{org_id}/policy-definitions").json()["items"]
    assert len(defs) == 6
    sys_override = c1.post(
        f"/api/v1/organizations/{org_id}/policies",
        json={
            "policy_code": "security.audit_trail_required",
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "value_json": {"value": False},
            "change_reason": "Try disabling audit",
            "effective_from": "2026-04-01",
        },
    )
    assert sys_override.status_code == 403

    # 2. Unverified legal mandatory policy is refused
    unverified_legal = ct.post(
        f"/api/v1/organizations/{org_id}/policies",
        json={
            "policy_code": "legal.student_record_retention_years",
            "scope_type": "TENANT",
            "value_json": {"value": 15},
            "is_mandatory": True,
            "legal_verification_status": "UNVERIFIED",
            "change_reason": "Unverified legal claim",
            "effective_from": "2026-04-01",
        },
    )
    assert unverified_legal.status_code == 422

    # 3. Verified legal mandatory policy wins as MANDATORY_LEGAL
    verified_legal = ct.post(
        f"/api/v1/organizations/{org_id}/policies",
        json={
            "policy_code": "legal.student_record_retention_years",
            "scope_type": "TENANT",
            "value_json": {"value": 12},
            "is_mandatory": True,
            "legal_jurisdiction": "IN-GJ",
            "legal_source_ref": "PO-APPROVED-REF",
            "legal_verification_status": "VERIFIED",
            "change_reason": "PO verified retention",
            "effective_from": "2026-04-01",
        },
    )
    assert verified_legal.status_code == 201
    v_id = verified_legal.json()["id"]
    act = sup.activate_as_recorded(
        sessions, ct, f"/api/v1/organizations/{org_id}/policies/{v_id}/activate",
        "policy_version", v_id, json={"expected_row_version": 1},
    )
    assert act.status_code == 200
    resolved_legal = c1.get(
        f"/api/v1/organizations/{org_id}/policies/resolve",
        params={"policy_code": "legal.student_record_retention_years", "school_id": s1.id, "as_of": "2026-06-01"},
    )
    assert resolved_legal.status_code == 200
    assert resolved_legal.json()["precedence_tier"] == "MANDATORY_LEGAL"
    assert resolved_legal.json()["value_json"] == {"value": 12}

    # 4. Trust default -> School 1 override -> School 2 isolation -> Historical as_of
    td = ct.post(
        f"/api/v1/organizations/{org_id}/policies",
        json={
            "policy_code": "school.attendance_cutoff_grace_minutes",
            "scope_type": "TENANT",
            "value_json": {"value": 20},
            "allow_school_override": True,
            "change_reason": "Trust default 20m",
            "effective_from": "2026-01-01",
        },
    )
    assert td.status_code == 201
    assert sup.activate_as_recorded(
        sessions, ct, f"/api/v1/organizations/{org_id}/policies/{td.json()['id']}/activate",
        "policy_version", td.json()['id'], json={"expected_row_version": 1},
    ).status_code == 200

    so = c1.post(
        f"/api/v1/organizations/{org_id}/policies",
        json={
            "policy_code": "school.attendance_cutoff_grace_minutes",
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "value_json": {"value": 10},
            "change_reason": "School 1 stricter grace",
            "effective_from": "2026-06-01",
        },
    )
    assert so.status_code == 201
    assert sup.activate_as_recorded(
        sessions, c1, f"/api/v1/organizations/{org_id}/policies/{so.json()['id']}/activate",
        "policy_version", so.json()['id'], json={"expected_row_version": 1},
    ).status_code == 200

    # On 2026-06-15: School 1 gets SCHOOL_OVERRIDE (10); School 2 gets TRUST_DEFAULT (20)
    r_s1_june = c1.get(
        f"/api/v1/organizations/{org_id}/policies/resolve",
        params={"policy_code": "school.attendance_cutoff_grace_minutes", "school_id": s1.id, "as_of": "2026-06-15"},
    ).json()
    assert r_s1_june["precedence_tier"] == "SCHOOL_OVERRIDE"
    assert r_s1_june["value_json"] == {"value": 10}

    r_s2_june = c2.get(
        f"/api/v1/organizations/{org_id}/policies/resolve",
        params={"policy_code": "school.attendance_cutoff_grace_minutes", "school_id": s2.id, "as_of": "2026-06-15"},
    ).json()
    assert r_s2_june["precedence_tier"] == "TRUST_DEFAULT"
    assert r_s2_june["value_json"] == {"value": 20}

    # Historical as_of before School 1 override (2026-03-01) -> TRUST_DEFAULT (20)
    r_s1_mar = c1.get(
        f"/api/v1/organizations/{org_id}/policies/resolve",
        params={"policy_code": "school.attendance_cutoff_grace_minutes", "school_id": s1.id, "as_of": "2026-03-01"},
    ).json()
    assert r_s1_mar["precedence_tier"] == "TRUST_DEFAULT"
    assert r_s1_mar["value_json"] == {"value": 20}


def test_sch014_school_settings_and_approval_policy_rules(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "SettingsOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    p1 = sup.make_person(sessions, tenant, "p1_set")
    p1_approver = sup.make_person(sessions, tenant, "p1_appr")
    role = sup.make_role(sessions, tenant, "principal_set", tuple(DEFAULT_PRINCIPAL_PERMISSIONS | {"approval_policy.manage"}))
    sup.give(sessions, tenant.context, p1, role, s1)
    sup.give(sessions, tenant.context, p1_approver, role, s1)

    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, p1.user_id, "p1-set"))
    c_app = _client_for(sessions)
    c_app.cookies.set("school_erp_session", _bind_and_issue(sessions, p1_approver.user_id, "p1-appr"))

    # Typed School setting
    st = sup.create_setting_as_recorded(
        sessions,
        c1,
        f"/api/v1/organizations/{org_id}/school-settings",
        json={
            "setting_key": "default_section_capacity",
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "value_json": {"value": 35},
            "effective_from": "2026-04-01",
            "change_reason": "School 1 class cap",
        },
    )
    assert st.status_code == 201
    resolved = c1.get(
        f"/api/v1/organizations/{org_id}/school-settings/resolve",
        params={"school_id": s1.id, "as_of": "2026-05-01"},
    ).json()
    assert resolved["settings"]["default_section_capacity"]["value"] == 35
    assert resolved["settings"]["default_section_capacity"]["source"] == "SCHOOL_OVERRIDE"

    # Zero approval policy rules seeded by default
    rules_resp = c1.get(f"/api/v1/organizations/{org_id}/approval-policy-rules", params={"school_id": s1.id})
    assert rules_resp.status_code == 200
    assert rules_resp.json()["items"] == []

    # School 1 cannot create approval rule for School 2
    cross = c1.post(
        f"/api/v1/organizations/{org_id}/approval-policy-rules",
        json={
            "scope_type": "SCHOOL",
            "school_id": s2.id,
            "rule_code": "FEE_WAIVER_TEST",
            "target_kind": "ACADEMIC_YEAR",
            "action_code": "REOPEN",
            "create_permission": "academic_calendar.manage",
            "approve_permission": "school.administer",
            "effective_from": "2026-04-01",
            "change_reason": "Cross school attempt",
        },
    )
    assert cross.status_code == 403

    # Create and activate School 1 approval policy rule
    apr_rule = c1.post(
        f"/api/v1/organizations/{org_id}/approval-policy-rules",
        json={
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "rule_code": "ACADEMIC_CAL_CHANGE",
            "target_kind": "ACADEMIC_YEAR",
            "action_code": "EXTEND_DATES",
            "create_permission": "academic_calendar.manage",
            "approve_permission": "school.administer",
            "required_steps": 1,
            "validity_hours": 48,
            "effective_from": "2026-04-01",
            "change_reason": "Enable calendar change approval",
        },
    )
    assert apr_rule.status_code == 201
    rule_id = apr_rule.json()["id"]
    assert c1.post(
        f"/api/v1/organizations/{org_id}/approval-policy-rules/{rule_id}/activate",
        json={"expected_row_version": 1},
    ).status_code == 200

    # Create an approval request resolved from this active rule, verify SoD
    req = c1.post(
        f"/api/v1/organizations/{org_id}/approvals",
        json={
            "request_type": "ACADEMIC_CAL_CHANGE",
            "target_kind": "ACADEMIC_YEAR",
            "requested_action": "EXTEND_DATES",
            "reason": "Extend term dates",
            "scope_type": "SCHOOL",
            "school_id": s1.id,
        },
    )
    assert req.status_code == 201
    req_id = req.json()["id"]

    # Self-approval refused (SoD)
    self_dec = c1.post(
        f"/api/v1/organizations/{org_id}/approvals/{req_id}/approve",
        json={"remarks": "Self approve"},
    )
    assert self_dec.status_code == 403

    # Distinct approver succeeds
    ok_dec = c_app.post(
        f"/api/v1/organizations/{org_id}/approvals/{req_id}/approve",
        json={"remarks": "Approved by second admin"},
    )
    assert ok_dec.status_code == 200
    assert ok_dec.json()["status"] == "APPROVED"


def test_sch013_academic_progression_rules_and_preview(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "ProgOrg")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    p1 = sup.make_person(sessions, tenant, "p1_prog")
    role = sup.make_role(sessions, tenant, "principal_prog", tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    sup.give(sessions, tenant.context, p1, role, s1)
    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, p1.user_id, "p1-prog"))

    boards = {
        b["board_code"]: b
        for b in c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards").json()["items"]
    }
    cbse_tv_id = boards["CBSE"]["templates"][0]["latest_version_id"]
    cfg = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/from-template",
        json={
            "template_version_id": cbse_tv_id,
            "config_code": "AY2026",
            "name": "CBSE 2026",
            "effective_from": "2026-04-01",
        },
    ).json()
    cfg_id = cfg["id"]
    detail = c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}").json()
    cls_9 = next(c for c in detail["classes"] if c["class_code"] == "CLS_9")
    cls_10 = next(c for c in detail["classes"] if c["class_code"] == "CLS_10")
    cls_12 = next(c for c in detail["classes"] if c["class_code"] == "CLS_12")

    # PROMOTE rule 9 -> 10
    pr = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-progression-rules",
        json={
            "config_id": cfg_id,
            "rule_name": "Promote Class 9 to Class 10",
            "source_class_id": cls_9["id"],
            "outcome_type": "PROMOTE",
            "target_class_id": cls_10["id"],
            "is_default": True,
            "effective_from": "2026-04-01",
        },
    )
    assert pr.status_code == 201
    assert c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-progression-rules/{pr.json()['id']}/activate",
        json={"expected_row_version": 1},
    ).status_code == 200

    # Contradictory default PROMOTE rule refused
    pr_dup = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-progression-rules",
        json={
            "config_id": cfg_id,
            "rule_name": "Contradictory Class 9",
            "source_class_id": cls_9["id"],
            "outcome_type": "PROMOTE",
            "target_class_id": cls_12["id"],
            "is_default": True,
            "effective_from": "2026-04-01",
        },
    )
    assert pr_dup.status_code == 201
    assert c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-progression-rules/{pr_dup.json()['id']}/activate",
        json={"expected_row_version": 1},
    ).status_code == 409

    # GRADUATE terminal rule for Class 12
    grad = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-progression-rules",
        json={
            "config_id": cfg_id,
            "rule_name": "Class 12 Graduation",
            "source_class_id": cls_12["id"],
            "outcome_type": "GRADUATE",
            "is_default": True,
            "effective_from": "2026-04-01",
        },
    )
    assert grad.status_code == 201
    assert c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-progression-rules/{grad.json()['id']}/activate",
        json={"expected_row_version": 1},
    ).status_code == 200

    # Preview read-only resolution
    prev = c1.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-progression-rules/preview",
        params={"config_id": cfg_id, "source_class_id": cls_9["id"], "as_of": "2026-06-01"},
    )
    assert prev.status_code == 200
    assert prev.json()["default_rule"]["outcome_type"] == "PROMOTE"
    assert prev.json()["default_rule"]["target_class_id"] == cls_10["id"]


def test_sch004_and_sch015_school_lifecycle_and_workspace_isolation(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "LifecycleOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    c_super = _client_for(sessions)
    c_super.cookies.set(
        "school_erp_session",
        _bind_and_issue(sessions, tenant.context.actor_user_id, "super-sess"),
    )

    # Issue a SCHOOL workspace context BEFORE deactivation
    prior_ws = c_super.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s1.id},
    )
    assert prior_ws.status_code == 200
    prior_token = prior_ws.json()["context_token"]

    # Deactivate School 1 via explicit lifecycle endpoint
    deact = c_super.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/lifecycle",
        json={
            "target_status": "INACTIVE",
            "reason": "Seasonal suspension",
            "expected_row_version": s1.row_version,
        },
    )
    assert deact.status_code == 200
    assert deact.json()["status"] == "INACTIVE"
    new_ver = deact.json()["row_version"]

    # Selecting an INACTIVE School workspace strips mutating permissions to .view only
    ws = c_super.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s1.id},
    )
    assert ws.status_code == 200
    from app.authz.permissions import is_inactive_school_readable

    assert ws.json()["permissions"]
    assert all(is_inactive_school_readable(p) for p in ws.json()["permissions"])

    # Historical .view reads still succeed on INACTIVE School 1 (including with previously issued token)
    assert c_super.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}").status_code == 200
    assert (
        c_super.get(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}",
            headers={"X-Workspace-Context": prior_token},
        ).status_code
        == 200
    )
    assert c_super.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards").status_code == 200

    # Previously issued SCHOOL workspace context cannot mutate INACTIVE School 1 (403 AccessDenied)
    prior_ws_mut = c_super.post(
        f"/api/v1/organizations/{org_id}/roles",
        headers={"X-Workspace-Context": prior_token},
        json={
            "role_code": "STALE_WS_ROLE",
            "display_name": "Stale Workspace Role",
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "permissions": ["school.view"],
        },
    )
    assert prior_ws_mut.status_code == 403

    # Operational mutations on INACTIVE School 1 are refused (409 Conflict)
    mut_blocked = c_super.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-departments",
        json={"department_code": "SCI", "name": "Science"},
    )
    assert mut_blocked.status_code == 409

    # School 2 remains ACTIVE and operational
    s2_ok = c_super.post(
        f"/api/v1/organizations/{org_id}/schools/{s2.id}/academic-departments",
        json={"department_code": "SCI", "name": "Science"},
    )
    assert s2_ok.status_code == 201

    # Reactivate School 1
    react = c_super.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/lifecycle",
        json={
            "target_status": "ACTIVE",
            "reason": "Reopened",
            "expected_row_version": new_ver,
        },
    )
    assert react.status_code == 200
    assert react.json()["status"] == "ACTIVE"

    # Audit events recorded
    with sessions() as db:
        actions = set(
            db.scalars(
                select(AuditEvent.action_code).where(AuditEvent.organization_id == org_id)
            ).all()
        )
        assert {"school.deactivated", "school.reactivated"}.issubset(actions)


def test_ac01_and_ac02_capacity_and_calendar_ownership(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "OwnershipOrg")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    p1 = sup.make_person(sessions, tenant, "p1_own")
    role = sup.make_role(sessions, tenant, "principal_own", tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    sup.give(sessions, tenant.context, p1, role, s1)
    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, p1.user_id, "p1-own"))

    # AC-01: Section explicit capacity is independent of default_section_capacity
    boards = {
        b["board_code"]: b
        for b in c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards").json()["items"]
    }
    cbse_tv_id = boards["CBSE"]["templates"][0]["latest_version_id"]
    cfg_id = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/from-template",
        json={
            "template_version_id": cbse_tv_id,
            "config_code": "AY2026",
            "name": "CBSE 2026",
            "effective_from": "2026-04-01",
        },
    ).json()["id"]
    detail = c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}").json()
    cls_1 = next(c for c in detail["classes"] if c["class_code"] == "CLS_1")
    sec = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/sections",
        json={"class_id": cls_1["id"], "section_code": "CAP_X", "name": "Section Cap X", "capacity": 28},
    )
    assert sec.status_code == 201
    sec_id = sec.json()["id"]

    # Updating default_section_capacity to 45 does not alter existing section capacity (28)
    assert c1.post(
        f"/api/v1/organizations/{org_id}/school-settings",
        json={
            "setting_key": "default_section_capacity",
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "value_json": {"value": 45},
            "effective_from": business_today().isoformat(),
            "change_reason": "Default prefill update",
        },
    ).status_code == 201
    after_detail = c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}").json()
    sec_after = next(s for s in after_detail["sections"] if s["id"] == sec_id)
    assert sec_after["capacity"] == 28

    # AC-02: academic_year.calendar_settings_json refuses working_days / operating hours
    bad_yr = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        json={
            "year_code": "2026-27",
            "name": "AY 2026-27",
            "starts_on": "2026-04-01",
            "ends_on": "2027-03-31",
            "calendar_settings_json": {"working_days": ["MON", "TUE"]},
        },
    )
    assert bad_yr.status_code == 422
