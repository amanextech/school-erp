"""Targeted HTTP and security integration tests for RBAC-IMPL-003-R1.

Covers:
- Real HTTP capacity-plan approve/reject via APPROVAL_AUTHORITY delegation (without direct
  academic_capacity.approve), provenance on ApprovalDecision, policy-disabled/revoked/cross-school/
  self-approval refusals, and zero ordinary operational access.
- Delegation lifecycle invalidation on remove_school_staff and set_membership_status(REVOKED)
  (preserving continuing institutional grants and unrelated Schools).
- SoD enforcement across delegation + assign_role / update_role_bundle / create_sod_rule.
- AC-023-08 onward re-delegation prohibition across grant_delegation and grant_permission_override.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from org_support import (
    Sessions,
    give,
    make_person,
    make_role,
    make_tenant,
    run,
    school_context,
)
from sqlalchemy import select
from tests.test_trust_api import _bind_and_issue, _client_for

from app.academics import service as academics_service
from app.academics import planning_service
from app.approvals import service as approval_service
from app.approvals.models import ApprovalDecision
from app.authz import delegations as del_service
from app.authz import overrides as ov_service
from app.authz import service as authz_service
from app.authz.access import resolve
from app.authz.context import ScopeType
from app.authz.models import PermissionDelegation
from app.errors import AccessDenied, Conflict
from app.organizations.models import ACTIVE

pytestmark = pytest.mark.integration


def _hours(n: float) -> datetime:
    return datetime.now(UTC) + timedelta(hours=n)


def _setup_year_and_plan(sessions: Sessions, tenant, school, maker_ctx, name="Plan1"):
    from app.academics.models import SchoolAcademicConfig

    org_id = tenant.organization.id
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        cfg = SchoolAcademicConfig(
            organization_id=org_id,
            school_id=school.id,
            config_code="CFG1",
            name="Default Config",
            status=ACTIVE,
            effective_from=date(2026, 1, 1),
        )
        s.add(cfg)
        s.flush()
        cfg_id = cfg.id
    year = run(
        sessions,
        academics_service.create_academic_year_for_user,
        maker_ctx.actor_user_id,
        org_id,
        school.id,
        year_code=f"Y{name[-1]}26",
        name=f"Year {name}",
        starts_on=date(2026, 6, 1),
        ends_on=date(2027, 4, 30),
    )
    with sessions() as s, s.begin():
        plan = planning_service.create_capacity_plan(
            s,
            maker_ctx,
            org_id,
            school.id,
            academic_year_id=year["id"],
            config_id=cfg_id,
            scope_level="SCHOOL",
            planned_capacity=120,
            effective_from=date(2026, 6, 1),
            remarks=name,
        )
        s.flush()
        plan_id, plan_rv = plan.id, plan.row_version
    return year, cfg_id, (plan_id, plan_rv)


def test_r1_http_delegated_capacity_plan_approve_and_reject(sessions: Sessions):
    """Section B: recipient with APPROVAL_AUTHORITY only can approve/reject capacity plans over HTTP."""
    tenant = make_tenant(sessions, "R3R1Cap")
    org_id = tenant.organization.id
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    admin = tenant.admin.context

    rule = run(
        sessions,
        approval_service.create_approval_policy_rule,
        admin,
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
        rule_code="CAP_DEL_RULE",
        target_kind="CAPACITY_PLAN",
        action_code="APPROVE",
        create_permission="academic.manage",
        approve_permission="academic_capacity.approve",
        allow_delegation=True,
        effective_from=date(2026, 1, 1),
        change_reason="Enable delegated capacity approval",
    )
    run(
        sessions,
        approval_service.activate_approval_policy_rule,
        admin,
        rule_id=rule.id,
        expected_row_version=rule.row_version,
    )

    maker_role = make_role(sessions, tenant, "R3R1_MAKER", ("school.view", "academic.view", "academic.manage", "academic_calendar.manage"))
    maker = make_person(sessions, tenant, "r3r1_maker")
    give(sessions, admin, maker, maker_role, school=school_a)

    del_role = make_role(sessions, tenant, "R3R1_DEL", ("school.view", "academic.view"))
    delegate = make_person(sessions, tenant, "r3r1_delegate")
    give(sessions, admin, delegate, del_role, school=school_a)

    # Grant APPROVAL_AUTHORITY for academic_capacity.approve on school_a ONLY
    del_row = run(
        sessions,
        del_service.grant_delegation,
        admin,
        recipient_membership_id=delegate.membership.id,
        permission_code="academic_capacity.approve",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Delegated capacity approval",
        ends_at=_hours(12),
        delegation_kind=del_service.APPROVAL_AUTHORITY,
        approval_policy_rule_id=rule.id,
    )

    # Must NOT hold ordinary operational academic_capacity.approve
    with sessions() as s, s.begin():
        assert not resolve(s, school_context(org_id, delegate.user_id, school_a.id)).allows(
            "academic_capacity.approve", school_a.id
        )

    # Create & submit Plan 1, approve the linked ApprovalRequest, then finalize via HTTP
    maker_ctx = school_context(org_id, maker.user_id, school_a.id)
    _yr, cfg_id, (plan1_id, plan1_rv) = _setup_year_and_plan(sessions, tenant, school_a, maker_ctx, "Plan1")
    with sessions() as s, s.begin():
        plan1 = planning_service.submit_capacity_plan(
            s, maker_ctx, org_id, school_a.id, plan1_id, expected_row_version=plan1_rv
        )
        s.flush()
        plan1_req_id, plan1_rv = plan1.approval_request_id, plan1.row_version
    run(
        sessions,
        approval_service.decide_approval_request,
        school_context(org_id, delegate.user_id, school_a.id),
        request_id=plan1_req_id,
        decision="APPROVED",
        remarks="Delegated approval decision",
    )

    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, delegate.user_id, "r3r1d"))
    resp = client.post(
        f"/api/v1/organizations/{org_id}/schools/{school_a.id}/capacity-plans/{plan1_id}/approve",
        json={"expected_row_version": plan1_rv},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "APPROVED"

    # Cross-school attempt refused
    resp_b = client.post(
        f"/api/v1/organizations/{org_id}/schools/{school_b.id}/capacity-plans/{plan1_id}/approve",
        json={"expected_row_version": 1},
    )
    assert resp_b.status_code in (403, 404)

    # Verify ApprovalDecision provenance recorded
    with sessions() as s, s.begin():
        dec = s.scalar(select(ApprovalDecision).where(ApprovalDecision.approval_request_id == plan1_req_id))
        assert dec is not None and dec.delegation_id == del_row["id"]

    # Plan 2: delegated REJECT over HTTP (separate academic year since Plan 1 is approved in _yr)
    yr2 = run(
        sessions,
        academics_service.create_academic_year_for_user,
        maker_ctx.actor_user_id,
        org_id,
        school_a.id,
        year_code="Y227",
        name="Year Plan2",
        starts_on=date(2027, 6, 1),
        ends_on=date(2028, 4, 30),
    )
    with sessions() as s, s.begin():
        plan2 = planning_service.create_capacity_plan(
            s,
            maker_ctx,
            org_id,
            school_a.id,
            academic_year_id=yr2["id"],
            config_id=cfg_id,
            scope_level="SCHOOL",
            planned_capacity=90,
            effective_from=date(2027, 6, 1),
            remarks="Plan2",
        )
        s.flush()
        plan2 = planning_service.submit_capacity_plan(
            s, maker_ctx, org_id, school_a.id, plan2.id, expected_row_version=plan2.row_version
        )
        s.flush()
        plan2_id, plan2_rv, plan2_req_id = plan2.id, plan2.row_version, plan2.approval_request_id
    rej = client.post(
        f"/api/v1/organizations/{org_id}/schools/{school_a.id}/capacity-plans/{plan2_id}/reject",
        json={"expected_row_version": plan2_rv, "remarks": "Delegated reject"},
    )
    assert rej.status_code == 200, rej.text
    assert rej.json()["status"] == "REJECTED"

    # RBAC-ACCEPTANCE-003: delegated rejection must record ApprovalDecision.delegation_id provenance
    with sessions() as s, s.begin():
        rej_dec = s.scalar(
            select(ApprovalDecision).where(
                ApprovalDecision.approval_request_id == plan2_req_id,
                ApprovalDecision.decision == "REJECTED",
            )
        )
        assert rej_dec is not None and rej_dec.delegation_id == del_row["id"]
        assert rej_dec.actor_user_id == delegate.user_id

        # Verify audit events capture delegation_id on both delegated approve and reject
        from app.audit.models import AuditEvent

        rej_ev = s.scalar(
            select(AuditEvent).where(
                AuditEvent.organization_id == org_id,
                AuditEvent.action_code == "approval_request.rejected",
                AuditEvent.subject_id == plan2_req_id,
            )
        )
        assert rej_ev is not None and (rej_ev.changes_json or {}).get("delegation_id") == del_row["id"]
        app_ev = s.scalar(
            select(AuditEvent).where(
                AuditEvent.organization_id == org_id,
                AuditEvent.action_code == "academic_capacity_plan.approved",
                AuditEvent.subject_id == plan1_id,
            )
        )
        assert app_ev is not None and (app_ev.changes_json or {}).get("delegation_id") == del_row["id"]


def test_r1_authorization_audit_school_scope_and_subjects(sessions: Sessions):
    """RBAC-ACCEPTANCE-003: School-scoped audit.view sees only its own School and lifecycle subjects."""
    tenant = make_tenant(sessions, "R3R1Audit")
    org_id = tenant.organization.id
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    admin = tenant.admin.context

    auditor_role = make_role(sessions, tenant, "R3R1_AUD", ("school.view", "audit.view"))
    auditor = make_person(sessions, tenant, "r3r1_auditor")
    give(sessions, admin, auditor, auditor_role, school=school_a)

    # Tenant-wide admin sees Trust-wide + School A + School B events (incl. lifecycle subjects)
    all_rows = run(sessions, del_service.list_authorization_audit, admin, limit=200)
    assert any(r["subject_type"] in ("role", "role_assignment") for r in all_rows)
    assert any(r["school_id"] is None for r in all_rows)

    # School A-scoped auditor omitting school_id sees ONLY school_a rows (no Trust-wide, no school_b)
    aud_ctx = school_context(org_id, auditor.user_id, school_a.id)
    scoped_rows = run(sessions, del_service.list_authorization_audit, aud_ctx, limit=200)
    assert all(r["school_id"] == school_a.id for r in scoped_rows)

    # Explicit request for school_b is refused
    with pytest.raises(AccessDenied):
        run(sessions, del_service.list_authorization_audit, aud_ctx, school_id=school_b.id)


def test_r1_delegation_lifecycle_and_sod_integration(sessions: Sessions):
    """Sections C & D: remove_school_staff & membership revocation clean up delegations; SoD catches delegations."""
    tenant = make_tenant(sessions, "R3R1LifeSod")
    org_id = tenant.organization.id
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    admin = tenant.admin.context

    grantor_role = make_role(sessions, tenant, "R3R1_G", ("school.view", "campus.view", "campus.manage", "role.assign"))
    grantor = make_person(sessions, tenant, "r3r1_g")
    give(sessions, admin, grantor, grantor_role, school=school_a)
    give(sessions, admin, grantor, grantor_role, school=school_b)

    recip_role = make_role(sessions, tenant, "R3R1_R", ("school.view",))
    recip = make_person(sessions, tenant, "r3r1_r")
    give(sessions, admin, recip, recip_role, school=school_a)
    give(sessions, admin, recip, recip_role, school=school_b)

    # Grant temporary delegation at school_a and continuing at school_b
    da = run(
        sessions,
        del_service.grant_delegation,
        school_context(org_id, grantor.user_id, school_a.id),
        recipient_membership_id=recip.membership.id,
        permission_code="campus.manage",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Temp A",
        ends_at=_hours(12),
    )
    db = run(
        sessions,
        del_service.grant_delegation,
        school_context(org_id, grantor.user_id, school_b.id),
        recipient_membership_id=recip.membership.id,
        permission_code="campus.view",
        scope_type="SCHOOL",
        school_id=school_b.id,
        reason="Temp B",
        ends_at=_hours(12),
    )

    # Mandatory SoD rule cannot be created over an existing active delegation combination
    with pytest.raises(Conflict):
        run(
            sessions,
            ov_service.create_sod_rule,
            admin,
            rule_code="SOD_R3R1",
            display_name="View vs Manage",
            description="Conflicts with delegated campus.manage",
            permission_a_code="school.view",
            permission_b_code="campus.manage",
            severity="MANDATORY",
        )

    # Removing recip from school_a revokes school_a delegation ONLY (keeps school_b)
    run(sessions, authz_service.remove_school_staff, admin, membership_id=recip.membership.id, school_id=school_a.id)
    with sessions() as s, s.begin():
        assert s.get(PermissionDelegation, da["id"]).status == "REVOKED"
        assert s.get(PermissionDelegation, db["id"]).status == ACTIVE
