"""Focused Student Foundation runtime independent-authority tests (RBAC-IMPL-003-R2-FINAL).

Proves that ``app.students._scope.begin()`` enforces ``Access.independent_require()`` /
``Access.independent_allows()`` for all four Student Foundation governed decision permissions:
- student_register.decide
- student_transfer.decide
- student_privacy.approve
- student_retention.approve

Also verifies preservation of:
- Legitimate independent role-based authority
- Permitted direct individual ALLOW overrides
- Explicit individual DENY precedence
- Ordinary non-governed Student permissions via GENERAL_PERMISSION delegation
- Cross-School institutional boundaries
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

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

from app.authz import delegations as del_service
from app.authz import overrides as ov_service
from app.authz.context import PlatformContext
from app.authz.models import Permission, PermissionDelegation
from app.entitlements import service as ent_service
from app.entitlements.catalogue import STUDENT_MANAGEMENT
from app.errors import AccessDenied
from app.organizations.models import ACTIVE
from app.platform.models import OWNER, PlatformOperator, PlatformRoleAssignment
from app.students._scope import begin

pytestmark = pytest.mark.integration

STUDENT_DECISION_PERMS = (
    "student_register.decide",
    "student_transfer.decide",
    "student_privacy.approve",
    "student_retention.approve",
)


def _hours(n: float) -> datetime:
    return datetime.now(UTC) + timedelta(hours=n)


def _grant_student_mgmt(sessions: Sessions, org_id: int, label: str = "r2f") -> None:
    """Grant active TENANT STUDENT_MANAGEMENT entitlement in disposable test DB."""
    import uuid
    from app.entitlements.models import ModuleCatalogue, OrganizationModuleEntitlement
    from sqlalchemy import select

    op_tenant = make_tenant(sessions, f"Plat{label}")
    now = datetime.now(UTC)
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        op = PlatformOperator(user_id=op_tenant.admin.user_id, status="ACTIVE")
        s.add(op)
        s.flush()
        s.add(PlatformRoleAssignment(operator_id=op.id, role_code=OWNER, status="ACTIVE"))
        mod_id = s.scalar(
            select(ModuleCatalogue.id).where(ModuleCatalogue.module_code == STUDENT_MANAGEMENT)
        )
        s.add(
            OrganizationModuleEntitlement(
                organization_id=org_id,
                module_id=mod_id,
                scope_type="TENANT",
                school_id=None,
                status="ACTIVE",
                starts_at=now - timedelta(minutes=5),
                ends_at=None,
                reason=f"Test entitlement ({uuid.uuid4().hex[:8]})",
                granted_by_operator_id=op.id,
            )
        )


def test_student_begin_refuses_delegation_for_governed_decisions(sessions: Sessions):
    """Defense-in-depth fixture: pre-existing GENERAL_PERMISSION rows cannot pass begin()."""
    tenant = make_tenant(sessions, "R3R2FinDel")
    org_id = tenant.organization.id
    school_a = tenant.schools[0]
    admin = tenant.admin.context
    _grant_student_mgmt(sessions, org_id, "r2fdel")

    base_role = make_role(sessions, tenant, "R3R2F_BASE", ("school.view",))
    recip = make_person(sessions, tenant, "r3r2f_recip")
    give(sessions, admin, recip, base_role, school=school_a)

    # Insert controlled defense-in-depth GENERAL_PERMISSION rows (unobtainable via production APIs)
    now = datetime.now(UTC)
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        for code in STUDENT_DECISION_PERMS:
            perm_id = s.scalar(select(Permission.id).where(Permission.code == code))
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
        for code in STUDENT_DECISION_PERMS:
            # Single-permission check refused
            with pytest.raises(AccessDenied):
                begin(s, recip_ctx, org_id, school_a.id, code, write=True)
            # Tuple-permission check refused too
            with pytest.raises(AccessDenied):
                begin(s, recip_ctx, org_id, school_a.id, (code,), write=True)

    # Ordinary non-governed Student permission (student.view) via GENERAL_PERMISSION STILL WORKS
    viewer_role = make_role(sessions, tenant, "R3R2F_VIEW", ("school.view", "student.view", "role.assign"))
    grantor = make_person(sessions, tenant, "r3r2f_grantor")
    give(sessions, admin, grantor, viewer_role, school=school_a)
    run(
        sessions,
        del_service.grant_delegation,
        school_context(org_id, grantor.user_id, school_a.id),
        recipient_membership_id=recip.membership.id,
        permission_code="student.view",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Ordinary student view delegation",
        ends_at=_hours(12),
        delegation_kind=del_service.GENERAL_PERMISSION,
    )
    with sessions() as s, s.begin():
        sch, _ = begin(s, recip_ctx, org_id, school_a.id, "student.view", write=False)
        assert sch.id == school_a.id


def test_student_begin_preserves_independent_allow_deny_and_scope(sessions: Sessions):
    """Independent role authority and direct ALLOW pass; DENY and cross-School fail."""
    tenant = make_tenant(sessions, "R3R2FinInd")
    org_id = tenant.organization.id
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    admin = tenant.admin.context
    _grant_student_mgmt(sessions, org_id, "r2find")

    # Role-based independent authority on school_a
    decider_role = make_role(sessions, tenant, "R3R2F_DEC", ("school.view",) + STUDENT_DECISION_PERMS)
    decider = make_person(sessions, tenant, "r3r2f_decider")
    give(sessions, admin, decider, decider_role, school=school_a)

    dec_ctx = school_context(org_id, decider.user_id, school_a.id)
    with sessions() as s, s.begin():
        for code in STUDENT_DECISION_PERMS:
            sch, _ = begin(s, dec_ctx, org_id, school_a.id, code, write=True)
            assert sch.id == school_a.id

    # Cross-School boundary refused
    dec_ctx_b = school_context(org_id, decider.user_id, school_b.id)
    with sessions() as s, s.begin():
        with pytest.raises(AccessDenied):
            begin(s, dec_ctx_b, org_id, school_b.id, "student_register.decide", write=True)

    # Explicit DENY blocks independent role authority
    ov_deny = run(
        sessions,
        ov_service.grant_permission_override,
        admin,
        membership_id=decider.membership.id,
        permission_code="student_privacy.approve",
        effect="DENY",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Deny privacy approval",
    )
    with sessions() as s, s.begin():
        with pytest.raises(AccessDenied):
            begin(s, dec_ctx, org_id, school_a.id, "student_privacy.approve", write=True)

    run(
        sessions,
        ov_service.revoke_permission_override,
        admin,
        membership_id=decider.membership.id,
        override_id=ov_deny["id"],
        expected_row_version=ov_deny["row_version"],
        reason="Restore",
    )

    # Direct individual ALLOW override passes begin()
    base_role = make_role(sessions, tenant, "R3R2F_OV", ("school.view",))
    ov_user = make_person(sessions, tenant, "r3r2f_ov_user")
    give(sessions, admin, ov_user, base_role, school=school_a)
    run(
        sessions,
        ov_service.grant_permission_override,
        admin,
        membership_id=ov_user.membership.id,
        permission_code="student_transfer.decide",
        effect="ALLOW",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Direct individual grant",
    )
    ov_ctx = school_context(org_id, ov_user.user_id, school_a.id)
    with sessions() as s, s.begin():
        sch, _ = begin(s, ov_ctx, org_id, school_a.id, "student_transfer.decide", write=True)
        assert sch.id == school_a.id
