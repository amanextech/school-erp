"""Focused integration tests for RBAC-IMPL-003 (RBAC-016..020, RBAC-026, SCH-014, AC-023-08)."""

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
    sql,
    tenant_context,
)
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from app.approvals import service as approval_service
from app.approvals.models import ApprovalDecision, ApprovalPolicyRule
from app.authz import delegations as del_service
from app.authz import overrides as ov_service
from app.authz import service as authz_service
from app.authz.access import resolve
from app.authz.context import ScopeType
from app.authz.models import PermissionDelegation
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput

pytestmark = pytest.mark.integration


def _hours(n: float) -> datetime:
    return datetime.now(UTC) + timedelta(hours=n)


def test_0046_table_empty_and_app_readonly(sessions: Sessions, app_engine: Engine):
    with sessions() as s, s.begin():
        assert s.scalars(select(PermissionDelegation)).all() == []
    with pytest.raises(OperationalError):
        with app_engine.begin() as conn:
            conn.execute(text("DELETE FROM permission_delegation WHERE id = -1"))


def test_general_permission_temporary_and_continuing_delegation_lifecycle(sessions: Sessions):
    """RBAC-016, RBAC-017, RBAC-018, RBAC-019: temp, continuing, scheduled, DENY, source loss, revoke."""
    tenant = make_tenant(sessions, "Rbac016")
    org_id = tenant.organization.id
    school_a = tenant.schools[0]
    admin = tenant.admin.context

    grantor_role = make_role(sessions, tenant, "R3_GRANTOR", ("school.view", "campus.view", "role.assign"))
    grantor = make_person(sessions, tenant, "r3_grantor")
    give(sessions, admin, grantor, grantor_role, school=school_a)

    recip_role = make_role(sessions, tenant, "R3_RECIP", ("school.view",))
    recip = make_person(sessions, tenant, "r3_recip")
    give(sessions, admin, recip, recip_role, school=school_a)

    # Self-delegation refused
    with pytest.raises(AccessDenied):
        run(
            sessions,
            del_service.grant_delegation,
            school_context(org_id, grantor.user_id, school_a.id),
            recipient_membership_id=grantor.membership.id,
            permission_code="campus.view",
            scope_type="SCHOOL",
            school_id=school_a.id,
            reason="Self attempt",
            ends_at=_hours(4),
        )

    # Holding the permission without access-administration authority is not enough (PO-1, PO-4)
    plain = make_person(sessions, tenant, "r3_plain")
    give(sessions, admin, plain, make_role(sessions, tenant, "R3_PLAIN", ("school.view", "campus.view")), school=school_a)
    with pytest.raises(AccessDenied):
        run(
            sessions,
            del_service.grant_delegation,
            school_context(org_id, plain.user_id, school_a.id),
            recipient_membership_id=recip.membership.id,
            permission_code="campus.view",
            scope_type="SCHOOL",
            school_id=school_a.id,
            reason="Not an administrator",
            ends_at=_hours(4),
        )

    # Temporary immediate delegation grants campus.view without altering recip's shared role
    d1 = run(
        sessions,
        del_service.grant_delegation,
        school_context(org_id, grantor.user_id, school_a.id),
        recipient_membership_id=recip.membership.id,
        permission_code="campus.view",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Covering campus lookup",
        ends_at=_hours(4),
    )
    assert d1["effective_state"] == "ACTIVE"
    with sessions() as s, s.begin():
        assert resolve(s, school_context(org_id, recip.user_id, school_a.id)).allows("campus.view", school_a.id)
        exp = ov_service.explain_effective_access(
            s, admin, membership_id=recip.membership.id, permission_code="campus.view", school_id=school_a.id
        )
        assert exp["allowed"] is True
        assert len(exp["delegations"]) == 1

    # Explicit individual DENY overrides delegated permission (AC-016-08 / AC-019-06)
    deny = run(
        sessions,
        ov_service.grant_permission_override,
        admin,
        membership_id=recip.membership.id,
        permission_code="campus.view",
        effect="DENY",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Explicit block beats delegation",
    )
    with sessions() as s, s.begin():
        assert not resolve(s, school_context(org_id, recip.user_id, school_a.id)).allows("campus.view", school_a.id)
    run(
        sessions,
        ov_service.revoke_permission_override,
        admin,
        membership_id=recip.membership.id,
        override_id=deny["id"],
        expected_row_version=deny["row_version"],
        reason="Lift block",
    )
    with sessions() as s, s.begin():
        assert resolve(s, school_context(org_id, recip.user_id, school_a.id)).allows("campus.view", school_a.id)

    # Stale row_version on revoke refused with ConcurrentUpdate
    with pytest.raises(ConcurrentUpdate):
        run(
            sessions,
            del_service.revoke_delegation,
            admin,
            delegation_id=d1["id"],
            expected_row_version=99,
            reason="Stale",
        )

    # Revoking stops access immediately while keeping unrelated school.view
    rev = run(
        sessions,
        del_service.revoke_delegation,
        admin,
        delegation_id=d1["id"],
        expected_row_version=d1["row_version"],
        reason="Done covering",
    )
    assert rev["status"] == "REVOKED"
    with sessions() as s, s.begin():
        acc = resolve(s, school_context(org_id, recip.user_id, school_a.id))
        assert not acc.allows("campus.view", school_a.id)
        assert acc.allows("school.view", school_a.id)

    # Future-dated scheduled delegation does not take effect prematurely (AC-018-03)
    d_sched = run(
        sessions,
        del_service.grant_delegation,
        school_context(org_id, grantor.user_id, school_a.id),
        recipient_membership_id=recip.membership.id,
        permission_code="campus.view",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Next week cover",
        starts_at=_hours(24),
        ends_at=_hours(48),
    )
    assert d_sched["effective_state"] == "SCHEDULED"
    with sessions() as s, s.begin():
        assert not resolve(s, school_context(org_id, recip.user_id, school_a.id)).allows("campus.view", school_a.id)

    # Continuing delegation requires durable independent authority (AC-017-03 / AC-017-04)
    d_cont = run(
        sessions,
        del_service.grant_delegation,
        school_context(org_id, grantor.user_id, school_a.id),
        recipient_membership_id=recip.membership.id,
        permission_code="campus.view",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Continuing responsibility",
        is_continuing=True,
    )
    assert d_cont["is_continuing"] is True and d_cont["ends_at"] is None
    with sessions() as s, s.begin():
        assert resolve(s, school_context(org_id, recip.user_id, school_a.id)).allows("campus.view", school_a.id)

    # Onward re-delegation from delegated authority is PROHIBITED (AC-023-08 / DEC-RBAC-006)
    third = make_person(sessions, tenant, "r3_third")
    give(sessions, admin, third, recip_role, school=school_a)
    with pytest.raises(AccessDenied):
        run(
            sessions,
            del_service.grant_delegation,
            school_context(org_id, recip.user_id, school_a.id),
            recipient_membership_id=third.membership.id,
            permission_code="campus.view",
            scope_type="SCHOOL",
            school_id=school_a.id,
            reason="Attempted re-delegation",
            ends_at=_hours(2),
        )


