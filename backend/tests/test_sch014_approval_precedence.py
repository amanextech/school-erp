"""SCH-014 (decision 004-D-04): mandatory Trust approval rules take precedence over School rules.

Covers designation, deterministic resolution across scopes and dates, refusal of School overrides of
a mandatory rule, preservation of earlier rules and requests, evidence on requests, and isolation.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.approvals.models import ApprovalPolicyRule, ApprovalRequest
from app.audit.models import AuditEvent
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import _actor
from tests.test_residual_003_remediation import SCHOOL_PERMS, Env, iso
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

YESTERDAY = business_today() - timedelta(days=1)
SOON = business_today() + timedelta(days=5)
KIND, ACTION = "ACADEMIC_YEAR", "EXTEND_DATES"
PERMS = SCHOOL_PERMS + ("approval_policy.manage", "school.administer")
STRONG, WEAK = "school.administer", "school_regulatory.verify"


class Rules:
    def __init__(self, sessions: Sessions, label: str) -> None:
        self.sessions = sessions
        self.env = Env(sessions, label, PERMS)
        self.url = f"{self.env.org_url}/approval-policy-rules"
        # An approver at School 1 who can finalise either rule's approve permission.
        self.approver, self.ca, self.ha = _actor(sessions, self.env.tenant, f"{label}_apr".lower(), (STRONG, WEAK, "school.view"), self.env.s1)
        # A manager of School 2 only.
        self.other, self.co, self.ho = _actor(sessions, self.env.tenant, f"{label}_oth".lower(), PERMS, self.env.s2)

    # Trust level (organization workspace) ---------------------------------------------------
    def trust(self, code: str, approve: str = STRONG, *, mandatory: bool = False, start: date = YESTERDAY,
              end: date | None = None, status: int = 201, activate: bool = True) -> dict:
        body = self._body("TENANT", None, code, approve, start, end) | {"is_mandatory": mandatory}
        r = self.env.post(self.url, body, status, client=self.env.admin, headers=self.env.ha)
        row = r.json()
        if status == 201 and activate:
            row = self.act(row, client=self.env.admin, headers=self.env.ha)
        return row

    # School level (School 1 workspace) --------------------------------------------------------
    def school(self, code: str, approve: str = WEAK, *, start: date = YESTERDAY, end: date | None = None,
               status: int = 201, activate: bool = True) -> dict:
        body = self._body("SCHOOL", self.env.s1.id, code, approve, start, end)
        r = self.env.post(self.url, body, status)
        row = r.json()
        if status == 201 and activate:
            row = self.act(row)
        return row

    def _body(self, scope, school_id, code, approve, start, end) -> dict:
        return {
            "scope_type": scope, "school_id": school_id, "rule_code": code, "target_kind": KIND,
            "action_code": ACTION, "create_permission": "academic_calendar.manage",
            "approve_permission": approve, "effective_from": iso(start),
            "effective_to": iso(end) if end else None, "change_reason": "Rule under test",
        }

    def act(self, row: dict, *, client=None, headers=None, status: int = 200) -> dict:
        r = self.env.post(f"{self.url}/{row['id']}/activate", {"expected_row_version": row["row_version"]},
                          status, client=client, headers=headers)
        return r.json()

    def retire(self, row: dict, *, client=None, headers=None, status: int = 200) -> dict:
        r = self.env.post(f"{self.url}/{row['id']}/retire",
                          {"expected_row_version": row["row_version"], "change_reason": "No longer needed"},
                          status, client=client, headers=headers)
        return r.json()

    def request(self, code: str, status: int = 201) -> dict:
        r = self.env.post(
            f"{self.env.org_url}/approvals",
            {"request_type": code, "target_kind": KIND, "requested_action": ACTION, "reason": "Under test",
             "scope_type": "SCHOOL", "school_id": self.env.s1.id}, status)
        return r.json()

    def explain(self, code: str, as_of: date | None = None, *, school: int | None = None, client=None, headers=None,
                status: int = 200) -> dict:
        params = {"rule_code": code, "target_kind": KIND, "action_code": ACTION}
        if as_of:
            params["as_of"] = iso(as_of)
        if school:
            params["school_id"] = school
        r = (client or self.env.cm).get(f"{self.url}/resolve", headers=headers or self.env.hm, params=params)
        assert r.status_code == status, r.text
        return r.json()

    def status_of(self, rule_id: int) -> str:
        with self.sessions() as db:
            return db.get(ApprovalPolicyRule, rule_id).status

    def request_row(self, request_id: int) -> ApprovalRequest:
        with self.sessions() as db:
            row = db.get(ApprovalRequest, request_id)
            db.expunge(row)
            return row

    def audit(self, action: str, subject_id: int) -> list[dict]:
        with self.sessions() as db:
            return [
                e.changes_json
                for e in db.scalars(
                    select(AuditEvent).where(AuditEvent.action_code == action, AuditEvent.subject_id == subject_id)
                )
            ]


def test_mandatory_trust_rule_governs_and_a_school_cannot_override_it(sessions: Sessions) -> None:
    r = Rules(sessions, "P1")
    mandatory = r.trust("P1_RULE", STRONG, mandatory=True)
    assert mandatory["is_mandatory"] is True and mandatory["status"] == "ACTIVE"

    # The School cannot write a weaker rule for the request type, drafted or otherwise.
    r.school("P1_RULE", WEAK, status=409, activate=False)
    assert [x["id"] for x in r.env.get(r.url)["items"]] == [mandatory["id"]]

    request = r.request("P1_RULE")
    assert request["required_permission"] == STRONG and request["policy_rule_id"] == mandatory["id"]
    audit = r.audit("approval_request.created", request["id"])
    assert audit and audit[0]["policy_rule_tier"] == "MANDATORY_TRUST" and audit[0]["policy_rule_id"] == mandatory["id"]
    # A holder of only the weaker permission cannot decide it.
    weak_only, cw, hw = _actor(sessions, r.env.tenant, "p1_weak", (WEAK, "school.view"), r.env.s1)
    denied = cw.post(f"{r.env.org_url}/approvals/{request['id']}/approve", headers=hw, json={"remarks": "no"})
    assert denied.status_code in (403, 404), denied.text
    ok = r.ca.post(f"{r.env.org_url}/approvals/{request['id']}/approve", headers=r.ha, json={"remarks": "yes"})
    assert ok.status_code == 200, ok.text


def test_a_school_may_override_a_non_mandatory_trust_rule(sessions: Sessions) -> None:
    r = Rules(sessions, "P2")
    trust = r.trust("P2_RULE", STRONG, mandatory=False)
    assert trust["is_mandatory"] is False
    school = r.school("P2_RULE", WEAK)
    assert school["status"] == "ACTIVE"

    own = r.request("P2_RULE")
    assert own["required_permission"] == WEAK and own["policy_rule_id"] == school["id"]

    # School 2 has no rule of its own, so the Trust rule governs it (isolation of the override).
    other = r.env.post(
        f"{r.env.org_url}/approvals",
        {"request_type": "P2_RULE", "target_kind": KIND, "requested_action": ACTION, "reason": "Other school",
         "scope_type": "SCHOOL", "school_id": r.env.s2.id}, 201, client=r.env.admin, headers=r.env.ha).json()
    assert other["required_permission"] == STRONG and other["policy_rule_id"] == trust["id"]


def test_a_mandatory_rule_activated_later_displaces_without_rewriting(sessions: Sessions) -> None:
    r = Rules(sessions, "P3")
    school = r.school("P3_RULE", WEAK)
    earlier = r.request("P3_RULE")
    assert earlier["required_permission"] == WEAK

    mandatory = r.trust("P3_RULE", STRONG, mandatory=True)

    # The School rule and the earlier request are preserved exactly as they were.
    assert r.status_of(school["id"]) == "ACTIVE"
    stored = r.request_row(earlier["id"])
    assert (stored.required_permission, stored.policy_rule_id, stored.status) == (WEAK, school["id"], "PENDING")
    assert r.audit("approval_policy_rule.activated", mandatory["id"])[0]["displaced_school_rule_ids"] == [school["id"]]

    # New requests follow the mandatory rule; the earlier request is still decided under its own terms.
    later = r.request("P3_RULE", 201)
    assert later["required_permission"] == STRONG and later["policy_rule_id"] == mandatory["id"]
    assert r.explain("P3_RULE")["governing_tier"] == "MANDATORY_TRUST"
    only_weak, cw, hw = _actor(sessions, r.env.tenant, "p3_weak", (WEAK, "school.view"), r.env.s1)
    decided = cw.post(f"{r.env.org_url}/approvals/{earlier['id']}/approve", headers=hw, json={"remarks": "as recorded"})
    assert decided.status_code == 200, decided.text

    # Retiring the mandatory rule hands precedence back to the preserved School rule.
    r.retire(mandatory, client=r.env.admin, headers=r.env.ha)
    assert r.explain("P3_RULE")["governing_rule"]["id"] == school["id"]
    assert r.request_row(later["id"]).policy_rule_id == mandatory["id"]


def test_rule_resolution_is_deterministic_across_dates(sessions: Sessions) -> None:
    r = Rules(sessions, "P4")
    ordinary = r.trust("P4_RULE", STRONG)
    # A School rule that ends exactly when a mandatory Trust rule begins is allowed; one that
    # reaches into the mandatory period is refused.
    school = r.school("P4_RULE", WEAK, end=SOON)
    r.school("P4_OVER", WEAK, end=None, activate=False)  # unrelated type: allowed
    mandatory = r.trust("P4_RULE", STRONG, mandatory=True, start=SOON, activate=False)
    r.act(mandatory, client=r.env.admin, headers=r.env.ha, status=409)  # same Trust scope: ordinary rule overlaps
    r.retire(ordinary, client=r.env.admin, headers=r.env.ha)
    mandatory = r.act(mandatory, client=r.env.admin, headers=r.env.ha)

    before = r.explain("P4_RULE", SOON - timedelta(days=1))
    assert (before["governing_tier"], before["governing_rule"]["id"]) == ("SCHOOL", school["id"])
    on = r.explain("P4_RULE", SOON)
    assert (on["governing_tier"], on["governing_rule"]["id"]) == ("MANDATORY_TRUST", mandatory["id"])
    assert on["considered"] == [{"tier": "MANDATORY_TRUST", "rule": on["governing_rule"]}] and len(on["considered"]) == 1
    assert r.explain("P4_RULE", SOON - timedelta(days=1))["governing_rule"]["id"] == school["id"]  # repeatable
    # No rule at all on a date nothing covers.
    assert r.explain("P4_RULE", YESTERDAY - timedelta(days=30))["governing_rule"] is None
    # A School rule overlapping the mandatory period cannot be written.
    r.school("P4_RULE2", WEAK, activate=False)  # different type: allowed
    r.trust("P4_RULE2", STRONG, mandatory=True, start=SOON)
    r.school("P4_RULE2", WEAK, status=409, activate=False, start=SOON + timedelta(days=3))


def test_mandatory_designation_rules_and_school_cannot_disable_it(sessions: Sessions) -> None:
    r = Rules(sessions, "P5")
    # Only a Trust-level rule can be mandatory.
    bad = r._body("SCHOOL", r.env.s1.id, "P5_RULE", WEAK, YESTERDAY, None) | {"is_mandatory": True}
    assert r.env.post(r.url, bad, 422).status_code == 422
    # A School administrator cannot create, activate or retire Trust-level rules.
    trust_body = r._body("TENANT", None, "P5_RULE", STRONG, YESTERDAY, None) | {"is_mandatory": True}
    assert r.env.post(r.url, trust_body, 403).status_code == 403
    mandatory = r.trust("P5_RULE", STRONG, mandatory=True)
    r.retire(mandatory, status=403)
    assert r.status_of(mandatory["id"]) == "ACTIVE"
    # The School can see it, with its designation.
    seen = {x["id"]: x for x in r.env.get(r.url)["items"]}
    assert seen[mandatory["id"]]["is_mandatory"] is True
    # Another School's manager cannot preview this School's resolution.
    r.explain("P5_RULE", school=r.env.s1.id, client=r.co, headers=r.ho, status=403)


def test_unsupported_mandatory_rule_fails_closed_instead_of_falling_back(sessions: Sessions) -> None:
    r = Rules(sessions, "P6")
    r.school("P6_RULE", WEAK)
    mandatory = r.trust("P6_RULE", STRONG, mandatory=False)
    r.retire(mandatory, client=r.env.admin, headers=r.env.ha)
    mandatory = r.trust("P6_RULE", STRONG, mandatory=True)
    # A persisted rule carrying unsupported routing (arranged directly) must not let the School's
    # weaker rule govern in its place.
    sup.sql(sessions, "UPDATE approval_policy_rule SET required_steps = 2 WHERE id = :i", i=mandatory["id"])
    refused = r.request("P6_RULE", 409)
    assert "unsupported" in str(refused).lower(), refused


def test_new_columns_are_written_at_insert_only(sessions: Sessions) -> None:
    r = Rules(sessions, "P7")
    rule = r.trust("P7_RULE", STRONG, mandatory=True)
    with sessions() as db:
        assert db.get(ApprovalPolicyRule, rule["id"]).is_mandatory is True
    # Designation is immutable through the application: there is no endpoint and no column grant.
    for statement in (
        "UPDATE approval_policy_rule SET is_mandatory = 0 WHERE id = :i",
        "UPDATE approval_policy_rule SET approve_permission = 'academic.view' WHERE id = :i",
    ):
        with pytest.raises(DBAPIError):
            with sessions() as db, db.begin():
                db.execute(text(statement), {"i": rule["id"]})
    with sessions() as db:
        assert db.get(ApprovalPolicyRule, rule["id"]).is_mandatory is True
