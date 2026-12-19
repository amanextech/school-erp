"""PLATFORM-AUDIT-REMEDIATION-001: MariaDB concurrency, query efficiency, and API regression tests."""

from __future__ import annotations

from datetime import timedelta
from threading import Barrier, Thread
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.approvals.models import ApprovalRequest
from app.audit.events import platform_event
from app.audit.models import PlatformAuditEvent
from app.audit import repository as audit_repo
from app.authn.models import UserInvitation
from app.authn.otp import EmailDeliveryError
from app.authn.service import accept_invitation
from app.authn.tokens import generate_token
from app.authz.context import PlatformContext, ScopeType
from app.authz.models import OrganizationMembership, Role, UserAccount
from app.db.columns import UTC_NOW
from app.errors import AccessDenied, Conflict
from app.main import create_app
from app.organizations.models import ACTIVE, Organization
from app.platform import admin as platform_admin
from app.platform import invitations as platform_invitations
from app.platform import registry as platform_registry
from app.platform.models import (
    OWNER,
    SECURITY,
    SUPPORT,
    PlatformBootstrap,
    PlatformOperator,
    PlatformOperatorInvitation,
    PlatformOperatorInvitationRole,
    PlatformRoleAssignment,
)
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_security_foundation_001 import _client_as

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def _make_verified_user(engine: Engine, email: str, username: str) -> UserAccount:
    with Session(engine) as session, session.begin():
        user = UserAccount(
            login_email=email,
            username=username,
            account_status=ACTIVE,
        )
        session.add(user)
        session.flush()
        now = session.scalar(select(UTC_NOW))
        user.email_verified_at = now
        session.flush()
        session.expunge(user)
        return user


def _make_owner(
    engine: Engine, email: str, username: str, *, bootstrap: bool = False
) -> tuple[UserAccount, PlatformOperator]:
    with Session(engine) as session, session.begin():
        user = UserAccount(
            login_email=email,
            username=username,
            account_status=ACTIVE,
        )
        session.add(user)
        session.flush()
        now = session.scalar(select(UTC_NOW))
        user.email_verified_at = now
        op = PlatformOperator(user_id=user.id, status=ACTIVE)
        session.add(op)
        session.flush()
        session.add(PlatformRoleAssignment(operator_id=op.id, role_code=OWNER, status=ACTIVE))
        if bootstrap and session.get(PlatformBootstrap, 1) is None:
            session.add(PlatformBootstrap(id=1, operator_id=op.id))
        session.flush()
        session.expunge(user)
        session.expunge(op)
        return user, op


def test_a02_01_missing_email_adapter_refuses_without_persisting_invite(
    migrator_engine: Engine, authority_engine: Engine, app_engine: Engine
) -> None:
    owner, _ = _make_owner(migrator_engine, "owner-a0201@example.test", "owner.a0201", bootstrap=True)

    with Session(authority_engine) as s:
        with pytest.raises(EmailDeliveryError):
            platform_invitations.issue_operator_invitation(
                s,
                PlatformContext(actor_user_id=owner.id),
                email="newop-a0201@example.test",
                roles=[SUPPORT],
                email_adapter=None,
            )
    with Session(app_engine) as s:
        page = platform_invitations.list_operator_invitations(
            s, PlatformContext(actor_user_id=owner.id)
        )
        assert page.total == 0