def test_acting_authority_scoped_and_no_governance_transfer(sessions: Sessions):
    """RBAC-020: Acting authority is temporary, School-scoped, never grants reserved governance."""
    tenant = make_tenant(sessions, "Rbac020")
    org_id = tenant.organization.id
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    admin = tenant.admin.context

    principal_role = make_role(sessions, tenant, "R3_PR", ("school.view", "campus.view", "role.manage"))
    principal = make_person(sessions, tenant, "r3_pr")
    give(sessions, admin, principal, principal_role, school=school_a, is_governing_principal=True)

    acting = make_person(sessions, tenant, "r3_acting")
    base = make_role(sessions, tenant, "R3_BASE", ("school.view",))
    give(sessions, admin, acting, base, school=school_a)

    # Cannot confer role.manage via acting authority
    with pytest.raises(AccessDenied):
        run(
            sessions,
            del_service.grant_delegation,
            admin,
            recipient_membership_id=acting.membership.id,
            permission_code="role.manage",
            scope_type="SCHOOL",
            school_id=school_a.id,
            reason="Illegal governance acting transfer",
            ends_at=_hours(12),
            delegation_kind=del_service.ACTING_AUTHORITY,
            acting_for_membership_id=principal.membership.id,
        )

    # Valid explicit operational acting authority at school_a only
    act = run(
        sessions,
        del_service.grant_delegation,
        admin,
        recipient_membership_id=acting.membership.id,
        permission_code="campus.view",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Principal leave",
        ends_at=_hours(12),
        delegation_kind=del_service.ACTING_AUTHORITY,
        acting_for_membership_id=principal.membership.id,
    )
    assert act["delegation_kind"] == "ACTING_AUTHORITY"
    with sessions() as s, s.begin():
        acc_a = resolve(s, school_context(org_id, acting.user_id, school_a.id))
        acc_b = resolve(s, school_context(org_id, acting.user_id, school_b.id))
        assert acc_a.allows("campus.view", school_a.id)
        assert not acc_a.allows("role.manage", school_a.id)
        assert not acc_b.allows("campus.view", school_b.id)


