"""SCH-014-DB-BE-R1: ordering of delegated decisions, per-request applicability,
Principal authority boundaries and recovery between the two approval stages."""

from __future__ import annotations

from threading import Event, Thread

import pytest

from app.academics import planning_service
from app.approvals import service as approvals
from app.authz import delegations
from app.authz import service as authz
from app.authz.models import RoleAssignment
from app.errors import AccessDenied, Conflict
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_sch014_delegated_journey import APPROVE, Journey, _later

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

# stage -> (module writing its audit event, action)
STAGES = {
    "decide": (approvals, "approval_request.approved"),
    "finalize": (planning_service, "academic_capacity_plan.approved"),
    "reject": (planning_service, "academic_capacity_plan.rejected"),
}
CHANGES = {
    "delegation_revoked": (delegations, ".revoked"),
    "rule_retired": (approvals, "approval_policy_rule.retired"),
    "grantor_lost": (authz, "role_assignment.revoked"),
}


class Gate:
    """Pauses the operation that writes ``action``, inside its still-open transaction."""

    def __init__(self, monkeypatch, module, action: str) -> None:
        self.reached, self.release = Event(), Event()
        real = module.tenant_event

        def paused(session, context, written, *args, **kwargs):
            if written.endswith(action):
                self.reached.set()
                assert self.release.wait(30), "never released"
            return real(session, context, written, *args, **kwargs)

        monkeypatch.setattr(module, "tenant_event", paused)


def _start(job, outcome: list) -> Thread:
    def work() -> None:
        try:
            outcome.append(job())
        except BaseException as error:  # reported by the assertion, not lost in the thread
            outcome.append(error)

    thread = Thread(target=work, daemon=True)
    thread.start()
    return thread


def _status(who, url: str, body: dict) -> int:
    _, client, headers = who
    return client.post(url, json=body, headers=headers).status_code


@pytest.mark.parametrize("order", ["change_first", "decision_first"])
@pytest.mark.parametrize("change", list(CHANGES))
@pytest.mark.parametrize("stage", list(STAGES))
def test_change_and_delegated_decision_are_ordered(
    sessions: Sessions, monkeypatch, stage: str, change: str, order: str
) -> None:
    j = Journey(sessions, "Race")
    rule = j.rule(j.principal, "CAP")
    delegation = j.delegate_rule(j.principal, rule)
    plan = j.submitted_plan()
    request_id = plan["approval_request_id"]
    if stage == "finalize":
        j.call(j.delegate, "POST", f"/approvals/{request_id}/approve", 200, {})
    before = (j.request_state(request_id), j.plan_row(plan["id"])["status"])

    plan_url = f"{j.org}{j.plans()}/{plan['id']}"
    version = {"expected_row_version": plan["row_version"]}
    url, body = {
        "decide": (f"{j.org}/approvals/{request_id}/approve", {}),
        "finalize": (f"{plan_url}/approve", version),
        "reject": (f"{plan_url}/reject", version),
    }[stage]

    def decide() -> int:
        return _status(j.delegate, url, body)

    def alter() -> int:
        if change == "delegation_revoked":
            return _status(
                j.principal,
                f"{j.org}/approval-delegations/{delegation['id']}/revoke",
                {"expected_row_version": delegation["row_version"], "reason": "Back"},
            )
        if change == "rule_retired":
            return _status(
                j.principal,
                f"{j.org}/approval-policy-rules/{rule['id']}/retire",
                {"expected_row_version": rule["row_version"], "change_reason": "Replaced"},
            )
        with sessions() as s:
            held = s.query(RoleAssignment).filter_by(membership_id=j.principal[0].membership.id).one()
        sup.run(
            sessions,
            authz.revoke_assignment,
            j.tenant.context,
            assignment_id=held.id,
            expected_row_version=held.row_version,
        )
        return 200

    if order == "change_first":
        gate, first, second = Gate(monkeypatch, *CHANGES[change]), alter, decide
    else:
        gate, first, second = Gate(monkeypatch, *STAGES[stage]), decide, alter
    first_result: list = []
    second_result: list = []
    one = _start(first, first_result)
    assert gate.reached.wait(30), f"first operation never reached its write: {first_result}"
    two = _start(second, second_result)
    two.join(2)
    waited = two.is_alive()
    gate.release.set()
    one.join(30)
    two.join(30)

    assert waited, f"the second operation did not wait for the first: {second_result}"
    assert first_result == [200]
    if order == "decision_first":
        assert second_result == [200]
        return
    assert second_result[0] in ((409,) if change == "rule_retired" else (403,)), second_result
    after = (j.request_state(request_id), j.plan_status(plan["id"]))
    assert after == before


