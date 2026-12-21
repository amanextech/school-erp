"""Focused tests for RBAC-025 / RBAC-IMPL-004: Subscription and Module Entitlement Enforcement.

Covers:
- Centralized module catalogue (5 mandatory + 2 optional: STUDENT_MANAGEMENT, STUDENT_FEES).
- 2x2 matrix: entitled/unentitled x authorized/unauthorized.
- Trust-wide vs School-specific vs cross-School / cross-Trust boundaries.
- Deterministic overlap (ACTIVE beats EXPIRED/REVOKED/SCHEDULED).
- Approved expiry policy (normal expiry allows read/report/export, blocks write with ENTITLEMENT_EXPIRED;
  privacy/retention compliance stays exempt; RESTRICTED and REVOKED block both read and write).
- Scheduled future-dated entitlement, amendment with optimistic concurrency, and platform audit events.
- Platform Operator independence (tenant admin cannot mutate entitlements).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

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

from app.audit.models import PlatformAuditEvent
from app.authz.context import PlatformContext
from app.entitlements import service as ent_service
from app.entitlements.catalogue import (
    CORE_AUTH,
    MANDATORY_MODULES,
    STUDENT_FEES,
    STUDENT_MANAGEMENT,
)
from app.errors import AccessDenied, ConcurrentUpdate, InvalidInput
from app.platform.models import OWNER, PlatformOperator, PlatformRoleAssignment
from app.students._scope import begin

pytestmark = pytest.mark.integration


def _hours(n: float) -> datetime:
    return datetime.now(UTC) + timedelta(hours=n)


def _make_platform_owner(sessions: Sessions, label: str = "ent_owner"):
    tenant = make_tenant(sessions, f"Plat{label}")
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        op = PlatformOperator(user_id=tenant.admin.user_id, status="ACTIVE")
        s.add(op)
        s.flush()
        s.add(PlatformRoleAssignment(operator_id=op.id, role_code=OWNER, status="ACTIVE"))
        op_id = op.id
    return PlatformContext(actor_user_id=tenant.admin.user_id, correlation_id=str(uuid.uuid4())), op_id


def test_entitlement_2x2_matrix_and_mandatory_foundations(sessions: Sessions):
    """AC-025-48, AC-025-49, AC-025-92, AC-025-94, AC-025-95."""
    plat_ctx, _ = _make_platform_owner(sessions, "2x2")
    tenant = make_tenant(sessions, "Ent2x2")
    org_id = tenant.organization.id
    school_a = tenant.schools[0]
    admin = tenant.admin.context

    stu_role = make_role(sessions, tenant, "ENT_STU", ("school.view", "student.view", "student.manage"))
    auth_user = make_person(sessions, tenant, "ent_auth")
    give(sessions, admin, auth_user, stu_role, school=school_a)

    plain_role = make_role(sessions, tenant, "ENT_PLAIN", ("school.view",))
    unauth_user = make_person(sessions, tenant, "ent_unauth")
    give(sessions, admin, unauth_user, plain_role, school=school_a)

    # Mandatory foundations are always MANDATORY even with 0 entitlements
    with sessions() as s, s.begin():
        for code in MANDATORY_MODULES:
            assert ent_service.resolve_module_state(s, org_id, code, school_id=school_a.id) == "MANDATORY"
        assert ent_service.resolve_module_state(s, org_id, STUDENT_MANAGEMENT, school_id=school_a.id) == "NEVER_ENTITLED"
        assert ent_service.resolve_module_state(s, org_id, STUDENT_FEES, school_id=school_a.id) == "NEVER_ENTITLED"

    # Unentitled + authorized -> ENTITLEMENT_REQUIRED
    with sessions() as s, s.begin():
        with pytest.raises(AccessDenied) as exc:
            begin(s, school_context(org_id, auth_user.user_id, school_a.id), org_id, school_a.id, "student.view")
        assert exc.value.reason == "ENTITLEMENT_REQUIRED"

    # Unentitled + unauthorized -> NOT_PERMITTED (RBAC checked independently)
    with sessions() as s, s.begin():
        with pytest.raises(AccessDenied) as exc:
            begin(s, school_context(org_id, unauth_user.user_id, school_a.id), org_id, school_a.id, "student.view")
        assert exc.value.reason == "NOT_PERMITTED"

    # Grant STUDENT_MANAGEMENT on school_a ONLY
    run(
        sessions,
        ent_service.grant_entitlement,
        plat_ctx,
        organization_id=org_id,
        module_code=STUDENT_MANAGEMENT,
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Pilot subscription",
    )

    # Entitled + authorized -> ALLOWED
    with sessions() as s, s.begin():
        sch, _ = begin(
            s, school_context(org_id, auth_user.user_id, school_a.id), org_id, school_a.id, "student.manage", write=True
        )
        assert sch.id == school_a.id

    # Entitled + unauthorized -> NOT_PERMITTED
    with sessions() as s, s.begin():
        with pytest.raises(AccessDenied) as exc:
            begin(s, school_context(org_id, unauth_user.user_id, school_a.id), org_id, school_a.id, "student.view")
        assert exc.value.reason == "NOT_PERMITTED"

    # STUDENT_FEES remains independent and unentitled
    with sessions() as s, s.begin():
        assert ent_service.resolve_module_state(s, org_id, STUDENT_FEES, school_id=school_a.id) == "NEVER_ENTITLED"


def test_entitlement_scope_isolation_and_overlap(sessions: Sessions):
    """AC-025-12..16, AC-025-23, AC-025-96."""
    plat_ctx, _ = _make_platform_owner(sessions, "Scope")
    tenant_a = make_tenant(sessions, "EntA")
    tenant_b = make_tenant(sessions, "EntB")
    school_a1, school_a2 = tenant_a.schools[0], tenant_a.schools[1]
    school_b1 = tenant_b.schools[0]

    # School-specific grant on A1 does NOT unlock A2 or B1
    run(
        sessions,
        ent_service.grant_entitlement,
        plat_ctx,
        organization_id=tenant_a.organization.id,
        module_code=STUDENT_MANAGEMENT,
        scope_type="SCHOOL",
        school_id=school_a1.id,
        reason="School A1 only",
    )
    with sessions() as s, s.begin():
        assert ent_service.resolve_module_state(s, tenant_a.organization.id, STUDENT_MANAGEMENT, school_id=school_a1.id) == "ACTIVE"
        assert ent_service.resolve_module_state(s, tenant_a.organization.id, STUDENT_MANAGEMENT, school_id=school_a2.id) == "NEVER_ENTITLED"
        assert ent_service.resolve_module_state(s, tenant_b.organization.id, STUDENT_MANAGEMENT, school_id=school_b1.id) == "NEVER_ENTITLED"

    # Trust-wide grant on tenant_a covers A2 too, still NOT tenant_b
    run(
        sessions,
        ent_service.grant_entitlement,
        plat_ctx,
        organization_id=tenant_a.organization.id,
        module_code=STUDENT_MANAGEMENT,
        scope_type="TENANT",
        reason="Trust-wide coverage",
    )
    with sessions() as s, s.begin():
        assert ent_service.resolve_module_state(s, tenant_a.organization.id, STUDENT_MANAGEMENT, school_id=school_a2.id) == "ACTIVE"
        assert ent_service.resolve_module_state(s, tenant_b.organization.id, STUDENT_MANAGEMENT, school_id=school_b1.id) == "NEVER_ENTITLED"


def test_entitlement_expiry_policy_restricted_and_audit(sessions: Sessions):
    """AC-025-50..66, AC-025-68, AC-025-73, AC-025-82..84."""
    plat_ctx, _ = _make_platform_owner(sessions, "Exp")
    tenant = make_tenant(sessions, "EntExp")
    org_id = tenant.organization.id
    school_a = tenant.schools[0]
    admin = tenant.admin.context

    stu_role = make_role(
        sessions, tenant, "ENT_EXP", ("school.view", "student.view", "student.manage", "student_privacy.view")
    )
    user = make_person(sessions, tenant, "ent_exp_user")
    give(sessions, admin, user, stu_role, school=school_a)

    # Mandatory module cannot be subscribed; tenant admin cannot grant entitlements
    with pytest.raises(InvalidInput):
        run(
            sessions,
            ent_service.grant_entitlement,
            plat_ctx,
            organization_id=org_id,
            module_code=CORE_AUTH,
            scope_type="TENANT",
            reason="Invalid mandatory",
        )
    with pytest.raises(AccessDenied):
        run(
            sessions,
            ent_service.grant_entitlement,
            admin,
            organization_id=org_id,
            module_code=STUDENT_MANAGEMENT,
            scope_type="SCHOOL",
            school_id=school_a.id,
            reason="Tenant self-grant must fail",
        )

    # Past-expired entitlement: read allowed (read_only=True), write refused ENTITLEMENT_EXPIRED,
    # privacy compliance exempt!
    ent = run(
        sessions,
        ent_service.grant_entitlement,
        plat_ctx,
        organization_id=org_id,
        module_code=STUDENT_MANAGEMENT,
        scope_type="SCHOOL",
        school_id=school_a.id,
        starts_at=_hours(-48),
        ends_at=_hours(-1),
        reason="Expired contract",
    )
    u_ctx = school_context(org_id, user.user_id, school_a.id)
    with sessions() as s, s.begin():
        assert ent_service.resolve_module_state(s, org_id, STUDENT_MANAGEMENT, school_id=school_a.id) == "EXPIRED"
        # Read allowed
        sch, _ = begin(s, u_ctx, org_id, school_a.id, "student.view", write=False)
        assert sch.id == school_a.id
        # Write refused with ENTITLEMENT_EXPIRED
        with pytest.raises(AccessDenied) as exc:
            begin(s, u_ctx, org_id, school_a.id, "student.manage", write=True)
        assert exc.value.reason == "ENTITLEMENT_EXPIRED"
        # Privacy/retention compliance remains allowed after normal expiry (AC-025-66)
        sch2, _ = begin(s, u_ctx, org_id, school_a.id, "student_privacy.view", write=True)
        assert sch2.id == school_a.id

    # Status summary exposes read_only=True
    with sessions() as s, s.begin():
        statuses = {x["module_code"]: x for x in ent_service.get_institution_module_statuses(s, org_id, school_id=school_a.id)}
        assert statuses[STUDENT_MANAGEMENT]["state"] == "EXPIRED"
        assert statuses[STUDENT_MANAGEMENT]["read_only"] is True
        assert statuses[STUDENT_MANAGEMENT]["read_allowed"] is True
        assert statuses[STUDENT_MANAGEMENT]["write_allowed"] is False

    # Optimistic concurrency on amend
    amended = run(
        sessions,
        ent_service.amend_entitlement,
        plat_ctx,
        organization_id=org_id,
        entitlement_id=ent["id"],
        expected_row_version=ent["row_version"],
        ends_at=_hours(24),
        reason="Renewed for 24h",
    )
    assert amended["row_version"] == ent["row_version"] + 1
    with pytest.raises(ConcurrentUpdate):
        run(
            sessions,
            ent_service.amend_entitlement,
            plat_ctx,
            organization_id=org_id,
            entitlement_id=ent["id"],
            expected_row_version=ent["row_version"],
            ends_at=_hours(48),
            reason="Stale version",
        )

    # RESTRICTED blocks both read and write
    run(
        sessions,
        ent_service.revoke_entitlement,
        plat_ctx,
        organization_id=org_id,
        entitlement_id=amended["id"],
        expected_row_version=amended["row_version"],
        target_status="RESTRICTED",
        reason="Security restriction",
    )
    with sessions() as s, s.begin():
        assert ent_service.resolve_module_state(s, org_id, STUDENT_MANAGEMENT, school_id=school_a.id) == "RESTRICTED"
        with pytest.raises(AccessDenied) as exc:
            begin(s, u_ctx, org_id, school_a.id, "student.view", write=False)
        assert exc.value.reason == "ENTITLEMENT_REQUIRED"

    # Platform audit trail captured grant, amend, and restrict
    with sessions() as s, s.begin():
        actions = set(
            s.scalars(
                select(PlatformAuditEvent.action_code).where(
                    PlatformAuditEvent.organization_id == org_id,
                    PlatformAuditEvent.subject_kind == "organization_module_entitlement",
                )
            ).all()
        )
        assert {"module_entitlement.granted", "module_entitlement.amended", "module_entitlement.restricted"} <= actions


def test_r1_restricted_overrides_active_and_exact_exemption_allowlist(sessions: Sessions):
    """AC-R1-01, AC-R1-02, AC-R1-04, AC-R1-24, AC-R1-25."""
    from app.entitlements.catalogue import is_expiry_exempt_permission
    from app.errors import Conflict

    # Broad prefix match is gone: unknown future code is NOT exempt
    assert is_expiry_exempt_permission("student_privacy.view") is True
    assert is_expiry_exempt_permission("student_privacy.approve") is True
    assert is_expiry_exempt_permission("student_privacy.future_operational_op") is False
    assert is_expiry_exempt_permission("student.manage") is False

    plat_ctx, _ = _make_platform_owner(sessions, "R1Rest")
    tenant = make_tenant(sessions, "EntR1")
    org_id = tenant.organization.id
    school_a = tenant.schools[0]

    # Active School-specific grant + expired Trust-wide grant -> ACTIVE (AC-R1-01)
    exp_trust = run(
        sessions,
        ent_service.grant_entitlement,
        plat_ctx,
        organization_id=org_id,
        module_code=STUDENT_MANAGEMENT,
        scope_type="TENANT",
        starts_at=_hours(-72),
        ends_at=_hours(-2),
        reason="Expired trust grant",
    )
    act_sch = run(
        sessions,
        ent_service.grant_entitlement,
        plat_ctx,
        organization_id=org_id,
        module_code=STUDENT_MANAGEMENT,
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Active school grant",
    )
    with sessions() as s, s.begin():
        assert ent_service.resolve_module_state(s, org_id, STUDENT_MANAGEMENT, school_id=school_a.id) == "ACTIVE"

    # RESTRICTED Trust-wide grant ALWAYS overrides ACTIVE School-specific grant (AC-R1-02)
    run(
        sessions,
        ent_service.revoke_entitlement,
        plat_ctx,
        organization_id=org_id,
        entitlement_id=exp_trust["id"],
        expected_row_version=exp_trust["row_version"],
        target_status="RESTRICTED",
        reason="Security restriction overrides active school grant",
    )
    with sessions() as s, s.begin():
        assert ent_service.resolve_module_state(s, org_id, STUDENT_MANAGEMENT, school_id=school_a.id) == "RESTRICTED"

    # Amending a RESTRICTED record is refused (AC-R1-04)
    with pytest.raises(Conflict):
        run(
            sessions,
            ent_service.amend_entitlement,
            plat_ctx,
            organization_id=org_id,
            entitlement_id=exp_trust["id"],
            expected_row_version=exp_trust["row_version"] + 1,
            ends_at=_hours(24),
            reason="Cannot amend restricted record",
        )

    # Revoking active school grant leaves RESTRICTED intact
    run(
        sessions,
        ent_service.revoke_entitlement,
        plat_ctx,
        organization_id=org_id,
        entitlement_id=act_sch["id"],
        expected_row_version=act_sch["row_version"],
        target_status="REVOKED",
        reason="Revoke school grant",
    )
    with sessions() as s, s.begin():
        assert ent_service.resolve_module_state(s, org_id, STUDENT_MANAGEMENT, school_id=school_a.id) == "RESTRICTED"

    # Scheduled future-dated entitlement on a fresh org refuses access until starts_at
    tenant2 = make_tenant(sessions, "EntR1Sched")
    run(
        sessions,
        ent_service.grant_entitlement,
        plat_ctx,
        organization_id=tenant2.organization.id,
        module_code=STUDENT_MANAGEMENT,
        scope_type="TENANT",
        starts_at=_hours(24),
        ends_at=_hours(72),
        reason="Future scheduled entitlement",
    )
    with sessions() as s, s.begin():
        assert ent_service.resolve_module_state(s, tenant2.organization.id, STUDENT_MANAGEMENT) == "SCHEDULED"
        with pytest.raises(AccessDenied) as exc:
            ent_service.require_module_entitlement(s, tenant2.organization.id, STUDENT_MANAGEMENT, write=False)
        assert exc.value.reason == "ENTITLEMENT_REQUIRED"


def test_r2_cross_school_transfer_blocks_unentitled_destination(sessions: Sessions):
    """Section 4A: entitled originating School cannot transfer into an unentitled destination School."""
    from datetime import date
    from app.students import lifecycle as stu_life
    from app.students.models import Student, StudentSchoolRecord

    plat_ctx, _ = _make_platform_owner(sessions, "R2Xfer")
    tenant = make_tenant(sessions, "EntR2Xfer")
    org_id = tenant.organization.id
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    admin = tenant.admin.context

    # Grant STUDENT_MANAGEMENT on school_a ONLY (school_b is NEVER_ENTITLED)
    run(
        sessions,
        ent_service.grant_entitlement,
        plat_ctx,
        organization_id=org_id,
        module_code=STUDENT_MANAGEMENT,
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Origin school only",
    )

    # Create student record in school_a via migrator fixture
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        stu = Student(organization_id=org_id, origin_school_id=school_a.id, status="ACTIVE")
        s.add(stu)
        s.flush()
        s.add(
            StudentSchoolRecord(
                organization_id=org_id,
                student_id=stu.id,
                school_id=school_a.id,
                status="ACTIVE",
                started_on=date(2026, 6, 1),
            )
        )
        stu_id = stu.id

    xfer_role = make_role(sessions, tenant, "R2_XFER", ("school.view", "student.view", "student_transfer.request"))
    actor = make_person(sessions, tenant, "r2_xfer_actor")
    give(sessions, admin, actor, xfer_role, school=school_a)

    with sessions() as s, s.begin():
        with pytest.raises(AccessDenied) as exc:
            stu_life.request_transfer(
                s,
                school_context(org_id, actor.user_id, school_a.id),
                org_id,
                school_a.id,
                stu_id,
                destination_school_id=school_b.id,
                effective_on=date(2026, 7, 1),
                reason="Should fail because destination school is unentitled",
            )
        assert exc.value.reason == "ENTITLEMENT_REQUIRED"
