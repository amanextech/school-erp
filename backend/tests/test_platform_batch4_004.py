"""Focused tests for PLATFORM-BACKEND-004 Batch 4 (PLAT-032, PLAT-034)."""

from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.audit import events as audit_events
from app.authn.delivery_capture import CaptureEmailDeliveryAdapter, CaptureOutbox
from app.platform import admin as platform_admin
from app.platform import emergency as emergency_service
from app.platform import invitations as op_invitations
from app.platform import service as platform_service
from app.platform.models import OWNER, SECURITY, SUPPORT
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_security_foundation_001 import _client_as

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def _csrf(client) -> dict[str, str]:
    token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    return {"X-CSRF-Token": token}


def _add_op(sessions: Sessions, role: str = SUPPORT) -> int:
    op = sup.run(
        sessions.kw["info"]["migrator"],
        platform_admin.add_operator,
        login_email=f"b4-{uuid4().hex[:8]}@platform.test",
        role_code=role,
    )
    sup.verify_operator_email(sessions, op.user_id)
    return op.user_id


def test_plat032_security_events_feed_auth_filters_pagination_and_redaction(
    sessions: Sessions,
) -> None:
    owner = _client_as(sessions, sessions.kw["info"]["platform_owner"])
    owner.app.state.email_delivery_adapter = CaptureEmailDeliveryAdapter(CaptureOutbox())
    sec_client = _client_as(sessions, _add_op(sessions, SECURITY))
    sup_client = _client_as(sessions, _add_op(sessions, SUPPORT))
    tenant = sup.make_tenant(sessions, "SecFeed Trust")
    tenant_client = _client_as(sessions, tenant.admin.user_id)

    # Authorization boundaries: unauthenticated, tenant, non-Owner platform roles refused.
    with TestClient(owner.app) as anon:
        assert anon.get("/api/v1/platform/security-events").status_code == 401
    assert tenant_client.get("/api/v1/platform/security-events").status_code == 403
    assert sup_client.get("/api/v1/platform/security-events").status_code == 403
    assert sec_client.get("/api/v1/platform/security-events").status_code == 403

    # Generate persisted security-relevant events:
    # 1) PlatformSecurityEvent (DENIED refusal via sec_client hitting owner-only endpoint above)
    # 2) PlatformAuditEvent (operator invitation with token secret that must NEVER leak)
    inv_res = owner.post(
        "/api/v1/platform/operator-invitations",
        json={"email": "secret.invitee@platform.test", "roles": [SUPPORT]},
        headers=_csrf(owner),
    )
    assert inv_res.status_code == 201
    # 3) Tenant-only AuditEvent that must NOT appear in the platform security feed.
    with sessions() as s, s.begin():
        audit_events.tenant_event(
            s,
            tenant.context,
            "tenant.internal_only_action",
            tenant.organization,
            organization_id=tenant.organization.id,
            changes={"note": "tenant_private_secret"},
        )

    res = owner.get("/api/v1/platform/security-events", params={"limit": 2, "offset": 0})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["total"] >= 2
    assert body["limit"] == 2
    assert len(body["items"]) == 2
    page2 = owner.get("/api/v1/platform/security-events", params={"limit": 2, "offset": 2}).json()
    ids_p1 = {i["event_id"] for i in body["items"]}
    ids_p2 = {i["event_id"] for i in page2["items"]}
    assert ids_p1.isdisjoint(ids_p2)

    # Ensure tenant-only event never appears and no secret/email leaks.
    all_events = owner.get("/api/v1/platform/security-events", params={"limit": 100}).json()
    raw_text = str(all_events)
    assert "tenant.internal_only_action" not in raw_text
    assert "tenant_private_secret" not in raw_text
    assert "secret.invitee@platform.test" not in raw_text

    # Filters: outcome=DENIED, category, date range, empty result, invalid filters.
    denied = owner.get("/api/v1/platform/security-events", params={"outcome": "DENIED"}).json()
    assert denied["total"] >= 1
    assert all(i["outcome"] == "DENIED" for i in denied["items"])

    empty = owner.get(
        "/api/v1/platform/security-events",
        params={"event_type": "nonexistent.event.code"},
    ).json()
    assert empty["total"] == 0 and empty["items"] == []

    today = date.today()
    assert (
        owner.get(
            "/api/v1/platform/security-events",
            params={"from": str(today), "to": str(today - timedelta(days=1))},
        ).status_code
        == 422
    )
    assert (
        owner.get("/api/v1/platform/security-events", params={"outcome": "MAYBE"}).status_code
        == 422
    )
    assert owner.get("/api/v1/platform/security-events", params={"limit": 101}).status_code == 422


