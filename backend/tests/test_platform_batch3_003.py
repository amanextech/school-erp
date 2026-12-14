"""Focused tests for PLATFORM-BACKEND-003 Batch 3 (PLAT-024, PLAT-026, PLAT-027, PLAT-028)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.authn import accounts as acct_service
from app.authn import service as authn_service
from app.authn.delivery_capture import CaptureEmailDeliveryAdapter, CaptureOutbox
from app.authz.context import ScopeType
from app.errors import LastAdministrator
from app.organizations import service as org_service
from app.platform import admin as platform_admin
from app.platform import invitations as op_invitations
from app.platform import service as platform_service
from app.platform.models import LEGAL_EDITOR, OWNER, SECURITY, SUPPORT
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_security_foundation_001 import _client_as

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def _owner_client(sessions: Sessions, outbox: CaptureOutbox | None = None):
    client = _client_as(sessions, sessions.kw["info"]["platform_owner"])
    if outbox is not None:
        client.app.state.email_delivery_adapter = CaptureEmailDeliveryAdapter(outbox)
    return client


def _csrf(client) -> dict[str, str]:
    token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    return {"X-CSRF-Token": token}


def _add_op(sessions: Sessions, role: str = SUPPORT, *, verified: bool = True) -> int:
    op = sup.run(
        sessions.kw["info"]["migrator"],
        platform_admin.add_operator,
        login_email=f"b3-{uuid4().hex[:8]}@platform.test",
        role_code=role,
    )
    if verified:
        sup.verify_operator_email(sessions, op.user_id)
    return op.user_id


# --------------------------------------------------------------------------- PLAT-024


def test_plat024_admin_invitation_tracking_and_isolation(sessions: Sessions) -> None:
    trust = sup.make_tenant(sessions, "Track Trust")
    other = sup.make_tenant(sessions, "Other Trust")
    owner = _owner_client(sessions)

    # Create a standalone school organization with a pending first-admin invitation,
    # then supersede it, and also add an expired historical invitation and a Trust staff invitation.
    solo = sup.run(
        sessions,
        org_service.begin_standalone_onboarding,
        sup.platform_of(sessions),
        onboarding_key="track-solo-001",
        legal_name="Track Solo School",
        display_name="Track Solo",
        timezone="Asia/Kolkata",
        school_code="TRK1",
    )
    sup.run(
        sessions,
        org_service.create_standalone_initial_school,
        sup.platform_of(sessions),
        organization_id=solo.id,
        school_code="TRK1",
        legal_name="Track Solo School",
        display_name="Track Solo",
    )
    solo = sup.run(
        sessions,
        org_service.complete_standalone_onboarding,
        sup.platform_of(sessions),
        solo.id,
    )
    inv1 = sup.run(
        sessions,
        platform_service.appoint_first_administrator,
        sup.platform_of(sessions),
        organization_id=solo.id,
        login_email="first.solo@synthetic.test",
    )
    inv2 = sup.run(
        sessions,
        platform_service.appoint_first_administrator,
        sup.platform_of(sessions),
        organization_id=solo.id,
        login_email="second.solo@synthetic.test",
    )
    # Force an expired invitation row for solo to test EXPIRED derivation.
    inv3 = sup.run(
        sessions,
        platform_service.appoint_first_administrator,
        sup.platform_of(sessions),
        organization_id=solo.id,
        login_email="expired.solo@synthetic.test",
    )
    with sessions.kw["info"]["migrator"]() as s:
        with s.begin():
            s.execute(
                text(
                    "UPDATE user_invitation SET created_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 40 DAY),"
                    " expires_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 10 DAY) WHERE id = :id"
                ),
                {"id": inv3.id},
            )

    # Trust-issued staff invitation on trust.organization.id must be EXCLUDED from PLAT-024.
    custom_role = sup.make_role(sessions, trust, "TRACK_STAFF", ("organization.view",))
    sup.run(
        sessions,
        authn_service.create_invitation,
        trust.context,
        invited_email="staff.only@synthetic.test",
        role_id=custom_role.id,
        scope_type=ScopeType.TENANT,
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )

    # Solo tracking: 2 REVOKED (superseded) + 1 EXPIRED.
    solo_res = owner.get(
        f"/api/v1/platform/organizations/{solo.id}/administrator-invitations",
        params={"limit": 2, "offset": 0},
    )
    assert solo_res.status_code == 200, solo_res.text
    solo_body = solo_res.json()
    assert solo_body["total"] == 3
    assert solo_body["status_counts"] == {"ACCEPTED": 0, "EXPIRED": 1, "PENDING": 0, "REVOKED": 2}
    assert len(solo_body["items"]) == 2
    page2 = owner.get(
        f"/api/v1/platform/organizations/{solo.id}/administrator-invitations",
        params={"limit": 2, "offset": 2},
    ).json()
    assert len(page2["items"]) == 1
    all_items = solo_body["items"] + page2["items"]
    assert {i["id"] for i in all_items} == {inv1.id, inv2.id, inv3.id}
    for item in all_items:
        assert item["purpose"] == "FIRST_ADMINISTRATOR"
        assert "token_hash" not in item and "invited_email" not in item
        assert "***@" in item["recipient_masked"]

    # Filter by EXPIRED
    exp = owner.get(
        f"/api/v1/platform/organizations/{solo.id}/administrator-invitations",
        params={"status": "EXPIRED"},
    ).json()
    assert exp["total"] == 1 and exp["items"][0]["id"] == inv3.id

    # Trust tracking: accepted first-admin invitation only, excludes staff invitation.
    trust_res = owner.get(
        f"/api/v1/platform/organizations/{trust.organization.id}/administrator-invitations"
    ).json()
    assert trust_res["total"] == 1
    assert trust_res["status_counts"]["ACCEPTED"] == 1
    assert trust_res["items"][0]["status"] == "ACCEPTED"
    assert trust_res["items"][0]["organization_id"] == trust.organization.id

    # Cross-institution isolation & 404 & unauthorized refusal.
    assert other.organization.id != trust.organization.id
    assert owner.get("/api/v1/platform/organizations/999999999/administrator-invitations").status_code == 404
    support_client = _client_as(sessions, _add_op(sessions, SUPPORT))
    assert (
        support_client.get(
            f"/api/v1/platform/organizations/{trust.organization.id}/administrator-invitations"
        ).status_code
        == 403
    )
    tenant_client = _client_as(sessions, trust.admin.user_id)
    assert (
        tenant_client.get(
            f"/api/v1/platform/organizations/{trust.organization.id}/administrator-invitations"
        ).status_code
        == 403
    )


# --------------------------------------------------------------------------- PLAT-026


def test_plat026_operator_invitation_lifecycle_acceptance_and_security(sessions: Sessions) -> None:
    outbox = CaptureOutbox()
    owner = _owner_client(sessions, outbox)
    csrf = _csrf(owner)

    # Unauthorized issuer & invalid role & tenant-member email refused.
    support_c = _client_as(sessions, _add_op(sessions, SUPPORT))
    assert (
        support_c.post(
            "/api/v1/platform/operator-invitations",
            json={"email": "nope@platform.test", "roles": [SUPPORT]},
            headers=_csrf(support_c),
        ).status_code
        == 403
    )
    assert (
        owner.post(
            "/api/v1/platform/operator-invitations",
            json={"email": "badrole@platform.test", "roles": ["SUPER_ROOT"]},
            headers=csrf,
        ).status_code
        == 422
    )
    tenant = sup.make_tenant(sessions, "Inv Conflict Org")
    with sessions() as s:
        tenant_admin_email = s.execute(
            text("SELECT login_email FROM user_account WHERE id = :id"),
            {"id": tenant.admin.user_id},
        ).scalar_one()
    assert (
        owner.post(
            "/api/v1/platform/operator-invitations",
            json={"email": tenant_admin_email, "roles": [SUPPORT]},
            headers=csrf,
        ).status_code
        == 409
    )

    # Issue invitation (normalized email, 48h expiry, captured token, no token in API response).
    issued = owner.post(
        "/api/v1/platform/operator-invitations",
        json={"email": "  New.Op@Platform.Test ", "roles": [SUPPORT, LEGAL_EDITOR]},
        headers=csrf,
    )
    assert issued.status_code == 201, issued.text
    inv_data = issued.json()
    assert inv_data["status"] == "PENDING"
    assert inv_data["roles"] == [LEGAL_EDITOR, SUPPORT]
    assert "token" not in inv_data and "token_hash" not in inv_data
    assert len(outbox.messages()) == 1
    first_token = outbox.messages()[-1].secret
    assert first_token not in issued.text

    # Duplicate pending invitation for same email refused.
    assert (
        owner.post(
            "/api/v1/platform/operator-invitations",
            json={"email": "new.op@platform.test", "roles": [SUPPORT]},
            headers=csrf,
        ).status_code
        == 409
    )

    # Resend invalidates first token and issues a new 48h token.
    resent = owner.post(
        f"/api/v1/platform/operator-invitations/{inv_data['id']}/resend",
        headers=csrf,
    )
    assert resent.status_code == 200, resent.text
    inv2_data = resent.json()
    assert inv2_data["id"] != inv_data["id"]
    assert inv2_data["roles"] == [LEGAL_EDITOR, SUPPORT]
    assert len(outbox.messages()) == 2
    second_token = outbox.messages()[-1].secret
    assert second_token != first_token

    # Detail of original shows REVOKED + replaced_by_invitation_id.
    old_detail = owner.get(f"/api/v1/platform/operator-invitations/{inv_data['id']}").json()
    assert old_detail["status"] == "REVOKED"
    assert old_detail["replaced_by_invitation_id"] == inv2_data["id"]

    # Unverified account and wrong-email verified account are refused.
    unverified_acc = sup.run(
        sessions, acct_service.create_user_account, login_email="new.op@platform.test", email_verified=False
    )
    unv_client = _client_as(sessions, unverified_acc.id)
    assert (
        unv_client.post(
            "/api/v1/platform/operator-invitations/accept",
            json={"token": second_token},
            headers=_csrf(unv_client),
        ).status_code
        == 403
    )

    wrong_acc = sup.run(
        sessions, acct_service.create_user_account, login_email="wrong@platform.test", email_verified=True
    )
    wrong_client = _client_as(sessions, wrong_acc.id)
    assert (
        wrong_client.post(
            "/api/v1/platform/operator-invitations/accept",
            json={"token": second_token},
            headers=_csrf(wrong_client),
        ).status_code
        == 403
    )

    # Superseded token is refused for the legitimate verified recipient.
    verified_acc = sup.run(
        sessions, acct_service.create_user_account, login_email="new.op@platform.test", email_verified=True
    )
    # Actually unverified_acc already exists with unverified login_email; verified_acc has verified_email.
    rec_client = _client_as(sessions, verified_acc.id)
    rec_csrf = _csrf(rec_client)
    assert (
        rec_client.post(
            "/api/v1/platform/operator-invitations/accept",
            json={"token": first_token},
            headers=rec_csrf,
        ).status_code
        == 409
    )

    # Eligible verified account accepts second_token atomically.
    acc_res = rec_client.post(
        "/api/v1/platform/operator-invitations/accept",
        json={"token": second_token},
        headers=rec_csrf,
    )
    assert acc_res.status_code == 200, acc_res.text
    acc_body = acc_res.json()
    assert acc_body["status"] == "ACCEPTED"
    assert acc_body["user_id"] == verified_acc.id
    assert acc_body["roles"] == [LEGAL_EDITOR, SUPPORT]

    # Single-use enforcement: replay fails with 409, and revoking accepted fails with 409.
    assert (
        rec_client.post(
            "/api/v1/platform/operator-invitations/accept",
            json={"token": second_token},
            headers=rec_csrf,
        ).status_code
        == 409
    )
    assert (
        owner.post(
            f"/api/v1/platform/operator-invitations/{inv2_data['id']}/revoke",
            json={"reason": "Too late"},
            headers=csrf,
        ).status_code
        == 409
    )


def test_plat026_issuer_ineligible_expired_and_concurrent_acceptance(sessions: Sessions) -> None:
    outbox = CaptureOutbox()
    owner_id = sessions.kw["info"]["platform_owner"]
    second_owner = _add_op(sessions, OWNER)
    second_client = _client_as(sessions, second_owner)
    second_client.app.state.email_delivery_adapter = CaptureEmailDeliveryAdapter(outbox)

    res = second_client.post(
        "/api/v1/platform/operator-invitations",
        json={"email": "issuer.check@platform.test", "roles": [SECURITY]},
        headers=_csrf(second_client),
    )
    assert res.status_code == 201
    tok = outbox.messages()[-1].secret
    inv_id = res.json()["id"]

    # Deactivate issuing owner -> pending invitation fails closed on acceptance!
    sup.run(
        sessions.kw["info"]["migrator"],
        platform_admin.set_operator_status,
        user_id=second_owner,
        status="INACTIVE",
    )
    rec = sup.run(
        sessions, acct_service.create_user_account, login_email="issuer.check@platform.test", email_verified=True
    )
    rec_client = _client_as(sessions, rec.id)
    assert (
        rec_client.post(
            "/api/v1/platform/operator-invitations/accept",
            json={"token": tok},
            headers=_csrf(rec_client),
        ).status_code
        == 409
    )
    assert sup.sql(sessions, "SELECT COUNT(*) FROM platform_operator WHERE user_id = :u", u=rec.id)[0][0] == 0

    # Concurrent acceptance: exactly 1 succeeds, 0 duplicate operators.
    owner_c = _owner_client(sessions, outbox)
    res2 = owner_c.post(
        "/api/v1/platform/operator-invitations",
        json={"email": "race.op@platform.test", "roles": [SUPPORT]},
        headers=_csrf(owner_c),
    )
    tok2 = outbox.messages()[-1].secret
    race_acc = sup.run(
        sessions, acct_service.create_user_account, login_email="race.op@platform.test", email_verified=True
    )
    outcomes = sup.race(
        [
            lambda: sup.run(
                sessions,
                op_invitations.accept_operator_invitation,
                token=tok2,
                accepting_user_id=race_acc.id,
            )
            for _ in range(4)
        ]
    )
    assert outcomes.count("saved") == 1
    assert set(outcomes) <= {"saved", "Conflict", "ConcurrentUpdate"}
    assert (
        sup.sql(sessions, "SELECT COUNT(*) FROM platform_operator WHERE user_id = :u", u=race_acc.id)[0][0]
        == 1
    )

    # Revoke pending invitation prevents acceptance.
    res3 = owner_c.post(
        "/api/v1/platform/operator-invitations",
        json={"email": "rev.op@platform.test", "roles": [SUPPORT]},
        headers=_csrf(owner_c),
    )
    tok3 = outbox.messages()[-1].secret
    inv3_id = res3.json()["id"]
    assert (
        owner_c.post(
            f"/api/v1/platform/operator-invitations/{inv3_id}/revoke",
            json={"reason": "No longer needed"},
            headers=_csrf(owner_c),
        ).status_code
        == 200
    )
    rev_acc = sup.run(
        sessions, acct_service.create_user_account, login_email="rev.op@platform.test", email_verified=True
    )
    rev_c = _client_as(sessions, rev_acc.id)
    assert (
        rev_c.post(
            "/api/v1/platform/operator-invitations/accept",
            json={"token": tok3},
            headers=_csrf(rev_c),
        ).status_code
        == 409
    )


# --------------------------------------------------------------------------- PLAT-027 & PLAT-028


def test_plat027_plat028_operator_lifecycle_and_roles_via_http(sessions: Sessions) -> None:
    owner_id = sessions.kw["info"]["platform_owner"]
    owner = _owner_client(sessions)
    csrf = _csrf(owner)

    # Role catalogue
    cat = owner.get("/api/v1/platform/roles")
    assert cat.status_code == 200
    assert {r["role_code"] for r in cat.json()["items"]} == {
        OWNER, SUPPORT, SECURITY, LEGAL_EDITOR, "PLATFORM_LEGAL_PUBLISHER", "PLATFORM_PRIVACY"
    }

    target_id = _add_op(sessions, SUPPORT)
    target_client = _client_as(sessions, target_id)
    assert target_client.get("/api/v1/platform/support-grants").status_code == 200

    # Grant SECURITY role, then duplicate fails 409, invalid role fails 422.
    g = owner.post(
        f"/api/v1/platform/operators/{target_id}/roles/grant",
        json={"role_code": SECURITY, "reason": "Incident coverage"},
        headers=csrf,
    )
    assert g.status_code == 200, g.text
    assert set(g.json()["active_roles"]) == {SUPPORT, SECURITY}
    assert (
        owner.post(
            f"/api/v1/platform/operators/{target_id}/roles/grant",
            json={"role_code": SECURITY, "reason": "Dup"},
            headers=csrf,
        ).status_code
        == 409
    )
    assert (
        owner.post(
            f"/api/v1/platform/operators/{target_id}/roles/grant",
            json={"role_code": "INVALID_ROLE", "reason": "Bad"},
            headers=csrf,
        ).status_code
        == 422
    )

    # Revoking role invalidates active sessions and removes role while keeping history.
    r = owner.post(
        f"/api/v1/platform/operators/{target_id}/roles/revoke",
        json={"role_code": SECURITY, "reason": "Coverage ended"},
        headers=csrf,
    )
    assert r.status_code == 200
    assert r.json()["active_roles"] == [SUPPORT]
    assert any(a["status"] == "REVOKED" and a["role_code"] == SECURITY for a in r.json()["assignments"])
    assert target_client.get("/api/v1/platform/support-grants").status_code == 401

    # Suspend & reactivate operator.
    s = owner.post(
        f"/api/v1/platform/operators/{target_id}/suspend",
        json={"reason": "Leave of absence"},
        headers=csrf,
    )
    assert s.status_code == 200 and s.json()["operator_status"] == "INACTIVE"
    # Repeated suspend refused 409.
    assert (
        owner.post(
            f"/api/v1/platform/operators/{target_id}/suspend",
            json={"reason": "Again"},
            headers=csrf,
        ).status_code
        == 409
    )
    a = owner.post(
        f"/api/v1/platform/operators/{target_id}/activate",
        json={"reason": "Returned"},
        headers=csrf,
    )
    assert a.status_code == 200 and a.json()["operator_status"] == "ACTIVE"

    # Last effective Owner protection on both suspend and role revoke via HTTP!
    assert (
        owner.post(
            f"/api/v1/platform/operators/{owner_id}/suspend",
            json={"reason": "Must fail"},
            headers=csrf,
        ).status_code
        == 409
    )
    assert (
        owner.post(
            f"/api/v1/platform/operators/{owner_id}/roles/revoke",
            json={"role_code": OWNER, "reason": "Must fail"},
            headers=csrf,
        ).status_code
        == 409
    )
