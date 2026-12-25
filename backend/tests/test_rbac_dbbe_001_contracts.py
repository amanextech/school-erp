"""RBAC-DB-BE-REMEDIATION-001, Package B: G-03, G-09, G-10, G-11, G-12, G-13."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from org_support import Sessions, give, make_person, run, sql
from sqlalchemy import event
from test_rbac_dbbe_001_authorization import ADMIN_PERMS, PERM, World
from test_rbac_impl_004 import _make_platform_owner

from app.authz import delegations as del_service
from app.authz import overrides as ov_service
from app.authz import service as authz_service
from app.authz.access import resolve
from app.authz.permissions import (
    ACCESS_ADMIN_PERMISSIONS,
    CATALOGUE,
    GOVERNED_APPROVAL_PERMISSIONS,
    RESERVED_GOVERNANCE,
)
from app.entitlements import service as ent_service
from app.entitlements.catalogue import STUDENT_MANAGEMENT
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound, ServiceError
from app.students._scope import begin
from tests.business_date import business_today

pytestmark = pytest.mark.integration


def _hours(n: float) -> datetime:
    return datetime.now(UTC) + timedelta(hours=n)


def _override(w: World, person, code=PERM, effect="ALLOW", **kwargs):
    values = {"scope_type": "SCHOOL", "school_id": w.a.id, "reason": "test"}
    values.update(kwargs)
    return run(
        w.sessions,
        ov_service.grant_permission_override,
        w.root,
        membership_id=person.membership.id,
        permission_code=code,
        effect=effect,
        **values,
    )


def _inventory(w: World, context, person, school=None):
    with w.sessions() as s, s.begin():
        return ov_service.effective_access_inventory(
            s, context, membership_id=person.membership.id, school_id=None if school is None else school.id
        )


# -- G-13 ----------------------------------------------------------------------


def test_override_lifecycle_state_uses_the_authorization_clock(sessions: Sessions):
    w = World(sessions, "B13")
    person = w.person("person", ("school.view",), w.a)
    active = _override(w, person)
    later = _override(w, person, "academic.view", starts_at=_hours(2), ends_at=_hours(3))
    ended = _override(w, person, "policy.view")
    gone = _override(w, person, "branding.view")
    assert active["effective_state"] == "ACTIVE" and later["effective_state"] == "SCHEDULED"
    sql(
        sessions,
        "UPDATE user_permission_override SET starts_at = UTC_TIMESTAMP(6) - INTERVAL 2 DAY,"
        " ends_at = UTC_TIMESTAMP(6) - INTERVAL 1 DAY WHERE id = :i",
        i=ended["id"],
    )
    run(
        sessions,
        ov_service.revoke_permission_override,
        w.root,
        membership_id=person.membership.id,
        override_id=gone["id"],
        expected_row_version=gone["row_version"],
        reason="test",
    )
    before = sql(sessions, "SELECT id, status, updated_at FROM user_permission_override ORDER BY id")
    with sessions() as s, s.begin():
        rows = ov_service.list_permission_overrides(
            s, w.root, membership_id=person.membership.id, school_id=w.a.id, include_revoked=True
        )
    assert {r["id"]: r["effective_state"] for r in rows} == {
        active["id"]: "ACTIVE",
        later["id"]: "SCHEDULED",
        ended["id"]: "EXPIRED",
        gone["id"]: "REVOKED",
    }
    assert before == sql(sessions, "SELECT id, status, updated_at FROM user_permission_override ORDER BY id")


# -- G-11 ----------------------------------------------------------------------


def test_inventory_covers_the_catalogue_and_agrees_with_the_resolver(sessions: Sessions):
    w = World(sessions, "B11")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    person = w.person("person", ("school.view", "academic.view", "policy.view"), w.a, w.b)
    _override(w, person, "branding.view")
    _override(w, person, "policy.view", "DENY")
    w.grant(admin, person)

    inventory = _inventory(w, w.root, person, w.a)
    items = {item["permission_code"]: item for item in inventory["items"]}
    assert inventory["total"] == len(CATALOGUE) == len(items)
    with sessions() as s, s.begin():
        access = resolve(s, w.ctx(person))
    for code, item in items.items():
        assert item["allowed"] == access.allows(code, w.a.id), code
    assert items["branding.view"]["allow_overrides"] and items["branding.view"]["authority_level"] == "SCHOOL"
    assert items["policy.view"]["blocked_reasons"] == ["EXPLICIT_SCHOOL_DENY"]
    assert items[PERM]["delegations"] and items[PERM]["allowed"]
    assert not items[PERM]["independent_allowed"]
    assert items["role.manage"]["authority_level"] == "NONE"

    trust = {i["permission_code"]: i for i in _inventory(w, w.root, person)["items"]}
    assert not trust["academic.view"]["allowed"]
    assert trust["academic.view"]["school_ids"] == sorted([w.a.id, w.b.id])
    single = _inventory(w, w.root, person, w.b)
    assert not {i["permission_code"]: i for i in single["items"]}[PERM]["allowed"]


def test_inventory_query_count_does_not_grow_per_permission(sessions: Sessions):
    w = World(sessions, "B11q")
    person = w.person("person", ("school.view",), w.a)
    count = 0

    def tally(*_args, **_kwargs):
        nonlocal count
        count += 1

    engine = sessions.kw["bind"]
    event.listen(engine, "before_cursor_execute", tally)
    try:
        _inventory(w, w.root, person, w.a)
    finally:
        event.remove(engine, "before_cursor_execute", tally)
    assert 0 < count < 60, count


def test_inventory_is_isolated_by_school_and_reachable_over_http(sessions: Sessions):
    w = World(sessions, "B11i")
    viewer = w.person("viewer", ("school.view", "role.view"), w.a)
    mine = w.person("mine", ("school.view",), w.a)
    theirs = w.person("theirs", ("school.view",), w.b)
    with pytest.raises(NotFound):
        _inventory(w, w.ctx(viewer), theirs, w.a)
    with pytest.raises(AccessDenied):
        _inventory(w, w.ctx(viewer), mine)
    client = w.client(viewer.user_id, "b11")
    base = f"/api/v1/organizations/{w.org}/members"
    ok = client.get(f"{base}/{mine.membership.id}/effective-access-inventory", params={"school_id": w.a.id})
    assert ok.status_code == 200, ok.text
    assert ok.json()["total"] == len(CATALOGUE)
    other = client.get(f"{base}/{theirs.membership.id}/effective-access-inventory", params={"school_id": w.a.id})
    assert other.status_code == 404
    foreign = client.get(f"{base}/{mine.membership.id}/effective-access-inventory", params={"school_id": w.b.id})
    assert foreign.status_code == 403
    one = client.get(
        f"{base}/{mine.membership.id}/effective-access",
        params={"school_id": w.a.id, "permission": "school.view"},
    )
    assert one.status_code == 200 and one.json()["entitlement"]["availability"] == "AVAILABLE"


# -- G-12 ----------------------------------------------------------------------


def test_entitlement_is_reported_beside_permission_and_matches_enforcement(sessions: Sessions):
    platform, _ = _make_platform_owner(sessions, "b12")
    w = World(sessions, "B12")
    person = w.person(
        "person",
        ("school.view", "student.view", "student.manage", "student_consent.record",
         "student_report.export", "student_transfer.decide"),
        w.a,
    )

    def reported(code):
        with sessions() as s, s.begin():
            out = ov_service.explain_effective_access(
                s, w.root, membership_id=person.membership.id, permission_code=code, school_id=w.a.id
            )
        assert out["allowed"] is True, "entitlement must not remove the stored permission"
        return out["entitlement"]["availability"]

    def enforced(code, write) -> bool:
        try:
            with sessions() as s, s.begin():
                begin(s, w.ctx(person), w.org, w.a.id, code, write=write)
            return True
        except ServiceError:
            return False

    # read, write, exempt write, export of history, governed approval
    cases = (
        ("student.view", False),
        ("student.manage", True),
        ("student_consent.record", True),
        ("student_report.export", False),
        ("student_transfer.decide", True),
    )

    def assert_agreement(expected):
        for (code, write), availability in zip(cases, expected, strict=True):
            assert reported(code) == availability, code
            usable = availability == "AVAILABLE" or (availability == "HISTORICAL_READ_ONLY" and not write)
            assert enforced(code, write) is usable, code

    assert_agreement(["BLOCKED"] * 5)
    granted = run(
        sessions,
        ent_service.grant_entitlement,
        platform,
        organization_id=w.org,
        module_code=STUDENT_MANAGEMENT,
        scope_type="TENANT",
        reason="subscribed",
    )
    assert_agreement(["AVAILABLE"] * 5)
    sql(
        sessions,
        "UPDATE organization_module_entitlement SET starts_at = UTC_TIMESTAMP(6) - INTERVAL 2 DAY,"
        " ends_at = UTC_TIMESTAMP(6) - INTERVAL 1 DAY WHERE id = :i",
        i=granted["id"],
    )
    assert_agreement(
        ["HISTORICAL_READ_ONLY", "HISTORICAL_READ_ONLY", "AVAILABLE", "HISTORICAL_READ_ONLY", "HISTORICAL_READ_ONLY"]
    )
    sql(sessions, "UPDATE organization_module_entitlement SET status = 'RESTRICTED' WHERE id = :i", i=granted["id"])
    assert_agreement(["BLOCKED"] * 5)


# -- G-09 ----------------------------------------------------------------------


def _preview(w: World, context, role_id, **kwargs):
    with w.sessions() as s, s.begin():
        return authz_service.preview_role_change_impact(s, context, role_id=role_id, **kwargs)


def _amend(w: World, context, role_id, version, **kwargs):
    return run(
        w.sessions,
        authz_service.update_role_bundle,
        context,
        role_id=role_id,
        expected_row_version=version,
        **kwargs,
    )


def test_preview_refuses_what_amendment_refuses(sessions: Sessions):
    w = World(sessions, "B09")
    manager = w.person("manager", ("school.view", "campus.view", "role.view", "role.manage"), w.a)
    owned = run(
        sessions,
        authz_service.create_role,
        w.root,
        role_code="OWNED",
        display_name="Owned",
        permissions=("school.view",),
        scope=__import__("app.authz.context", fromlist=["ScopeType"]).ScopeType.SCHOOL,
        school_id=w.a.id,
    )
    context = w.ctx(manager)
    refused = {
        "beyond ceiling": ["school.view", "academic.manage"],
        "reserved": ["school.view", "school_principal.manage"],
        "access admin": ["school.view", "role.assign"],
        "trust only": ["school.view", "school.create"],
    }
    for label, permissions in refused.items():
        preview = _preview(w, context, owned.id, proposed_permissions=permissions, school_id=w.a.id)
        assert not preview["can_apply"] and preview["prohibited_or_protected_issues"], label
        with pytest.raises(ServiceError):
            _amend(w, context, owned.id, owned.row_version, permissions=permissions)
    # Read-only, and an allowed change agrees too.
    assert sql(sessions, "SELECT updated_at FROM role WHERE id = :i", i=owned.id)[0][0] == owned.updated_at
    allowed = ["school.view", "campus.view"]
    preview = _preview(w, context, owned.id, proposed_permissions=allowed, school_id=w.a.id)
    assert preview["can_apply"], preview["prohibited_or_protected_issues"]
    _amend(w, context, owned.id, owned.row_version, permissions=allowed)
    with pytest.raises(ServiceError):
        _amend(w, context, owned.id, owned.row_version, permissions=["school.view"])


def test_preview_counts_working_scheduled_and_lapsed_assignments(sessions: Sessions):
    w = World(sessions, "B09c")
    person = w.person("first", ("school.view",), w.a)
    role_id = sql(sessions, "SELECT role_id FROM role_assignment WHERE id = :i", i=w.assignments["first"].id)[0][0]
    later = make_person(sessions, w.tenant, "later")
    lapsed = make_person(sessions, w.tenant, "lapsed")
    from app.authz.models import Role

    with sessions() as s, s.begin():
        role = s.get(Role, role_id)
    give(sessions, w.root, later, role, school=w.a, starts_at=_hours(5))
    old = give(sessions, w.root, lapsed, role, school=w.a, ends_at=_hours(5))
    sql(
        sessions,
        "UPDATE role_assignment SET starts_at = UTC_TIMESTAMP(6) - INTERVAL 2 DAY,"
        " ends_at = UTC_TIMESTAMP(6) - INTERVAL 1 DAY WHERE id = :i",
        i=old.id,
    )
    out = _preview(w, w.root, role_id)
    assert person
    assert (
        out["affected_assignment_count"],
        out["effective_assignment_count"],
        out["scheduled_assignment_count"],
        out["lapsed_assignment_count"],
    ) == (2, 1, 1, 1)


# -- G-10 ----------------------------------------------------------------------


def test_history_filters_by_member_role_and_delegation_within_scope(sessions: Sessions):
    w = World(sessions, "B10")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    person = w.person("person", ("school.view",), w.a)
    other = w.person("other", ("school.view",), w.b)
    auditor = w.person("auditor", ("school.view", "audit.view"), w.a)
    _override(w, person, "academic.view")
    _override(w, other, "academic.view", school_id=w.b.id)
    row = w.grant(admin, person)

    def search(context, **kwargs):
        with sessions() as s, s.begin():
            return del_service.search_authorization_audit(s, context, **kwargs)

    items, total = search(w.root, membership_id=person.membership.id)
    assert total == len(items) >= 3
    assert {i["subject_type"] for i in items} >= {
        "role_assignment", "user_permission_override", "permission_delegation"
    }
    assert [i["id"] for i in items] == sorted((i["id"] for i in items), reverse=True)
    paged = []
    for offset in range(total):
        page, page_total = search(w.root, membership_id=person.membership.id, limit=1, offset=offset)
        assert page_total == total
        paged += page
    assert [i["id"] for i in paged] == [i["id"] for i in items]

    one, count = search(w.root, subject_type="permission_delegation", subject_id=row["id"])
    assert count == 1 and one[0]["subject_id"] == row["id"]
    role_id = sql(sessions, "SELECT role_id FROM role_assignment WHERE id = :i", i=w.assignments["person"].id)[0][0]
    by_role, _ = search(w.root, role_id=role_id)
    assert {i["subject_type"] for i in by_role} >= {"role_assignment"}

    hidden, hidden_total = search(w.ctx(auditor), membership_id=other.membership.id, school_id=w.a.id)
    assert hidden == [] and hidden_total == 0
    with pytest.raises(AccessDenied):
        search(w.ctx(auditor), school_id=w.b.id)
    with pytest.raises(InvalidInput):
        search(w.root, subject_id=row["id"])

    client = w.client(auditor.user_id, "b10")
    response = client.get(
        f"/api/v1/organizations/{w.org}/authorization-audit",
        params={"school_id": w.a.id, "membership_id": person.membership.id, "limit": 1},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["items"]) == 1 and body["total"] > 1


# -- G-03 ----------------------------------------------------------------------


def test_permission_metadata_is_complete_and_matches_enforcement(sessions: Sessions):
    w = World(sessions, "B03")
    client = w.client(w.tenant.admin.user_id, "b03")
    url = f"/api/v1/organizations/{w.org}/permissions"
    body = client.get(url).json()
    items = {item["code"]: item for item in body["items"]}
    assert body["total"] == len(items) == len(CATALOGUE)
    for code, item in items.items():
        assert item["protected_governance"] == (code in RESERVED_GOVERNANCE), code
        assert item["access_administration"] == (code in ACCESS_ADMIN_PERMISSIONS), code
        assert item["governed_approval"] == (code in GOVERNED_APPROVAL_PERMISSIONS), code
        assert (item["scope_applicability"] == "SCHOOL_APPLICABLE") == CATALOGUE[code][1], code
    assert items["student.view"]["module_code"] == STUDENT_MANAGEMENT

    # Static eligibility agrees with what a fully authorized administrator can do.
    recipient = w.person("recipient", ("school.view",), w.a)
    for code, item in items.items():
        if item["scope_applicability"] != "SCHOOL_APPLICABLE":
            continue
        try:
            row = w.grant(None, recipient, context=w.root, permission_code=code)
        except (AccessDenied, Conflict):
            assert item["general_delegation"] != "ELIGIBLE", code
        else:
            assert item["general_delegation"] != "PROHIBITED", code
            w.revoke(w.root, row)


# -- Found while verifying: platform entitlement routes received the token, not the session --


def test_platform_entitlement_routes_receive_the_authenticated_session(sessions: Sessions):
    from test_privacy_legal_001 import _operator

    w = World(sessions, "B12h")
    client = w.client(_operator(sessions, "PLATFORM_OWNER"), "b12h")
    modules = client.get("/api/v1/platform/modules")
    assert modules.status_code == 200, modules.text
    listed = client.get(f"/api/v1/platform/organizations/{w.org}/entitlements")
    assert listed.status_code == 200, listed.text
    ordinary = w.client(w.tenant.admin.user_id, "b12t")
    assert ordinary.get("/api/v1/platform/modules").status_code == 403


# -- Conditions that must be represented rather than assumed -------------------


def test_inventory_states_rule_driven_and_conditional_authority(sessions: Sessions, monkeypatch):
    import dataclasses
    from datetime import date

    from org_support import assign

    from app.approvals import service as approval_service
    from app.authz.context import ScopeType
    from app.organizations import campuses

    w = World(sessions, "B72")
    campus = w.tenant.campuses[0]
    assign(sessions, w.tenant, 0, 0, business_today().isoformat())
    rule = run(
        sessions,
        approval_service.create_approval_policy_rule,
        w.root,
        scope=ScopeType.SCHOOL,
        school_id=w.a.id,
        rule_code="DYN_RULE",
        target_kind="TEST_TARGET",
        action_code="TEST_ACT",
        create_permission="school.view",
        approve_permission="campus.manage",
        allow_delegation=True,
        effective_from=date(2026, 1, 1),
        change_reason="dynamic",
    )
    run(sessions, approval_service.activate_approval_policy_rule, w.root,
        rule_id=rule.id, expected_row_version=rule.row_version)

    body = w.client(w.tenant.admin.user_id, "b72").get(f"/api/v1/organizations/{w.org}/permissions").json()
    item = {i["code"]: i for i in body["items"]}["campus.manage"]
    assert item["governed_approval"] and item["general_delegation"] == "PROHIBITED"
    assert item["approval_delegation"] == "UNDER_APPROVAL_POLICY" and not item["acting_authority_eligible"]

    eligible = w.person("eligible", ("school.view", "campus.manage", "role.assign"), w.a)
    person = w.person("person", ("school.view",), w.a)
    delegation = w.grant(
        eligible, person, permission_code="campus.manage",
        delegation_kind=del_service.APPROVAL_AUTHORITY, approval_policy_rule_id=rule.id,
    )
    _override(w, person, "campus.view", scope_type="CAMPUS", resource_id=campus.id)
    with sessions.kw["info"]["authority"]() as s:
        campuses.grant_campus_administrator_for_user(
            s, actor_user_id=w.tenant.admin.user_id, organization_id=w.org,
            campus_id=campus.id, membership_id=person.membership.id,
        )

    inventory = _inventory(w, w.root, person, w.a)
    items = {i["permission_code"]: i for i in inventory["items"]}
    assert [d["delegation_id"] for d in inventory["approval_delegations"]] == [delegation["id"]]
    assert not items["campus.manage"]["allowed"], "approval authority grants no operation"
    assert [(r["permission_code"], r["effect"], r["resource_id"]) for r in inventory["resource_authority"]] == [
        ("campus.view", "ALLOW", campus.id)
    ]
    assert not items["campus.view"]["allowed"] and items["campus.view"]["authority_level"] == "NONE"
    assert [(c["pathway"], c["campus_id"], c["permission_code"]) for c in inventory["conditional_authority"]] == [
        ("CAMPUS_ADMINISTRATOR", campus.id, "campus.manage"),
        ("CAMPUS_ADMINISTRATOR", campus.id, "campus_assignment.manage"),
    ]


def test_unverified_time_and_inactive_school_are_reported_without_writing(sessions: Sessions, monkeypatch):
    import dataclasses

    w = World(sessions, "B25")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    person = w.person("person", ("school.view",), w.a)
    row = w.grant(admin, person)
    stored = "SELECT status, row_version, updated_at FROM permission_delegation WHERE id = :i"
    before = sql(sessions, stored, i=row["id"])

    def state():
        with sessions() as s, s.begin():
            [item] = del_service.list_delegations(s, w.root)
            allowed = resolve(s, w.ctx(person)).allows(PERM, w.a.id)
        return item["effective_state"], item["ineffective_reason"], allowed

    assert state() == ("ACTIVE", None, True)
    real = del_service.current_marks
    with monkeypatch.context() as patch:
        patch.setattr(del_service, "current_marks", lambda s: dataclasses.replace(real(s), verified=False))
        assert state() == ("UNVERIFIED_TIME", None, False)
    sql(sessions, "UPDATE school SET status = 'INACTIVE' WHERE id = :i", i=w.a.id)
    assert state() == ("INEFFECTIVE", "SCHOOL_INACTIVE", False)
    assert sql(sessions, stored, i=row["id"]) == before