def test_sch014_delegated_approval_and_audit_history(sessions: Sessions):
    """SCH-014 & RBAC-026: delegated approval works only when allow_delegation=True,
    grants zero operational perms, records delegation_id provenance, and appears in audit history."""
    tenant = make_tenant(sessions, "Sch014Del")
    org_id = tenant.organization.id
    school_a = tenant.schools[0]
    admin = tenant.admin.context

    # Create & activate School approval policy rule with allow_delegation=True
    rule = run(
        sessions,
        approval_service.create_approval_policy_rule,
        admin,
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
        rule_code="TEST_DEL_RULE",
        target_kind="TEST_TARGET",
        action_code="TEST_ACT",
        create_permission="school.view",
        approve_permission="campus.manage",
        allow_delegation=True,
        effective_from=date(2026, 1, 1),
        change_reason="Enable delegated approval for test",
    )
    run(
        sessions,
        approval_service.activate_approval_policy_rule,
        admin,
        rule_id=rule.id,
        expected_row_version=rule.row_version,
    )

    requester = make_person(sessions, tenant, "s14_req")
    delegate = make_person(sessions, tenant, "s14_del")
    req_role = make_role(sessions, tenant, "R3_REQ", ("school.view",))
    give(sessions, admin, requester, req_role, school=school_a)
    give(sessions, admin, delegate, req_role, school=school_a)

    # Grant APPROVAL_AUTHORITY delegation for campus.manage
    del_row = run(
        sessions,
        del_service.grant_delegation,
        admin,
        recipient_membership_id=delegate.membership.id,
        permission_code="campus.manage",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Approval delegate during absence",
        ends_at=_hours(12),
        delegation_kind=del_service.APPROVAL_AUTHORITY,
        approval_policy_rule_id=rule.id,
    )

    # APPROVAL_AUTHORITY MUST NOT confer ordinary operational campus.manage permission (AC-SCH-014-08)
    with sessions() as s, s.begin():
        assert not resolve(s, school_context(org_id, delegate.user_id, school_a.id)).allows(
            "campus.manage", school_a.id
        )

    # Requester submits approval request
    req = run(
        sessions,
        approval_service.create_approval_request,
        school_context(org_id, requester.user_id, school_a.id),
        request_type="TEST_DEL_RULE",
        target_kind="TEST_TARGET",
        target_id=1,
        requested_action="TEST_ACT",
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
        reason="Need approval",
    )

    # Delegate approves using delegated approval authority
    decided = run(
        sessions,
        approval_service.decide_approval_request,
        school_context(org_id, delegate.user_id, school_a.id),
        request_id=req.id,
        decision="APPROVED",
        remarks="Approved under delegation",
    )
    assert decided.status == "APPROVED"

    # ApprovalDecision records delegation_id provenance (AC-SCH-014-16)
    with sessions() as s, s.begin():
        dec = s.scalar(select(ApprovalDecision).where(ApprovalDecision.approval_request_id == req.id))
        assert dec is not None and dec.delegation_id == del_row["id"]

    # Authorization audit history returns delegation and approval events (RBAC-026)
    audit = run(sessions, del_service.list_authorization_audit, admin, school_id=school_a.id)
    actions = {a["action_code"] for a in audit}
    assert "permission_delegation.approval_authority.granted" in actions