def test_a02_02_queued_mutation_rejected_after_actor_owner_revoked(
    migrator_engine: Engine, authority_engine: Engine
) -> None:
    owner1, _ = _make_owner(migrator_engine, "owner1-a0202@example.test", "owner1.a0202", bootstrap=True)
    owner2, _ = _make_owner(migrator_engine, "owner2-a0202@example.test", "owner2.a0202")
    target, _ = _make_owner(migrator_engine, "target-a0202@example.test", "target.a0202")

    s1 = Session(migrator_engine)
    s2 = Session(authority_engine)
    errors: list[Exception] = []
    lock_acquired = Barrier(2)

    def actor1_revoke() -> None:
        with s1.begin():
            platform_admin._lock_platform(s1)
            lock_acquired.wait(timeout=10)
            time.sleep(0.25)
            op2 = s1.scalar(select(PlatformOperator).where(PlatformOperator.user_id == owner2.id))
            role_row = s1.scalar(
                select(PlatformRoleAssignment).where(
                    PlatformRoleAssignment.operator_id == op2.id,
                    PlatformRoleAssignment.role_code == OWNER,
                    PlatformRoleAssignment.status == ACTIVE,
                )
            )
            role_row.status = "REVOKED"

    def actor2_queued_grant() -> None:
        lock_acquired.wait(timeout=10)
        try:
            platform_admin.grant_operator_role(
                s2,
                user_id=target.id,
                role_code=SECURITY,
                reason="Queued grant after revocation",
                context=PlatformContext(actor_user_id=owner2.id),
            )
        except Exception as exc:
            errors.append(exc)

    t1 = Thread(target=actor1_revoke)
    t2 = Thread(target=actor2_queued_grant)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)
    s1.close()
    s2.close()

    assert len(errors) == 1
    assert isinstance(errors[0], AccessDenied)

    with Session(migrator_engine) as s_check:
        target_roles = platform_admin.list_operator_roles(s_check, user_id=target.id)[1]
        assert not any(r.role_code == SECURITY and r.status == ACTIVE for r in target_roles)
        granted_events = s_check.scalars(
            select(PlatformAuditEvent).where(PlatformAuditEvent.action_code == "platform.role_granted")
        ).all()
        assert granted_events == []


def test_a02_03_concurrent_platform_and_tenant_acceptance_mutually_exclusive(
    migrator_engine: Engine, authority_engine: Engine
) -> None:
    owner, _ = _make_owner(migrator_engine, "owner-a0203@example.test", "owner.a0203", bootstrap=True)
    candidate = _make_verified_user(migrator_engine, "cand-a0203@example.test", "cand.a0203")

    with Session(migrator_engine) as s_setup, s_setup.begin():
        org = Organization(
            legal_name="Exclusivity Trust",
            display_name="Exclusivity Trust",
            organization_type="TRUST",
            status=ACTIVE,
            timezone="Asia/Kolkata",
        )
        s_setup.add(org)
        s_setup.flush()
        role = Role(
            organization_id=org.id,
            role_code="ORG_STAFF",
            display_name="Staff",
            is_system_role=False,
            status=ACTIVE,
        )
        s_setup.add(role)
        s_setup.flush()
        now = s_setup.scalar(select(UTC_NOW))
        t_raw, t_hash = generate_token()
        s_setup.add(
            UserInvitation(
                organization_id=org.id,
                invited_email=candidate.login_email,
                role_id=role.id,
                scope_type=ScopeType.TENANT.value,
                token_hash=t_hash,
                status="PENDING",
                invited_by_user_id=owner.id,
                expires_at=now + timedelta(hours=24),
            )
        )
        p_raw, p_hash = generate_token()
        pinv = PlatformOperatorInvitation(
            invited_email=candidate.login_email,
            status="PENDING",
            token_hash=p_hash,
            invited_by_user_id=owner.id,
            expires_at=now + timedelta(hours=24),
        )
        s_setup.add(pinv)
        s_setup.flush()
        s_setup.add(PlatformOperatorInvitationRole(invitation_id=pinv.id, role_code=SUPPORT))

    barrier = Barrier(2)
    results: list[str] = []

    def accept_platform() -> None:
        with Session(authority_engine) as s:
            barrier.wait(timeout=10)
            try:
                platform_invitations.accept_operator_invitation(
                    s, token=p_raw, accepting_user_id=candidate.id
                )
                results.append("platform_ok")
            except (Conflict, AccessDenied):
                results.append("platform_refused")

    def accept_tenant() -> None:
        with Session(authority_engine) as s:
            barrier.wait(timeout=10)
            try:
                accept_invitation(s, token=t_raw, accepting_user_id=candidate.id)
                results.append("tenant_ok")
            except (Conflict, AccessDenied):
                results.append("tenant_refused")

    t1 = Thread(target=accept_platform)
    t2 = Thread(target=accept_tenant)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert sorted(results) in (["platform_ok", "tenant_refused"], ["platform_refused", "tenant_ok"])
    with Session(migrator_engine) as s_check:
        has_op = (
            s_check.scalar(select(PlatformOperator.id).where(PlatformOperator.user_id == candidate.id))
            is not None
        )
        has_mem = (
            s_check.scalar(
                select(OrganizationMembership.id).where(OrganizationMembership.user_id == candidate.id)
            )
            is not None
        )
        assert has_op ^ has_mem


