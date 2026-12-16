"""FOUNDATION-FIX-001 regression tests (F-01, F-02, F-03, F-05, F-06, F-08, F-10).

MariaDB-backed. Each class of defect found by FOUNDATION-AUDIT-001 has a test here that
fails on the previous behaviour.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.exc import DBAPIError

from app.approvals import policy as registry
from app.approvals import service as approvals
from app.approvals.models import APPROVED, REJECTED, ApprovalDecision
from app.authz.context import ScopeType
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations import onboarding
from app.organizations import service as org_service
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

VIDYA = dict(
    legal_name="Vidya Mandir High School",
    display_name="Vidya Mandir",
    timezone="Asia/Kolkata",
    school_code="VIDYA01",
)


def _scalar(sessions: Sessions, statement: str, **values):
    rows = sup.sql(sessions, statement, **values)
    return rows[0][0] if rows else None


def _onboard(sessions: Sessions, key: str | None, **changes):
    data = VIDYA | changes
    with sessions.kw["info"]["authority"]() as authority, sessions() as app:
        return onboarding.onboard_standalone_school(
            authority, app, sup.platform_of(sessions), idempotency_key=key, **data
        )


def _org_count(sessions: Sessions, name: str = VIDYA["legal_name"]) -> int:
    return _scalar(sessions, "SELECT COUNT(*) FROM organization WHERE legal_name = :n", n=name)


def _school_count(sessions: Sessions, org_id: int) -> int:
    return _scalar(sessions, "SELECT COUNT(*) FROM school WHERE organization_id = :o", o=org_id)


# ---------------------------------------------------------------- F-01 onboarding


@pytest.mark.parametrize(
    "bad",
    [
        {"school_code": "   "},
        {"school_code": "ab​cd"},  # invisible character
        {"contact_email": "not-an-email"},
        {"contact_phone": "abc"},
        {"timezone": "Mars/Olympus"},
    ],
)
def test_f01_invalid_input_is_refused_before_anything_is_written(sessions: Sessions, bad) -> None:
    key = f"k-{uuid4().hex}"
    with pytest.raises(InvalidInput):
        _onboard(sessions, key, **bad)
    assert _org_count(sessions) == 0  # no half-created tenant


def test_f01_http_requires_key_validates_first_and_creates_one_complete_tenant(
    sessions: Sessions,
) -> None:
    client = _client_for(sessions)
    client.cookies.set(
        "school_erp_session", _bind_and_issue(sessions, sup.platform_of(sessions).actor_user_id, "f01")
    )
    url = "/api/v1/organizations/standalone-school"
    body = {**VIDYA, "contact_email": "office@vidya.edu.in"}

    assert client.post(url, json=body).status_code == 422  # missing Idempotency-Key
    for bad in ({"contact_email": "nope"}, {"contact_phone": "abc"}, {"school_code": "   "}):
        r = client.post(url, json={**body, **bad}, headers={"Idempotency-Key": "bad-1"})
        assert r.status_code == 422, r.text
    assert _org_count(sessions) == 0

    key = {"Idempotency-Key": f"ok-{uuid4().hex}"}
    first = client.post(url, json=body, headers=key)
    assert first.status_code == 201, first.text
    out = first.json()
    assert out["organization"]["status"] == "ACTIVE"
    assert out["organization"]["onboarding_status"] == "COMPLETE"
    assert out["organization"]["organization_type"] == "STANDALONE_SCHOOL"
    assert out["school"]["school_code"] == "VIDYA01"
    again = client.post(url, json=body, headers=key)
    assert again.status_code == 201 and again.json()["organization"]["id"] == out["organization"]["id"]
    assert again.json()["school"]["id"] == out["school"]["id"]
    assert _org_count(sessions) == 1 and _school_count(sessions, out["organization"]["id"]) == 1

    # Same key, different details; or a new key for the same, already onboarded school.
    assert client.post(url, json={**body, "school_code": "OTHER"}, headers=key).status_code == 409
    assert (
        client.post(url, json=body, headers={"Idempotency-Key": "another"}).status_code == 409
    )
    assert _org_count(sessions) == 1

    # Both histories record the onboarding.
    events = {
        row[0]
        for row in sup.sql(
            sessions,
            "SELECT action_code FROM audit_event WHERE organization_id = :o",
            o=out["organization"]["id"],
        )
    }
    assert {"organization.onboarding_started", "school.standalone_initialized",
            "organization.onboarding_completed"} <= events


def test_f01_concurrent_same_key_requests_make_one_organization_and_one_school(
    sessions: Sessions,
) -> None:
    key = f"race-{uuid4().hex}"
    results: list[tuple[int, int]] = []

    failures: list[str] = []

    def job() -> None:
        try:
            org, school = _onboard(sessions, key)
        except Exception as error:
            failures.append(f"{type(error).__name__}: {error}")
            raise
        results.append((org.id, school.id))

    outcomes = sup.race([job] * 5)
    assert set(outcomes) == {"saved"}, (outcomes, failures[:1])
    assert len(set(results)) == 1
    assert _org_count(sessions) == 1
    assert _school_count(sessions, results[0][0]) == 1


def test_f01_failure_after_organization_commit_is_resumable_and_never_operational(
    sessions: Sessions, monkeypatch
) -> None:
    key = f"fail-{uuid4().hex}"
    real = org_service.create_standalone_initial_school

    def boom(*args, **kwargs):
        raise RuntimeError("database went away")

    monkeypatch.setattr(org_service, "create_standalone_initial_school", boom)
    with pytest.raises(RuntimeError):
        _onboard(sessions, key)
    monkeypatch.setattr(org_service, "create_standalone_initial_school", real)

    org_id = _scalar(sessions, "SELECT id FROM organization WHERE legal_name = :n", n=VIDYA["legal_name"])
    row = sup.sql(sessions, "SELECT status, onboarding_status FROM organization WHERE id = :i", i=org_id)[0]
    assert tuple(row) == ("INACTIVE", "PENDING") and _school_count(sessions, org_id) == 0

    # Not usable: no administrator, no activation, no school-less "complete".
    with pytest.raises(Conflict):
        sup.run(
            sessions,
            __import__("app.platform.service", fromlist=["x"]).appoint_first_administrator,
            sup.platform_of(sessions),
            organization_id=org_id,
            login_email="early@vidya.test",
        )
    with pytest.raises(Conflict):
        sup.run(sessions, org_service.set_organization_status, sup.platform_of(sessions), org_id, "ACTIVE")
    with pytest.raises(Conflict):
        sup.run(sessions, org_service.complete_standalone_onboarding, sup.platform_of(sessions), org_id)

    # Retrying with the same key resumes; nothing is duplicated.
    org, school = _onboard(sessions, key)
    assert org.id == org_id and (org.status, org.onboarding_status) == ("ACTIVE", "COMPLETE")
    assert _org_count(sessions) == 1 and _school_count(sessions, org_id) == 1


def test_f01_failure_between_school_and_completion_resumes(
    sessions: Sessions, monkeypatch
) -> None:
    key = f"half-{uuid4().hex}"
    real = org_service.complete_standalone_onboarding

    def boom(*args, **kwargs):
        raise RuntimeError("crash before completion")

    monkeypatch.setattr(org_service, "complete_standalone_onboarding", boom)
    with pytest.raises(RuntimeError):
        _onboard(sessions, key)
    monkeypatch.setattr(org_service, "complete_standalone_onboarding", real)
    org_id = _scalar(sessions, "SELECT id FROM organization WHERE legal_name = :n", n=VIDYA["legal_name"])
    assert _scalar(sessions, "SELECT onboarding_status FROM organization WHERE id = :i", i=org_id) == "PENDING"
    assert _school_count(sessions, org_id) == 1
    org, school = _onboard(sessions, key)
    assert org.id == org_id and org.onboarding_status == "COMPLETE"
    assert _school_count(sessions, org_id) == 1  # still one school


def test_f01_lost_key_resumes_the_unfinished_onboarding_instead_of_duplicating(
    sessions: Sessions, monkeypatch
) -> None:
    real = org_service.create_standalone_initial_school
    monkeypatch.setattr(
        org_service,
        "create_standalone_initial_school",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")),
    )
    with pytest.raises(RuntimeError):
        _onboard(sessions, "key-that-was-lost")
    monkeypatch.setattr(org_service, "create_standalone_initial_school", real)
    org, _ = _onboard(sessions, "a-new-key")
    assert _org_count(sessions) == 1 and org.onboarding_status == "COMPLETE"


def test_f01_database_refuses_an_active_unfinished_or_trust_pending_organization(
    sessions: Sessions,
) -> None:
    tenant = sup.make_tenant(sessions, "Plain")
    with pytest.raises(DBAPIError):  # pending organizations are always inactive standalones
        sup.sql(
            sessions,
            "UPDATE organization SET onboarding_status = 'PENDING' WHERE id = :i",
            i=tenant.organization.id,
        )
    org, _ = _onboard(sessions, "ok")
    with pytest.raises(DBAPIError):
        sup.sql(
            sessions,
            "UPDATE organization SET onboarding_status = 'PENDING' WHERE id = :i",
            i=org.id,
        )  # ACTIVE with PENDING


def test_f01_registration_endpoint_no_longer_creates_standalone_organizations(
    sessions: Sessions,
) -> None:
    client = _client_for(sessions)
    client.cookies.set(
        "school_erp_session", _bind_and_issue(sessions, sup.platform_of(sessions).actor_user_id, "reg")
    )
    r = client.post(
        "/api/v1/organizations",
        json={"legal_name": "X", "display_name": "X", "timezone": "Asia/Kolkata",
              "organization_type": "STANDALONE_SCHOOL"},
    )
    assert r.status_code == 422
    with pytest.raises(InvalidInput):
        sup.run(
            sessions,
            org_service.create_organization,
            sup.platform_of(sessions),
            legal_name="X",
            display_name="X",
            timezone="Asia/Kolkata",
            organization_type="STANDALONE_SCHOOL",
        )


def test_f01_onboarding_is_platform_owner_only_and_isolated(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Other")
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "adm"))
    r = client.post(
        "/api/v1/organizations/standalone-school", json=VIDYA, headers={"Idempotency-Key": "x"}
    )
    assert r.status_code == 403 and _org_count(sessions) == 0
    org, school = _onboard(sessions, "owner")
    assert client.get(f"/api/v1/organizations/{org.id}").status_code in (403, 404)
    assert client.get(f"/api/v1/organizations/{org.id}/schools/{school.id}").status_code in (403, 404)
    assert client.get(f"/api/v1/organizations/{org.id}/schools").status_code in (403, 404)


# ------------------------------------------------------------ F-10 single school


def test_f10_database_allows_one_school_for_a_standalone_organization(sessions: Sessions) -> None:
    org, school = _onboard(sessions, "one")
    insert = (
        "INSERT INTO school (organization_id, organization_type, school_code, legal_name,"
        " display_name, status, row_version) VALUES (:o, :t, :c, 'Second', 'Second', 'ACTIVE', 1)"
    )
    with pytest.raises(DBAPIError):  # a second school, bypassing every service
        sup.sql(sessions, insert, o=org.id, t="STANDALONE_SCHOOL", c="SECOND")
    with pytest.raises(DBAPIError):  # lying about the type cannot get round it
        sup.sql(sessions, insert, o=org.id, t="TRUST", c="SNEAKY")
    assert _school_count(sessions, org.id) == 1
    # The application path says the same, in words.
    ctx = sup.tenant_context(org.id, _first_admin(sessions, org.id))
    with pytest.raises(Conflict):
        sup.run(sessions, org_service.create_school, ctx, school_code="S2",
                legal_name="Two", display_name="Two")


def _first_admin(sessions: Sessions, org_id: int) -> int:
    person = sup.appoint_admin(sessions, org_id, "principal")
    return person.user_id


def test_f10_trusts_keep_many_schools_and_two_requests_cannot_race_past_the_limit(
    sessions: Sessions,
) -> None:
    tenant = sup.make_tenant(sessions, "Many")
    assert len(tenant.schools) == 2  # a Trust owns as many as it likes
    sup.run(sessions, org_service.create_school, tenant.context, school_code="S3",
            legal_name="Three", display_name="Three")
    org, _ = _onboard(sessions, "race-one")
    admin_id = _first_admin(sessions, org.id)
    ctx = sup.tenant_context(org.id, admin_id)
    outcomes = sup.race(
        [lambda n=n: sup.run(sessions, org_service.create_school, ctx, school_code=f"R{n}",
                             legal_name=f"R{n}", display_name=f"R{n}") for n in range(4)]
    )
    assert "saved" not in outcomes and _school_count(sessions, org.id) == 1


# ----------------------------------------------------------- F-02/03/05 approvals


def _world(sessions: Sessions):
    tenant = sup.make_tenant(sessions, "Approvals")
    s1, s2 = tenant.schools
    requester = sup.make_person(sessions, tenant, "req")
    sup.give(sessions, tenant.context, requester, sup.make_role(sessions, tenant, "REQ", ("organization.view",)))
    approver_role = sup.make_role(sessions, tenant, "APPR", ("school.manage", "organization.view"))
    a1 = sup.make_person(sessions, tenant, "a1")
    a2 = sup.make_person(sessions, tenant, "a2")
    sup.give(sessions, tenant.context, a1, approver_role, s1)
    sup.give(sessions, tenant.context, a2, approver_role, s2)
    outsider = sup.make_person(sessions, tenant, "out")  # a member holding nothing
    return tenant, requester, a1, a2, outsider


def _ctx(tenant, person):
    return sup.tenant_context(tenant.organization.id, person.user_id)


def _ask(sessions, tenant, person, *, school=None, **changes):
    args = dict(
        request_type="TEST_SCHOOL_CHANGE",
        target_kind="TEST_TARGET",
        requested_action="TEST_CHANGE",
        reason="Because",
        scope=ScopeType.TENANT if school is None else ScopeType.SCHOOL,
        school_id=None if school is None else school.id,
    ) | changes
    return sup.run(sessions, approvals.create_approval_request, _ctx(tenant, person), **args)


def test_f02_production_registry_has_no_unapproved_policy_and_clients_cannot_choose_authority(
    sessions: Sessions,
) -> None:
    assert registry.APPROVED_POLICIES == ()
    tenant, requester, *_ = _world(sessions)
    with pytest.raises(InvalidInput):  # no approved policy: unavailable, not self-served
        _ask(sessions, tenant, requester, request_type="FEE_WAIVER")

    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, requester.user_id, "f02"))
    org = tenant.organization.id
    base = {"request_type": "FEE_WAIVER", "target_kind": "STUDENT_FEE",
            "requested_action": "WAIVE", "reason": "x", "scope_type": "TENANT"}
    assert client.post(f"/api/v1/organizations/{org}/approvals", json=base).status_code == 422
    # A client-supplied approval permission is not an accepted field at all.
    over = client.post(
        f"/api/v1/organizations/{org}/approvals",
        json={**base, "required_permission": "organization.view"},
    )
    assert over.status_code == 422
    types = client.get(f"/api/v1/organizations/{org}/approvals/types")
    assert types.status_code == 200 and types.json() == {"items": [], "total": 0}
    assert _scalar(sessions, "SELECT COUNT(*) FROM approval_request") == 0


def test_f02_registered_policy_fixes_authority_scope_and_lifetime(
    sessions: Sessions, approval_policy
) -> None:
    tenant, requester, a1, a2, outsider = _world(sessions)
    s1, s2 = tenant.schools
    req = _ask(sessions, tenant, requester, school=s1)
    assert req.required_permission == "school.manage"  # from the policy, not the requester
    assert req.expires_at is not None  # a default lifetime applies

    with pytest.raises(AccessDenied):  # creating needs the policy's create permission
        _ask(sessions, tenant, outsider)
    with pytest.raises(InvalidInput):
        _ask(sessions, tenant, requester, target_kind="OTHER")
    with pytest.raises(InvalidInput):
        _ask(sessions, tenant, requester, requested_action="OTHER")
    with pytest.raises(InvalidInput):
        _ask(sessions, tenant, requester, expires_at=datetime.now(UTC) + timedelta(days=400))
    other = sup.make_tenant(sessions, "Elsewhere")
    with pytest.raises(NotFound):  # another organization's school
        _ask(sessions, tenant, requester, school=other.schools[0])

    # Nobody without the approving permission, nor the wrong school's approver, decides.
    for person in (outsider, a2, requester):
        with pytest.raises(AccessDenied):
            sup.run(sessions, approvals.decide_approval_request, _ctx(tenant, person),
                    request_id=req.id, decision=APPROVED)
    done = sup.run(sessions, approvals.decide_approval_request, _ctx(tenant, a1),
                   request_id=req.id, decision=APPROVED)
    assert done.status == APPROVED and done.decided_by_user_id == a1.user_id
    # Another organization's administrator cannot see or decide it.
    with pytest.raises((AccessDenied, NotFound)):
        sup.run(sessions, approvals.decide_approval_request,
                sup.tenant_context(other.organization.id, other.admin.user_id),
                request_id=req.id, decision=REJECTED)


def test_f02_policy_registration_is_validated() -> None:
    from app.approvals.policy import ApprovalPolicy, register_policy

    base = dict(
        request_type="T", description="d", target_kinds=frozenset({"A"}), actions=frozenset({"B"}),
        create_permission="organization.view", approve_permission="school.manage",
        scopes=frozenset({ScopeType.TENANT}),
    )
    snapshot = dict(registry._REGISTRY)
    try:
        with pytest.raises(ValueError):
            register_policy(ApprovalPolicy(**(base | {"approve_permission": "no.such"})))
        with pytest.raises(ValueError):  # school scope needs per-school permissions
            register_policy(ApprovalPolicy(**(base | {
                "approve_permission": "school_principal.manage", "scopes": frozenset({ScopeType.SCHOOL})})))
        register_policy(ApprovalPolicy(**base))
        register_policy(ApprovalPolicy(**base))  # identical: idempotent
        with pytest.raises(ValueError):  # a different policy cannot replace it
            register_policy(ApprovalPolicy(**(base | {"approve_permission": "organization.view"})))
    finally:
        registry._REGISTRY.clear()
        registry._REGISTRY.update(snapshot)


def test_f03_expiry_inactive_organization_and_terminal_states(
    sessions: Sessions, approval_policy
) -> None:
    tenant, requester, a1, a2, outsider = _world(sessions)
    s1 = tenant.schools[0]
    org = tenant.organization.id

    # A PENDING request past its deadline is reported EXPIRED and cannot be decided.
    lapsed = _ask(sessions, tenant, requester, school=s1)
    sup.sql(sessions, "UPDATE approval_request SET expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 MINUTE"
            " WHERE id = :i", i=lapsed.id)
    pending, _ = sup.run(sessions, approvals.list_approval_requests, _ctx(tenant, a1), status="PENDING")
    expired, _ = sup.run(sessions, approvals.list_approval_requests, _ctx(tenant, a1), status="EXPIRED")
    assert lapsed.id not in [r.id for r in pending]
    assert [(r.id, r.effective_status) for r in expired] == [(lapsed.id, "EXPIRED")]
    with pytest.raises(Conflict):
        sup.run(sessions, approvals.decide_approval_request, _ctx(tenant, a1),
                request_id=lapsed.id, decision=APPROVED)
    assert _scalar(sessions, "SELECT status FROM approval_request WHERE id = :i", i=lapsed.id) == "EXPIRED"
    assert [r[0] for r in sup.sql(sessions, "SELECT decision FROM approval_decision WHERE"
            " approval_request_id = :i ORDER BY id", i=lapsed.id)] == ["EXPIRED"]
    with pytest.raises(Conflict):  # an expired request cannot be cancelled back to life either
        sup.run(sessions, approvals.cancel_approval_request, _ctx(tenant, requester), request_id=lapsed.id)

    # Approved, then the approval lapses: it can no longer be executed.
    ok = _ask(sessions, tenant, requester, school=s1)
    sup.run(sessions, approvals.decide_approval_request, _ctx(tenant, a1), request_id=ok.id, decision=APPROVED)
    sup.sql(sessions, "UPDATE approval_request SET expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND"
            " WHERE id = :i", i=ok.id)
    with pytest.raises(Conflict):
        sup.run(sessions, approvals.mark_approval_executed, _ctx(tenant, a1), request_id=ok.id)
    assert _scalar(sessions, "SELECT executed_at FROM approval_request WHERE id = :i", i=ok.id) is None

    # Rejected and cancelled requests can never be executed.
    rej = _ask(sessions, tenant, requester, school=s1)
    sup.run(sessions, approvals.decide_approval_request, _ctx(tenant, a1), request_id=rej.id, decision=REJECTED)
    can = _ask(sessions, tenant, requester, school=s1)
    sup.run(sessions, approvals.cancel_approval_request, _ctx(tenant, requester), request_id=can.id)
    for dead in (rej, can):
        with pytest.raises(Conflict):
            sup.run(sessions, approvals.mark_approval_executed, _ctx(tenant, a1), request_id=dead.id)

    # An inactive organization decides, cancels and executes nothing.
    live = _ask(sessions, tenant, requester, school=s1)
    done = _ask(sessions, tenant, requester, school=s1)
    sup.run(sessions, approvals.decide_approval_request, _ctx(tenant, a1), request_id=done.id, decision=APPROVED)
    sup.sql(sessions, "UPDATE organization SET status = 'INACTIVE' WHERE id = :i", i=org)
    with pytest.raises(Conflict):
        sup.run(sessions, approvals.decide_approval_request, _ctx(tenant, a1), request_id=live.id, decision=APPROVED)
    with pytest.raises(Conflict):
        sup.run(sessions, approvals.cancel_approval_request, _ctx(tenant, requester), request_id=live.id)
    with pytest.raises(Conflict):
        sup.run(sessions, approvals.mark_approval_executed, _ctx(tenant, a1), request_id=done.id)
    with pytest.raises(Conflict):
        _ask(sessions, tenant, requester, school=s1)


def test_f03_concurrent_decisions_and_executions_have_one_winner(
    sessions: Sessions, approval_policy
) -> None:
    tenant, requester, a1, _, _ = _world(sessions)
    s1 = tenant.schools[0]
    admin = tenant.admin
    req = _ask(sessions, tenant, requester, school=s1)
    outcomes = sup.race(
        [
            lambda: sup.run(sessions, approvals.decide_approval_request, _ctx(tenant, a1),
                            request_id=req.id, decision=APPROVED),
            lambda: sup.run(sessions, approvals.decide_approval_request, _ctx(tenant, admin),
                            request_id=req.id, decision=REJECTED),
            lambda: sup.run(sessions, approvals.decide_approval_request, _ctx(tenant, a1),
                            request_id=req.id, decision=APPROVED),
        ]
    )
    assert outcomes.count("saved") == 1 and outcomes.count("Conflict") == 2, outcomes
    rows = sup.sql(sessions, "SELECT decision FROM approval_decision WHERE approval_request_id = :i", i=req.id)
    assert len(rows) == 1  # append-only history has the single decision

    final = _scalar(sessions, "SELECT status FROM approval_request WHERE id = :i", i=req.id)
    if final == APPROVED:
        runs = sup.race([lambda: sup.run(sessions, approvals.mark_approval_executed,
                                         _ctx(tenant, a1), request_id=req.id)] * 4)
        assert runs.count("saved") == 1 and runs.count("Conflict") == 3, runs
        assert _scalar(sessions, "SELECT COUNT(*) FROM approval_decision WHERE approval_request_id = :i"
                       " AND decision = 'EXECUTED'", i=req.id) == 1


def test_f05_listing_visibility_status_and_pagination_are_done_in_sql(
    sessions: Sessions, approval_policy
) -> None:
    tenant, requester, a1, a2, outsider = _world(sessions)
    s1, s2 = tenant.schools
    mine = [_ask(sessions, tenant, requester, school=s1) for _ in range(3)]
    other_school = [_ask(sessions, tenant, requester, school=s2) for _ in range(2)]
    tenant_wide = _ask(sessions, tenant, requester)
    everyone = sorted([r.id for r in (*mine, *other_school, tenant_wide)], reverse=True)

    def ids(person, **kw):
        rows, total = sup.run(sessions, approvals.list_approval_requests, _ctx(tenant, person), **kw)
        return [r.id for r in rows], total

    # Requester sees their own; the school-1 approver only school-1; admin everything.
    assert ids(requester) == (everyone, 6)
    assert ids(a1) == (sorted([r.id for r in mine], reverse=True), 3)
    assert ids(a2) == (sorted([r.id for r in other_school], reverse=True), 2)
    got, total = ids(tenant.admin)
    assert (got, total) == (everyone, 6)
    with pytest.raises(AccessDenied):  # a member with no authority sees no inbox at all
        ids(outsider)

    # Pagination: stable order, correct totals that never count hidden rows, boundaries.
    page1, t1 = ids(requester, limit=4, offset=0)
    page2, t2 = ids(requester, limit=4, offset=4)
    assert page1 + page2 == everyone and t1 == t2 == 6
    assert ids(requester, limit=4, offset=6) == ([], 6)
    assert ids(a1, limit=2, offset=2) == ([sorted([r.id for r in mine], reverse=True)[2]], 3)
    assert ids(a1, school_id=s2.id) == ([], 0)  # a filter cannot widen visibility
    approved, _ = ids(tenant.admin, status="APPROVED")
    assert approved == []
    sup.run(sessions, approvals.decide_approval_request, _ctx(tenant, a1),
            request_id=mine[0].id, decision=APPROVED)
    assert ids(tenant.admin, status="APPROVED") == ([mine[0].id], 1)
    assert ids(tenant.admin, status="PENDING")[1] == 5
    with pytest.raises(InvalidInput):
        ids(a1, limit=0)

    # A revoked membership loses the inbox immediately.
    sup.sql(sessions, "UPDATE organization_membership SET membership_status = 'REVOKED',"
            " revoked_at = UTC_TIMESTAMP(6) WHERE id = :m", m=a1.membership.id)
    with pytest.raises(AccessDenied):
        ids(a1)

    # HTTP envelope unchanged: items/total/limit/offset, effective status.
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, requester.user_id, "f05"))
    r = client.get(f"/api/v1/organizations/{tenant.organization.id}/approvals?limit=2&offset=1")
    assert r.status_code == 200
    assert set(r.json()) == {"items", "total", "limit", "offset"} and r.json()["total"] == 6
    assert client.get(f"/api/v1/organizations/{tenant.organization.id}/approvals?limit=101").status_code == 422


def test_f02_f03_http_flow_reports_effective_status_and_history(
    sessions: Sessions, approval_policy
) -> None:
    tenant, requester, a1, _, _ = _world(sessions)
    org = tenant.organization.id
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, requester.user_id, "h-req"))
    body = {"request_type": "TEST_SCHOOL_CHANGE", "target_kind": "TEST_TARGET",
            "requested_action": "TEST_CHANGE", "reason": "r", "scope_type": "TENANT"}
    types = client.get(f"/api/v1/organizations/{org}/approvals/types").json()
    assert [t["request_type"] for t in types["items"]] == ["TEST_SCHOOL_CHANGE"]
    created = client.post(f"/api/v1/organizations/{org}/approvals", json=body,
                          headers={"Idempotency-Key": "i1"})
    assert created.status_code == 201 and created.json()["required_permission"] == "school.manage"
    rid = created.json()["id"]
    assert client.post(f"/api/v1/organizations/{org}/approvals", json=body,
                       headers={"Idempotency-Key": "i1"}).json()["id"] == rid
    sup.sql(sessions, "UPDATE approval_request SET expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 MINUTE"
            " WHERE id = :i", i=rid)
    detail = client.get(f"/api/v1/organizations/{org}/approvals/{rid}").json()
    assert detail["request"]["status"] == "EXPIRED"


# ------------------------------------------------------------------ F-08 support


def test_f08_support_grant_retry_is_safe_and_revocation_keeps_its_actions(
    sessions: Sessions,
) -> None:
    tenant = sup.make_tenant(sessions, "Support")
    operator = sup.security_operator(sessions)
    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "f08"))
    org = tenant.organization.id
    body = {"operator_user_id": operator.actor_user_id, "reason": "Fix", "actions": ["school.view"],
            "scope_type": "TENANT",
            "expires_at": (datetime.now(UTC) + timedelta(hours=3)).isoformat()}
    url = f"/api/v1/organizations/{org}/support-grants"
    one = client.post(url, json=body, headers={"Idempotency-Key": "g1"})
    two = client.post(url, json=body, headers={"Idempotency-Key": "g1"})
    assert one.status_code == two.status_code == 201 and one.json()["id"] == two.json()["id"]
    assert client.get(url).json()["total"] == 1
    other_key = client.post(url, json=body, headers={"Idempotency-Key": "g2"})
    assert other_key.json()["id"] != one.json()["id"]  # a genuinely new decision is a new grant
    revoked = client.post(f"{url}/{one.json()['id']}/revoke")
    assert revoked.json()["actions"] == ["school.view"] and revoked.json()["status"] == "REVOKED"
    # A retry after revocation returns the same (revoked) grant; it never silently re-grants.
    again = client.post(url, json=body, headers={"Idempotency-Key": "g1"})
    assert again.json()["id"] == one.json()["id"] and again.json()["status"] == "REVOKED"
    # Self-grant by an operator is refused, whatever the key.
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, operator.actor_user_id, "op"))
    refused = client.post(url, json=body, headers={"Idempotency-Key": "g9"})
    assert refused.status_code == 403
    assert client.get(url).status_code == 403


# ------------------------------------------------------------------- F-06 schools


def test_f06_school_api_lists_gets_and_creates_within_tenant_and_scope(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Schools")
    other = sup.make_tenant(sessions, "Rival")
    org = tenant.organization.id
    principal = sup.make_principal(sessions, tenant, "pr", 0)  # school 1 only
    client = _client_for(sessions)
    base = f"/api/v1/organizations/{org}/schools"

    assert client.get(base).status_code == 401  # no session
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "adm"))
    listed = client.get(base)
    assert listed.status_code == 200
    assert [s["school_code"] for s in listed.json()["items"]] == ["S1", "S2"]
    assert listed.json()["total"] == 2 and set(listed.json()) == {"items", "total", "limit", "offset"}
    page = client.get(f"{base}?limit=1&offset=1").json()
    assert [s["school_code"] for s in page["items"]] == ["S2"] and page["total"] == 2

    created = client.post(base, json={"school_code": "S3", "legal_name": "Three", "display_name": "Three"})
    assert created.status_code == 201 and created.json()["organization_id"] == org
    assert client.post(base, json={"school_code": "S3", "legal_name": "x", "display_name": "x"}).status_code == 409
    assert client.get(f"{base}/{created.json()['id']}").json()["school_code"] == "S3"
    assert client.get(f"{base}/999999").status_code == 404
    assert client.post(base, json={"school_code": "S4", "legal_name": "x", "display_name": "x",
                                   "organization_id": other.organization.id}).status_code == 422

    # CSRF is required on the mutation.
    raw = _client_for(sessions, auto_csrf=False)
    raw.cookies.set("school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "adm2"))
    assert raw.post(base, json={"school_code": "S9", "legal_name": "x", "display_name": "x"}).status_code == 403

    # A school-level user sees only their school and cannot create one.
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, principal.user_id, "pr"))
    mine = client.get(base).json()
    assert [s["school_code"] for s in mine["items"]] == ["S1"] and mine["total"] == 1
    assert client.get(f"{base}/{tenant.schools[1].id}").status_code in (403, 404)
    assert client.post(base, json={"school_code": "S8", "legal_name": "x", "display_name": "x"}).status_code == 403

    # Other tenants: nothing, whether listing, reading or writing.
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, other.admin.user_id, "rival"))
    assert client.get(base).status_code in (403, 404)
    assert client.get(f"{base}/{tenant.schools[0].id}").status_code in (403, 404)
    assert client.post(base, json={"school_code": "X", "legal_name": "x", "display_name": "x"}).status_code in (403, 404)

    # Platform operators use a support grant, never the tenant school routes.
    operator = sup.security_operator(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, operator.actor_user_id, "op"))
    assert client.get(base).status_code == 403


def test_f06_standalone_school_api_and_me_report_organization_type(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "TrustMe")
    org, school = _onboard(sessions, "me")
    principal = sup.appoint_admin(sessions, org.id, "head")
    client = _client_for(sessions)

    client.cookies.set("school_erp_session", _bind_and_issue(sessions, principal.user_id, "head"))
    base = f"/api/v1/organizations/{org.id}/schools"
    assert client.get(base).json()["total"] == 1
    again = client.post(base, json={"school_code": "TWO", "legal_name": "Two", "display_name": "Two"})
    assert again.status_code == 409  # single-school rule, through the HTTP contract
    me = client.get("/api/v1/auth/me").json()
    assert [(m["organization_id"], m["organization_type"]) for m in me["memberships"]] == [
        (org.id, "STANDALONE_SCHOOL")
    ]
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "tm"))
    me = client.get("/api/v1/auth/me").json()
    assert me["memberships"][0]["organization_type"] == "TRUST"
    assert school.id  # the standalone school exists independently of the session
