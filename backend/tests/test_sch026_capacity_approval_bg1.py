"""SCH-026 / BG-1: capacity plan approval is governed by the shared rule resolver and is traceable.

A mandatory Trust rule must govern a capacity submission whatever a School's rule is called, every
policy-governed request records its governing rule, creation is audited, and the request carries
what an approver needs. Existing separation-of-duty and stale-version checks stay intact.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.approvals.models import ApprovalRequest
from app.audit.models import AuditEvent
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import _actor
from tests.test_residual_003_remediation import SCHOOL_PERMS, Env, iso
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

START = business_today() - timedelta(days=60)
END = business_today() + timedelta(days=300)
YESTERDAY = business_today() - timedelta(days=1)
PERMS = SCHOOL_PERMS + ("approval_policy.manage",)
APPROVE = "academic_capacity.approve"


class Cap:
    def __init__(self, sessions: Sessions, label: str) -> None:
        self.sessions = sessions
        self.env = Env(sessions, label, PERMS)
        env = self.env
        self.rules = f"{env.org_url}/approval-policy-rules"
        # Approvers hold the protected permission; neither is the requester.
        _, self.ca, self.ha = _actor(sessions, env.tenant, f"{label}_apr".lower(), ("academic.view", APPROVE, "school.view"), env.s1)
        _, self.cb, self.hb = _actor(sessions, env.tenant, f"{label}_apr2".lower(), ("academic.view", APPROVE, "school.view"), env.s1)
        _, self.co, self.ho = _actor(sessions, env.tenant, f"{label}_oth".lower(), PERMS + (APPROVE,), env.s2)
        self.cfg = env.config(f"CFG{label}", START)
        self.year = env.year(f"Y{label}", START, END, self.cfg["id"])
        self.cls = self.cfg["classes"][0]

    def rule(self, scope: str, code: str, *, mandatory: bool = False, status: int = 201, activate: bool = True,
             approve: str = APPROVE) -> dict:
        env = self.env
        body = {
            "scope_type": scope, "school_id": env.s1.id if scope == "SCHOOL" else None, "rule_code": code,
            "target_kind": "CAPACITY_PLAN", "action_code": "APPROVE", "create_permission": "academic.manage",
            "approve_permission": approve, "effective_from": iso(YESTERDAY), "validity_hours": 24,
            "change_reason": "BG-1 test",
        }
        if scope == "TENANT":
            body["is_mandatory"] = mandatory
            r = env.post(self.rules, body, status, client=env.admin, headers=env.ha)
        else:
            r = env.post(self.rules, body, status)
        row = r.json()
        if status == 201 and activate:
            row = env.post(f"{self.rules}/{row['id']}/activate", {"expected_row_version": row["row_version"]}, 200,
                           **({"client": env.admin, "headers": env.ha} if scope == "TENANT" else {})).json()
        return row

    def plan(self, seats: int = 40, *, scope: str = "CLASS") -> dict:
        body = {"academic_year_id": self.year["id"], "config_id": self.cfg["id"], "scope_level": scope,
                "planned_capacity": seats}
        if scope == "CLASS":
            body["class_id"] = self.cls["id"]
        return self.env.post("/capacity-plans", body, 201).json()

    def submit(self, plan: dict, status: int = 200) -> dict:
        r = self.env.post(f"/capacity-plans/{plan['id']}/submit", {"expected_row_version": plan["row_version"]}, status)
        return r.json()

    def request(self, request_id: int) -> ApprovalRequest:
        with self.sessions() as db:
            row = db.get(ApprovalRequest, request_id)
            db.expunge(row)
            return row

    def audit(self, request_id: int) -> list[dict]:
        with self.sessions() as db:
            return [e.changes_json for e in db.scalars(select(AuditEvent).where(
                AuditEvent.action_code == "approval_request.created", AuditEvent.subject_id == request_id))]

    def decide(self, request_id: int, verb: str = "approve", *, client=None, headers=None, status: int = 200):
        r = (client or self.ca).post(f"{self.env.org_url}/approvals/{request_id}/{verb}", headers=headers or self.ha,
                                     json={"remarks": "Reviewed"})
        assert r.status_code == status, r.text
        return r

    def finalize(self, plan: dict, status: int = 200, *, client=None, headers=None):
        r = (client or self.ca).post(f"{self.env.base}/capacity-plans/{plan['id']}/approve", headers=headers or self.ha,
                                     json={"expected_row_version": plan["row_version"]})
        assert r.status_code == status, r.text
        return r.json()


def test_mandatory_trust_rule_governs_despite_a_differently_coded_school_rule(sessions: Sessions) -> None:
    c = Cap(sessions, "BG1A")
    # The School's rule is written first; a mandatory Trust rule is activated afterwards.
    school = c.rule("SCHOOL", "CAP_SCHOOL_LOCAL")
    mandatory = c.rule("TENANT", "CAP_TRUST_MANDATORY", mandatory=True)
    request = c.submit(c.plan())
    assert request["status"] == "PENDING_APPROVAL"
    row = c.request(request["approval_request_id"])
    assert row.policy_rule_id == mandatory["id"] and row.request_type == "CAP_TRUST_MANDATORY"
    audit = c.audit(row.id)
    assert audit and audit[0]["policy_rule_tier"] == "MANDATORY_TRUST"
    assert audit[0]["policy_rule_id"] == mandatory["id"] and school["id"] in audit[0]["displaced_rule_ids"]


def test_a_school_cannot_write_a_differently_coded_rule_over_a_mandatory_trust_rule(sessions: Sessions) -> None:
    c = Cap(sessions, "BG1B")
    c.rule("TENANT", "CAP_TRUST_MANDATORY", mandatory=True)
    c.rule("SCHOOL", "CAP_SCHOOL_LOCAL", status=409, activate=False)


def test_a_school_rule_alone_still_governs_and_a_school_may_override_an_ordinary_trust_rule(sessions: Sessions) -> None:
    c = Cap(sessions, "BG1C")
    school = c.rule("SCHOOL", "CAP_SCHOOL_LOCAL")
    sub = c.submit(c.plan())
    assert c.request(sub["approval_request_id"]).policy_rule_id == school["id"]
    d = Cap(sessions, "BG1D")
    d.rule("TENANT", "CAP_TRUST_PLAIN", mandatory=False)
    local = d.rule("SCHOOL", "CAP_SCHOOL_OVERRIDE")
    sub = d.submit(d.plan())
    assert d.request(sub["approval_request_id"]).policy_rule_id == local["id"]


def test_two_equally_strong_rules_are_refused_not_ranked(sessions: Sessions) -> None:
    c = Cap(sessions, "BG1E")
    c.rule("SCHOOL", "CAP_ONE")
    c.rule("SCHOOL", "CAP_TWO")
    plan = c.plan()
    assert c.submit(plan, 409) is not None
    with sessions() as db:
        assert db.scalar(select(ApprovalRequest.id).where(ApprovalRequest.target_kind == "CAPACITY_PLAN")) is None


def test_request_carries_what_an_approver_needs(sessions: Sessions) -> None:
    c = Cap(sessions, "BG1F")
    c.rule("SCHOOL", "CAP_SCHOOL_LOCAL")
    sub = c.submit(c.plan(55))
    payload = c.request(sub["approval_request_id"]).payload_json
    assert payload["planned_capacity"] == 55 and payload["revision_number"] == 1
    assert payload["school_name"] and payload["academic_year_name"] and payload["configuration_name"]
    assert payload["class_name"] == c.cls["name"] and payload["previous_approved_capacity"] is None
    fetched = c.env.cm.get(f"{c.env.org_url}/approvals/{sub['approval_request_id']}", headers=c.env.hm)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["request"]["payload_json"]["class_name"] == c.cls["name"]


def test_approval_rejection_separation_and_isolation(sessions: Sessions) -> None:
    c = Cap(sessions, "BG1G")
    c.rule("SCHOOL", "CAP_SCHOOL_LOCAL")
    plan = c.plan(40)
    sub = c.submit(plan)
    rid = sub["approval_request_id"]
    # The requester cannot decide or finalize, and another School's approver cannot see it.
    selfdecide = c.env.cm.post(f"{c.env.org_url}/approvals/{rid}/approve", headers=c.env.hm, json={"remarks": "self"})
    assert selfdecide.status_code in (403, 404, 409), selfdecide.text
    own = c.env.cm.get(f"{c.env.org_url}/approvals/{rid}", headers=c.env.hm).json()
    assert own["request"]["status"] == "PENDING"
    c.finalize(sub, 409)  # not approved yet
    c.decide(rid, client=c.co, headers=c.ho, status=404)
    assert c.co.post(f"{c.env.base}/capacity-plans/{sub['id']}/approve", headers=c.ho,
                     json={"expected_row_version": sub["row_version"]}).status_code in (403, 404)
    # Direct finalization needs the decided request; self-finalization by the requester is refused.
    c.decide(rid)
    own_final = c.env.cm.post(f"{c.env.base}/capacity-plans/{sub['id']}/approve", headers=c.env.hm,
                              json={"expected_row_version": sub["row_version"]})
    assert own_final.status_code == 403, own_final.text
    # A stale version is refused; the current one finalizes.
    c.finalize({**sub, "row_version": sub["row_version"] - 1}, 409)
    done = c.finalize(sub)
    assert done["status"] == "APPROVED" and done["approved_capacity"] == 40
    # A revision is a draft; the approved figure is unchanged, then a rejection keeps history.
    rev = c.env.post(f"/capacity-plans/{done['id']}/revise",
                     {"expected_row_version": done["row_version"], "planned_capacity": 60}).json()
    assert rev["status"] == "DRAFT"
    resolved = c.env.get("/capacity-resolution", academic_year_id=c.year["id"], class_id=c.cls["id"])
    assert resolved["resolved_capacity"] == 40
    sub2 = c.submit(rev)
    rejected = c.ca.post(f"{c.env.base}/capacity-plans/{rev['id']}/reject", headers=c.ha,
                         json={"expected_row_version": sub2["row_version"], "remarks": "Over budget"})
    assert rejected.status_code == 200 and rejected.json()["status"] == "REJECTED"
    assert c.request(sub2["approval_request_id"]).status in ("REJECTED", "PENDING")
    again = c.env.get("/capacity-resolution", academic_year_id=c.year["id"], class_id=c.cls["id"])
    assert again["resolved_capacity"] == 40
    # Another School's approver cannot reject this School's plan.
    assert c.co.post(f"{c.env.base}/capacity-plans/{rev['id']}/reject", headers=c.ho,
                     json={"expected_row_version": 1}).status_code in (403, 404)


def test_competing_decisions_on_one_plan_leave_exactly_one_outcome(sessions: Sessions) -> None:
    import threading
    from concurrent.futures import ThreadPoolExecutor

    c = Cap(sessions, "BG1H")
    sub = c.submit(c.plan(30))  # no rule is active: the approver decides directly
    barrier = threading.Barrier(2)
    base = f"{c.env.base}/capacity-plans/{sub['id']}"

    def approve():
        barrier.wait(5)
        return c.ca.post(f"{base}/approve", headers=c.ha, json={"expected_row_version": sub["row_version"]})

    def reject():
        barrier.wait(5)
        return c.cb.post(f"{base}/reject", headers=c.hb, json={"expected_row_version": sub["row_version"], "remarks": "No"})

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.submit(approve), pool.submit(reject)
        codes = sorted([first.result().status_code, second.result().status_code])
    assert codes == [200, 409], codes
    final = c.env.get("/capacity-plans", academic_year_id=c.year["id"], include_history="true")["items"][0]
    assert final["status"] in ("APPROVED", "REJECTED")
    assert (final["approved_capacity"] == 30) == (final["status"] == "APPROVED")