def test_a02_04_approvals_overview_derives_expired_status(
    migrator_engine: Engine, app_engine: Engine
) -> None:
    owner, _ = _make_owner(migrator_engine, "owner-a0204@example.test", "owner.a0204", bootstrap=True)
    requester = _make_verified_user(migrator_engine, "req-a0204@example.test", "req.a0204")

    with Session(migrator_engine, expire_on_commit=False) as s, s.begin():
        org = Organization(
            legal_name="Approval Trust",
            display_name="Approval Trust",
            organization_type="TRUST",
            status=ACTIVE,
            timezone="Asia/Kolkata",
        )
        s.add(org)
        s.flush()
        now = s.scalar(select(UTC_NOW))
        s.add_all(
            [
                ApprovalRequest(
                    organization_id=org.id,
                    request_type="FEE_WAIVER",
                    target_kind="FEE",
                    target_id=1,
                    requested_action="waive",
                    reason="test",
                    required_permission="fee.waive",
                    scope_type=ScopeType.TENANT.value,
                    requested_by_user_id=requester.id,
                    status="PENDING",
                    expires_at=now - timedelta(hours=1),
                    correlation_id=f"cid-{uuid4().hex[:8]}",
                ),
                ApprovalRequest(
                    organization_id=org.id,
                    request_type="FEE_WAIVER",
                    target_kind="FEE",
                    target_id=2,
                    requested_action="waive",
                    reason="test",
                    required_permission="fee.waive",
                    scope_type=ScopeType.TENANT.value,
                    requested_by_user_id=requester.id,
                    status="PENDING",
                    expires_at=now + timedelta(hours=12),
                    correlation_id=f"cid-{uuid4().hex[:8]}",
                ),
                ApprovalRequest(
                    organization_id=org.id,
                    request_type="FEE_WAIVER",
                    target_kind="FEE",
                    target_id=3,
                    requested_action="waive",
                    reason="test",
                    required_permission="fee.waive",
                    scope_type=ScopeType.TENANT.value,
                    requested_by_user_id=requester.id,
                    status="APPROVED",
                    expires_at=now - timedelta(hours=2),
                    decided_at=now - timedelta(hours=3),
                    decided_by_user_id=owner.id,
                    correlation_id=f"cid-{uuid4().hex[:8]}",
                ),
            ]
        )

    ctx = PlatformContext(actor_user_id=owner.id)
    with Session(app_engine) as s:
        all_page = platform_registry.list_approval_requests_overview(s, ctx)
        assert all_page.status_counts["EXPIRED"] == 1
        assert all_page.status_counts["PENDING"] == 1
        assert all_page.status_counts["APPROVED"] == 1
        expired_items = [i for i in all_page.items if i.status == "EXPIRED"]
        assert len(expired_items) == 1
        assert expired_items[0].pending_seconds is None

        exp_page = platform_registry.list_approval_requests_overview(s, ctx, status="EXPIRED")
        assert exp_page.total == 1
        assert exp_page.items[0].status == "EXPIRED"

        pend_page = platform_registry.list_approval_requests_overview(s, ctx, status="PENDING")
        assert pend_page.total == 1
        assert pend_page.items[0].pending_seconds is not None