def test_one_delegation_covers_only_the_requests_its_rule_governs(sessions: Sessions) -> None:
    j = Journey(sessions, "PerRequest")
    delegation = j.delegate_rule(j.principal, j.rule(j.principal, "CAP"))
    j.rule(
        j.admin,
        "TRUST_BIG",
        school=None,
        is_mandatory=True,
        threshold_json={"metric": "planned_capacity", "operator": "GT", "value": 100},
    )
    small = j.submitted_plan(capacity=80)
    large = j.submitted_plan(capacity=150, year=1)

    listed = j.call(j.delegate, "GET", "/approvals", 200)["items"]
    assert [(r["id"], r["may_decide"]) for r in listed] == [(small["approval_request_id"], True)]
    j.call(j.delegate, "GET", f"/approvals/{large['approval_request_id']}", 403)
    j.call(j.delegate, "POST", f"/approvals/{large['approval_request_id']}/approve", 403, {})
    assert j.listed_delegation(delegation["id"])["effective_state"] == "ACTIVE"
    j.call(j.delegate, "POST", f"/approvals/{small['approval_request_id']}/approve", 200, {})


def test_interrupted_completion_is_recoverable_and_never_runs_twice(sessions: Sessions) -> None:
    j = Journey(sessions, "Resume")
    delegation = j.delegate_rule(j.principal, j.rule(j.principal, "CAP"))
    plan = j.submitted_plan()
    request = f"/approvals/{plan['approval_request_id']}"
    finalize = f"{j.plans()}/{plan['id']}/approve"
    version = {"expected_row_version": plan["row_version"]}

    j.call(j.delegate, "POST", f"{request}/approve", 200, {})
    j.call(j.delegate, "POST", f"{request}/approve", 409, {})  # repeated decision
    j.call(
        j.principal,
        "POST",
        f"/approval-delegations/{delegation['id']}/revoke",
        200,
        {"expected_row_version": delegation["row_version"], "reason": "Back"},
    )
    j.call(j.delegate, "POST", finalize, 403, version)
    detail = j.call(j.principal, "GET", request, 200)["request"]
    assert detail["status"] == "APPROVED" and detail["capacity_plan"]["may_approve"] is True

    results: list = []
    url = f"{j.org}{finalize}"
    threads = [_start(lambda who=who: _status(who, url, version), results) for who in (j.principal, j.admin)]
    for thread in threads:
        thread.join(30)
    assert sorted(results) == [200, 409], results
    j.call(j.principal, "POST", finalize, 409, version)
    executed = sup.sql(
        sessions,
        "SELECT COUNT(*) FROM approval_decision WHERE approval_request_id = :i AND decision = 'EXECUTED'",
        i=plan["approval_request_id"],
    )
    assert executed[0][0] == 1