def test_plat034_emergency_suspension_review_and_isolation(sessions: Sessions) -> None:
    sec1_id = _add_op(sessions, SECURITY)
    sec2_id = _add_op(sessions, SECURITY)
    sec1 = _client_as(sessions, sec1_id)
    sec2 = _client_as(sessions, sec2_id)
    owner = _client_as(sessions, sessions.kw["info"]["platform_owner"])
    owner.app.state.email_delivery_adapter = CaptureEmailDeliveryAdapter(CaptureOutbox())
    sup_client = _client_as(sessions, _add_op(sessions, SUPPORT))

    trust_a = sup.make_tenant(sessions, "Emerg Trust A")
    trust_b = sup.make_tenant(sessions, "Emerg Trust B")
    # Add a second member in trust_a so trust_a still has an administrator when member_a is suspended.
    staff_role = sup.make_role(sessions, trust_a, "EMERG_VIEWER", ("organization.view",))
    member_a = sup.make_person(sessions, trust_a, "member-a")
    sup.give(sessions, trust_a.context, member_a, staff_role)
    member_a_client = _client_as(sessions, member_a.user_id)
    other_org_client = _client_as(sessions, trust_b.admin.user_id)

    # Non-SECURITY actors cannot suspend (even OWNER without SECURITY, SUPPORT, or tenant).
    for bad_client in (owner, sup_client, other_org_client):
        assert (
            bad_client.post(
                "/api/v1/platform/emergency-suspensions",
                json={
                    "organization_id": trust_a.organization.id,
                    "user_id": member_a.user_id,
                    "incident_reference": "INC-9001",
                    "reason": "Unauthorized attempt",
                },
                headers=_csrf(bad_client),
            ).status_code
            == 403
        )

    # Validation & missing target checks.
    assert (
        sec1.post(
            "/api/v1/platform/emergency-suspensions",
            json={
                "organization_id": 999999999,
                "user_id": member_a.user_id,
                "incident_reference": "INC-9001",
                "reason": "Missing org",
            },
            headers=_csrf(sec1),
        ).status_code
        == 404
    )
    assert (
        sec1.post(
            "/api/v1/platform/emergency-suspensions",
            json={
                "organization_id": trust_a.organization.id,
                "user_id": member_a.user_id,
                "incident_reference": " ",
                "reason": "Blank incident",
            },
            headers=_csrf(sec1),
        ).status_code
        == 422
    )

    # Authorized emergency suspension by PLATFORM_SECURITY.
    created = sec1.post(
        "/api/v1/platform/emergency-suspensions",
        json={
            "organization_id": trust_a.organization.id,
            "user_id": member_a.user_id,
            "incident_reference": "INC-9001",
            "reason": "Compromised session indicators",
            "confidential": True,
        },
        headers=_csrf(sec1),
    )
    assert created.status_code == 201, created.text
    susp = created.json()
    sid = susp["id"]
    assert susp["status"] == "ACTIVE"
    assert susp["review_state"] == "PENDING"
    assert susp["reviews"] == []

    # Repeat suspension is refused (409 Conflict).
    assert (
        sec1.post(
            "/api/v1/platform/emergency-suspensions",
            json={
                "organization_id": trust_a.organization.id,
                "user_id": member_a.user_id,
                "incident_reference": "INC-9002",
                "reason": "Duplicate",
            },
            headers=_csrf(sec1),
        ).status_code
        == 409
    )

    # Suspended user loses tenant access, while unrelated organization and memberships stay intact.
    assert member_a_client.get(f"/api/v1/organizations/{trust_a.organization.id}").status_code in (401, 403)
    assert other_org_client.get(f"/api/v1/organizations/{trust_b.organization.id}").status_code == 200
    with sessions() as s:
        m_status = s.execute(
            text("SELECT membership_status FROM organization_membership WHERE user_id = :u"),
            {"u": member_a.user_id},
        ).scalar_one()
        assert m_status == "ACTIVE"

    # Status & history retrieval: OWNER and SECURITY allowed; SUPPORT/tenant refused.
    assert owner.get(f"/api/v1/platform/emergency-suspensions/{sid}").status_code == 200
    assert (
        owner.get(
            "/api/v1/platform/emergency-suspensions",
            params={"organization_id": trust_a.organization.id, "status": "ACTIVE"},
        ).json()["total"]
        == 1
    )
    assert sup_client.get("/api/v1/platform/emergency-suspensions").status_code == 403
    assert other_org_client.get(f"/api/v1/platform/emergency-suspensions/{sid}").status_code == 403

    # Separation of duties: sec1 (suspender) cannot review own suspension.
    assert (
        sec1.post(
            f"/api/v1/platform/emergency-suspensions/{sid}/reviews",
            json={"outcome": "CONTINUE", "reason": "Self review must fail"},
            headers=_csrf(sec1),
        ).status_code
        == 403
    )

    # Independent sec2 records CONTINUE (stays ACTIVE, review_state becomes REVIEWED).
    cont = sec2.post(
        f"/api/v1/platform/emergency-suspensions/{sid}/reviews",
        json={"outcome": "CONTINUE", "reason": "Investigation ongoing"},
        headers=_csrf(sec2),
    )
    assert cont.status_code == 201, cont.text
    detail_after_cont = sec2.get(f"/api/v1/platform/emergency-suspensions/{sid}").json()
    assert detail_after_cont["status"] == "ACTIVE"
    assert detail_after_cont["review_state"] == "REVIEWED"
    assert len(detail_after_cont["reviews"]) == 1

    # Independent sec2 records RELEASE -> transitions to RELEASED and restores tenant access.
    rel = sec2.post(
        f"/api/v1/platform/emergency-suspensions/{sid}/reviews",
        json={"outcome": "RELEASE", "reason": "Credentials rotated and verified"},
        headers=_csrf(sec2),
    )
    assert rel.status_code == 201, rel.text
    detail_after_rel = owner.get(f"/api/v1/platform/emergency-suspensions/{sid}").json()
    assert detail_after_rel["status"] == "RELEASED"
    assert detail_after_rel["release_review_id"] == rel.json()["id"]
    assert len(detail_after_rel["reviews"]) == 2
    # AUTH-BATCH-001-R1 (approved change to PLAT-034): release restores eligibility to
    # sign in, never the earlier session.
    assert member_a_client.get(f"/api/v1/organizations/{trust_a.organization.id}").status_code == 401
    member_a_client = _client_as(sessions, member_a.user_id)
    assert member_a_client.get(f"/api/v1/organizations/{trust_a.organization.id}").status_code == 200

    # Review after release is refused (409 Conflict).
    assert (
        sec2.post(
            f"/api/v1/platform/emergency-suspensions/{sid}/reviews",
            json={"outcome": "CONTINUE", "reason": "Too late"},
            headers=_csrf(sec2),
        ).status_code
        == 409
    )

    # Concurrent emergency suspension race on trust_b.admin: exactly 1 saved, 1 Conflict.
    outcomes = sup.race(
        [
            lambda: sup.run(
                sessions,
                emergency_service.suspend,
                sup.PlatformContext(actor_user_id=sec1_id),
                organization_id=trust_b.organization.id,
                user_id=trust_b.admin.user_id,
                incident_reference="INC-RACE-1",
                reason="Concurrent check 1",
            ),
            lambda: sup.run(
                sessions,
                emergency_service.suspend,
                sup.PlatformContext(actor_user_id=sec2_id),
                organization_id=trust_b.organization.id,
                user_id=trust_b.admin.user_id,
                incident_reference="INC-RACE-2",
                reason="Concurrent check 2",
            ),
        ]
    )
    assert outcomes == ["Conflict", "saved"]