def test_a02_05_bounded_query_counts_and_a02_10_redaction(
    migrator_engine: Engine, app_engine: Engine
) -> None:
    owner, _ = _make_owner(migrator_engine, "owner-a0205@example.test", "owner.a0205", bootstrap=True)
    ctx = PlatformContext(actor_user_id=owner.id)

    with Session(migrator_engine, expire_on_commit=False) as s, s.begin():
        for idx in range(25):
            u = UserAccount(
                login_email=f"op{idx}-{uuid4().hex[:6]}@example.test",
                username=f"op{idx}.a0205.{uuid4().hex[:4]}",
                account_status=ACTIVE,
            )
            s.add(u)
            s.flush()
            op = PlatformOperator(user_id=u.id, status=ACTIVE)
            s.add(op)
            s.flush()
            s.add(PlatformRoleAssignment(operator_id=op.id, role_code=SUPPORT, status=ACTIVE))

        platform_event(
            s,
            ctx,
            "platform.operator_status_changed",
            owner,
            changes={
                "status": {"before": "ACTIVE", "after": "INACTIVE"},
                "reason": "TOP_SECRET_PHONE_9999999999",
            },
        )

    queries: list[str] = []

    def _count_query(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement)

    event.listen(app_engine, "before_cursor_execute", _count_query)
    try:
        with Session(app_engine) as s:
            page = platform_registry.list_operators(s, ctx, limit=5, offset=0)
    finally:
        event.remove(app_engine, "before_cursor_execute", _count_query)

    assert page.total == 26
    assert len(page.items) == 5
    assert len(queries) <= 8

    with Session(app_engine) as s:
        feed, _ = audit_repo.search_platform_security_feed(s, ctx, limit=20, offset=0)
        for item in feed:
            assert "TOP_SECRET_PHONE_9999999999" not in item["summary"]


def test_a02_09_date_max_overflow_rejected_cleanly(
    migrator_engine: Engine, sessions: Sessions
) -> None:
    owner, _ = _make_owner(migrator_engine, "owner-a0209@example.test", "owner.a0209", bootstrap=True)
    with _client_as(sessions, owner.id) as client:
        for path in (
            "/api/v1/platform/audit-events?to=9999-12-31",
            "/api/v1/platform/security-events?to=9999-12-31",
            "/api/v1/platform/approvals?to=9999-12-31",
            "/api/v1/platform/audit-events?from=2026-12-14&to=2026-12-01",
        ):
            r = client.get(path)
            assert r.status_code == 422, f"{path} returned {r.status_code}: {r.text}"


