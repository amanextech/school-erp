"""SCH-014: a Principal's own-School approval rules and delegated capacity approval, over HTTP."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from app.academics.models import SchoolAcademicConfig
from app.academics.planning_models import AcademicCapacityPlan
from app.approvals.models import ApprovalRequest
from app.authz.permissions import DEFAULT_PRINCIPAL_PERMISSIONS
from app.organizations.models import ACTIVE
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import _actor, _client, _ws
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

YESTERDAY = (business_today() - timedelta(days=1)).isoformat()
APPROVE = "academic_capacity.approve"
MAKER = ("school.view", "academic.view", "academic.manage", "academic_calendar.manage")


def _later(hours: int = 12) -> str:
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat()


class Journey:
    """Trust administrator, a Principal of each School, a plan maker and a delegate at School 1."""

    def __init__(self, sessions: Sessions, label: str) -> None:
        self.sessions = sessions
        self.tenant = sup.make_tenant(sessions, label)
        self.org_id = self.tenant.organization.id
        self.s1, self.s2 = self.tenant.schools
        self.org = f"/api/v1/organizations/{self.org_id}"
        low = label.lower()
        principal = tuple(DEFAULT_PRINCIPAL_PERMISSIONS)
        self.principal = _actor(sessions, self.tenant, f"{low}_pr", principal, self.s1)
        self.other = _actor(sessions, self.tenant, f"{low}_pr2", principal, self.s2)
        self.maker = _actor(sessions, self.tenant, f"{low}_mk", MAKER, self.s1)
        self.delegate = _actor(sessions, self.tenant, f"{low}_dg", ("school.view",), self.s1)
        admin = _client(sessions, self.tenant.admin.user_id, f"{low}-admin")
        self.admin = (self.tenant.admin, admin, _ws(admin, self.org_id))

    def call(self, who, method: str, path: str, status: int, body: dict | None = None, **params):
        _, client, headers = who
        url = path if path.startswith("/api/") else f"{self.org}{path}"
        kwargs = {"headers": headers, "params": params}
        if body is not None:
            kwargs["json"] = body
        response = client.request(method, url, **kwargs)
        assert response.status_code == status, f"{method} {path}: {response.status_code} {response.text}"
        return response.json()

    def plans(self, school=None) -> str:
        return f"/schools/{(school or self.s1).id}/capacity-plans"

    def rule(self, who, code: str, *, school="s1", status: int = 201, activate: bool = True, **extra) -> dict:
        target = None if school is None else getattr(self, school)
        body = {
            "scope_type": "TENANT" if target is None else "SCHOOL",
            "school_id": None if target is None else target.id,
            "rule_code": code,
            "target_kind": "CAPACITY_PLAN",
            "action_code": "APPROVE",
            "create_permission": "academic.manage",
            "approve_permission": APPROVE,
            "allow_delegation": True,
            "effective_from": YESTERDAY,
            "change_reason": "Journey rule",
            **extra,
        }
        row = self.call(who, "POST", "/approval-policy-rules", status, body)
        if status == 201 and activate:
            row = self.call(
                who,
                "POST",
                f"/approval-policy-rules/{row['id']}/activate",
                200,
                {"expected_row_version": row["row_version"]},
            )
        return row

    def delegate_rule(self, who, rule: dict, status: int = 201, *, scope="SCHOOL", school=None) -> dict:
        body = {
            "approval_policy_rule_id": rule["id"],
            "recipient_membership_id": self.delegate[0].membership.id,
            "permission_code": rule["approve_permission"],
            "scope_type": scope,
            "school_id": None if scope == "TENANT" else (school or self.s1).id,
            "reason": "Leave cover",
            "ends_at": _later(),
        }
        return self.call(who, "POST", "/approval-delegations", status, body)

    def submitted_plan(self, who=None, *, capacity: int = 120, year: int = 0) -> dict:
        who = who or self.maker
        with self.sessions.kw["info"]["migrator"]() as s, s.begin():
            config = SchoolAcademicConfig(
                organization_id=self.org_id,
                school_id=self.s1.id,
                config_code=f"CFG{year}",
                name="Default Config",
                status=ACTIVE,
                effective_from=date(2026, 1, 1),
            )
            s.add(config)
            s.flush()
            config_id = config.id
        academic_year = self.call(
            self.maker,
            "POST",
            f"/schools/{self.s1.id}/academic-years",
            201,
            {
                "year_code": f"Y{26 + year}",
                "name": f"Year {year}",
                "starts_on": f"{2026 + year}-06-01",
                "ends_on": f"{2027 + year}-04-30",
            },
        )
        plan = self.call(
            self.maker,
            "POST",
            self.plans(),
            201,
            {
                "academic_year_id": academic_year["id"],
                "config_id": config_id,
                "scope_level": "SCHOOL",
                "planned_capacity": capacity,
                "effective_from": f"{2026 + year}-06-01",
            },
        )
        return self.call(
            who, "POST", f"{self.plans()}/{plan['id']}/submit", 200, {"expected_row_version": plan["row_version"]}
        )

    def request_state(self, request_id: int) -> str:
        with self.sessions() as s:
            return s.get(ApprovalRequest, request_id).status

    def plan_status(self, plan_id: int) -> str:
        with self.sessions() as s:
            return s.get(AcademicCapacityPlan, plan_id).status

    def plan_row(self, plan_id: int) -> dict:
        items = self.call(self.principal, "GET", self.plans(), 200, include_history=True)["items"]
        return next(p for p in items if p["id"] == plan_id)

    def listed_delegation(self, delegation_id: int) -> dict:
        items = self.call(
            self.principal, "GET", "/approval-delegations", 200, school_id=self.s1.id
        )["items"]
        return next(d for d in items if d["id"] == delegation_id)


def test_principal_manages_own_school_rules_and_nothing_wider(sessions: Sessions) -> None:
    j = Journey(sessions, "Rules")
    rule = j.rule(j.principal, "OWN_RULE")
    assert rule["status"] == "ACTIVE"
    listed = j.call(j.principal, "GET", "/approval-policy-rules", 200)["items"]
    assert [r["id"] for r in listed] == [rule["id"]]
    preview = j.call(
        j.principal,
        "GET",
        "/approval-policy-rules/resolve",
        200,
        rule_code="*",
        target_kind="CAPACITY_PLAN",
        action_code="APPROVE",
        school_id=j.s1.id,
    )
    assert preview["governing_rule"]["id"] == rule["id"]

    j.rule(j.principal, "OTHER_SCHOOL", school="s2", status=403)
    j.rule(j.principal, "TRUST_WIDE", school=None, status=403)
    theirs = j.rule(j.other, "THEIRS", school="s2")
    retire = {"expected_row_version": theirs["row_version"], "change_reason": "Not mine"}
    j.call(j.principal, "POST", f"/approval-policy-rules/{theirs['id']}/retire", 403, retire)

    j.call(
        j.principal,
        "POST",
        f"/approval-policy-rules/{rule['id']}/retire",
        200,
        {"expected_row_version": rule["row_version"], "change_reason": "Replaced"},
    )
    trust = j.rule(j.admin, "TRUST_MUST", school=None, is_mandatory=True)
    j.rule(j.principal, "BYPASS", status=409, activate=False)
    retire = {"expected_row_version": trust["row_version"], "change_reason": "Unwanted"}
    j.call(j.principal, "POST", f"/approval-policy-rules/{trust['id']}/retire", 403, retire)


def test_delegate_sees_and_decides_only_the_covered_request(sessions: Sessions) -> None:
    j = Journey(sessions, "Cover")
    rule = j.rule(j.principal, "CAP")
    plan = j.submitted_plan()
    request_id = plan["approval_request_id"]
    path = f"/approvals/{request_id}"

    # Before the delegation: no sight of it at all.
    assert j.call(j.delegate, "GET", "/approvals", 200)["total"] == 0
    j.call(j.delegate, "GET", path, 403)
    j.delegate_rule(j.principal, rule)

    listed = j.call(j.delegate, "GET", "/approvals", 200)
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == request_id and listed["items"][0]["may_decide"] is True
    detail = j.call(j.delegate, "GET", path, 200)["request"]
    assert detail["may_decide"] is True
    assert detail["capacity_plan"]["may_approve"] is False  # the request is not decided yet
    assert detail["capacity_plan"]["may_reject"] is True
    # The delegation opens the request, not academic or policy data.
    j.call(j.delegate, "GET", j.plans(), 403)
    j.call(j.delegate, "GET", "/approval-policy-rules", 403)
    j.call(j.other, "GET", path, 404)  # another School: not disclosed

    # The requester: no hint, and no decision by either route.
    mine = j.call(j.maker, "GET", path, 200)["request"]
    assert mine["may_decide"] is False and mine["capacity_plan"]["may_reject"] is False
    j.call(j.maker, "POST", f"{path}/approve", 403, {})
    refusal = j.call(
        j.maker,
        "POST",
        f"{j.plans()}/{plan['id']}/reject",
        403,
        {"expected_row_version": plan["row_version"]},
    )
    assert refusal["code"] == "ACCESS_DENIED"  # no approval authority at all
    assert j.plan_row(plan["id"])["status"] == "PENDING_APPROVAL"
    assert j.request_state(request_id) == "PENDING"

    j.call(j.delegate, "POST", f"{path}/approve", 200, {"remarks": "Fine"})
    after = j.call(j.delegate, "GET", path, 200)["request"]
    assert after["may_decide"] is False and after["capacity_plan"]["may_approve"] is True
    assert j.plan_row(plan["id"])["may_approve"] is True
    done = j.call(
        j.delegate,
        "POST",
        f"{j.plans()}/{plan['id']}/approve",
        200,
        {"expected_row_version": after["capacity_plan"]["row_version"]},
    )
    assert done["status"] == "APPROVED"


def test_requester_withdraws_by_cancel_and_delegate_never_decides_the_grantors_own(sessions: Sessions) -> None:
    j = Journey(sessions, "Own")
    rule = j.rule(j.principal, "CAP")
    j.delegate_rule(j.principal, rule)
    plan = j.submitted_plan(who=j.principal)  # the grantor's own request
    request_id = plan["approval_request_id"]
    assert j.call(j.delegate, "GET", "/approvals", 200)["total"] == 0
    j.call(j.delegate, "GET", f"/approvals/{request_id}", 403)
    j.call(j.delegate, "POST", f"/approvals/{request_id}/approve", 403, {})

    # A requester who holds approval authority cannot decide their own, by either route.
    body = {"expected_row_version": plan["row_version"]}
    for path, payload in (
        (f"/approvals/{request_id}/approve", {}),
        (f"/approvals/{request_id}/reject", {}),
        (f"{j.plans()}/{plan['id']}/reject", body),
    ):
        refusal = j.call(j.principal, "POST", path, 403, payload)
        assert refusal["code"] == "SELF_APPROVAL_FORBIDDEN", path
    row = j.plan_row(plan["id"])
    assert row["status"] == "PENDING_APPROVAL" and row["may_reject"] is False
    assert j.request_state(request_id) == "PENDING"

    j.call(j.principal, "POST", f"/approvals/{request_id}/cancel", 200, {})
    assert j.plan_row(plan["id"])["status"] == "DRAFT"


@pytest.mark.parametrize("threshold", [None, {"metric": "planned_capacity", "operator": "GT", "value": 100}])
def test_displaced_rule_stops_the_delegate(sessions: Sessions, threshold) -> None:
    j = Journey(sessions, "Displaced")
    delegation = j.delegate_rule(j.principal, j.rule(j.principal, "CAP"))
    plan = j.submitted_plan()
    request_id = plan["approval_request_id"]
    j.rule(j.admin, "TRUST_MUST", school=None, is_mandatory=True, threshold_json=threshold)

    assert j.call(j.delegate, "GET", "/approvals", 200)["total"] == 0
    j.call(j.delegate, "GET", f"/approvals/{request_id}", 403)
    refusal = j.call(j.delegate, "POST", f"/approvals/{request_id}/approve", 409, {})
    assert "Governing approval policy changed" in refusal["message"]
    j.call(
        j.delegate,
        "POST",
        f"{j.plans()}/{plan['id']}/reject",
        409,
        {"expected_row_version": plan["row_version"]},
    )
    assert j.request_state(request_id) == "PENDING"
    assert j.plan_row(plan["id"])["status"] == "PENDING_APPROVAL"
    listed = j.listed_delegation(delegation["id"])
    if threshold is None:  # displaced for every value: reported as not in effect
        assert listed["effective_state"] == "INEFFECTIVE"
        assert listed["ineffective_reason"] == "APPROVAL_RULE_UNAVAILABLE"
    else:  # displaced only for some values: judged per request
        assert listed["effective_state"] == "ACTIVE"


@pytest.mark.parametrize("cause", ["rule_ended", "rule_not_started", "revoked", "grantor_lost"])
def test_unusable_delegation_opens_nothing(sessions: Sessions, cause: str) -> None:
    j = Journey(sessions, "Lapse")
    rule = j.rule(j.principal, "CAP")
    delegation = j.delegate_rule(j.principal, rule)
    plan = j.submitted_plan()
    request_id = plan["approval_request_id"]
    assert j.call(j.delegate, "GET", "/approvals", 200)["total"] == 1

    today = business_today()
    if cause == "rule_ended":
        sup.sql(
            sessions,
            "UPDATE approval_policy_rule SET effective_from = :f, effective_to = :t WHERE id = :i",
            f=today - timedelta(days=30),
            t=today - timedelta(days=2),
            i=rule["id"],
        )
        refused = j.delegate_rule(j.principal, rule, 409)
        assert refused["message"] == "Approval policy rule is no longer in force."
    elif cause == "rule_not_started":
        sup.sql(
            sessions,
            "UPDATE approval_policy_rule SET effective_from = :f WHERE id = :i",
            f=today + timedelta(days=5),
            i=rule["id"],
        )
    elif cause == "revoked":
        j.call(
            j.principal,
            "POST",
            f"/approval-delegations/{delegation['id']}/revoke",
            200,
            {"expected_row_version": delegation["row_version"], "reason": "Back"},
        )
    else:
        sup.sql(
            sessions,
            "UPDATE role_permission rp JOIN permission p ON p.id = rp.permission_id "
            "JOIN role_assignment a ON a.role_id = rp.role_id SET rp.grant_status = 'REVOKED' "
            "WHERE p.code = :c AND a.membership_id = :m",
            c=APPROVE,
            m=j.principal[0].membership.id,
        )

    assert j.call(j.delegate, "GET", "/approvals", 200)["total"] == 0
    j.call(j.delegate, "GET", f"/approvals/{request_id}", 403)
    j.call(j.delegate, "POST", f"/approvals/{request_id}/approve", 403, {})
    assert j.request_state(request_id) == "PENDING"


def test_grant_scope_and_school_listing(sessions: Sessions) -> None:
    j = Journey(sessions, "Scope")
    own = j.rule(j.principal, "CAP")
    for scope, school in (("TENANT", None), ("SCHOOL", j.s2)):
        j.delegate_rule(j.admin, own, 409, scope=scope, school=school)

    trust = j.rule(
        j.admin,
        "TRUST_REC",
        school=None,
        target_kind="CUSTOM_RECORD",
        approve_permission="campus.manage",
    )
    wide = j.delegate_rule(j.admin, trust, scope="TENANT")
    mine = j.delegate_rule(j.principal, own)
    listed = j.call(j.principal, "GET", "/approval-delegations", 200, school_id=j.s1.id)["items"]
    assert {d["id"] for d in listed} == {wide["id"], mine["id"]}
    theirs = j.call(j.other, "GET", "/approval-delegations", 200, school_id=j.s2.id)["items"]
    assert [d["id"] for d in theirs] == [wide["id"]]
    j.call(j.other, "GET", "/approval-delegations", 403, school_id=j.s1.id)


def test_one_schools_rule_does_not_restrict_delegation_at_another(sessions: Sessions) -> None:
    j = Journey(sessions, "Governed")
    j.rule(j.other, "THEIRS", school="s2", target_kind="CUSTOM_RECORD", approve_permission="campus.manage")

    def general(school, status: int):
        body = {
            "recipient_membership_id": j.delegate[0].membership.id,
            "permission_code": "campus.manage",
            "scope_type": "SCHOOL",
            "school_id": school.id,
            "reason": "Cover",
            "ends_at": _later(),
        }
        return j.call(j.admin, "POST", "/delegations", status, body)

    general(j.s1, 201)
    give_role = sup.make_role(sessions, j.tenant, "GOV_S2", ("school.view",))
    sup.give(sessions, j.tenant.admin.context, j.delegate[0], give_role, j.s2)
    general(j.s2, 403)


def test_school_member_list_carries_names(sessions: Sessions) -> None:
    j = Journey(sessions, "Names")
    sup.sql(
        sessions,
        "UPDATE user_account SET first_name = 'Asha', last_name = 'Rao' WHERE id = :i",
        i=j.delegate[0].user_id,
    )
    items = j.call(j.principal, "GET", "/members", 200, school_id=j.s1.id)["items"]
    row = next(m for m in items if m["membership_id"] == j.delegate[0].membership.id)
    assert (row["first_name"], row["last_name"]) == ("Asha", "Rao")