def test_an_approval_that_lapsed_before_completion_can_be_recovered(sessions: Sessions) -> None:
    j = Journey(sessions, "Lapsed")
    j.rule(j.principal, "CAP")
    plan = j.submitted_plan()
    request = f"/approvals/{plan['approval_request_id']}"
    path = f"{j.plans()}/{plan['id']}"
    version = {"expected_row_version": plan["row_version"]}
    j.call(j.principal, "POST", f"{request}/approve", 200, {})
    sup.sql(
        sessions,
        "UPDATE approval_request SET expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 MINUTE WHERE id = :i",
        i=plan["approval_request_id"],
    )

    j.call(j.principal, "POST", f"{path}/approve", 409, version)
    detail = j.call(j.principal, "GET", request, 200)["request"]
    hints = detail["capacity_plan"]
    assert (hints["may_approve"], hints["may_reject"]) == (False, True)
    j.call(j.principal, "POST", f"{request}/cancel", 409, {})
    j.call(j.maker, "POST", f"{path}/reject", 403, version)
    j.call(j.principal, "POST", f"{path}/reject", 200, version)
    assert j.request_state(plan["approval_request_id"]) == "EXPIRED"

    # The same slot can be planned and approved again.
    again = j.call(
        j.maker,
        "POST",
        j.plans(),
        201,
        {
            key: plan[key]
            for key in ("academic_year_id", "config_id", "scope_level", "planned_capacity", "effective_from")
        },
    )
    j.call(j.maker, "POST", f"{j.plans()}/{again['id']}/submit", 200, {"expected_row_version": again["row_version"]})


def test_principal_template_copies_cannot_widen_a_principals_authority(sessions: Sessions) -> None:
    j = Journey(sessions, "Widen")
    copy = j.call(
        j.admin,
        "POST",
        "/role-templates/SCHOOL_PRINCIPAL/copy",
        201,
        {"role_code": "TRUST_PRINCIPAL", "display_name": "Trust Principal", "scope_type": "TENANT"},
    )
    assert "approval_policy.manage" in copy["permissions"]
    with sessions() as s:
        role = s.get(authz.Role, copy["id"])
        s.expunge(role)

    # A Trust role trimmed to the rule authority, to isolate the assigner's ceiling.
    slim = j.call(
        j.admin,
        "POST",
        "/role-templates/SCHOOL_PRINCIPAL/copy",
        201,
        {
            "role_code": "TRUST_RULES",
            "display_name": "Trust Rules",
            "scope_type": "TENANT",
            "permissions": ["school.view", "approval_policy.manage"],
        },
    )
    with sessions() as s:
        slim_role = s.get(authz.Role, slim["id"])
        s.expunge(slim_role)

    # Holding role assignment Trust-wide is not enough without the authority being given.
    hr = sup.make_person(sessions, j.tenant, "widen_hr")
    hr_role = sup.make_role(sessions, j.tenant, "WIDEN_HR", ("school.view", "role.view", "role.assign"))
    sup.give(sessions, j.tenant.context, hr, hr_role)
    target = sup.make_person(sessions, j.tenant, "widen_target")
    for held in (role, slim_role):
        with pytest.raises(AccessDenied):
            sup.give(sessions, hr.context, target, held)

    # Nor can a School Principal hand the authority out Trust-wide as a delegation.
    j.call(
        j.principal,
        "POST",
        "/delegations",
        403,
        {
            "recipient_membership_id": j.delegate[0].membership.id,
            "permission_code": "approval_policy.manage",
            "scope_type": "TENANT",
            "school_id": None,
            "reason": "Widen",
            "ends_at": _later(),
        },
    )

    # A School Principal cannot give it Trust-wide, to another or (at School scope) create Trust rules.
    with pytest.raises(AccessDenied):
        sup.give(sessions, j.principal[0].context, target, role)
    sup.give(sessions, j.tenant.context, j.delegate[0], role, j.s1)
    j.rule(j.delegate, "STILL_SCHOOL", school=None, status=403)

    # A School-owned copy cannot be assigned Trust-wide at all.
    local = j.call(
        j.admin,
        "POST",
        "/role-templates/SCHOOL_PRINCIPAL/copy",
        201,
        {"role_code": "LOCAL_PRINCIPAL", "display_name": "Local", "scope_type": "SCHOOL", "school_id": j.s1.id},
    )
    with sessions() as s:
        school_role = s.get(authz.Role, local["id"])
        s.expunge(school_role)
    with pytest.raises(Conflict):
        sup.give(sessions, j.tenant.context, target, school_role)

    # A Trust administrator who holds the authority may still grant it deliberately.
    sup.give(sessions, j.tenant.context, target, role)
