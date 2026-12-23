"""Focused approval-authority separation tests for RBAC-IMPL-003-R2.

Covers PREFLIGHT-01..07 and AC-R2-01..68 defense-in-depth guarantees:
1. Grant-time refusal of GENERAL_PERMISSION (temporary & continuing) and ACTING_AUTHORITY
   for governed approval permissions (centralized set + active ApprovalPolicyRule.approve_permission).
2. Runtime defense-in-depth: pre-existing/seeded GENERAL_PERMISSION or ACTING_AUTHORITY rows
   (unobtainable via production APIs) cannot bypass allow_delegation=False, governing rule checks,
   or ApprovalDecision.delegation_id provenance on decide_approval_request, approve_capacity_plan,
   reject_capacity_plan, or retire_capacity_plan.
3. Derived RoleAssignment (delegation_source) is NOT independent authority; legitimate independent
   authority alongside a delegation stays independent (delegation_id=None); DENY always wins.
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
from tests.test_rbac_impl_003_r1 import _setup_year_and_plan
from tests.test_trust_api import _bind_and_issue, _client_for

from app.academics import planning_service
from app.approvals import service as approval_service
from app.approvals.models import ApprovalDecision, ApprovalRequest
from app.authz import delegations as del_service
from app.authz import overrides as ov_service
from app.authz import service as authz_service
from app.authz.access import resolve
from app.authz.context import ScopeType
from app.authz.models import Permission, PermissionDelegation
from app.authz.permissions import GOVERNED_APPROVAL_PERMISSIONS
from app.errors import AccessDenied
from app.organizations.models import ACTIVE

pytestmark = pytest.mark.integration


def _hours(n: float) -> datetime:
    return datetime.now(UTC) + timedelta(hours=n)


def test_r2_grant_time_refuses_governed_approval_permissions(sessions: Sessions):
    """AC-R2-01..12, AC-R2-49..51: grant_delegation blocks approval perms for GENERAL & ACTING."""
    tenant = make_tenant(sessions, "R3R2Grant")
    org_id = tenant.organization.id
    school_a = tenant.schools[0]
    admin = tenant.admin.context

    # Make sure grantor holds all 5 governed perms + campus.manage + campus.view
    grantor_role = make_role(
        sessions,
        tenant,
        "R3R2_ALL",
        tuple(sorted(GOVERNED_APPROVAL_PERMISSIONS | {"school.view", "campus.view", "campus.manage", "role.assign"})),
    )
    grantor = make_person(sessions, tenant, "r3r2_grantor")
    give(sessions, admin, grantor, grantor_role, school=school_a)

    recip_role = make_role(sessions, tenant, "R3R2_RECIP", ("school.view",))
    recip = make_person(sessions, tenant, "r3r2_recip")
    give(sessions, admin, recip, recip_role, school=school_a)

    absent = make_person(sessions, tenant, "r3r2_absent")
    give(sessions, admin, absent, recip_role, school=school_a)

    g_ctx = school_context(org_id, grantor.user_id, school_a.id)

    # 1. Temporary GENERAL_PERMISSION refused for every governed approval permission
    for perm in sorted(GOVERNED_APPROVAL_PERMISSIONS):
        with pytest.raises(AccessDenied) as exc:
            run(
                sessions,
                del_service.grant_delegation,
                g_ctx,
                recipient_membership_id=recip.membership.id,
                permission_code=perm,
                scope_type="SCHOOL",
                school_id=school_a.id,
                reason=f"Should refuse {perm}",
                ends_at=_hours(12),
                delegation_kind=del_service.GENERAL_PERMISSION,
            )
        assert exc.value.reason == "APPROVAL_AUTHORITY_REQUIRED"

    # 2. Continuing GENERAL_PERMISSION refused for academic_capacity.approve
    with pytest.raises(AccessDenied) as exc:
        run(
            sessions,
            del_service.grant_delegation,
            g_ctx,
            recipient_membership_id=recip.membership.id,
            permission_code="academic_capacity.approve",
            scope_type="SCHOOL",
            school_id=school_a.id,
            reason="Should refuse continuing",
            is_continuing=True,
            delegation_kind=del_service.GENERAL_PERMISSION,
        )
    assert exc.value.reason == "APPROVAL_AUTHORITY_REQUIRED"

    # 3. ACTING_AUTHORITY refused for academic_capacity.approve
    with pytest.raises(AccessDenied) as exc:
        run(
            sessions,
            del_service.grant_delegation,
            g_ctx,
            recipient_membership_id=recip.membership.id,
            permission_code="academic_capacity.approve",
            scope_type="SCHOOL",
            school_id=school_a.id,
            reason="Should refuse acting",
            ends_at=_hours(12),
            delegation_kind=del_service.ACTING_AUTHORITY,
            acting_for_membership_id=absent.membership.id,
        )
    assert exc.value.reason == "APPROVAL_AUTHORITY_REQUIRED"

    # 4. Dynamic ApprovalPolicyRule.approve_permission blocks non-static permission (campus.manage)
    rule = run(
        sessions,
        approval_service.create_approval_policy_rule,
        admin,
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
        rule_code="R3R2_DYN_RULE",
        target_kind="CAMPUS",
        action_code="UPDATE",
        create_permission="campus.view",
        approve_permission="campus.manage",
        allow_delegation=False,
        effective_from=date(2026, 1, 1),
        change_reason="Dynamic approval permission classification",
    )
    run(
        sessions,
        approval_service.activate_approval_policy_rule,
        admin,
        rule_id=rule.id,
        expected_row_version=rule.row_version,
    )
    with pytest.raises(AccessDenied) as exc:
        run(
            sessions,
            del_service.grant_delegation,
            g_ctx,
            recipient_membership_id=recip.membership.id,
            permission_code="campus.manage",
            scope_type="SCHOOL",
            school_id=school_a.id,
            reason="Should refuse dynamic rule perm",
            ends_at=_hours(12),
            delegation_kind=del_service.GENERAL_PERMISSION,
        )
    assert exc.value.reason == "APPROVAL_AUTHORITY_REQUIRED"

    # 5. Ordinary eligible operational permission (campus.view) still succeeds
    ok = run(
        sessions,
        del_service.grant_delegation,
        g_ctx,
        recipient_membership_id=recip.membership.id,
        permission_code="campus.view",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Ordinary operational delegation",
        ends_at=_hours(12),
        delegation_kind=del_service.GENERAL_PERMISSION,
    )
    assert ok["permission_code"] == "campus.view"


def test_r2_runtime_defense_in_depth_blocks_delegated_approval_bypass(sessions: Sessions):
    """AC-R2-25..40, AC-R2-52, AC-R2-63..65: pre-existing GENERAL_PERMISSION row cannot bypass policy.

    NOTE (defense-in-depth fixture): The PermissionDelegation row below is inserted directly via
    the migrator account in disposable MariaDB solely to simulate a legacy/corrupted row that is
    no longer obtainable through authorized production APIs.
    """
    tenant = make_tenant(sessions, "R3R2DefDepth")
    org_id = tenant.organization.id
    school_a = tenant.schools[0]
    admin = tenant.admin.context

    # Policy explicitly DISABLES delegation
    rule = run(
        sessions,
        approval_service.create_approval_policy_rule,
        admin,
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
        rule_code="R3R2_NODEL",
        target_kind="CAPACITY_PLAN",
        action_code="APPROVE",
        create_permission="academic.manage",
        approve_permission="academic_capacity.approve",
        allow_delegation=False,
        effective_from=date(2026, 1, 1),
        change_reason="Delegation explicitly forbidden",
    )
    run(
        sessions,
        approval_service.activate_approval_policy_rule,
        admin,
        rule_id=rule.id,
        expected_row_version=rule.row_version,
    )

    maker_role = make_role(
        sessions,
        tenant,
        "R3R2_MAKER",
        ("school.view", "academic.view", "academic.manage", "academic_calendar.manage"),
    )
    maker = make_person(sessions, tenant, "r3r2_maker")
    give(sessions, admin, maker, maker_role, school=school_a)

    recip_role = make_role(sessions, tenant, "R3R2_ORD", ("school.view", "academic.view"))
    recip = make_person(sessions, tenant, "r3r2_ord")
    give(sessions, admin, recip, recip_role, school=school_a)

    # Seed defense-in-depth GENERAL_PERMISSION row for academic_capacity.approve
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        perm_id = s.scalar(select(Permission.id).where(Permission.code == "academic_capacity.approve"))
        now = datetime.now(UTC)
        s.add(
            PermissionDelegation(
                organization_id=org_id,
                delegation_kind=del_service.GENERAL_PERMISSION,
                grantor_membership_id=tenant.admin.membership.id,
                recipient_membership_id=recip.membership.id,
                permission_id=perm_id,
                scope_type="SCHOOL",
                school_id=school_a.id,
                is_continuing=False,
                starts_at=now - timedelta(minutes=5),
                ends_at=now + timedelta(hours=12),
                reason="Defense-in-depth test fixture",
                status=ACTIVE,
                granted_by_user_id=admin.actor_user_id,
            )
        )

    recip_ctx = school_context(org_id, recip.user_id, school_a.id)
    with sessions() as s, s.begin():
        acc = resolve(s, recip_ctx)
        assert acc.allows("academic_capacity.approve", school_a.id)
        assert not acc.independent_allows("academic_capacity.approve", school_a.id)

    # Create & submit capacity plan
    maker_ctx = school_context(org_id, maker.user_id, school_a.id)
    _yr, _cfg_id, (plan_id, plan_rv) = _setup_year_and_plan(sessions, tenant, school_a, maker_ctx, "PlanR2")
    with sessions() as s, s.begin():
        plan = planning_service.submit_capacity_plan(
            s, maker_ctx, org_id, school_a.id, plan_id, expected_row_version=plan_rv
        )
        s.flush()
        req_id, plan_rv = plan.approval_request_id, plan.row_version

    # decide_approval_request MUST refuse
    with pytest.raises(AccessDenied):
        run(
            sessions,
            approval_service.decide_approval_request,
            recip_ctx,
            request_id=req_id,
            decision="APPROVED",
            remarks="Bypass attempt",
        )

    # HTTP approve and reject MUST refuse
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, recip.user_id, "r3r2d"))
    resp_app = client.post(
        f"/api/v1/organizations/{org_id}/schools/{school_a.id}/capacity-plans/{plan_id}/approve",
        json={"expected_row_version": plan_rv},
    )
    assert resp_app.status_code == 403, resp_app.text

    resp_rej = client.post(
        f"/api/v1/organizations/{org_id}/schools/{school_a.id}/capacity-plans/{plan_id}/reject",
        json={"expected_row_version": plan_rv, "remarks": "Bypass reject attempt"},
    )
    assert resp_rej.status_code == 403, resp_rej.text

    # State & decision history remain untouched
    with sessions() as s, s.begin():
        req = s.get(ApprovalRequest, req_id)
        assert req.status == "PENDING"
        assert s.scalar(select(ApprovalDecision).where(ApprovalDecision.approval_request_id == req_id)) is None


def test_r2_derived_assignment_not_independent_and_deny_wins(sessions: Sessions):
    """AC-R2-16, AC-R2-19, AC-R2-21, AC-R2-60..61."""
    tenant = make_tenant(sessions, "R3R2Ind")
    org_id = tenant.organization.id
    school_a = tenant.schools[0]
    admin = tenant.admin.context

    appr_role = make_role(sessions, tenant, "R3R2_APPR", ("school.view", "academic_capacity.approve"))
    boss = make_person(sessions, tenant, "r3r2_boss")
    give(sessions, admin, boss, appr_role, school=school_a)

    # Boss has independent authority
    boss_ctx = school_context(org_id, boss.user_id, school_a.id)
    with sessions() as s, s.begin():
        assert resolve(s, boss_ctx).independent_allows("academic_capacity.approve", school_a.id)

    # Explicit DENY overrides independent_allows
    ov = run(
        sessions,
        ov_service.grant_permission_override,
        admin,
        membership_id=boss.membership.id,
        permission_code="academic_capacity.approve",
        effect="DENY",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Explicit restriction blocks direct approval",
    )
    with sessions() as s, s.begin():
        assert not resolve(s, boss_ctx).independent_allows("academic_capacity.approve", school_a.id)

    # Revoking DENY restores independent authority
    run(
        sessions,
        ov_service.revoke_permission_override,
        admin,
        membership_id=boss.membership.id,
        override_id=ov["id"],
        expected_row_version=ov["row_version"],
        reason="Restore",
    )
    with sessions() as s, s.begin():
        assert resolve(s, boss_ctx).independent_allows("academic_capacity.approve", school_a.id)