def test_a02_01_delivery_state_retry_rotation_interruption_and_historical_null(
    migrator_engine: Engine, authority_engine: Engine, app_engine: Engine
) -> None:
    from app.authn.contracts import EmailDeliveryResult
    from app.authn.delivery_capture import CaptureEmailDeliveryAdapter, CaptureOutbox

    class _FailingAdapter:
        def send_operator_invitation(self, *, email: str, invitation_token: str, expires_in_seconds: int):
            return EmailDeliveryResult(status="REJECTED")

    owner, _ = _make_owner(migrator_engine, "owner-a0201r@example.test", "owner.a0201r", bootstrap=True)
    ctx = PlatformContext(actor_user_id=owner.id)
    outbox = CaptureOutbox()
    good_adapter = CaptureEmailDeliveryAdapter(outbox)

    with Session(authority_engine) as s:
        inv, _ = platform_invitations.issue_operator_invitation(
            s,
            ctx,
            email="retry-op@example.test",
            roles=[SUPPORT],
            email_adapter=_FailingAdapter(),
        )
        assert inv.delivery_status == "FAILED"
        assert inv.delivery_attempts == 1
        assert inv.last_delivery_error is not None
        old_hash = inv.token_hash
        inv_id = inv.id

    with Session(authority_engine) as s:
        # Retry rotates token_hash and dispatches through working adapter.
        retried = platform_invitations.retry_operator_invitation_delivery(
            s, ctx, invitation_id=inv_id, email_adapter=good_adapter
        )
        assert retried.delivery_status == "DISPATCHED"
        assert retried.delivery_attempts == 2
        assert retried.token_hash != old_hash
        assert retried.last_delivery_error is None

    with Session(authority_engine) as s:
        # Duplicate retry after DISPATCHED is refused.
        with pytest.raises(Conflict):
            platform_invitations.retry_operator_invitation_delivery(
                s, ctx, invitation_id=inv_id, email_adapter=good_adapter
            )

    # Simulate interrupted DISPATCHING (> 60s old) -> recovery retry succeeds.
    with Session(migrator_engine, expire_on_commit=False) as s, s.begin():
        inv2 = PlatformOperatorInvitation(
            invited_email="interrupted-op@example.test",
            status="PENDING",
            token_hash=generate_token()[1],
            invited_by_user_id=owner.id,
            expires_at=s.scalar(select(UTC_NOW)) + timedelta(hours=24),
            delivery_status="DISPATCHING",
            delivery_attempts=1,
            last_delivery_attempt_at=s.scalar(select(UTC_NOW)) - timedelta(minutes=5),
        )
        s.add(inv2)
        s.flush()
        s.add(PlatformOperatorInvitationRole(invitation_id=inv2.id, role_code=SUPPORT))
        inv2_id = inv2.id

    with Session(authority_engine) as s:
        recovered = platform_invitations.retry_operator_invitation_delivery(
            s, ctx, invitation_id=inv2_id, email_adapter=good_adapter
        )
        assert recovered.delivery_status == "DISPATCHED"
        assert recovered.delivery_attempts == 2

    # Stale outcome fencing: a stale token_hash cannot overwrite a newer attempt's delivery_status.
    with Session(authority_engine) as s:
        fenced = platform_invitations._record_delivery_outcome(
            s,
            ctx,
            inv2_id,
            expected_token_hash=b"\x00" * 32,
            delivery_status="FAILED",
            delivery_error="stale error",
        )
        assert fenced.delivery_status == "DISPATCHED"


