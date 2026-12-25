"""SCH-014-EXT-001: typed capacity approval thresholds, fallback, ambiguity, and fail-closed checks."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.approvals.models import ApprovalRequest
from app.audit.models import AuditEvent
from tests.org_support import Sessions
from tests.test_residual_003_remediation import SCHOOL_PERMS, Env, iso
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

START = business_today() - timedelta(days=60)
END = business_today() + timedelta(days=300)
YESTERDAY = business_today() - timedelta(days=1)
PERMS = SCHOOL_PERMS + ("approval_policy.manage",)
APPROVE = "academic_capacity.approve"


def _make_rule(env: Env, code: str, *, threshold: dict | None = None, scope: str = "SCHOOL",
               mandatory: bool = False, status: int = 201, activate: bool = True,
               target: str = "CAPACITY_PLAN", action: str = "APPROVE",
               delegation: bool = False, steps: int = 1) -> dict:
    body = {
        "scope_type": scope,
        "school_id": env.s1.id if scope == "SCHOOL" else None,
        "rule_code": code,
        "target_kind": target,
        "action_code": action,
        "create_permission": "academic.manage",
        "approve_permission": APPROVE if target == "CAPACITY_PLAN" else "policy.manage",
        "required_steps": steps,
        "allow_delegation": delegation,
        "threshold_json": threshold,
        "effective_from": iso(YESTERDAY),
        "validity_hours": 24,
        "change_reason": "Threshold test",
    }
    if scope == "TENANT":
        body["is_mandatory"] = mandatory
        r = env.post(f"{env.org_url}/approval-policy-rules", body, status, client=env.admin, headers=env.ha)
    else:
        r = env.post(f"{env.org_url}/approval-policy-rules", body, status)
    row = r.json()
    if status == 201 and activate:
        kw = {"client": env.admin, "headers": env.ha} if scope == "TENANT" else {}
        row = env.post(
            f"{env.org_url}/approval-policy-rules/{row['id']}/activate",
            {"expected_row_version": row["row_version"]},
            200,
            **kw,
        ).json()
    return row


def test_threshold_validation_and_unsupported_flags(sessions: Sessions) -> None:
    env = Env(sessions, "THR1", PERMS)
    # Invalid metric, operator, bool, negative, LT 0, bad BETWEEN, extra key, non-capacity target
    for bad in (
        {"metric": "fee_amount", "operator": "GT", "value": 10},
        {"metric": "planned_capacity", "operator": "EQ", "value": 10},
        {"metric": "planned_capacity", "operator": "GT", "value": True},
        {"metric": "planned_capacity", "operator": "GT", "value": -1},
        {"metric": "planned_capacity", "operator": "LT", "value": 0},
        {"metric": "planned_capacity", "operator": "BETWEEN", "value": 50, "upper_value": 40},
        {"metric": "planned_capacity", "operator": "GT", "value": 50, "upper_value": 80},
        {"metric": "planned_capacity", "operator": "GT", "value": 50, "extra": 1},
    ):
        _make_rule(env, "BAD", threshold=bad, status=422, activate=False)
    _make_rule(
        env, "BAD_TARGET", target="CUSTOM_RECORD",
        threshold={"metric": "planned_capacity", "operator": "GT", "value": 50},
        status=422, activate=False,
    )
    # Multi-step remains refused, with or without delegation.
    _make_rule(env, "NO_MS", steps=2, status=422, activate=False)
    _make_rule(env, "NO_MS_DEL", steps=2, delegation=True, status=422, activate=False)
    # Migration 0046 (RBAC-IMPL-003) supports governed approval delegation on a rule.
    allowed = _make_rule(env, "DEL_OK", delegation=True, threshold=None)
    assert allowed["allow_delegation"] is True and allowed["status"] == "ACTIVE"
    # Delegation does not relax the threshold rules or the pinned approval permission.
    _make_rule(env, "DEL_BAD", delegation=True, status=422, activate=False,
               threshold={"metric": "planned_capacity", "operator": "EQ", "value": 10})
    body = {
        "scope_type": "SCHOOL", "school_id": env.s1.id, "rule_code": "DEL_PIN",
        "target_kind": "CAPACITY_PLAN", "action_code": "APPROVE", "create_permission": "academic.manage",
        "approve_permission": "policy.manage", "allow_delegation": True,
        "effective_from": iso(YESTERDAY), "change_reason": "Pinned",
    }
    env.post(f"{env.org_url}/approval-policy-rules", body, 403)
    body.update(rule_code="DEL_RESERVED", target_kind="CUSTOM_RECORD", approve_permission="school_principal.manage")
    env.post(f"{env.org_url}/approval-policy-rules", body, 403)


def test_delegable_rule_needs_policy_administration(sessions: Sessions) -> None:
    env = Env(sessions, "THR9", tuple(p for p in PERMS if p != "approval_policy.manage"))
    _make_rule(env, "NO_AUTH", delegation=True, status=403, activate=False, threshold=None)


def test_threshold_routing_boundary_fallback_audit_and_preview(sessions: Sessions) -> None:
    env = Env(sessions, "THR2", PERMS)
    cfg = env.config("CFGTHR2", START)
    year = env.year("YTHR2", START, END, cfg["id"])
    cls = cfg["classes"][0]

    fallback = _make_rule(env, "CAP_FALLBACK", threshold=None)
    high = _make_rule(env, "CAP_HIGH", threshold={"metric": "planned_capacity", "operator": "GT", "value": 60})

    # Preview without metric fails closed (409) when a threshold rule exists
    r_missing = env.cm.get(
        f"{env.org_url}/approval-policy-rules/resolve",
        params={"rule_code": "*", "target_kind": "CAPACITY_PLAN", "action_code": "APPROVE", "school_id": env.s1.id},
        headers=env.hm,
    )
    assert r_missing.status_code == 409, r_missing.text

    # Preview at exact boundary 60 -> GT 60 is False -> fallback governs
    r_60 = env.cm.get(
        f"{env.org_url}/approval-policy-rules/resolve",
        params={
            "rule_code": "*", "target_kind": "CAPACITY_PLAN", "action_code": "APPROVE",
            "school_id": env.s1.id, "planned_capacity": 60,
        },
        headers=env.hm,
    )
    assert r_60.status_code == 200, r_60.text
    assert r_60.json()["governing_rule"]["id"] == fallback["id"]
    assert r_60.json()["evaluated_metrics"] == {"planned_capacity": 60}

    # Operational submit with 65 seats -> CAP_HIGH governs and records threshold evidence in audit
    plan = env.post("/capacity-plans", {
        "academic_year_id": year["id"], "config_id": cfg["id"],
        "scope_level": "CLASS", "class_id": cls["id"], "planned_capacity": 65,
    }, 201).json()
    sub = env.post(f"/capacity-plans/{plan['id']}/submit", {"expected_row_version": plan["row_version"]}, 200).json()
    with sessions() as db:
        req = db.get(ApprovalRequest, sub["approval_request_id"])
        assert req is not None and req.policy_rule_id == high["id"]
        ev = db.scalar(select(AuditEvent).where(
            AuditEvent.action_code == "approval_request.created", AuditEvent.subject_id == req.id
        ))
        assert ev is not None
        assert ev.changes_json["matched_threshold_json"] == {"metric": "planned_capacity", "operator": "GT", "value": 60}
        assert ev.changes_json["evaluated_metrics"] == {"planned_capacity": 65}


def test_overlapping_thresholds_and_mandatory_trust_protection(sessions: Sessions) -> None:
    env = Env(sessions, "THR3", PERMS)
    _make_rule(env, "CAP_BAND1", threshold={"metric": "planned_capacity", "operator": "BETWEEN", "value": 40, "upper_value": 80})
    draft_overlap = _make_rule(
        env, "CAP_BAND2",
        threshold={"metric": "planned_capacity", "operator": "GTE", "value": 80},
        activate=False,
    )
    env.post(
        f"{env.org_url}/approval-policy-rules/{draft_overlap['id']}/activate",
        {"expected_row_version": draft_overlap["row_version"]},
        409,
    )
    # Disjoint band activates cleanly
    _make_rule(env, "CAP_BAND_OK", threshold={"metric": "planned_capacity", "operator": "GTE", "value": 81})

    # Mandatory Trust rule still blocks School threshold override
    env2 = Env(sessions, "THR4", PERMS)
    _make_rule(env2, "TRUST_MAND", scope="TENANT", mandatory=True, threshold=None)
    _make_rule(
        env2, "SCHOOL_THR",
        threshold={"metric": "planned_capacity", "operator": "GT", "value": 100},
        status=409, activate=False,
    )
