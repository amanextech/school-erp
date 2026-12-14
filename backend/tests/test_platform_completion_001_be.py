"""Focused tests for PLATFORM-COMPLETION-001 Phase 1 (PLAT-030, PLAT-035)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.approvals.models import APPROVED, PENDING, ApprovalRequest
from app.authn.delivery_capture import CaptureEmailDeliveryAdapter, CaptureOutbox
from app.platform import admin as platform_admin
from app.platform.models import OWNER, SECURITY, SUPPORT
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_security_foundation_001 import _client_as

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def _csrf(client) -> dict[str, str]:
    token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    return {"X-CSRF-Token": token}


def _add_op(sessions: Sessions, role: str = SUPPORT, *, verified: bool = True) -> int:
    op = sup.run(
        sessions.kw["info"]["migrator"],
        platform_admin.add_operator,
        login_email=f"c1-{uuid4().hex[:8]}@platform.test",
        role_code=role,
    )
    if verified:
        sup.verify_operator_email(sessions, op.user_id)
    return op.user_id


def test_plat030_operator_recovery_and_sole_admin_recovery_cases(sessions: Sessions) -> None:
    owner = _client_as(sessions, sessions.kw["info"]["platform_owner"])
    sec1_id = _add_op(sessions, SECURITY)
    sec2_id = _add_op(sessions, SECURITY)
    sec3_id = _add_op(sessions, SECURITY)
    sup_id = _add_op(sessions, SUPPORT)
    unverified_id = _add_op(sessions, SUPPORT, verified=False)

    sec1 = _client_as(sessions, sec1_id)
    sec2 = _client_as(sessions, sec2_id)
    sec3 = _client_as(sessions, sec3_id)
    sup_client = _client_as(sessions, sup_id)

    # Authorization boundaries on operator recovery status & reset.
    assert sup_client.get(f"/api/v1/platform/operators/{sup_id}/recovery-status").status_code == 403
    assert sec1.get(f"/api/v1/platform/operators/{sup_id}/recovery-status").status_code == 403

    st = owner.get(f"/api/v1/platform/operators/{sup_id}/recovery-status")
    assert st.status_code == 200, st.text
    st_body = st.json()
    assert st_body["self_service_recovery_eligible"] is True
    assert st_body["active_roles"] == [SUPPORT]
    assert st_body["active_session_count"] >= 1
    assert "@platform.test" not in st.text

    # Unverified operator cannot undergo recovery reset.
    assert (
        owner.post(
            f"/api/v1/platform/operators/{unverified_id}/recovery-reset",
            json={"reason": "Unverified test"},
            headers=_csrf(owner),
        ).status_code
        == 409
    )

    # Authorized recovery reset revokes active sessions and preserves roles.
    rst = owner.post(
        f"/api/v1/platform/operators/{sup_id}/recovery-reset",
        json={"reason": "Operator lost device; reset active sessions"},
        headers=_csrf(owner),
    )
    assert rst.status_code == 200, rst.text
    assert rst.json()["revoked_sessions"] >= 1
    assert sup_client.get("/api/v1/auth/me").status_code == 401
    with sessions() as s:
        role_cnt = s.execute(
            text(
                "SELECT COUNT(*) FROM platform_role_assignment pra"
                " JOIN platform_operator po ON po.id = pra.operator_id"
                " WHERE po.user_id = :u AND pra.status = 'ACTIVE'"
            ),
            {"u": sup_id},
        ).scalar_one()
        assert role_cnt == 1

    # Institutional sole-administrator recovery case workflow.
    trust = sup.make_tenant(sessions, "Recovery Trust")
    susp = sec1.post(
        "/api/v1/platform/emergency-suspensions",
        json={
            "organization_id": trust.organization.id,
            "user_id": trust.admin.user_id,
            "incident_reference": "INC-REC-1",
            "reason": "Sole admin compromised",
        },
        headers=_csrf(sec1),
    )
    assert susp.status_code == 201
    sid = susp.json()["id"]

    # OWNER without SECURITY cannot open recovery case; SECURITY can.
    assert (
        owner.post(
            "/api/v1/platform/recovery-cases",
            json={
                "organization_id": trust.organization.id,
                "suspension_id": sid,
                "case_reference": "RC-100",
                "justification": "Owner attempt",
            },
            headers=_csrf(owner),
        ).status_code
        == 403
    )
    rc = sec2.post(
        "/api/v1/platform/recovery-cases",
        json={
            "organization_id": trust.organization.id,
            "suspension_id": sid,
            "case_reference": "RC-100",
            "justification": "Sole admin locked out",
        },
        headers=_csrf(sec2),
    )
    assert rc.status_code == 201, rc.text
    cid = rc.json()["id"]
    assert rc.json()["status"] == "REQUESTED"
    assert rc.json()["identity_status"] == "NOT_VERIFIED"

    # Read endpoints accessible to OWNER and SECURITY.
    assert owner.get("/api/v1/platform/recovery-cases").json()["total"] == 1
    assert owner.get(f"/api/v1/platform/recovery-cases/{cid}").status_code == 200

    # Separation of duties: sec1 (suspender) and sec2 (requester) cannot decide; sec3 can.
    for bad in (sec1, sec2):
        assert (
            bad.post(
                f"/api/v1/platform/recovery-cases/{cid}/decisions",
                json={"decision": "APPROVED", "reason": "Self decision"},
                headers=_csrf(bad),
            ).status_code
            == 403
        )
    dec = sec3.post(
        f"/api/v1/platform/recovery-cases/{cid}/decisions",
        json={"decision": "APPROVED", "reason": "Verified procedural review"},
        headers=_csrf(sec3),
    )
    assert dec.status_code == 200, dec.text
    assert dec.json()["status"] == "APPROVED"
    # Emergency suspension remains ACTIVE (guard not weakened).
    assert sec3.get(f"/api/v1/platform/emergency-suspensions/{sid}").json()["status"] == "ACTIVE"


def test_plat035_approvals_overview_read_only_and_redacted(sessions: Sessions) -> None:
    owner = _client_as(sessions, sessions.kw["info"]["platform_owner"])
    sec_client = _client_as(sessions, _add_op(sessions, SECURITY))
    trust1 = sup.make_tenant(sessions, "Approval Trust 1")
    trust2 = sup.make_tenant(sessions, "Approval Trust 2")
    tenant_client = _client_as(sessions, trust1.admin.user_id)

    # Seed two synthetic ApprovalRequest rows with sensitive payload/reason that must NEVER leak.
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        now = datetime.now(UTC).replace(tzinfo=None)
        s.add_all(
            [
                ApprovalRequest(
                    organization_id=trust1.organization.id,
                    scope_type="TENANT",
                    school_id=None,
                    request_type="FEE_CONCESSION",
                    target_kind="fee_ledger",
                    target_id=101,
                    requested_action="WAIVE_FEE",
                    payload_json={"student_name": "SENSITIVE_STUDENT_PII", "amount": 50000},
                    reason="SENSITIVE_BUSINESS_REASON",
                    required_permission="role.assign",
                    requested_by_user_id=trust1.admin.user_id,
                    status=PENDING,
                    created_at=now - timedelta(hours=3),
                    correlation_id=str(uuid4()),
                ),
                ApprovalRequest(
                    organization_id=trust2.organization.id,
                    scope_type="TENANT",
                    school_id=None,
                    request_type="ADMISSION_OVERRIDE",
                    target_kind="admission",
                    target_id=202,
                    requested_action="LATE_ADMIT",
                    payload_json={"guardian_phone": "9999999999"},
                    reason="ANOTHER_SENSITIVE_REASON",
                    required_permission="role.assign",
                    requested_by_user_id=trust2.admin.user_id,
                    status=APPROVED,
                    created_at=now - timedelta(hours=1),
                    decided_at=now,
                    decided_by_user_id=trust1.admin.user_id,
                    decision_remarks="SENSITIVE_DECISION_NOTE",
                    correlation_id=str(uuid4()),
                ),
            ]
        )

    with TestClient(owner.app) as anon:
        assert anon.get("/api/v1/platform/approvals").status_code == 401
    assert tenant_client.get("/api/v1/platform/approvals").status_code == 403
    assert sec_client.get("/api/v1/platform/approvals").status_code == 403

    res = owner.get("/api/v1/platform/approvals", params={"limit": 1, "offset": 0})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["total"] == 2
    assert body["status_counts"]["PENDING"] == 1
    assert body["status_counts"]["APPROVED"] == 1
    assert len(body["items"]) == 1

    all_res = owner.get("/api/v1/platform/approvals", params={"limit": 50})
    raw = all_res.text
    for secret_str in (
        "SENSITIVE_STUDENT_PII",
        "SENSITIVE_BUSINESS_REASON",
        "9999999999",
        "ANOTHER_SENSITIVE_REASON",
        "SENSITIVE_DECISION_NOTE",
        "payload_json",
        "requested_by_user_id",
    ):
        assert secret_str not in raw

    # Filters & validation.
    filt = owner.get(
        "/api/v1/platform/approvals",
        params={"organization_id": trust1.organization.id, "status": "PENDING"},
    ).json()
    assert filt["total"] == 1
    assert filt["items"][0]["category"] == "FEE_CONCESSION"
    assert filt["items"][0]["pending_seconds"] >= 10000

    today = date.today()
    assert (
        owner.get(
            "/api/v1/platform/approvals",
            params={"from": str(today), "to": str(today - timedelta(days=1))},
        ).status_code
        == 422
    )
    assert (
        owner.get("/api/v1/platform/approvals", params={"status": "BOGUS"}).status_code == 422
    )