def test_a02_03_both_deterministic_orders_exclusivity(
    migrator_engine: Engine, authority_engine: Engine
) -> None:
    owner, _ = _make_owner(migrator_engine, "owner-a0203d@example.test", "owner.a0203d", bootstrap=True)
    user_a = _make_verified_user(migrator_engine, "ordera@example.test", "ordera")
    user_b = _make_verified_user(migrator_engine, "orderb@example.test", "orderb")

    with Session(migrator_engine, expire_on_commit=False) as s, s.begin():
        org = Organization(
            legal_name="Order Trust",
            display_name="Order Trust",
            organization_type="TRUST",
            status=ACTIVE,
            timezone="Asia/Kolkata",
        )
        s.add(org)
        s.flush()
        role = Role(
            organization_id=org.id,
            role_code="TENANT_SUPER_ADMIN",
            display_name="Super Administrator",
            is_system_role=True,
            status=ACTIVE,
        )
        s.add(role)
        s.flush()
        now = s.scalar(select(UTC_NOW))
        ta_raw, ta_hash = generate_token()
        tb_raw, tb_hash = generate_token()
        pa_raw, pa_hash = generate_token()
        pb_raw, pb_hash = generate_token()
        s.add_all(
            [
                UserInvitation(
                    organization_id=org.id,
                    invited_email=user_a.login_email,
                    role_id=role.id,
                    scope_type=ScopeType.TENANT.value,
                    token_hash=ta_hash,
                    status="PENDING",
                    invited_by_user_id=owner.id,
                    expires_at=now + timedelta(hours=24),
                ),
                UserInvitation(
                    organization_id=org.id,
                    invited_email=user_b.login_email,
                    role_id=role.id,
                    scope_type=ScopeType.TENANT.value,
                    token_hash=tb_hash,
                    status="PENDING",
                    invited_by_user_id=owner.id,
                    expires_at=now + timedelta(hours=24),
                ),
            ]
        )
        pinv_a = PlatformOperatorInvitation(
            invited_email=user_a.login_email,
            status="PENDING",
            token_hash=pa_hash,
            invited_by_user_id=owner.id,
            expires_at=now + timedelta(hours=24),
        )
        pinv_b = PlatformOperatorInvitation(
            invited_email=user_b.login_email,
            status="PENDING",
            token_hash=pb_hash,
            invited_by_user_id=owner.id,
            expires_at=now + timedelta(hours=24),
        )
        s.add_all([pinv_a, pinv_b])
        s.flush()
        s.add_all(
            [
                PlatformOperatorInvitationRole(invitation_id=pinv_a.id, role_code=SUPPORT),
                PlatformOperatorInvitationRole(invitation_id=pinv_b.id, role_code=SUPPORT),
            ]
        )

    # Order A: Platform first -> Tenant refused.
    with Session(authority_engine) as s:
        platform_invitations.accept_operator_invitation(s, token=pa_raw, accepting_user_id=user_a.id)
        with pytest.raises((Conflict, AccessDenied)):
            accept_invitation(s, token=ta_raw, accepting_user_id=user_a.id)

    # Order B: Tenant first -> Platform refused.
    with Session(authority_engine) as s:
        accept_invitation(s, token=tb_raw, accepting_user_id=user_b.id)
        with pytest.raises((Conflict, AccessDenied)):
            platform_invitations.accept_operator_invitation(s, token=pb_raw, accepting_user_id=user_b.id)


def test_a02_05_explain_plans_and_support_query_budget(
    migrator_engine: Engine, app_engine: Engine
) -> None:
    from sqlalchemy import text

    owner, _ = _make_owner(migrator_engine, "owner-a0205p@example.test", "owner.a0205p", bootstrap=True)
    ctx = PlatformContext(actor_user_id=owner.id)
    with Session(app_engine) as s:
        plan_rows = s.execute(
            text(
                "EXPLAIN SELECT id, status, expires_at FROM platform_operator_invitation"
                " WHERE status = 'PENDING' ORDER BY id DESC LIMIT 20"
            )
        ).all()
        assert len(plan_rows) >= 1
        t0 = time.perf_counter()
        page = platform_registry.list_operators(s, ctx, limit=20, offset=0)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        assert page.total >= 1
        assert elapsed_ms < 2000