def test_a_delegate_cannot_approve_the_delegators_own_request(sessions: Sessions):
    """Delegated authority is the delegator's authority, and nobody approves their own request."""
    tenant = make_tenant(sessions, "SelfAppr")
    org_id = tenant.organization.id
    school_a = tenant.schools[0]
    admin = tenant.admin.context
    rule = run(
        sessions,
        approval_service.create_approval_policy_rule,
        admin,
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
        rule_code="SELF_DEL_RULE",
        target_kind="TEST_TARGET",
        action_code="TEST_ACT",
        create_permission="school.view",
        approve_permission="campus.manage",
        allow_delegation=True,
        effective_from=date(2026, 1, 1),
        change_reason="Delegated self-approval test",
    )
    run(
        sessions,
        approval_service.activate_approval_policy_rule,
        admin,
        rule_id=rule.id,
        expected_row_version=rule.row_version,
    )
    basic = make_role(sessions, tenant, "SELF_BASIC", ("school.view",))
    delegate = make_person(sessions, tenant, "self_delegate")
    give(sessions, admin, delegate, basic, school=school_a)
    other = make_person(sessions, tenant, "self_other")
    give(sessions, admin, other, basic, school=school_a)
    delegation = run(
        sessions,
        del_service.grant_delegation,
        admin,
        recipient_membership_id=delegate.membership.id,
        permission_code="campus.manage",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Approval delegate during absence",
        ends_at=_hours(12),
        delegation_kind=del_service.APPROVAL_AUTHORITY,
        approval_policy_rule_id=rule.id,
    )

    def submit(user_id: int, target_id: int):
        return run(
            sessions,
            approval_service.create_approval_request,
            school_context(org_id, user_id, school_a.id),
            request_type="SELF_DEL_RULE",
            target_kind="TEST_TARGET",
            target_id=target_id,
            requested_action="TEST_ACT",
            scope=ScopeType.SCHOOL,
            school_id=school_a.id,
            reason="Need approval",
        )

    def decide(request_id: int, decision: str):
        return run(
            sessions,
            approval_service.decide_approval_request,
            school_context(org_id, delegate.user_id, school_a.id),
            request_id=request_id,
            decision=decision,
            remarks="Delegated decision",
        )

    own = submit(admin.actor_user_id, 1)  # the delegator's own request
    for decision in ("APPROVED", "REJECTED"):
        with pytest.raises(AccessDenied):
            decide(own.id, decision)
    with sessions() as s, s.begin():
        assert s.get(type(own), own.id).status == "PENDING"
        assert not s.scalars(select(ApprovalDecision).where(ApprovalDecision.approval_request_id == own.id)).all()

    # The same delegation does decide another person's request, so the refusal above is about
    # whose request it is, not a delegation that never worked.
    theirs = submit(other.user_id, 2)
    assert decide(theirs.id, "APPROVED").status == "APPROVED"
    with sessions() as s, s.begin():
        row = s.scalar(select(ApprovalDecision).where(ApprovalDecision.approval_request_id == theirs.id))
        assert row.delegation_id == delegation["id"]
