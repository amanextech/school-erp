"""MariaDB integration tests for M1B-A: external_identity, auth_session, user_invitation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session

from app.audit.models import AuditEvent, PlatformAuditEvent, SecurityEvent
from app.authn import service as authn
from app.authn.models import AuthSession, ExternalIdentity, UserInvitation
from app.authn.policy import SessionPolicy
from app.authz import access
from app.authz import service as authz
from app.authz.context import ScopeType
from app.authz.models import OrganizationMembership, Role, RoleAssignment, UserAccount
from app.errors import AccessDenied, Conflict, InvalidInput
from tests import org_support as sup
from tests.authn_support import FakeIdentityAdapter
from tests.org_support import Sessions

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def _verify_email(sessions: Sessions, user_id: int) -> None:
    sup.sql(
        sessions,
        "UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :id",
        id=user_id,
    )


def _create_verified_user(sessions: Sessions, email: str) -> int:
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        user = UserAccount(login_email=email, account_status="ACTIVE")
        s.add(user)
        s.flush()
        user_id = user.id
    _verify_email(sessions, user_id)
    return user_id


# --- External Identity Binding ---


def test_external_identity_uniqueness_and_revocation(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "A")
    trustee_id = tenant.admin.user_id
    member_id = _create_verified_user(sessions, f"staff-{uuid4().hex[:6]}@school.test")
    with sessions.kw["info"]["authority"]() as s:
        binding = authn.bind_external_identity(
            s, user_id=member_id, issuer="https://idp.example.test", subject="sub-100"
        )
        assert binding.status == "ACTIVE"

    # Same (issuer, subject) cannot bind to another user (even trustee).
    with sessions.kw["info"]["authority"]() as s, pytest.raises(Conflict):
        authn.bind_external_identity(
            s, user_id=trustee_id, issuer="https://idp.example.test", subject="sub-100"
        )

    # Lookup returns active binding.
    with sessions() as s:
        found = authn.lookup_external_identity(
            s, issuer="https://idp.example.test", subject="sub-100"
        )
        assert found is not None and found.user_id == member_id

    # Revoke binding -> lookup returns None, audit recorded.
    with sessions.kw["info"]["authority"]() as s:
        revoked = authn.revoke_external_identity(s, identity_id=binding.id, reason="IdP rotated")
        assert revoked.status == "REVOKED"
    with sessions() as s:
        assert (
            authn.lookup_external_identity(
                s, issuer="https://idp.example.test", subject="sub-100"
            )
            is None
        )
        assert s.scalar(
            select(PlatformAuditEvent).where(
                PlatformAuditEvent.subject_kind == "external_identity",
                PlatformAuditEvent.subject_id == binding.id,
                PlatformAuditEvent.action_code == "external_identity.revoked",
            )
        )


def test_external_identity_blocks_platform_tenant_crossover(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "A")
    org = tenant.organization
    op_user_id = sup.platform_of(sessions).actor_user_id
    # Injecting a forbidden membership on a platform operator is blocked at bind time.
    sup.sql(
        sessions,
        "INSERT INTO organization_membership (organization_id, user_id, membership_status, row_version)"
        " VALUES (:org, :u, 'ACTIVE', 1)",
        org=org.id,
        u=op_user_id,
    )
    with sessions.kw["info"]["authority"]() as s, pytest.raises(Conflict):
        authn.bind_external_identity(
            s, user_id=op_user_id, issuer="https://idp.example.test", subject="op-cross"
        )


# --- Authentication Sessions ---


def test_session_lifecycle_expiry_revocation_and_suspension(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "A")
    org, trustee_id = tenant.organization, tenant.admin.user_id
    adapter = FakeIdentityAdapter()
    trustee_identity = adapter.verify_credential(f"sub:trustee-{trustee_id}|amr:pwd,mfa")
    policy = SessionPolicy(
        absolute_timeout=timedelta(hours=2),
        idle_timeout=timedelta(minutes=15),
        touch_interval=timedelta(0),
    )

    with sessions.kw["info"]["authority"]() as s:
        authn.bind_external_identity(
            s, user_id=trustee_id, issuer=trustee_identity.issuer, subject=trustee_identity.subject
        )
    with sessions.kw["info"]["authority"]() as s:
        s1, tok1 = authn.issue_session_for_verified_identity(s, trustee_identity, policy=policy)
        s2, tok2 = authn.issue_session_for_verified_identity(s, trustee_identity, policy=policy)
        assert tok1 != tok2
        assert s1.token_hash != tok1.encode("utf-8")
        assert s1.auth_method == "EXTERNAL_IDP"

    # Valid session lookup succeeds and updates last_activity_at, but grants no AuthContext.
    with sessions.kw["info"]["authority"]() as s:
        found = authn.lookup_valid_session(s, tok1, policy=policy)
        assert found is not None and found.user_id == trustee_id

    # Logout single session (tok1); tok2 stays valid.
    with sessions.kw["info"]["authority"]() as s:
        authn.revoke_session(s, token=tok1, reason="USER_LOGOUT")
    with sessions.kw["info"]["authority"]() as s:
        assert authn.lookup_valid_session(s, tok1, policy=policy) is None
        assert authn.lookup_valid_session(s, tok2, policy=policy) is not None

    # Emergency suspension immediately invalidates tok2 on next lookup.
    guard = sup.security_operator(sessions)
    sup.suspend_account(sessions, guard, org.id, trustee_id)
    with sessions.kw["info"]["authority"]() as s:
        assert authn.lookup_valid_session(s, tok2, policy=policy) is None

    # Expired absolute and idle sessions are rejected.
    other_id = _create_verified_user(sessions, f"other-{uuid4().hex[:6]}@school.test")
    other_identity = adapter.verify_credential(f"sub:other-{other_id}")
    with sessions.kw["info"]["authority"]() as s:
        authn.bind_external_identity(
            s, user_id=other_id, issuer=other_identity.issuer, subject=other_identity.subject
        )
    with sessions.kw["info"]["authority"]() as s:
        exp_s, exp_tok = authn.issue_session_for_verified_identity(
            s, other_identity, policy=policy
        )
        idle_s, idle_tok = authn.issue_session_for_verified_identity(
            s, other_identity, policy=policy
        )
    sup.sql(
        sessions,
        "UPDATE auth_session SET issued_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 3 HOUR),"
        " expires_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 1 MINUTE) WHERE id = :id",
        id=exp_s.id,
    )
    sup.sql(
        sessions,
        "UPDATE auth_session SET last_activity_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 20 MINUTE) WHERE id = :id",
        id=idle_s.id,
    )
    with sessions.kw["info"]["authority"]() as s:
        assert authn.lookup_valid_session(s, exp_tok, policy=policy) is None
        assert authn.lookup_valid_session(s, idle_tok, policy=policy) is None

    # Revoke all sessions for other_id.
    with sessions.kw["info"]["authority"]() as s:
        _, tok3 = authn.issue_session_for_verified_identity(s, other_identity, policy=policy)
    with sessions.kw["info"]["authority"]() as s:
        count = authn.revoke_all_user_sessions(s, user_id=other_id, reason="PASSWORD_RESET")
        assert count >= 1
    with sessions.kw["info"]["authority"]() as s:
        assert authn.lookup_valid_session(s, tok3, policy=policy) is None


# --- User Invitations ---


def test_invitation_lifecycle_escalation_cross_tenant_and_replay(sessions: Sessions) -> None:
    tenant_a = sup.make_tenant(sessions, "A")
    tenant_b = sup.make_tenant(sessions, "B")
    org_a, trustee_a, school_a = tenant_a.organization, tenant_a.admin.user_id, tenant_a.schools[0]
    org_b, trustee_b = tenant_b.organization, tenant_b.admin.user_id
    ctx_a = tenant_a.context
    ctx_b = tenant_b.context

    # Create a limited school role in org_a.
    teacher_role = sup.make_role(sessions, tenant_a, "TEACHER", ("school.view",))
    super_role = sup.run(
        sessions,
        lambda s, c: s.scalar(
            select(Role).where(Role.organization_id == org_a.id, Role.is_system_role)
        ),
        ctx_a,
    )

    # Cross-tenant role_id is rejected by FK / NotFound.
    target_email = f"invitee-{uuid4().hex[:6]}@school.test"
    future = datetime.now(UTC) + timedelta(days=2)
    with sessions.kw["info"]["authority"]() as s, pytest.raises(Exception):
        authn.create_invitation(
            s,
            ctx_b,
            invited_email=target_email,
            role_id=teacher_role.id,
            scope_type=ScopeType.TENANT,
            expires_at=future,
        )

    # System admin role cannot be invited at SCHOOL scope.
    with sessions.kw["info"]["authority"]() as s, pytest.raises(AccessDenied):
        authn.create_invitation(
            s,
            ctx_a,
            invited_email=target_email,
            role_id=super_role.id,
            scope_type=ScopeType.SCHOOL,
            school_id=school_a.id,
            expires_at=future,
        )

    # Platform operator email cannot be invited.
    with sessions.kw["info"]["authority"]() as s, pytest.raises(Conflict):
        authn.create_invitation(
            s,
            ctx_a,
            invited_email="owner@platform.test",
            role_id=teacher_role.id,
            scope_type=ScopeType.SCHOOL,
            school_id=school_a.id,
            expires_at=future,
        )

    # Valid invitation creation + acceptance.
    with sessions.kw["info"]["authority"]() as s:
        inv, raw_token = authn.create_invitation(
            s,
            ctx_a,
            invited_email=target_email,
            role_id=teacher_role.id,
            scope_type=ScopeType.SCHOOL,
            school_id=school_a.id,
            expires_at=future,
        )
        assert inv.token_hash != raw_token.encode("utf-8")

    # Wrong user or unverified user cannot accept.
    wrong_user = _create_verified_user(sessions, f"wrong-{uuid4().hex[:6]}@school.test")
    with sessions.kw["info"]["authority"]() as s, pytest.raises(AccessDenied):
        authn.accept_invitation(s, token=raw_token, accepting_user_id=wrong_user)

    invitee_id = _create_verified_user(sessions, target_email)
    with sessions.kw["info"]["authority"]() as s:
        accepted_inv, membership, assignment = authn.accept_invitation(
            s, token=raw_token, accepting_user_id=invitee_id
        )
        assert accepted_inv.status == "ACCEPTED"
        assert membership.organization_id == org_a.id
        assert assignment.school_id == school_a.id

    # Replay of used token is denied.
    with sessions.kw["info"]["authority"]() as s, pytest.raises(AccessDenied):
        authn.accept_invitation(s, token=raw_token, accepting_user_id=invitee_id)

    # Accepted member actually holds school.view via M1A resolve().
    with sessions() as s:
        resolved = access.resolve(s, sup.school_context(org_a.id, invitee_id, school_a.id))
        assert resolved.allows("school.view", school_a.id)
        assert not resolved.allows("school.manage", school_a.id)
        assert s.scalar(
            select(AuditEvent).where(
                AuditEvent.organization_id == org_a.id,
                AuditEvent.subject_kind == "user_invitation",
                AuditEvent.subject_id == inv.id,
                AuditEvent.action_code == "invitation.accepted",
            )
        )


def test_invitation_race_only_one_acceptance_succeeds(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "A")
    school = tenant.schools[0]
    ctx = tenant.context
    role = sup.make_role(sessions, tenant, "CLERK", ("school.view",))
    email = f"race-{uuid4().hex[:6]}@school.test"
    user_id = _create_verified_user(sessions, email)
    with sessions.kw["info"]["authority"]() as s:
        _, raw_token = authn.create_invitation(
            s,
            ctx,
            invited_email=email,
            role_id=role.id,
            scope_type=ScopeType.SCHOOL,
            school_id=school.id,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )

    barrier = Barrier(2)
    authority_factory = sessions.kw["info"]["authority"]

    def attempt() -> str:
        barrier.wait(timeout=5)
        with authority_factory() as s:
            try:
                authn.accept_invitation(s, token=raw_token, accepting_user_id=user_id)
                return "OK"
            except Exception as exc:
                return type(exc).__name__

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: attempt(), range(2)))
    assert results.count("OK") == 1
    assert len(results) == 2


def test_app_account_cannot_write_authn_tables(sessions: Sessions) -> None:
    with sessions() as s, pytest.raises((OperationalError, ProgrammingError)):
        s.execute(
            text(
                "INSERT INTO user_invitation (organization_id, invited_email, role_id,"
                " scope_type, invited_by_membership_id, token_hash, expires_at, status, row_version)"
                " VALUES (1, 'x@y.test', 1, 'TENANT', 1, UNHEX('00'), UTC_TIMESTAMP(6), 'PENDING', 1)"
            )
        )


def test_verified_identity_resolution_and_rejection_boundaries(sessions: Sessions) -> None:
    email = f"member-{uuid4().hex[:6]}@school.test"
    user_id = _create_verified_user(sessions, email)
    adapter_a = FakeIdentityAdapter(issuer="https://idp-a.example.test")
    adapter_b = FakeIdentityAdapter(issuer="https://idp-b.example.test")

    id_a = adapter_a.verify_credential(f"sub:sub-1|email:{email}|verified:1")
    # Same email & subject on a different issuer must NOT resolve.
    id_b = adapter_b.verify_credential(f"sub:sub-1|email:{email}|verified:1")

    with sessions.kw["info"]["authority"]() as s:
        binding = authn.bind_external_identity(
            s, user_id=user_id, issuer=id_a.issuer, subject=id_a.subject
        )

    with sessions() as s:
        resolved_user, _ = authn.resolve_verified_identity(s, id_a)
        assert resolved_user.id == user_id
        with pytest.raises(AccessDenied):
            authn.resolve_verified_identity(s, id_b)

    # Inactive user cannot resolve or keep using session.
    with sessions.kw["info"]["authority"]() as s:
        auth_session, raw_token = authn.issue_session_for_verified_identity(s, id_a)
    sup.deactivate_account(sessions, user_id)
    with sessions() as s, pytest.raises(AccessDenied):
        authn.resolve_verified_identity(s, id_a)
    with sessions.kw["info"]["authority"]() as s:
        assert authn.lookup_valid_session(s, raw_token) is None

    # Reactivate, then revoke identity binding -> session immediately invalid.
    sup.sql(sessions, "UPDATE user_account SET account_status = 'ACTIVE' WHERE id = :id", id=user_id)
    with sessions.kw["info"]["authority"]() as s:
        authn.revoke_external_identity(s, identity_id=binding.id, reason="Unlinked")
    with sessions.kw["info"]["authority"]() as s:
        assert authn.lookup_valid_session(s, raw_token) is None

    # No sensitive tokens appear in audit events.
    with sessions() as s:
        events = list(s.scalars(select(PlatformAuditEvent)))
        assert all(raw_token not in str(e.changes_json or "") for e in events)


def test_context_selection_and_cross_tenant_platform_isolation(sessions: Sessions) -> None:
    tenant_a = sup.make_tenant(sessions, "A")
    tenant_b = sup.make_tenant(sessions, "B")
    school_a = tenant_a.schools[0]
    role_a = sup.make_role(sessions, tenant_a, "VIEWER", ("school.view",))

    email = f"multi-{uuid4().hex[:6]}@school.test"
    user_id = _create_verified_user(sessions, email)
    adapter = FakeIdentityAdapter()
    identity = adapter.verify_credential(f"sub:multi-{user_id}|email:{email}|verified:1")

    with sessions.kw["info"]["authority"]() as s:
        authn.bind_external_identity(s, user_id=user_id, issuer=identity.issuer, subject=identity.subject)
        _, inv_tok = authn.create_invitation(
            s,
            tenant_a.context,
            invited_email=email,
            role_id=role_a.id,
            scope_type=ScopeType.SCHOOL,
            school_id=school_a.id,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
    with sessions.kw["info"]["authority"]() as s:
        _, _, assignment = authn.accept_invitation(s, token=inv_tok, accepting_user_id=user_id)
    with sessions.kw["info"]["authority"]() as s:
        auth_session, raw_tok = authn.issue_session_for_verified_identity(s, identity)

    with sessions() as s:
        # Allowed in tenant_a at school_a.
        ctx_a = authn.select_tenant_context(
            s,
            auth_session,
            organization_id=tenant_a.organization.id,
            scope=ScopeType.SCHOOL,
            school_ids=frozenset({school_a.id}),
        )
        assert access.resolve(s, ctx_a).allows("school.view", school_a.id)
        # Denied in tenant_b (no membership) and denied PlatformContext.
        with pytest.raises(AccessDenied):
            authn.select_tenant_context(s, auth_session, organization_id=tenant_b.organization.id)
        with pytest.raises(AccessDenied):
            authn.select_platform_context(s, auth_session)

    # Expired role assignment denies authorization while the session remains valid.
    sup.sql(
        sessions,
        "UPDATE role_assignment SET starts_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 2 HOUR),"
        " ends_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 1 MINUTE) WHERE id = :id",
        id=assignment.id,
    )
    with sessions.kw["info"]["authority"]() as s:
        assert authn.lookup_valid_session(s, raw_tok) is not None
    with sessions() as s, pytest.raises(AccessDenied):
        authn.select_tenant_context(
            s,
            auth_session,
            organization_id=tenant_a.organization.id,
            scope=ScopeType.SCHOOL,
            school_ids=frozenset({school_a.id}),
        )

    # Platform operator cannot enter tenant context without an explicit support grant.
    op_id = sup.platform_of(sessions).actor_user_id
    op_identity = adapter.verify_credential(f"sub:op-{op_id}")
    with sessions.kw["info"]["authority"]() as s:
        authn.bind_external_identity(
            s, user_id=op_id, issuer=op_identity.issuer, subject=op_identity.subject
        )
    with sessions.kw["info"]["authority"]() as s:
        op_session, _ = authn.issue_session_for_verified_identity(s, op_identity)
    with sessions() as s:
        assert authn.select_platform_context(s, op_session).actor_user_id == op_id
        with pytest.raises(AccessDenied):
            authn.select_tenant_context(s, op_session, organization_id=tenant_a.organization.id)
        with pytest.raises(AccessDenied):
            authn.select_support_context(
                s, op_session, organization_id=tenant_a.organization.id, grant_id=999999
            )


def test_concurrent_session_touch_and_revocation(sessions: Sessions) -> None:
    user_id = _create_verified_user(sessions, f"conc-{uuid4().hex[:6]}@school.test")
    adapter = FakeIdentityAdapter()
    identity = adapter.verify_credential(f"sub:conc-{user_id}")
    policy = SessionPolicy(touch_interval=timedelta(minutes=5))
    with sessions.kw["info"]["authority"]() as s:
        authn.bind_external_identity(s, user_id=user_id, issuer=identity.issuer, subject=identity.subject)
    with sessions.kw["info"]["authority"]() as s:
        auth_session, raw_tok = authn.issue_session_for_verified_identity(s, identity, policy=policy)

    barrier = Barrier(2)
    authority_factory = sessions.kw["info"]["authority"]

    def reader() -> bool:
        barrier.wait(timeout=5)
        with authority_factory() as s:
            return authn.lookup_valid_session(s, raw_tok, policy=policy) is not None

    def revoker() -> str:
        barrier.wait(timeout=5)
        with authority_factory() as s:
            authn.revoke_session(s, session_id=auth_session.id, reason="CONCURRENT_LOGOUT")
            return "REVOKED"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_read = pool.submit(reader)
        f_revoke = pool.submit(revoker)
        assert isinstance(f_read.result(), bool)
        assert f_revoke.result() == "REVOKED"

    # After concurrent revocation completes, lookup must consistently return None.
    with sessions.kw["info"]["authority"]() as s:
        assert authn.lookup_valid_session(s, raw_tok, policy=policy) is None