def test_a02_11_restore_and_replace_recovery_execution(
    migrator_engine: Engine, authority_engine: Engine, app_engine: Engine
) -> None:
    from app.authn.delivery_capture import CaptureEmailDeliveryAdapter, CaptureOutbox
    from app.authn.models import AuthSession, UserInvitation
    from app.authn.otp import EmailDeliveryError
    from app.authz.models import RoleAssignment
    from app.platform import emergency as platform_emergency
    from app.platform import recovery as platform_recovery
    from app.platform.models import EmergencySuspension, NotificationObligation

    owner, _ = _make_owner(migrator_engine, "owner-a0211@example.test", "owner.a0211", bootstrap=True)
    sec1_user, _ = _make_owner(migrator_engine, "sec1-a0211@example.test", "sec1.a0211")
    sec2_user, _ = _make_owner(migrator_engine, "sec2-a0211@example.test", "sec2.a0211")
    sec3_user, _ = _make_owner(migrator_engine, "sec3-a0211@example.test", "sec3.a0211")
    with Session(authority_engine) as s:
        platform_admin.grant_operator_role(s, user_id=sec1_user.id, role_code=SECURITY)
        platform_admin.grant_operator_role(s, user_id=sec2_user.id, role_code=SECURITY)
        platform_admin.grant_operator_role(s, user_id=sec3_user.id, role_code=SECURITY)

    sole_admin = _make_verified_user(migrator_engine, "sole-a0211@example.test", "sole.a0211")
    replacement_user = _make_verified_user(migrator_engine, "repl-a0211@example.test", "repl.a0211")

    with Session(migrator_engine, expire_on_commit=False) as s, s.begin():
        org1 = Organization(
            legal_name="Restore Org",
            display_name="Restore Org",
            organization_type="TRUST",
            status=ACTIVE,
            timezone="Asia/Kolkata",
        )
        org2 = Organization(
            legal_name="Replace Org",
            display_name="Replace Org",
            organization_type="TRUST",
            status=ACTIVE,
            timezone="Asia/Kolkata",
        )
        s.add_all([org1, org2])
        s.flush()
        # Dated in the past: assignments are judged against the authorization clock, which
        # may trail the database clock by up to its granularity, so "now" can read as not
        # yet started.
        now = s.scalar(select(UTC_NOW)) - timedelta(minutes=1)
        for o in (org1, org2):
            sys_role = Role(
                organization_id=o.id,
                role_code="TENANT_SUPER_ADMIN",
                display_name="Super Administrator",
                is_system_role=True,
                status=ACTIVE,
            )
            s.add(sys_role)
            s.flush()
            mem = OrganizationMembership(
                organization_id=o.id,
                user_id=sole_admin.id,
                membership_status=ACTIVE,
                joined_at=now,
                created_by_user_id=owner.id,
            )
            s.add(mem)
            s.flush()
            s.add(
                RoleAssignment(
                    organization_id=o.id,
                    membership_id=mem.id,
                    role_id=sys_role.id,
                    scope_type=ScopeType.TENANT.value,
                    starts_at=now,
                    created_by_user_id=owner.id,
                )
            )
        s.add(
            AuthSession(
                user_id=sole_admin.id,
                token_hash=generate_token()[1],
                status=ACTIVE,
                issued_at=now,
                last_activity_at=now,
                expires_at=now + timedelta(hours=2),
            )
        )

    sec1_ctx = PlatformContext(actor_user_id=sec1_user.id)
    sec2_ctx = PlatformContext(actor_user_id=sec2_user.id)
    sec3_ctx = PlatformContext(actor_user_id=sec3_user.id)

    with Session(authority_engine, expire_on_commit=False) as s:
        susp = platform_emergency.suspend(
            s, sec1_ctx, organization_id=org1.id, user_id=sole_admin.id,
            incident_reference="INC-RESTORE-1", reason="Compromised token",
        )
    with Session(authority_engine, expire_on_commit=False) as s:
        case_restore = platform_recovery.request_recovery(
            s, sec2_ctx, organization_id=org1.id, suspension_id=susp.id,
            case_reference="RC-RESTORE-1", justification="Verified identity",
            outcome=platform_recovery.RESTORE_OUTCOME,
        )
    with Session(authority_engine, expire_on_commit=False) as s:
        with pytest.raises(Conflict):
            platform_recovery.execute_recovery(
                s, sec3_ctx, case_id=case_restore.id,
                identity_evidence_reference="IDV-001", reason="Early attempt",
            )
    with Session(authority_engine, expire_on_commit=False) as s:
        platform_recovery.decide_recovery(
            s, sec3_ctx, case_id=case_restore.id, decision="APPROVED", reason="Approved",
        )
    with Session(authority_engine, expire_on_commit=False) as s:
        with pytest.raises(AccessDenied):
            platform_recovery.execute_recovery(
                s, sec2_ctx, case_id=case_restore.id,
                identity_evidence_reference="IDV-001", reason="Self exec",
            )
    with Session(authority_engine, expire_on_commit=False) as s:
        executed = platform_recovery.execute_recovery(
            s, sec3_ctx, case_id=case_restore.id,
            identity_evidence_reference="IDV-001", reason="Verified owner restored",
        )
        assert executed.status == "EXECUTED"
        assert executed.identity_status == "VERIFIED"

    with Session(authority_engine, expire_on_commit=False) as s:
        with pytest.raises(Conflict):
            platform_recovery.execute_recovery(
                s, sec3_ctx, case_id=case_restore.id,
                identity_evidence_reference="IDV-001", reason="Replay",
            )

    with Session(app_engine) as s:
        assert s.get(EmergencySuspension, susp.id).status == "RELEASED"
        active_sessions = s.scalars(
            select(AuthSession).where(AuthSession.user_id == sole_admin.id, AuthSession.status == ACTIVE)
        ).all()
        assert active_sessions == []

    with Session(authority_engine, expire_on_commit=False) as s:
        susp2 = platform_emergency.suspend(
            s, sec1_ctx, organization_id=org2.id, user_id=sole_admin.id,
            incident_reference="INC-REPLACE-1", reason="Account lost",
        )
    with Session(authority_engine, expire_on_commit=False) as s:
        case_replace = platform_recovery.request_recovery(
            s, sec2_ctx, organization_id=org2.id, suspension_id=susp2.id,
            case_reference="RC-REPLACE-1", justification="Appoint replacement",
            outcome=platform_recovery.REPLACE_OUTCOME,
        )
    with Session(authority_engine, expire_on_commit=False) as s:
        platform_recovery.decide_recovery(
            s, sec3_ctx, case_id=case_replace.id, decision="APPROVED", reason="Approved",
        )
    outbox = CaptureOutbox()
    adapter = CaptureEmailDeliveryAdapter(outbox)
    other_user = _make_verified_user(migrator_engine, "other-a0211@example.test", "other.a0211")
    with Session(authority_engine, expire_on_commit=False) as s:
        with pytest.raises(EmailDeliveryError):
            platform_recovery.execute_recovery(
                s, sec3_ctx, case_id=case_replace.id,
                identity_evidence_reference="IDV-002", reason="No adapter",
                replacement_email=replacement_user.login_email,
                email_adapter=None,
            )
    with Session(authority_engine, expire_on_commit=False) as s:
        executed2 = platform_recovery.execute_recovery(
            s, sec3_ctx, case_id=case_replace.id,
            identity_evidence_reference="IDV-002", reason="Replacement verified",
            replacement_email=replacement_user.login_email,
            email_adapter=adapter,
        )
        assert executed2.status == "EXECUTED"
        assert executed2.replacement_invitation_id is not None

    with Session(app_engine) as s:
        assert s.get(EmergencySuspension, susp2.id).status == "ACTIVE"
        inv_row = s.get(UserInvitation, executed2.replacement_invitation_id)
        assert inv_row is not None and inv_row.status == "PENDING"
        # Replacement is NOT active merely from supplying replacement_email; recipient must accept.
        assert s.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == org2.id,
                OrganizationMembership.user_id == replacement_user.id,
                OrganizationMembership.membership_status == ACTIVE,
            )
        ) is None

    captured_token = outbox.messages(recipient=replacement_user.login_email)[-1].secret
    with Session(authority_engine, expire_on_commit=False) as s:
        with pytest.raises(AccessDenied):
            accept_invitation(s, token=captured_token, accepting_user_id=other_user.id)
    with Session(authority_engine, expire_on_commit=False) as s:
        accept_invitation(s, token=captured_token, accepting_user_id=replacement_user.id)

    with Session(app_engine) as s:
        assert s.get(EmergencySuspension, susp2.id).status == "ACTIVE"
        repl_mem = s.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == org2.id,
                OrganizationMembership.user_id == replacement_user.id,
                OrganizationMembership.membership_status == ACTIVE,
            )
        )
        assert repl_mem is not None
        notif = s.scalar(
            select(NotificationObligation).where(
                NotificationObligation.recovery_case_id == case_replace.id,
                NotificationObligation.event_type == "RECOVERY_EXECUTED",
            )
        )
        assert notif is not None
