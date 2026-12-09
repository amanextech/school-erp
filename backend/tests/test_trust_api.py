"""MariaDB-backed HTTP integration tests for TRUST-001 (/api/v1/organizations)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session

from app.audit.models import AuditEvent, PlatformAuditEvent, PlatformSecurityEvent, SecurityEvent
from app.authn import service as authn
from app.authz import service as authz_service
from app.authz.context import PlatformContext, ScopeType
from app.authz.models import OrganizationMembership, Role, RoleAssignment, UserAccount
from app.db.session import get_authority_session, get_session
from app.errors import AccessDenied
from app.main import create_app
from app.organizations import members as member_service
from app.organizations import roles as role_service
from app.organizations import service as org_service
from app.organizations import super_admins as super_admin_service
from app.organizations.models import Campus, Organization, School
from app.platform import admin as platform_admin
from app.platform import models as platform_models
from app.platform import support as support_service
from tests import org_support as sup
from tests.audit_support import writes_failing
from tests.authn_support import FakeIdentityAdapter
from tests.org_support import Sessions

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def _client_for(sessions: Sessions, *, auto_csrf: bool = True) -> TestClient:
    app = create_app()
    authority_factory = sessions.kw["info"]["authority"]

    def _override_session():
        with sessions() as s:
            yield s

    def _override_authority():
        with authority_factory() as s:
            yield s

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_authority_session] = _override_authority

    class _CsrfTestClient(TestClient):
        def request(self, method: str, url: str, **kwargs):
            if auto_csrf and method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
                headers = dict(kwargs.get("headers") or {})
                if "X-CSRF-Token" not in headers and self.cookies.get("school_erp_session"):
                    csrf_resp = super().request("GET", "/api/v1/auth/csrf")
                    if csrf_resp.status_code == 200:
                        headers["X-CSRF-Token"] = csrf_resp.json()["csrf_token"]
                        kwargs["headers"] = headers
            return super().request(method, url, **kwargs)

    return _CsrfTestClient(app, base_url="https://testserver")


def _bind_and_issue(sessions: Sessions, user_id: int, sub_prefix: str) -> str:
    adapter = FakeIdentityAdapter()
    identity = adapter.verify_credential(f"sub:{sub_prefix}-{user_id}")
    with sessions.kw["info"]["authority"]() as s:
        authn.bind_external_identity(
            s, user_id=user_id, issuer=identity.issuer, subject=identity.subject
        )
    with sessions.kw["info"]["authority"]() as s:
        _, token = authn.issue_session_for_verified_identity(s, identity)
    return token


def test_trust_list_pagination_detail_and_isolation(sessions: Sessions) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    # Also give tenant_a's admin membership + organization.view in a 3rd org to test pagination.
    org_c = sup.make_organization(sessions, "Gamma")
    sup.run(
        sessions,
        lambda s, ctx: None,
        tenant_a.context,
    )
    # Appoint tenant_a's admin email in org_c? Wait: use invitation to add same user_id to org_c!
    admin_a_id = tenant_a.admin.user_id
    sup.sql(
        sessions,
        "UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :id",
        id=admin_a_id,
    )
    admin_c = sup.appoint_admin(sessions, org_c.id, label="admin-c")
    role_c = sup.make_role(sessions, sup.Tenant(org_c, admin_c, [], []), "ORG_VIEWER", ("organization.view",))
    with sessions() as s:
        email_a = s.scalar(
            select(func.lower(UserAccount.login_email)).where(UserAccount.id == admin_a_id)
        )
    with sessions.kw["info"]["authority"]() as s:
        _, inv_tok = authn.create_invitation(
            s,
            admin_c.context,
            invited_email=email_a,
            role_id=role_c.id,
            scope_type=ScopeType.TENANT,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
    with sessions.kw["info"]["authority"]() as s:
        authn.accept_invitation(s, token=inv_tok, accepting_user_id=admin_a_id)

    token_a = _bind_and_issue(sessions, admin_a_id, "admin-a")
    client = _client_for(sessions)

    # Unauthenticated fails closed.
    assert client.get("/api/v1/organizations").status_code == 401

    # Page 1 (limit=1, offset=0) via HttpOnly cookie.
    client.cookies.set("school_erp_session", token_a)
    r_p1 = client.get("/api/v1/organizations?limit=1&offset=0")
    assert r_p1.status_code == 200
    body1 = r_p1.json()
    assert body1["total"] == 2
    assert len(body1["items"]) == 1
    assert body1["items"][0]["id"] == tenant_a.organization.id

    # Page 2 (limit=1, offset=1).
    r_p2 = client.get("/api/v1/organizations?limit=1&offset=1")
    assert r_p2.status_code == 200
    body2 = r_p2.json()
    assert body2["total"] == 2
    assert body2["items"][0]["id"] == org_c.id

    # Detail retrieval for authorized org_a checks exact fields.
    r_det = client.get(f"/api/v1/organizations/{tenant_a.organization.id}")
    assert r_det.status_code == 200
    det = r_det.json()
    assert det["legal_name"] == tenant_a.organization.legal_name
    assert det["display_name"] == tenant_a.organization.display_name
    assert det["timezone"] == tenant_a.organization.timezone
    assert det["status"] == "ACTIVE"
    assert "row_version" in det

    # Cross-tenant access to tenant_b AND unknown org ID both return 403 without leaking.
    assert client.get(f"/api/v1/organizations/{tenant_b.organization.id}").status_code == 403
    assert client.get("/api/v1/organizations/9999999").status_code == 403

    # Suspended user immediately gets 401.
    guard = sup.security_operator(sessions)
    sup.suspend_account(sessions, guard, tenant_a.organization.id, admin_a_id)
    assert client.get("/api/v1/organizations").status_code == 401
    assert client.get(f"/api/v1/organizations/{tenant_a.organization.id}").status_code == 401


def test_platform_operator_restricted_without_support_grant(sessions: Sessions) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    op_ctx = sup.run(
        sessions.kw["info"]["migrator"],
        sup.admin.add_operator,
        login_email=f"sup-{uuid4().hex[:6]}@platform.test",
        role_code="PLATFORM_SUPPORT",
    )
    op_token = _bind_and_issue(sessions, op_ctx.user_id, "op")
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", op_token)

    # Without support grant: list is empty, get by ID is 403.
    r_list = client.get("/api/v1/organizations")
    assert r_list.status_code == 200
    assert r_list.json()["total"] == 0
    assert r_list.json()["items"] == []

    r_get = client.get(f"/api/v1/organizations/{tenant_a.organization.id}")
    assert r_get.status_code == 403
    with sessions() as s:
        assert s.scalar(
            select(PlatformSecurityEvent).where(
                PlatformSecurityEvent.action_code == "organization.get",
                PlatformSecurityEvent.reason_code == "SUPPORT_GRANT_REQUIRED",
            )
        )

    # With an explicit support grant holding organization.view: allowed & audited.
    grant = sup.run(
        sessions,
        support_service.authorize_support,
        tenant_a.context,
        operator_user_id=op_ctx.user_id,
        scope=ScopeType.TENANT,
        actions=["organization.view"],
        reason="Verify trust settings",
        expires_at=datetime.now(UTC) + timedelta(hours=2),
        correlation_id=str(uuid4()),
    )
    r_list2 = client.get("/api/v1/organizations")
    assert r_list2.status_code == 200
    assert r_list2.json()["total"] == 1
    assert r_list2.json()["items"][0]["id"] == tenant_a.organization.id

    r_get2 = client.get(
        f"/api/v1/organizations/{tenant_a.organization.id}",
        headers={"X-Support-Grant-Id": str(grant.id)},
    )
    assert r_get2.status_code == 200
    assert r_get2.json()["id"] == tenant_a.organization.id
    with sessions() as s:
        assert s.scalar(
            select(AuditEvent).where(
                AuditEvent.organization_id == tenant_a.organization.id,
                AuditEvent.actor_type == "SUPPORT",
                AuditEvent.action_code == "organization.get",
            )
        )


def test_register_organization_authorized_idempotent_and_isolated(sessions: Sessions) -> None:
    owner_id = sup.platform_of(sessions).actor_user_id
    owner_token = _bind_and_issue(sessions, owner_id, "owner")
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", owner_token)

    payload = {
        "legal_name": "Gujarat Vidya Trust",
        "display_name": "Gujarat Vidya",
        "timezone": "Asia/Kolkata",
    }
    resp = client.post(
        "/api/v1/organizations",
        json=payload,
        headers={"Idempotency-Key": "reg-001"},
    )
    assert resp.status_code == 201
    created = resp.json()
    org_id = created["id"]
    assert created["legal_name"] == "Gujarat Vidya Trust"
    assert created["display_name"] == "Gujarat Vidya"
    assert created["timezone"] == "Asia/Kolkata"
    assert created["status"] == "ACTIVE"
    assert created["row_version"] == 1

    # Idempotent retry returns the exact same organization without creating a duplicate.
    retry = client.post(
        "/api/v1/organizations",
        json=payload,
        headers={"Idempotency-Key": "reg-001"},
    )
    assert retry.status_code == 201
    assert retry.json()["id"] == org_id

    # Same Idempotency-Key with different payload returns 409 CONFLICT.
    mismatch = client.post(
        "/api/v1/organizations",
        json={**payload, "display_name": "Different"},
        headers={"Idempotency-Key": "reg-001"},
    )
    assert mismatch.status_code == 409

    # Verify minimal setup: system role exists, but NO memberships, assignments, schools, or campuses.
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(Organization).where(Organization.id == org_id)) == 1
        assert s.scalar(select(func.count()).select_from(Role).where(Role.organization_id == org_id, Role.is_system_role)) == 1
        assert s.scalar(select(func.count()).select_from(OrganizationMembership).where(OrganizationMembership.organization_id == org_id)) == 0
        assert s.scalar(select(func.count()).select_from(RoleAssignment).where(RoleAssignment.organization_id == org_id)) == 0
        assert s.scalar(select(func.count()).select_from(School).where(School.organization_id == org_id)) == 0
        assert s.scalar(select(func.count()).select_from(Campus).where(Campus.organization_id == org_id)) == 0
        assert s.scalar(select(PlatformAuditEvent).where(PlatformAuditEvent.action_code == "organization.created", PlatformAuditEvent.subject_id == org_id))
        assert s.scalar(select(AuditEvent).where(AuditEvent.organization_id == org_id, AuditEvent.action_code == "organization.created"))

    # Platform Owner did NOT gain Trust Super Admin or read access to the new Trust.
    assert client.get("/api/v1/organizations").json()["total"] == 0
    assert client.get(f"/api/v1/organizations/{org_id}").status_code == 403


def test_register_organization_refusals_validation_and_privileges(sessions: Sessions) -> None:
    owner_id = sup.platform_of(sessions).actor_user_id
    owner_token = _bind_and_issue(sessions, owner_id, "owner")
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_token = _bind_and_issue(sessions, tenant_a.admin.user_id, "tenant-admin")
    support_op = sup.run(
        sessions.kw["info"]["migrator"],
        sup.admin.add_operator,
        login_email=f"sup-{uuid4().hex[:6]}@platform.test",
        role_code="PLATFORM_SUPPORT",
    )
    support_token = _bind_and_issue(sessions, support_op.user_id, "support")

    client = _client_for(sessions)

    # Tenant admin and PLATFORM_SUPPORT are refused (403) and logged.
    for tok in (tenant_token, support_token):
        client.cookies.set("school_erp_session", tok)
        r = client.post(
            "/api/v1/organizations",
            json={"legal_name": "Blocked", "display_name": "Blocked", "timezone": "Asia/Kolkata"},
        )
        assert r.status_code == 403

    # Invalid fields return 422 and create no rows.
    client.cookies.set("school_erp_session", owner_token)
    before_count = sessions().scalar(select(func.count()).select_from(Organization))
    for bad in (
        {"legal_name": "   ", "display_name": "Valid", "timezone": "Asia/Kolkata"},
        {"legal_name": "Valid", "display_name": "", "timezone": "Asia/Kolkata"},
        {"legal_name": "Valid", "display_name": "Valid", "timezone": "Invalid/Zone"},
    ):
        assert client.post("/api/v1/organizations", json=bad).status_code == 422
    after_count = sessions().scalar(select(func.count()).select_from(Organization))
    assert after_count == before_count

    # Ordinary app DB session cannot write organization directly.
    with sessions() as s, pytest.raises((OperationalError, ProgrammingError)):
        org_service.create_organization(
            s,
            PlatformContext(actor_user_id=owner_id),
            legal_name="Should Fail",
            display_name="Fail",
            timezone="Asia/Kolkata",
        )


def test_register_organization_concurrent_requests(sessions: Sessions) -> None:
    owner_id = sup.platform_of(sessions).actor_user_id
    barrier = Barrier(2)
    authority_factory = sessions.kw["info"]["authority"]

    def worker(idx: int) -> int:
        barrier.wait(timeout=5)
        with authority_factory() as s:
            created = org_service.create_organization(
                s,
                PlatformContext(actor_user_id=owner_id),
                legal_name=f"Concurrent Trust {idx}",
                display_name=f"Concurrent {idx}",
                timezone="Asia/Kolkata",
            )
            return created.id

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(worker, (1, 2)))
    assert len(set(ids)) == 2


def test_patch_organization_profile_contacts_concurrency_and_redacted_audit(
    sessions: Sessions,
) -> None:
    tenant = sup.make_tenant(sessions, "Alpha")
    org_id = tenant.organization.id
    token = _bind_and_issue(sessions, tenant.admin.user_id, "admin")
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", token)

    # Full profile + contact update.
    r1 = client.patch(
        f"/api/v1/organizations/{org_id}",
        json={
            "expected_row_version": 1,
            "legal_name": "Alpha Educational Trust",
            "display_name": "Alpha Trust",
            "timezone": "Asia/Kolkata",
            "contact_email": "office@alpha.edu.in",
            "contact_phone": "+91 79 2658 1234",
            "contact_address": "Navrangpura, Ahmedabad, Gujarat",
        },
    )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["row_version"] == 2
    assert body1["contact_email"] == "office@alpha.edu.in"
    assert body1["contact_phone"] == "+91 79 2658 1234"
    assert body1["contact_address"] == "Navrangpura, Ahmedabad, Gujarat"

    # Partial update preserves unspecified fields; clearing contact_phone with "" sets None.
    r2 = client.patch(
        f"/api/v1/organizations/{org_id}",
        json={"expected_row_version": 2, "contact_phone": ""},
    )
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["row_version"] == 3
    assert body2["contact_phone"] is None
    assert body2["contact_email"] == "office@alpha.edu.in"
    assert body2["legal_name"] == "Alpha Educational Trust"

    # Audit redacts raw contact values.
    with sessions() as s:
        ev = s.scalar(
            select(AuditEvent)
            .where(
                AuditEvent.organization_id == org_id,
                AuditEvent.action_code == "organization.updated",
            )
            .order_by(AuditEvent.id)
            .limit(1)
        )
        assert ev is not None
        assert ev.changes_json["contact_email"] == "changed"
        assert ev.changes_json["contact_phone"] == "changed"
        assert ev.changes_json["contact_address"] == "changed"
        assert "office@alpha.edu.in" not in str(ev.changes_json)

    # Stale row_version returns 409 CONFLICT.
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}",
            json={"expected_row_version": 2, "display_name": "Stale"},
        ).status_code
        == 409
    )

    # Protected fields (status, id) and invalid contact inputs return 422.
    for bad in (
        {"expected_row_version": 3, "status": "INACTIVE"},
        {"expected_row_version": 3, "contact_email": "not-an-email"},
        {"expected_row_version": 3, "contact_phone": "abc"},
        {"expected_row_version": 3, "legal_name": "   "},
    ):
        assert client.patch(f"/api/v1/organizations/{org_id}", json=bad).status_code == 422

    # Concurrent PATCH race with same expected_row_version=3: 1 succeeds, 1 gets 409.
    barrier = Barrier(2)

    def patch_worker(suffix: str) -> int:
        c = _client_for(sessions)
        c.cookies.set("school_erp_session", token)
        barrier.wait(timeout=5)
        return c.patch(
            f"/api/v1/organizations/{org_id}",
            json={"expected_row_version": 3, "display_name": f"Race {suffix}"},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(patch_worker, ("A", "B")))
    assert codes == [200, 409]


def test_patch_organization_authorization_and_isolation(sessions: Sessions) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    school_a = tenant_a.schools[0]

    # School-scoped user with organization.view (cannot hold organization.manage at school).
    school_user = sup.make_person(sessions, tenant_a, "principal")
    viewer_role = sup.make_role(sessions, tenant_a, "VIEWER", ("organization.view",))
    sup.run(
        sessions,
        sup.authz.assign_role,
        tenant_a.context,
        membership_id=school_user.membership.id,
        role_id=viewer_role.id,
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    school_tok = _bind_and_issue(sessions, school_user.user_id, "school-user")
    b_tok = _bind_and_issue(sessions, tenant_b.admin.user_id, "admin-b")
    owner_tok = _bind_and_issue(sessions, sup.platform_of(sessions).actor_user_id, "owner")

    client = _client_for(sessions)
    for tok in (school_tok, b_tok, owner_tok):
        client.cookies.set("school_erp_session", tok)
        r = client.patch(
            f"/api/v1/organizations/{tenant_a.organization.id}",
            json={"expected_row_version": 1, "display_name": "Unauthorized"},
        )
        assert r.status_code == 403

    # Suspended admin gets 401.
    a_tok = _bind_and_issue(sessions, tenant_a.admin.user_id, "admin-a")
    guard = sup.security_operator(sessions)
    sup.suspend_account(sessions, guard, tenant_a.organization.id, tenant_a.admin.user_id)
    client.cookies.set("school_erp_session", a_tok)
    assert (
        client.patch(
            f"/api/v1/organizations/{tenant_a.organization.id}",
            json={"expected_row_version": 1, "display_name": "Suspended"},
        ).status_code
        == 401
    )


def test_trust_lifecycle_deactivate_activate_audit_and_preserves_records(
    sessions: Sessions,
) -> None:
    tenant = sup.make_tenant(sessions, "Alpha")
    org_id = tenant.organization.id
    sup.run(
        sessions,
        org_service.update_organization,
        tenant.context,
        expected_row_version=1,
        contact_email="office@alpha.edu.in",
    )
    owner_ctx = sup.platform_of(sessions)
    owner_tok = _bind_and_issue(sessions, owner_ctx.actor_user_id, "owner")
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", owner_tok)

    # Validation checks: blank reason, unknown org, repeated activate, stale version.
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/deactivate",
            json={"expected_row_version": 2, "reason": "   "},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id + 9999}/deactivate",
            json={"expected_row_version": 1, "reason": "Unknown org"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/activate",
            json={"expected_row_version": 2, "reason": "Already active"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/deactivate",
            json={"expected_row_version": 1, "reason": "Stale version"},
        ).status_code
        == 409
    )

    # Authorized deactivation.
    deact = client.post(
        f"/api/v1/organizations/{org_id}/deactivate",
        json={"expected_row_version": 2, "reason": "Annual governance review"},
    )
    assert deact.status_code == 200
    body = deact.json()
    assert body["status"] == "INACTIVE"
    assert body["row_version"] == 3
    assert body["contact_email"] == "office@alpha.edu.in"

    # Repeated deactivation is rejected with 409.
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/deactivate",
            json={"expected_row_version": 3, "reason": "Duplicate"},
        ).status_code
        == 409
    )

    # Authorized reactivation.
    act = client.post(
        f"/api/v1/organizations/{org_id}/activate",
        json={"expected_row_version": 3, "reason": "Governance review cleared"},
    )
    assert act.status_code == 200
    act_body = act.json()
    assert act_body["status"] == "ACTIVE"
    assert act_body["row_version"] == 4
    assert act_body["contact_email"] == "office@alpha.edu.in"

    with sessions() as s:
        assert s.scalar(select(func.count(School.id)).where(School.organization_id == org_id)) == 2
        assert s.scalar(select(func.count(Campus.id)).where(Campus.organization_id == org_id)) == 2
        assert (
            s.scalar(
                select(func.count(OrganizationMembership.id)).where(
                    OrganizationMembership.organization_id == org_id
                )
            )
            >= 1
        )
        deact_audit = s.scalar(
            select(AuditEvent).where(
                AuditEvent.organization_id == org_id,
                AuditEvent.action_code == "organization.deactivated",
            )
        )
        assert deact_audit is not None
        assert deact_audit.changes_json == {
            "status": {"from": "ACTIVE", "to": "INACTIVE"},
            "reason": "Annual governance review",
        }
        act_platform_audit = s.scalar(
            select(PlatformAuditEvent).where(
                PlatformAuditEvent.organization_id == org_id,
                PlatformAuditEvent.action_code == "organization.activated",
            )
        )
        assert act_platform_audit is not None
        assert act_platform_audit.changes_json == {
            "status": {"from": "INACTIVE", "to": "ACTIVE"},
            "reason": "Governance review cleared",
        }
        sec_events = list(
            s.scalars(
                select(SecurityEvent.action_code).where(
                    SecurityEvent.organization_id == org_id,
                    SecurityEvent.category == "ORGANIZATION_STATUS",
                )
            )
        )
        assert "organization.deactivate" in sec_events
        assert "organization.activate" in sec_events


def test_trust_lifecycle_authorization_and_concurrent_requests(
    sessions: Sessions, migrator_engine
) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_id = tenant_a.organization.id

    school_user = sup.make_person(sessions, tenant_a, "principal")
    viewer_role = sup.make_role(sessions, tenant_a, "VIEWER", ("organization.view",))
    sup.run(
        sessions,
        sup.authz.assign_role,
        tenant_a.context,
        membership_id=school_user.membership.id,
        role_id=viewer_role.id,
        scope=ScopeType.SCHOOL,
        school_id=tenant_a.schools[0].id,
    )
    with Session(migrator_engine, expire_on_commit=False) as ms:
        support_op = platform_admin.add_operator(
            ms,
            login_email="sup-life@p.test",
            role_code=platform_models.SUPPORT,
        )
        sec_op = platform_admin.add_operator(
            ms,
            login_email="sec-life@p.test",
            role_code=platform_models.SECURITY,
        )

    tokens = [
        _bind_and_issue(sessions, tenant_a.admin.user_id, "admin-a"),
        _bind_and_issue(sessions, school_user.user_id, "school-a"),
        _bind_and_issue(sessions, tenant_b.admin.user_id, "admin-b"),
        _bind_and_issue(sessions, support_op.user_id, "support-op"),
        _bind_and_issue(sessions, sec_op.user_id, "sec-op"),
    ]
    client = _client_for(sessions)
    for tok in tokens:
        client.cookies.set("school_erp_session", tok)
        for target_id in (org_id, org_id + 9999):
            assert (
                client.post(
                    f"/api/v1/organizations/{target_id}/deactivate",
                    json={"expected_row_version": 1, "reason": "Unauthorized"},
                ).status_code
                == 403
            )
            assert (
                client.post(
                    f"/api/v1/organizations/{target_id}/activate",
                    json={"expected_row_version": 1, "reason": "Unauthorized"},
                ).status_code
                == 403
            )

    # Concurrent deactivation: one succeeds (200), one loses the version race (409).
    owner_tok = _bind_and_issue(sessions, sup.platform_of(sessions).actor_user_id, "owner-conc")
    barrier = Barrier(2)

    def _hit() -> int:
        c = _client_for(sessions)
        c.cookies.set("school_erp_session", owner_tok)
        barrier.wait(timeout=5)
        return c.post(
            f"/api/v1/organizations/{org_id}/deactivate",
            json={"expected_row_version": 1, "reason": "Concurrent test"},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(lambda _: _hit(), range(2)))
    assert statuses == [200, 409]


def test_inactive_trust_blocks_access_and_reactivation_does_not_restore_revoked(
    sessions: Sessions, migrator_engine
) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id
    org_b = tenant_b.organization.id

    # Give tenant_a.admin an active membership in tenant_b via M1B invitation acceptance.
    with sessions() as s:
        admin_a_email = s.get(UserAccount, tenant_a.admin.user_id).login_email
    sup.sql(
        sessions,
        "UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :id",
        id=tenant_a.admin.user_id,
    )
    role_b = sup.make_role(sessions, tenant_b, "B_ADMIN", ("organization.view",))
    _, inv_token = sup.run(
        sessions,
        authn.create_invitation,
        tenant_b.context,
        invited_email=admin_a_email,
        role_id=role_b.id,
        scope_type=ScopeType.TENANT,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    sup.run(
        sessions,
        authn.accept_invitation,
        token=inv_token,
        accepting_user_id=tenant_a.admin.user_id,
    )

    # Create a second user in tenant_a whose role is permanently revoked before deactivation.
    revoked_person = sup.make_person(sessions, tenant_a, "revoked")
    view_role = sup.make_role(sessions, tenant_a, "A_VIEW", ("organization.view",))
    revoked_assign = sup.run(
        sessions,
        authz_service.assign_role,
        tenant_a.context,
        membership_id=revoked_person.membership.id,
        role_id=view_role.id,
        scope=ScopeType.TENANT,
    )
    sup.run(
        sessions,
        authz_service.revoke_assignment,
        tenant_a.context,
        assignment_id=revoked_assign.id,
    )

    # Also test audit-failure rollback: failed audit write must not change organization status.
    with writes_failing(migrator_engine, "audit_event", "action_code <> 'organization.deactivated'"):
        with pytest.raises(OperationalError):
            sup.run(
                sessions,
                org_service.deactivate_organization,
                sup.platform_of(sessions),
                org_a,
                expected_row_version=1,
                reason="Rollback test",
            )
    with sessions() as s:
        assert s.get(Organization, org_a).status == "ACTIVE"

    admin_tok = _bind_and_issue(sessions, tenant_a.admin.user_id, "multi-admin")
    revoked_tok = _bind_and_issue(sessions, revoked_person.user_id, "revoked-user")
    owner_tok = _bind_and_issue(sessions, sup.platform_of(sessions).actor_user_id, "owner-2")

    # Deactivate Trust A.
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", owner_tok)
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/deactivate",
            json={"expected_row_version": 1, "reason": "Term hold"},
        ).status_code
        == 200
    )

    # Existing session for multi-org user loses access to Trust A, retains access to Trust B.
    client.cookies.set("school_erp_session", admin_tok)
    listed = client.get("/api/v1/organizations")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [org_b]
    assert client.get(f"/api/v1/organizations/{org_a}").status_code == 403
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a}",
            json={"expected_row_version": 2, "display_name": "Blocked"},
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/organizations/{org_b}").status_code == 200

    with sessions() as s:
        auth_sess = authn.lookup_valid_session(s, admin_tok)
        assert auth_sess is not None
        with pytest.raises(AccessDenied):
            authn.select_tenant_context(s, auth_sess, organization_id=org_a)
        ctx_b = authn.select_tenant_context(s, auth_sess, organization_id=org_b)
        assert ctx_b.organization_id == org_b

    # Reactivate Trust A.
    client.cookies.set("school_erp_session", owner_tok)
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/activate",
            json={"expected_row_version": 2, "reason": "Restored"},
        ).status_code
        == 200
    )

    # Active admin regains access; revoked user remains denied.
    client.cookies.set("school_erp_session", admin_tok)
    assert client.get(f"/api/v1/organizations/{org_a}").status_code == 200
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a}",
            json={"expected_row_version": 3, "display_name": "Restored Alpha"},
        ).status_code
        == 200
    )
    client.cookies.set("school_erp_session", revoked_tok)
    assert client.get(f"/api/v1/organizations/{org_a}").status_code == 403


def test_super_admin_first_appointment_and_listing(sessions: Sessions) -> None:
    org = sup.make_organization(sessions, "FreshTrust")
    owner_ctx = sup.platform_of(sessions)
    owner_tok = _bind_and_issue(sessions, owner_ctx.actor_user_id, "owner-first")
    client = _client_for(sessions)

    # First appointment by PLATFORM_OWNER succeeds.
    client.cookies.set("school_erp_session", owner_tok)
    r1 = client.post(
        f"/api/v1/organizations/{org.id}/super-admins/first",
        json={"login_email": "first.admin@fresh.edu.in"},
    )
    assert r1.status_code == 201
    first = r1.json()
    assert first["login_email"] == "first.admin@fresh.edu.in"
    assert first["assignment_status"] == "ACTIVE"
    assert first["membership_status"] == "ACTIVE"

    # Second first-appointment attempt is refused with 409.
    assert (
        client.post(
            f"/api/v1/organizations/{org.id}/super-admins/first",
            json={"login_email": "second@fresh.edu.in"},
        ).status_code
        == 409
    )

    # Platform operator cannot list tenant Super Admins without support grant (403).
    assert client.get(f"/api/v1/organizations/{org.id}/super-admins").status_code == 403

    # Appointed Super Admin can list Super Admins; tenant admin cannot call /first (403).
    admin_tok = _bind_and_issue(sessions, first["user_id"], "first-admin")
    client.cookies.set("school_erp_session", admin_tok)
    listed = client.get(f"/api/v1/organizations/{org.id}/super-admins")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["assignment_id"] == first["assignment_id"]
    assert (
        client.post(
            f"/api/v1/organizations/{org.id}/super-admins/first",
            json={"login_email": "forged@fresh.edu.in"},
        ).status_code
        == 403
    )


def test_super_admin_invitation_acceptance_revoke_and_last_admin_guard(
    sessions: Sessions, migrator_engine
) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id
    admin_a_tok = _bind_and_issue(sessions, tenant_a.admin.user_id, "sa-a")
    admin_b_tok = _bind_and_issue(sessions, tenant_b.admin.user_id, "sa-b")

    # Also give tenant_b.admin a verified email so they can accept a Super Admin invite in tenant_a.
    with sessions() as s:
        admin_b_email = s.get(UserAccount, tenant_b.admin.user_id).login_email
    sup.sql(
        sessions,
        "UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :id",
        id=tenant_b.admin.user_id,
    )

    client = _client_for(sessions)
    client.cookies.set("school_erp_session", admin_a_tok)
    initial_list = client.get(f"/api/v1/organizations/{org_a}/super-admins").json()
    first_assignment_id = initial_list["items"][0]["assignment_id"]
    first_version = initial_list["items"][0]["row_version"]

    # Cannot revoke the last active Super Administrator (409 LastAdministrator).
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/super-admins/{first_assignment_id}/revoke",
            json={"expected_row_version": first_version},
        ).status_code
        == 409
    )

    # Cannot invite a Platform Operator or an already-active Super Admin.
    with sessions() as s:
        owner_email = s.get(UserAccount, sup.platform_of(sessions).actor_user_id).login_email
        admin_a_email = s.get(UserAccount, tenant_a.admin.user_id).login_email
    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/super-admins/invitations",
            json={"invited_email": owner_email, "expires_at": future},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/super-admins/invitations",
            json={"invited_email": admin_a_email, "expires_at": future},
        ).status_code
        == 409
    )

    # Create and revoke a pending Super Admin invitation via HTTP.
    inv_resp = client.post(
        f"/api/v1/organizations/{org_a}/super-admins/invitations",
        json={"invited_email": "cancelled.sa@alpha.edu.in", "expires_at": future},
    )
    assert inv_resp.status_code == 201
    inv_id = inv_resp.json()["id"]
    # Duplicate pending invitation is rejected (409).
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/super-admins/invitations",
            json={"invited_email": "cancelled.sa@alpha.edu.in", "expires_at": future},
        ).status_code
        == 409
    )
    rev_inv = client.post(f"/api/v1/organizations/{org_a}/super-admins/invitations/{inv_id}/revoke")
    assert rev_inv.status_code == 200
    assert rev_inv.json()["status"] == "REVOKED"

    # Invite tenant_b.admin to become a second Super Admin in tenant_a (service returns token).
    inv2, token2 = sup.run(
        sessions,
        super_admin_service.invite_super_admin_for_user,
        actor_user_id=tenant_a.admin.user_id,
        organization_id=org_a,
        invited_email=admin_b_email,
        expires_at=datetime.now(UTC) + timedelta(days=2),
    )
    # Pending invitation grants no access before acceptance.
    client.cookies.set("school_erp_session", admin_b_tok)
    assert client.get(f"/api/v1/organizations/{org_a}/super-admins").status_code == 403

    # Accept invitation -> becomes active Super Admin in tenant_a.
    sup.run(
        sessions,
        authn.accept_invitation,
        token=token2,
        accepting_user_id=tenant_b.admin.user_id,
    )
    listed = client.get(f"/api/v1/organizations/{org_a}/super-admins")
    assert listed.status_code == 200
    assert listed.json()["total"] == 2
    second = next(item for item in listed.json()["items"] if item["user_id"] == tenant_b.admin.user_id)

    # Audit write failure rolls back Super Admin revocation atomically.
    with writes_failing(migrator_engine, "audit_event", "action_code <> 'role_assignment.revoked'"):
        with pytest.raises(OperationalError):
            sup.run(
                sessions,
                super_admin_service.revoke_super_admin_for_user,
                actor_user_id=tenant_a.admin.user_id,
                organization_id=org_a,
                assignment_id=second["assignment_id"],
                expected_row_version=second["row_version"],
            )
    assert client.get(f"/api/v1/organizations/{org_a}/super-admins").json()["total"] == 2

    # Concurrent revocations of each other: one succeeds (200), one is blocked by LastAdministrator (409).
    barrier = Barrier(2)

    def _revoke(tok: str, assignment_id: int, version: int) -> int:
        c = _client_for(sessions)
        c.cookies.set("school_erp_session", tok)
        barrier.wait(timeout=5)
        return c.post(
            f"/api/v1/organizations/{org_a}/super-admins/{assignment_id}/revoke",
            json={"expected_row_version": version},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_revoke, admin_a_tok, second["assignment_id"], second["row_version"])
        f2 = pool.submit(_revoke, admin_b_tok, first_assignment_id, first_version)
        results = sorted([f1.result(), f2.result()])
    assert results in ([200, 403], [200, 409])

    # Revoking tenant_b.admin from tenant_a preserves their UserAccount & membership in tenant_b.
    client.cookies.set("school_erp_session", admin_b_tok)
    assert client.get(f"/api/v1/organizations/{tenant_b.organization.id}").status_code == 200


def test_super_admin_authorization_school_only_and_inactive_trust_restrictions(
    sessions: Sessions,
) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id

    # Non-super-admin with role.view + membership.view at TENANT scope can list but not invite/revoke.
    viewer = sup.make_person(sessions, tenant_a, "viewer")
    viewer_role = sup.make_role(sessions, tenant_a, "SA_VIEWER", ("role.view", "membership.view"))
    sup.run(
        sessions,
        sup.authz.assign_role,
        tenant_a.context,
        membership_id=viewer.membership.id,
        role_id=viewer_role.id,
        scope=ScopeType.TENANT,
    )
    # School-only user cannot list Super Admins at all.
    school_user = sup.make_person(sessions, tenant_a, "school")
    school_role = sup.make_role(sessions, tenant_a, "SCH_VIEW", ("role.view", "membership.view"))
    sup.run(
        sessions,
        sup.authz.assign_role,
        tenant_a.context,
        membership_id=school_user.membership.id,
        role_id=school_role.id,
        scope=ScopeType.SCHOOL,
        school_id=tenant_a.schools[0].id,
    )

    admin_a_tok = _bind_and_issue(sessions, tenant_a.admin.user_id, "sa-a-auth")
    viewer_tok = _bind_and_issue(sessions, viewer.user_id, "viewer-auth")
    school_tok = _bind_and_issue(sessions, school_user.user_id, "school-auth")
    admin_b_tok = _bind_and_issue(sessions, tenant_b.admin.user_id, "sa-b-auth")
    owner_tok = _bind_and_issue(sessions, sup.platform_of(sessions).actor_user_id, "owner-auth")

    client = _client_for(sessions)
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()

    client.cookies.set("school_erp_session", viewer_tok)
    assert client.get(f"/api/v1/organizations/{org_a}/super-admins").status_code == 200
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/super-admins/invitations",
            json={"invited_email": "nope@alpha.edu.in", "expires_at": future},
        ).status_code
        == 403
    )


def test_staff_members_listing_invitation_acceptance_and_revocation(
    sessions: Sessions, migrator_engine
) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id
    staff_a = sup.make_person(sessions, tenant_a, "staff")
    staff_role = sup.make_role(sessions, tenant_a, "STAFF_VIEW", ("organization.view",))

    # Give tenant_b.admin a verified email so they can accept a staff invite in tenant_a.
    with sessions() as s:
        admin_b_email = s.get(UserAccount, tenant_b.admin.user_id).login_email
        super_role = s.scalar(
            select(Role).where(Role.organization_id == org_a, Role.is_system_role)
        )
    sup.sql(
        sessions,
        "UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :id",
        id=tenant_b.admin.user_id,
    )

    admin_a_tok = _bind_and_issue(sessions, tenant_a.admin.user_id, "m-admin-a")
    admin_b_tok = _bind_and_issue(sessions, tenant_b.admin.user_id, "m-admin-b")
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", admin_a_tok)

    # Listing + status filter + pagination + detail retrieval.
    listed = client.get(f"/api/v1/organizations/{org_a}/members?status=ACTIVE&limit=1&offset=0")
    assert listed.status_code == 200
    assert listed.json()["total"] == 2
    assert len(listed.json()["items"]) == 1
    assert (
        client.get(f"/api/v1/organizations/{org_a}/members/{staff_a.membership.id}").status_code
        == 200
    )
    assert client.get(f"/api/v1/organizations/{org_a}/members/{tenant_b.admin.membership.id}").status_code == 404

    # Cannot invite using TENANT_SUPER_ADMIN on /members/invitations (409).
    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/members/invitations",
            json={"invited_email": "nope@alpha.edu.in", "role_id": super_role.id, "expires_at": future},
        ).status_code
        == 409
    )

    # Cannot use /members/{id}/revoke to bypass TRUST-005 Super Admin protection (409).
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/members/{tenant_a.admin.membership.id}/revoke",
            json={"expected_row_version": 1},
        ).status_code
        == 409
    )

    # Create + revoke a pending staff invitation (and verify raw token is not in response).
    inv_resp = client.post(
        f"/api/v1/organizations/{org_a}/members/invitations",
        json={"invited_email": "temp.staff@alpha.edu.in", "role_id": staff_role.id, "expires_at": future},
    )
    assert inv_resp.status_code == 201
    assert "token" not in inv_resp.json()
    inv_id = inv_resp.json()["id"]
    assert client.get(f"/api/v1/organizations/{org_a}/members/invitations").json()["total"] == 1
    # Duplicate pending invite is rejected (409).
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/members/invitations",
            json={"invited_email": "temp.staff@alpha.edu.in", "role_id": staff_role.id, "expires_at": future},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/members/invitations/{inv_id}/revoke"
        ).status_code
        == 200
    )

    # Invite existing user from tenant_b and accept -> joins tenant_a without duplicating UserAccount.
    inv2, token2 = sup.run(
        sessions,
        member_service.invite_member_for_user,
        actor_user_id=tenant_a.admin.user_id,
        organization_id=org_a,
        invited_email=admin_b_email,
        role_id=staff_role.id,
        scope_type=ScopeType.TENANT,
        school_id=None,
        expires_at=datetime.now(UTC) + timedelta(days=2),
    )
    _, new_membership, new_assign = sup.run(
        sessions,
        authn.accept_invitation,
        token=token2,
        accepting_user_id=tenant_b.admin.user_id,
    )
    assert new_membership.user_id == tenant_b.admin.user_id
    assert new_assign.role_id == staff_role.id

    # Audit failure rolls back membership revocation.
    with writes_failing(migrator_engine, "audit_event", "action_code <> 'membership.status_changed'"):
        with pytest.raises(OperationalError):
            sup.run(
                sessions,
                member_service.revoke_member_for_user,
                actor_user_id=tenant_a.admin.user_id,
                organization_id=org_a,
                membership_id=new_membership.id,
                expected_row_version=new_membership.row_version,
            )

    # Concurrent membership revocation: one succeeds (200), one gets version conflict (409).
    barrier = Barrier(2)

    def _revoke_member() -> int:
        c = _client_for(sessions)
        c.cookies.set("school_erp_session", admin_a_tok)
        barrier.wait(timeout=5)
        return c.post(
            f"/api/v1/organizations/{org_a}/members/{new_membership.id}/revoke",
            json={"expected_row_version": new_membership.row_version},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(lambda _: _revoke_member(), range(2)))
    assert results == [200, 409]

    # Preserves tenant_b.admin's UserAccount & membership in tenant_b.
    client.cookies.set("school_erp_session", admin_b_tok)
    assert client.get(f"/api/v1/organizations/{tenant_b.organization.id}").status_code == 200
    assert client.get(f"/api/v1/organizations/{org_a}").status_code == 403


def test_staff_members_authorization_school_scoped_and_inactive_trust(sessions: Sessions) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id

    school_user = sup.make_person(sessions, tenant_a, "sch")
    school_role = sup.make_role(
        sessions, tenant_a, "SCH_MEM_VIEW", ("membership.view", "role.view")
    )
    sup.run(
        sessions,
        sup.authz.assign_role,
        tenant_a.context,
        membership_id=school_user.membership.id,
        role_id=school_role.id,
        scope=ScopeType.SCHOOL,
        school_id=tenant_a.schools[0].id,
    )

    school_tok = _bind_and_issue(sessions, school_user.user_id, "sch-mem")
    admin_b_tok = _bind_and_issue(sessions, tenant_b.admin.user_id, "b-mem")
    owner_tok = _bind_and_issue(sessions, sup.platform_of(sessions).actor_user_id, "own-mem")
    admin_a_tok = _bind_and_issue(sessions, tenant_a.admin.user_id, "a-mem")

    client = _client_for(sessions)
    for tok in (school_tok, admin_b_tok, owner_tok):
        client.cookies.set("school_erp_session", tok)
        assert client.get(f"/api/v1/organizations/{org_a}/members").status_code == 403
        assert client.get(f"/api/v1/organizations/{org_a}/members/invitations").status_code == 403

    # Deactivating Trust A blocks member management; suspended admin gets 401.
    client.cookies.set("school_erp_session", owner_tok)
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/deactivate",
            json={"expected_row_version": 1, "reason": "Hold"},
        ).status_code
        == 200
    )
    client.cookies.set("school_erp_session", admin_a_tok)
    assert client.get(f"/api/v1/organizations/{org_a}/members").status_code == 403

    guard = sup.security_operator(sessions)
    sup.suspend_account(sessions, guard, org_a, tenant_a.admin.user_id)
    assert client.get(f"/api/v1/organizations/{org_a}/members").status_code == 401


def test_roles_permissions_and_assignments_lifecycle_and_ceilings(
    sessions: Sessions, migrator_engine
) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id
    staff = sup.make_person(sessions, tenant_a, "staff")

    admin_a_tok = _bind_and_issue(sessions, tenant_a.admin.user_id, "r-admin-a")
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", admin_a_tok)

    # List permissions & initial system role.
    perms = client.get(f"/api/v1/organizations/{org_a}/permissions")
    assert perms.status_code == 200
    assert perms.json()["total"] == 17

    roles_list = client.get(f"/api/v1/organizations/{org_a}/roles")
    assert roles_list.status_code == 200
    sys_role = next(r for r in roles_list.json()["items"] if r["is_system_role"])
    assert client.get(f"/api/v1/organizations/{org_a}/roles/{sys_role['id']}").status_code == 200

    # System role is immutable (409).
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a}/roles/{sys_role['id']}",
            json={"expected_row_version": sys_role["row_version"], "display_name": "Hacked"},
        ).status_code
        == 409
    )

    # Create custom role -> 201; duplicate role_code -> 409.
    created = client.post(
        f"/api/v1/organizations/{org_a}/roles",
        json={
            "role_code": "FEE_VIEWER",
            "display_name": "Fee Viewer",
            "permissions": ["organization.view", "role.view"],
        },
    )
    assert created.status_code == 201
    role_body = created.json()
    assert role_body["is_system_role"] is False
    assert role_body["permissions"] == ["organization.view", "role.view"]
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/roles",
            json={
                "role_code": "FEE_VIEWER",
                "display_name": "Dup",
                "permissions": ["organization.view"],
            },
        ).status_code
        == 409
    )

    # Update custom role display_name & permissions; stale version -> 409.
    patched = client.patch(
        f"/api/v1/organizations/{org_a}/roles/{role_body['id']}",
        json={
            "expected_row_version": role_body["row_version"],
            "display_name": "Trust Viewer",
            "permissions": ["organization.view", "membership.view", "role.view"],
        },
    )
    assert patched.status_code == 200
    assert patched.json()["display_name"] == "Trust Viewer"
    assert patched.json()["permissions"] == ["membership.view", "organization.view", "role.view"]
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a}/roles/{role_body['id']}",
            json={"expected_row_version": role_body["row_version"], "display_name": "Stale"},
        ).status_code
        == 409
    )

    # Cannot assign TENANT_SUPER_ADMIN via /role-assignments (409), nor cross-tenant membership (404).
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/role-assignments",
            json={
                "membership_id": staff.membership.id,
                "role_id": sys_role["id"],
                "scope_type": "TENANT",
            },
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/role-assignments",
            json={
                "membership_id": tenant_b.admin.membership.id,
                "role_id": role_body["id"],
                "scope_type": "TENANT",
            },
        ).status_code
        == 404
    )

    # Concurrent assignment of same (membership, role, TENANT): one 201, one 409.
    barrier = Barrier(2)

    def _assign() -> int:
        c = _client_for(sessions)
        c.cookies.set("school_erp_session", admin_a_tok)
        barrier.wait(timeout=5)
        return c.post(
            f"/api/v1/organizations/{org_a}/role-assignments",
            json={
                "membership_id": staff.membership.id,
                "role_id": role_body["id"],
                "scope_type": "TENANT",
            },
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: _assign(), range(2))) == [201, 409]

    assignments = client.get(
        f"/api/v1/organizations/{org_a}/role-assignments?membership_id={staff.membership.id}&status=ACTIVE"
    )
    assert assignments.status_code == 200
    assert assignments.json()["total"] == 1
    assign_item = assignments.json()["items"][0]

    # Audit failure rolls back role revocation.
    with writes_failing(migrator_engine, "audit_event", "action_code <> 'role_assignment.revoked'"):
        with pytest.raises(OperationalError):
            sup.run(
                sessions,
                role_service.revoke_role_assignment_for_user,
                actor_user_id=tenant_a.admin.user_id,
                organization_id=org_a,
                assignment_id=assign_item["id"],
                expected_row_version=assign_item["row_version"],
            )

    # Cannot revoke Super Admin assignment via /role-assignments/{id}/revoke (409).
    sa_assign = next(
        a
        for a in client.get(f"/api/v1/organizations/{org_a}/role-assignments").json()["items"]
        if a["role_id"] == sys_role["id"]
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/role-assignments/{sa_assign['id']}/revoke",
            json={"expected_row_version": sa_assign["row_version"]},
        ).status_code
        == 409
    )

    # Authorized revocation + stale version check.
    rev = client.post(
        f"/api/v1/organizations/{org_a}/role-assignments/{assign_item['id']}/revoke",
        json={"expected_row_version": assign_item["row_version"]},
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "REVOKED"
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/role-assignments/{assign_item['id']}/revoke",
            json={"expected_row_version": assign_item["row_version"]},
        ).status_code
        == 409
    )


def test_roles_delegation_ceiling_school_only_operator_and_inactive_trust(
    sessions: Sessions,
) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id

    # Limited admin with role.view + role.manage + role.assign, but NOT membership.manage.
    limited = sup.make_person(sessions, tenant_a, "limited")
    lim_role = sup.make_role(
        sessions,
        tenant_a,
        "LIMITED_ROLE_ADMIN",
        ("role.view", "role.manage", "role.assign", "organization.view"),
    )
    sup.run(
        sessions,
        sup.authz.assign_role,
        tenant_a.context,
        membership_id=limited.membership.id,
        role_id=lim_role.id,
        scope=ScopeType.TENANT,
    )
    # School-only user.
    school_user = sup.make_person(sessions, tenant_a, "sch")
    sch_role = sup.make_role(sessions, tenant_a, "SCH_R", ("role.view", "role.assign"))
    sup.run(
        sessions,
        sup.authz.assign_role,
        tenant_a.context,
        membership_id=school_user.membership.id,
        role_id=sch_role.id,
        scope=ScopeType.SCHOOL,
        school_id=tenant_a.schools[0].id,
    )

    lim_tok = _bind_and_issue(sessions, limited.user_id, "lim-r")
    sch_tok = _bind_and_issue(sessions, school_user.user_id, "sch-r")
    b_tok = _bind_and_issue(sessions, tenant_b.admin.user_id, "b-r")
    owner_tok = _bind_and_issue(sessions, sup.platform_of(sessions).actor_user_id, "own-r")
    admin_a_tok = _bind_and_issue(sessions, tenant_a.admin.user_id, "a-r")

    client = _client_for(sessions)

    # Delegation ceiling: limited admin cannot create a role with membership.manage (403),
    # nor widen their own role (403).
    client.cookies.set("school_erp_session", lim_tok)
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/roles",
            json={
                "role_code": "ESCALATE",
                "display_name": "Escalate",
                "permissions": ["membership.manage"],
            },
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a}/roles/{lim_role.id}",
            json={
                "expected_row_version": lim_role.row_version,
                "permissions": ["role.view", "role.manage", "role.assign", "organization.view", "school.view"],
            },
        ).status_code
        == 403
    )

    # School-only, cross-tenant, and platform operator are denied (403).
    for tok in (sch_tok, b_tok, owner_tok):
        client.cookies.set("school_erp_session", tok)
        assert client.get(f"/api/v1/organizations/{org_a}/permissions").status_code == 403
        assert client.get(f"/api/v1/organizations/{org_a}/roles").status_code == 403
        assert client.get(f"/api/v1/organizations/{org_a}/role-assignments").status_code == 403

    # Inactive Trust blocks role administration; suspended user gets 401.
    client.cookies.set("school_erp_session", owner_tok)
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/deactivate",
            json={"expected_row_version": 1, "reason": "Hold"},
        ).status_code
        == 200
    )
    client.cookies.set("school_erp_session", admin_a_tok)
    assert client.get(f"/api/v1/organizations/{org_a}/roles").status_code == 403

    guard = sup.security_operator(sessions)
    sup.suspend_account(sessions, guard, org_a, tenant_a.admin.user_id)
    assert client.get(f"/api/v1/organizations/{org_a}/roles").status_code == 401


def test_auth_callback_cookie_csrf_me_and_logout_lifecycle(sessions: Sessions) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id
    org_b = tenant_b.organization.id

    # School-scoped user in tenant_a.
    school_user = sup.make_person(sessions, tenant_a, "principal")
    sch_role = sup.make_role(sessions, tenant_a, "SCH_LEAD", ("school.view", "organization.view"))
    sup.run(
        sessions,
        sup.authz.assign_role,
        tenant_a.context,
        membership_id=school_user.membership.id,
        role_id=sch_role.id,
        scope=ScopeType.SCHOOL,
        school_id=tenant_a.schools[0].id,
    )

    # Bind external identities for tenant_a.admin, school_user, and platform owner.
    adapter = FakeIdentityAdapter()
    for uid, sub in (
        (tenant_a.admin.user_id, "sub:auth-admin-a"),
        (school_user.user_id, "sub:auth-school-a"),
        (sup.platform_of(sessions).actor_user_id, "sub:auth-owner"),
    ):
        ident = adapter.verify_credential(sub)
        sup.run(
            sessions,
            authn.bind_external_identity,
            user_id=uid,
            issuer=ident.issuer,
            subject=ident.subject,
        )

    # Unconfigured IdP fails closed with 503; configured IdP issues HttpOnly Secure SameSite=Lax cookie.
    raw_client = _client_for(sessions, auto_csrf=False)
    assert raw_client.get("/api/v1/auth/login").status_code == 503
    assert (
        raw_client.post("/api/v1/auth/callback", json={"credential": "sub:auth-admin-a"}).status_code
        == 503
    )

    raw_client.app.state.identity_provider = adapter
    cb = raw_client.post(
        "/api/v1/auth/callback",
        json={"credential": "sub:auth-admin-a", "next": f"/trusts/{org_a}"},
    )
    assert cb.status_code == 200
    assert cb.json()["redirect_to"] == f"/trusts/{org_a}"
    set_cookie = cb.headers["set-cookie"]
    assert "school_erp_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie
    assert "Secure" in set_cookie
    assert "Path=/" in set_cookie

    # GET /auth/session and GET /auth/me return DB-calculated permissions.
    assert raw_client.get("/api/v1/auth/session").status_code == 200
    me_admin = raw_client.get("/api/v1/auth/me")
    assert me_admin.status_code == 200
    me_body = me_admin.json()
    assert me_body["is_platform_operator"] is False
    assert me_body["platform_roles"] == []
    assert len(me_body["memberships"]) == 1
    assert me_body["memberships"][0]["organization_id"] == org_a
    assert "organization.manage" in me_body["memberships"][0]["tenant_permissions"]

    # Cookie-authenticated mutation without CSRF token is rejected (403 CSRF_INVALID).
    no_csrf = raw_client.patch(
        f"/api/v1/organizations/{org_a}",
        json={"expected_row_version": 1, "display_name": "No CSRF"},
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["code"] == "CSRF_INVALID"

    # Fetching CSRF token allows mutation and logout; logout invalidates session.
    csrf_tok = raw_client.get("/api/v1/auth/csrf").json()["csrf_token"]
    with_csrf = raw_client.patch(
        f"/api/v1/organizations/{org_a}",
        headers={"X-CSRF-Token": csrf_tok},
        json={"expected_row_version": 1, "display_name": "With CSRF"},
    )
    assert with_csrf.status_code == 200
    assert raw_client.post("/api/v1/auth/logout").status_code == 403  # missing CSRF
    lo = raw_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_tok})
    assert lo.status_code == 200
    assert raw_client.get("/api/v1/auth/me").status_code == 401

    # School-scoped user sees school_permissions only; platform operator sees platform_roles and empty memberships.
    sch_client = _client_for(sessions, auto_csrf=False)
    sch_client.app.state.identity_provider = adapter
    assert (
        sch_client.post("/api/v1/auth/callback", json={"credential": "sub:auth-school-a"}).status_code
        == 200
    )
    me_sch = sch_client.get("/api/v1/auth/me").json()
    assert me_sch["memberships"][0]["tenant_permissions"] == []
    assert str(tenant_a.schools[0].id) in me_sch["memberships"][0]["school_permissions"]

    owner_client = _client_for(sessions, auto_csrf=False)
    owner_client.app.state.identity_provider = adapter
    assert (
        owner_client.post("/api/v1/auth/callback", json={"credential": "sub:auth-owner"}).status_code
        == 200
    )
    me_owner = owner_client.get("/api/v1/auth/me").json()
    assert me_owner["is_platform_operator"] is True
    assert me_owner["platform_roles"] == ["PLATFORM_OWNER"]
    assert me_owner["memberships"] == []
    assert org_b != org_a


def test_invitations_check_and_accept_endpoints(sessions: Sessions) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id
    staff_role = sup.make_role(sessions, tenant_a, "INV_STAFF", ("organization.view",))

    with sessions() as s:
        admin_b_email = s.get(UserAccount, tenant_b.admin.user_id).login_email
    sup.sql(
        sessions,
        "UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :id",
        id=tenant_b.admin.user_id,
    )

    _, valid_token = sup.run(
        sessions,
        member_service.invite_member_for_user,
        actor_user_id=tenant_a.admin.user_id,
        organization_id=org_a,
        invited_email=admin_b_email,
        role_id=staff_role.id,
        scope_type=ScopeType.TENANT,
        school_id=None,
        expires_at=datetime.now(UTC) + timedelta(days=2),
    )
    inv_revoked, revoked_token = sup.run(
        sessions,
        member_service.invite_member_for_user,
        actor_user_id=tenant_a.admin.user_id,
        organization_id=org_a,
        invited_email="revoked.check@alpha.edu.in",
        role_id=staff_role.id,
        scope_type=ScopeType.TENANT,
        school_id=None,
        expires_at=datetime.now(UTC) + timedelta(days=2),
    )
    sup.run(
        sessions,
        authn.revoke_invitation,
        tenant_a.context,
        invitation_id=inv_revoked.id,
    )

    client = _client_for(sessions)
    # Check unknown, revoked, and valid invitations without login.
    assert client.post("/api/v1/invitations/check", json={"token": "unknown-tok"}).status_code == 404
    rev_check = client.post("/api/v1/invitations/check", json={"token": revoked_token})
    assert rev_check.status_code == 409
    assert rev_check.json()["code"] == "INVITATION_REVOKED"

    ok_check = client.post("/api/v1/invitations/check", json={"token": valid_token})
    assert ok_check.status_code == 200
    assert ok_check.json()["valid"] is True
    assert ok_check.json()["organization_id"] == org_a
    assert ok_check.json()["is_super_admin"] is False

    # Mismatched verified email cannot accept (403).
    other = sup.make_person(sessions, tenant_b, "mismatch")
    sup.sql(
        sessions,
        "UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :id",
        id=other.user_id,
    )
    other_tok = _bind_and_issue(sessions, other.user_id, "mismatch-user")
    client.cookies.set("school_erp_session", other_tok)
    assert client.post("/api/v1/invitations/accept", json={"token": valid_token}).status_code == 403

    # Matching verified user accepts -> 200 with redirect_to and updated /auth/me memberships.
    b_tok = _bind_and_issue(sessions, tenant_b.admin.user_id, "accept-user")
    client.cookies.set("school_erp_session", b_tok)
    acc = client.post("/api/v1/invitations/accept", json={"token": valid_token})
    assert acc.status_code == 200
    assert acc.json()["organization_id"] == org_a
    assert acc.json()["redirect_to"] == f"/trusts/{org_a}"

    me = client.get("/api/v1/auth/me").json()
    assert sorted(m["organization_id"] for m in me["memberships"]) == sorted([org_a, tenant_b.organization.id])
    # Re-checking accepted invitation returns 409 INVITATION_ACCEPTED.
    assert client.post("/api/v1/invitations/check", json={"token": valid_token}).status_code == 409

    for tok in (school_tok, admin_b_tok, owner_tok):
        client.cookies.set("school_erp_session", tok)
        assert client.get(f"/api/v1/organizations/{org_a}/super-admins").status_code == 403
        assert (
            client.post(
                f"/api/v1/organizations/{org_a}/super-admins/invitations",
                json={"invited_email": "nope@alpha.edu.in", "expires_at": future},
            ).status_code
            == 403
        )

    # Deactivating Trust A blocks Super Admin management on Trust A.
    client.cookies.set("school_erp_session", owner_tok)
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/deactivate",
            json={"expected_row_version": 1, "reason": "Hold"},
        ).status_code
        == 200
    )
    client.cookies.set("school_erp_session", admin_a_tok)
    assert client.get(f"/api/v1/organizations/{org_a}/super-admins").status_code == 403
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/super-admins/invitations",
            json={"invited_email": "nope@alpha.edu.in", "expires_at": future},
        ).status_code
        == 403
    )


def test_staff_members_listing_invitation_acceptance_and_revocation(
    sessions: Sessions, migrator_engine
) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id
    staff_a = sup.make_person(sessions, tenant_a, "staff")
    staff_role = sup.make_role(sessions, tenant_a, "STAFF_VIEW", ("organization.view",))

    # Give tenant_b.admin a verified email so they can accept a staff invite in tenant_a.
    with sessions() as s:
        admin_b_email = s.get(UserAccount, tenant_b.admin.user_id).login_email
        super_role = s.scalar(
            select(Role).where(Role.organization_id == org_a, Role.is_system_role)
        )
    sup.sql(
        sessions,
        "UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :id",
        id=tenant_b.admin.user_id,
    )

    admin_a_tok = _bind_and_issue(sessions, tenant_a.admin.user_id, "m-admin-a")
    admin_b_tok = _bind_and_issue(sessions, tenant_b.admin.user_id, "m-admin-b")
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", admin_a_tok)

    # Listing + status filter + pagination + detail retrieval.
    listed = client.get(f"/api/v1/organizations/{org_a}/members?status=ACTIVE&limit=1&offset=0")
    assert listed.status_code == 200
    assert listed.json()["total"] == 2
    assert len(listed.json()["items"]) == 1
    assert (
        client.get(f"/api/v1/organizations/{org_a}/members/{staff_a.membership.id}").status_code
        == 200
    )
    assert client.get(f"/api/v1/organizations/{org_a}/members/{tenant_b.admin.membership.id}").status_code == 404

    # Cannot invite using TENANT_SUPER_ADMIN on /members/invitations (409).
    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/members/invitations",
            json={"invited_email": "nope@alpha.edu.in", "role_id": super_role.id, "expires_at": future},
        ).status_code
        == 409
    )

    # Cannot use /members/{id}/revoke to bypass TRUST-005 Super Admin protection (409).
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/members/{tenant_a.admin.membership.id}/revoke",
            json={"expected_row_version": 1},
        ).status_code
        == 409
    )

    # Create + revoke a pending staff invitation (and verify raw token is not in response).
    inv_resp = client.post(
        f"/api/v1/organizations/{org_a}/members/invitations",
        json={"invited_email": "temp.staff@alpha.edu.in", "role_id": staff_role.id, "expires_at": future},
    )
    assert inv_resp.status_code == 201
    assert "token" not in inv_resp.json()
    inv_id = inv_resp.json()["id"]
    assert client.get(f"/api/v1/organizations/{org_a}/members/invitations").json()["total"] == 1
    # Duplicate pending invite is rejected (409).
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/members/invitations",
            json={"invited_email": "temp.staff@alpha.edu.in", "role_id": staff_role.id, "expires_at": future},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/members/invitations/{inv_id}/revoke"
        ).status_code
        == 200
    )

    # Invite existing user from tenant_b and accept -> joins tenant_a without duplicating UserAccount.
    inv2, token2 = sup.run(
        sessions,
        member_service.invite_member_for_user,
        actor_user_id=tenant_a.admin.user_id,
        organization_id=org_a,
        invited_email=admin_b_email,
        role_id=staff_role.id,
        scope_type=ScopeType.TENANT,
        school_id=None,
        expires_at=datetime.now(UTC) + timedelta(days=2),
    )
    _, new_membership, new_assign = sup.run(
        sessions,
        authn.accept_invitation,
        token=token2,
        accepting_user_id=tenant_b.admin.user_id,
    )
    assert new_membership.user_id == tenant_b.admin.user_id
    assert new_assign.role_id == staff_role.id

    # Audit failure rolls back membership revocation.
    with writes_failing(migrator_engine, "audit_event", "action_code <> 'membership.status_changed'"):
        with pytest.raises(OperationalError):
            sup.run(
                sessions,
                member_service.revoke_member_for_user,
                actor_user_id=tenant_a.admin.user_id,
                organization_id=org_a,
                membership_id=new_membership.id,
                expected_row_version=new_membership.row_version,
            )

    # Concurrent membership revocation: one succeeds (200), one gets version conflict (409).
    barrier = Barrier(2)

    def _revoke_member() -> int:
        c = _client_for(sessions)
        c.cookies.set("school_erp_session", admin_a_tok)
        barrier.wait(timeout=5)
        return c.post(
            f"/api/v1/organizations/{org_a}/members/{new_membership.id}/revoke",
            json={"expected_row_version": new_membership.row_version},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(lambda _: _revoke_member(), range(2)))
    assert results == [200, 409]

    # Preserves tenant_b.admin's UserAccount & membership in tenant_b.
    client.cookies.set("school_erp_session", admin_b_tok)
    assert client.get(f"/api/v1/organizations/{tenant_b.organization.id}").status_code == 200
    assert client.get(f"/api/v1/organizations/{org_a}").status_code == 403


def test_staff_members_authorization_school_scoped_and_inactive_trust(sessions: Sessions) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id

    school_user = sup.make_person(sessions, tenant_a, "sch")
    school_role = sup.make_role(
        sessions, tenant_a, "SCH_MEM_VIEW", ("membership.view", "role.view")
    )
    sup.run(
        sessions,
        sup.authz.assign_role,
        tenant_a.context,
        membership_id=school_user.membership.id,
        role_id=school_role.id,
        scope=ScopeType.SCHOOL,
        school_id=tenant_a.schools[0].id,
    )

    school_tok = _bind_and_issue(sessions, school_user.user_id, "sch-mem")
    admin_b_tok = _bind_and_issue(sessions, tenant_b.admin.user_id, "b-mem")
    owner_tok = _bind_and_issue(sessions, sup.platform_of(sessions).actor_user_id, "own-mem")
    admin_a_tok = _bind_and_issue(sessions, tenant_a.admin.user_id, "a-mem")

    client = _client_for(sessions)
    for tok in (school_tok, admin_b_tok, owner_tok):
        client.cookies.set("school_erp_session", tok)
        assert client.get(f"/api/v1/organizations/{org_a}/members").status_code == 403
        assert client.get(f"/api/v1/organizations/{org_a}/members/invitations").status_code == 403

    # Deactivating Trust A blocks member management; suspended admin gets 401.
    client.cookies.set("school_erp_session", owner_tok)
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/deactivate",
            json={"expected_row_version": 1, "reason": "Hold"},
        ).status_code
        == 200
    )
    client.cookies.set("school_erp_session", admin_a_tok)
    assert client.get(f"/api/v1/organizations/{org_a}/members").status_code == 403

    guard = sup.security_operator(sessions)
    sup.suspend_account(sessions, guard, org_a, tenant_a.admin.user_id)
    assert client.get(f"/api/v1/organizations/{org_a}/members").status_code == 401


def test_roles_permissions_and_assignments_lifecycle_and_ceilings(
    sessions: Sessions, migrator_engine
) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id
    staff = sup.make_person(sessions, tenant_a, "staff")

    admin_a_tok = _bind_and_issue(sessions, tenant_a.admin.user_id, "r-admin-a")
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", admin_a_tok)

    # List permissions & initial system role.
    perms = client.get(f"/api/v1/organizations/{org_a}/permissions")
    assert perms.status_code == 200
    assert perms.json()["total"] == 17

    roles_list = client.get(f"/api/v1/organizations/{org_a}/roles")
    assert roles_list.status_code == 200
    sys_role = next(r for r in roles_list.json()["items"] if r["is_system_role"])
    assert client.get(f"/api/v1/organizations/{org_a}/roles/{sys_role['id']}").status_code == 200

    # System role is immutable (409).
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a}/roles/{sys_role['id']}",
            json={"expected_row_version": sys_role["row_version"], "display_name": "Hacked"},
        ).status_code
        == 409
    )

    # Create custom role -> 201; duplicate role_code -> 409.
    created = client.post(
        f"/api/v1/organizations/{org_a}/roles",
        json={
            "role_code": "FEE_VIEWER",
            "display_name": "Fee Viewer",
            "permissions": ["organization.view", "role.view"],
        },
    )
    assert created.status_code == 201
    role_body = created.json()
    assert role_body["is_system_role"] is False
    assert role_body["permissions"] == ["organization.view", "role.view"]
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/roles",
            json={
                "role_code": "FEE_VIEWER",
                "display_name": "Dup",
                "permissions": ["organization.view"],
            },
        ).status_code
        == 409
    )

    # Update custom role display_name & permissions; stale version -> 409.
    patched = client.patch(
        f"/api/v1/organizations/{org_a}/roles/{role_body['id']}",
        json={
            "expected_row_version": role_body["row_version"],
            "display_name": "Trust Viewer",
            "permissions": ["organization.view", "membership.view", "role.view"],
        },
    )
    assert patched.status_code == 200
    assert patched.json()["display_name"] == "Trust Viewer"
    assert patched.json()["permissions"] == ["membership.view", "organization.view", "role.view"]
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a}/roles/{role_body['id']}",
            json={"expected_row_version": role_body["row_version"], "display_name": "Stale"},
        ).status_code
        == 409
    )

    # Cannot assign TENANT_SUPER_ADMIN via /role-assignments (409), nor cross-tenant membership (404).
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/role-assignments",
            json={
                "membership_id": staff.membership.id,
                "role_id": sys_role["id"],
                "scope_type": "TENANT",
            },
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/role-assignments",
            json={
                "membership_id": tenant_b.admin.membership.id,
                "role_id": role_body["id"],
                "scope_type": "TENANT",
            },
        ).status_code
        == 404
    )

    # Concurrent assignment of same (membership, role, TENANT): one 201, one 409.
    barrier = Barrier(2)

    def _assign() -> int:
        c = _client_for(sessions)
        c.cookies.set("school_erp_session", admin_a_tok)
        barrier.wait(timeout=5)
        return c.post(
            f"/api/v1/organizations/{org_a}/role-assignments",
            json={
                "membership_id": staff.membership.id,
                "role_id": role_body["id"],
                "scope_type": "TENANT",
            },
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: _assign(), range(2))) == [201, 409]

    assignments = client.get(
        f"/api/v1/organizations/{org_a}/role-assignments?membership_id={staff.membership.id}&status=ACTIVE"
    )
    assert assignments.status_code == 200
    assert assignments.json()["total"] == 1
    assign_item = assignments.json()["items"][0]

    # Audit failure rolls back role revocation.
    with writes_failing(migrator_engine, "audit_event", "action_code <> 'role_assignment.revoked'"):
        with pytest.raises(OperationalError):
            sup.run(
                sessions,
                role_service.revoke_role_assignment_for_user,
                actor_user_id=tenant_a.admin.user_id,
                organization_id=org_a,
                assignment_id=assign_item["id"],
                expected_row_version=assign_item["row_version"],
            )

    # Cannot revoke Super Admin assignment via /role-assignments/{id}/revoke (409).
    sa_assign = next(
        a
        for a in client.get(f"/api/v1/organizations/{org_a}/role-assignments").json()["items"]
        if a["role_id"] == sys_role["id"]
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/role-assignments/{sa_assign['id']}/revoke",
            json={"expected_row_version": sa_assign["row_version"]},
        ).status_code
        == 409
    )

    # Authorized revocation + stale version check.
    rev = client.post(
        f"/api/v1/organizations/{org_a}/role-assignments/{assign_item['id']}/revoke",
        json={"expected_row_version": assign_item["row_version"]},
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "REVOKED"
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/role-assignments/{assign_item['id']}/revoke",
            json={"expected_row_version": assign_item["row_version"]},
        ).status_code
        == 409
    )


def test_roles_delegation_ceiling_school_only_operator_and_inactive_trust(
    sessions: Sessions,
) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id

    # Limited admin with role.view + role.manage + role.assign, but NOT membership.manage.
    limited = sup.make_person(sessions, tenant_a, "limited")
    lim_role = sup.make_role(
        sessions,
        tenant_a,
        "LIMITED_ROLE_ADMIN",
        ("role.view", "role.manage", "role.assign", "organization.view"),
    )
    sup.run(
        sessions,
        sup.authz.assign_role,
        tenant_a.context,
        membership_id=limited.membership.id,
        role_id=lim_role.id,
        scope=ScopeType.TENANT,
    )
    # School-only user.
    school_user = sup.make_person(sessions, tenant_a, "sch")
    sch_role = sup.make_role(sessions, tenant_a, "SCH_R", ("role.view", "role.assign"))
    sup.run(
        sessions,
        sup.authz.assign_role,
        tenant_a.context,
        membership_id=school_user.membership.id,
        role_id=sch_role.id,
        scope=ScopeType.SCHOOL,
        school_id=tenant_a.schools[0].id,
    )

    lim_tok = _bind_and_issue(sessions, limited.user_id, "lim-r")
    sch_tok = _bind_and_issue(sessions, school_user.user_id, "sch-r")
    b_tok = _bind_and_issue(sessions, tenant_b.admin.user_id, "b-r")
    owner_tok = _bind_and_issue(sessions, sup.platform_of(sessions).actor_user_id, "own-r")
    admin_a_tok = _bind_and_issue(sessions, tenant_a.admin.user_id, "a-r")

    client = _client_for(sessions)

    # Delegation ceiling: limited admin cannot create a role with membership.manage (403),
    # nor widen their own role (403).
    client.cookies.set("school_erp_session", lim_tok)
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/roles",
            json={
                "role_code": "ESCALATE",
                "display_name": "Escalate",
                "permissions": ["membership.manage"],
            },
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a}/roles/{lim_role.id}",
            json={
                "expected_row_version": lim_role.row_version,
                "permissions": ["role.view", "role.manage", "role.assign", "organization.view", "school.view"],
            },
        ).status_code
        == 403
    )

    # School-only, cross-tenant, and platform operator are denied (403).
    for tok in (sch_tok, b_tok, owner_tok):
        client.cookies.set("school_erp_session", tok)
        assert client.get(f"/api/v1/organizations/{org_a}/permissions").status_code == 403
        assert client.get(f"/api/v1/organizations/{org_a}/roles").status_code == 403
        assert client.get(f"/api/v1/organizations/{org_a}/role-assignments").status_code == 403

    # Inactive Trust blocks role administration; suspended user gets 401.
    client.cookies.set("school_erp_session", owner_tok)
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/deactivate",
            json={"expected_row_version": 1, "reason": "Hold"},
        ).status_code
        == 200
    )
    client.cookies.set("school_erp_session", admin_a_tok)
    assert client.get(f"/api/v1/organizations/{org_a}/roles").status_code == 403

    guard = sup.security_operator(sessions)
    sup.suspend_account(sessions, guard, org_a, tenant_a.admin.user_id)
    assert client.get(f"/api/v1/organizations/{org_a}/roles").status_code == 401


def test_auth_callback_cookie_csrf_me_and_logout_lifecycle(sessions: Sessions) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id
    org_b = tenant_b.organization.id

    # School-scoped user in tenant_a.
    school_user = sup.make_person(sessions, tenant_a, "principal")
    sch_role = sup.make_role(sessions, tenant_a, "SCH_LEAD", ("school.view", "organization.view"))
    sup.run(
        sessions,
        sup.authz.assign_role,
        tenant_a.context,
        membership_id=school_user.membership.id,
        role_id=sch_role.id,
        scope=ScopeType.SCHOOL,
        school_id=tenant_a.schools[0].id,
    )

    # Bind external identities for tenant_a.admin, school_user, and platform owner.
    adapter = FakeIdentityAdapter()
    for uid, sub in (
        (tenant_a.admin.user_id, "sub:auth-admin-a"),
        (school_user.user_id, "sub:auth-school-a"),
        (sup.platform_of(sessions).actor_user_id, "sub:auth-owner"),
    ):
        ident = adapter.verify_credential(sub)
        sup.run(
            sessions,
            authn.bind_external_identity,
            user_id=uid,
            issuer=ident.issuer,
            subject=ident.subject,
        )

    # Unconfigured IdP fails closed with 503; configured IdP issues HttpOnly Secure SameSite=Lax cookie.
    raw_client = _client_for(sessions, auto_csrf=False)
    assert raw_client.get("/api/v1/auth/login").status_code == 503
    assert (
        raw_client.post("/api/v1/auth/callback", json={"credential": "sub:auth-admin-a"}).status_code
        == 503
    )

    raw_client.app.state.identity_provider = adapter
    cb = raw_client.post(
        "/api/v1/auth/callback",
        json={"credential": "sub:auth-admin-a", "next": f"/trusts/{org_a}"},
    )
    assert cb.status_code == 200
    assert cb.json()["redirect_to"] == f"/trusts/{org_a}"
    set_cookie = cb.headers["set-cookie"]
    assert "school_erp_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie
    assert "Secure" in set_cookie
    assert "Path=/" in set_cookie

    # GET /auth/session and GET /auth/me return DB-calculated permissions.
    assert raw_client.get("/api/v1/auth/session").status_code == 200
    me_admin = raw_client.get("/api/v1/auth/me")
    assert me_admin.status_code == 200
    me_body = me_admin.json()
    assert me_body["is_platform_operator"] is False
    assert me_body["platform_roles"] == []
    assert len(me_body["memberships"]) == 1
    assert me_body["memberships"][0]["organization_id"] == org_a
    assert "organization.manage" in me_body["memberships"][0]["tenant_permissions"]

    # Cookie-authenticated mutation without CSRF token is rejected (403 CSRF_INVALID).
    no_csrf = raw_client.patch(
        f"/api/v1/organizations/{org_a}",
        json={"expected_row_version": 1, "display_name": "No CSRF"},
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["code"] == "CSRF_INVALID"

    # Fetching CSRF token allows mutation and logout; logout invalidates session.
    csrf_tok = raw_client.get("/api/v1/auth/csrf").json()["csrf_token"]
    with_csrf = raw_client.patch(
        f"/api/v1/organizations/{org_a}",
        headers={"X-CSRF-Token": csrf_tok},
        json={"expected_row_version": 1, "display_name": "With CSRF"},
    )
    assert with_csrf.status_code == 200
    assert raw_client.post("/api/v1/auth/logout").status_code == 403  # missing CSRF
    lo = raw_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_tok})
    assert lo.status_code == 200
    assert raw_client.get("/api/v1/auth/me").status_code == 401

    # School-scoped user sees school_permissions only; platform operator sees platform_roles and empty memberships.
    sch_client = _client_for(sessions, auto_csrf=False)
    sch_client.app.state.identity_provider = adapter
    assert (
        sch_client.post("/api/v1/auth/callback", json={"credential": "sub:auth-school-a"}).status_code
        == 200
    )
    me_sch = sch_client.get("/api/v1/auth/me").json()
    assert me_sch["memberships"][0]["tenant_permissions"] == []
    assert str(tenant_a.schools[0].id) in me_sch["memberships"][0]["school_permissions"]

    owner_client = _client_for(sessions, auto_csrf=False)
    owner_client.app.state.identity_provider = adapter
    assert (
        owner_client.post("/api/v1/auth/callback", json={"credential": "sub:auth-owner"}).status_code
        == 200
    )
    me_owner = owner_client.get("/api/v1/auth/me").json()
    assert me_owner["is_platform_operator"] is True
    assert me_owner["platform_roles"] == ["PLATFORM_OWNER"]
    assert me_owner["memberships"] == []
    assert org_b != org_a


def test_invitations_check_and_accept_endpoints(sessions: Sessions) -> None:
    tenant_a = sup.make_tenant(sessions, "Alpha")
    tenant_b = sup.make_tenant(sessions, "Beta")
    org_a = tenant_a.organization.id
    staff_role = sup.make_role(sessions, tenant_a, "INV_STAFF", ("organization.view",))

    with sessions() as s:
        admin_b_email = s.get(UserAccount, tenant_b.admin.user_id).login_email
    sup.sql(
        sessions,
        "UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :id",
        id=tenant_b.admin.user_id,
    )

    _, valid_token = sup.run(
        sessions,
        member_service.invite_member_for_user,
        actor_user_id=tenant_a.admin.user_id,
        organization_id=org_a,
        invited_email=admin_b_email,
        role_id=staff_role.id,
        scope_type=ScopeType.TENANT,
        school_id=None,
        expires_at=datetime.now(UTC) + timedelta(days=2),
    )
    inv_revoked, revoked_token = sup.run(
        sessions,
        member_service.invite_member_for_user,
        actor_user_id=tenant_a.admin.user_id,
        organization_id=org_a,
        invited_email="revoked.check@alpha.edu.in",
        role_id=staff_role.id,
        scope_type=ScopeType.TENANT,
        school_id=None,
        expires_at=datetime.now(UTC) + timedelta(days=2),
    )
    sup.run(
        sessions,
        authn.revoke_invitation,
        tenant_a.context,
        invitation_id=inv_revoked.id,
    )

    client = _client_for(sessions)
    # Check unknown, revoked, and valid invitations without login.
    assert client.post("/api/v1/invitations/check", json={"token": "unknown-tok"}).status_code == 404
    rev_check = client.post("/api/v1/invitations/check", json={"token": revoked_token})
    assert rev_check.status_code == 409
    assert rev_check.json()["code"] == "INVITATION_REVOKED"

    ok_check = client.post("/api/v1/invitations/check", json={"token": valid_token})
    assert ok_check.status_code == 200
    assert ok_check.json()["valid"] is True
    assert ok_check.json()["organization_id"] == org_a
    assert ok_check.json()["is_super_admin"] is False

    # Mismatched verified email cannot accept (403).
    other = sup.make_person(sessions, tenant_b, "mismatch")
    sup.sql(
        sessions,
        "UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :id",
        id=other.user_id,
    )
    other_tok = _bind_and_issue(sessions, other.user_id, "mismatch-user")
    client.cookies.set("school_erp_session", other_tok)
    assert client.post("/api/v1/invitations/accept", json={"token": valid_token}).status_code == 403

    # Matching verified user accepts -> 200 with redirect_to and updated /auth/me memberships.
    b_tok = _bind_and_issue(sessions, tenant_b.admin.user_id, "accept-user")
    client.cookies.set("school_erp_session", b_tok)
    acc = client.post("/api/v1/invitations/accept", json={"token": valid_token})
    assert acc.status_code == 200
    assert acc.json()["organization_id"] == org_a
    assert acc.json()["redirect_to"] == f"/trusts/{org_a}"

    me = client.get("/api/v1/auth/me").json()
    assert sorted(m["organization_id"] for m in me["memberships"]) == sorted([org_a, tenant_b.organization.id])
    # Re-checking accepted invitation returns 409 INVITATION_ACCEPTED.
    assert client.post("/api/v1/invitations/check", json={"token": valid_token}).status_code == 409
