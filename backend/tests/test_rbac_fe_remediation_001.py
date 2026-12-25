"""RBAC-FE-REMEDIATION-001: the narrow reads and actions added for the RBAC screens."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from org_support import Sessions, make_person, make_role, run, sql, tenant_context
from test_rbac_dbbe_001_authorization import ADMIN_PERMS, World

from app.authz import delegations as del_service
from app.authz import overrides as ov_service
from app.authz import service as authz_service
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations import members as member_service
from app.organizations import roles as role_service
from app.teaching import contacts

pytestmark = pytest.mark.integration


def _read(w: World, function, *args, **kwargs):
    with w.sessions() as s, s.begin():
        return function(s, *args, **kwargs)


def _as(w: World, function, person=None, **kwargs):
    """A ``*_for_user`` service, as the Trust administrator or a named person."""
    user = w.root.actor_user_id if person is None else person.user_id
    organization = w.org
    if getattr(function, "requires_authority", False):
        return run(w.sessions, function, actor_user_id=user, organization_id=organization, **kwargs)
    with w.sessions() as s:
        return function(s, user, organization, **kwargs)


def test_school_role_viewers_read_their_duty_rules(sessions: Sessions):
    w = World(sessions, "RM1")
    viewer = w.person("viewer", ("role.view",), w.a)
    for code, a, b in (("SCHOOLPAIR", "student.view", "academic.view"), ("TRUSTPAIR", "trust_legal.view", "trust_legal.manage")):
        run(sessions, ov_service.create_sod_rule, w.root, rule_code=code, display_name=code, description=code,
            permission_a_code=a, permission_b_code=b, severity="ADVISORY")
    narrowed = _read(w, ov_service.list_sod_rules, w.ctx(viewer), school_id=w.a.id)
    assert [r["rule_code"] for r in narrowed] == ["SCHOOLPAIR"]
    assert {r["rule_code"] for r in _read(w, ov_service.list_sod_rules, w.root)} >= {"SCHOOLPAIR", "TRUSTPAIR"}
    for kwargs in ({}, {"school_id": w.b.id}):
        with pytest.raises(AccessDenied):
            _read(w, ov_service.list_sod_rules, w.ctx(viewer), **kwargs)
    with pytest.raises(NotFound):
        _read(w, ov_service.list_sod_rules, w.root, school_id=w.a.id + 10_000)


def test_customized_copy_keeps_provenance_and_the_granting_ceiling(sessions: Sessions):
    w = World(sessions, "RM2")
    source = make_role(sessions, w.tenant, "SOURCE", ("school.view", "academic.view"))
    copy = run(sessions, authz_service.copy_existing_role, w.root, source_role_id=source.id,
               role_code="CUSTOM", display_name="Custom", scope=source_scope(), school_id=None,
               override_permissions=["school.view", "policy.view"])
    stored = dict(sql(sessions, "SELECT id, source_role_id FROM role WHERE id IN (:a, :b)", a=copy.id, b=source.id))
    assert stored == {copy.id: source.id, source.id: None}
    codes = lambda rid: {c for (c,) in sql(sessions, "SELECT p.code FROM role_permission rp JOIN permission p ON p.id = rp.permission_id WHERE rp.role_id = :r AND rp.grant_status = 'ACTIVE'", r=rid)}
    assert codes(copy.id) == {"school.view", "policy.view"}
    assert codes(source.id) == {"school.view", "academic.view"}
    plain = run(sessions, authz_service.copy_existing_role, w.root, source_role_id=source.id,
                role_code="PLAIN", display_name="Plain", scope=source_scope(), school_id=None)
    assert codes(plain.id) == codes(source.id)
    limited = w.person("maker", ("role.manage", "role.view", "school.view", "academic.view"), trust=True)
    with pytest.raises(AccessDenied):
        run(sessions, authz_service.copy_existing_role, tenant_context(w.org, limited.user_id),
            source_role_id=source.id, role_code="OVER", display_name="Over",
            scope=source_scope(), school_id=None, override_permissions=["policy.view"])


def source_scope():
    from app.authz.context import ScopeType

    return ScopeType.TENANT


def test_counts_and_states_follow_the_assignment_lifecycle(sessions: Sessions):
    w = World(sessions, "RM3")
    role = make_role(sessions, w.tenant, "COUNTED", ("school.view",))
    from org_support import give

    people = {name: make_person(sessions, w.tenant, name) for name in ("now", "later", "over", "there")}
    rows = {name: give(sessions, w.root, person, role, school=w.b if name == "there" else w.a)
            for name, person in people.items()}
    sql(sessions, "UPDATE role_assignment SET starts_at = UTC_TIMESTAMP(6) + INTERVAL 1 DAY WHERE id = :i", i=rows["later"].id)
    sql(sessions, "UPDATE role_assignment SET starts_at = UTC_TIMESTAMP(6) - INTERVAL 2 DAY, ends_at = UTC_TIMESTAMP(6) - INTERVAL 1 DAY WHERE id = :i", i=rows["over"].id)

    def count(**kwargs):
        return _as(w, role_service.get_role_for_user, role_id=role.id, **kwargs)["active_assignment_count"]

    assert count() == 2 and count(school_id=w.a.id) == 1
    listed, _ = _as(w, role_service.list_roles_for_user, limit=100)
    assert next(r for r in listed if r["id"] == role.id)["active_assignment_count"] == 2
    assignments, _ = _as(w, role_service.list_role_assignments_for_user, role_id=role.id)
    assert {a.id: a.effective_state for a in assignments} == {
        rows["now"].id: "ACTIVE", rows["later"].id: "SCHEDULED",
        rows["over"].id: "EXPIRED", rows["there"].id: "ACTIVE",
    }
    scopes = {p["code"]: p["resource_scopes"] for p in _as(w, role_service.list_permissions_for_user)}
    assert scopes["academic.view"] == ["ACADEMIC_YEAR", "DEPARTMENT"]
    assert scopes["campus.view"] == ["CAMPUS"] and scopes["school.view"] == []


def test_listed_revocability_is_the_revocation_rule(sessions: Sessions):
    w = World(sessions, "RM4")
    grantor = w.person("grantor", ADMIN_PERMS, w.a)
    reader = w.person("reader", ("role.view",), w.a)
    colleague = w.person("colleague", ("school.view",), w.a)
    own = w.grant(grantor, colleague)
    trust = w.grant(None, colleague, context=w.root, permission_code="school.view")

    def can(context):
        return {r["id"]: r["can_revoke"] for r in _read(w, del_service.list_delegations, context, school_id=w.a.id)}

    assert can(w.ctx(grantor)) == {own["id"]: True, trust["id"]: False}
    assert can(w.ctx(reader)) == {own["id"]: False, trust["id"]: False}
    assert can(w.root)[own["id"]] is True and can(w.root)[trust["id"]] is True
    with pytest.raises(AccessDenied):
        w.revoke(w.ctx(reader), own)
    with pytest.raises(AccessDenied):
        w.revoke(w.ctx(grantor), trust)


def test_work_contact_is_read_back_by_its_maintainers_only(sessions: Sessions):
    w = World(sessions, "RM5")
    admin = w.person("tadmin", ("teaching_assignment.manage",), w.a)
    staff = w.person("staff", ("school.view",), w.a)
    target = {"school_id": w.a.id, "membership_id": staff.membership.id}
    run(sessions, contacts.set_work_contact, w.ctx(admin), work_email="a@school.example", work_phone=None, **target)
    assert _read_own(w, contacts.get_work_contact, w.ctx(admin), **target) == {
        "membership_id": staff.membership.id, "work_email": "a@school.example", "work_phone": None,
    }
    with pytest.raises(AccessDenied):
        _read_own(w, contacts.get_work_contact, w.ctx(staff), **target)
    with pytest.raises((AccessDenied, NotFound)):
        _read_own(w, contacts.get_work_contact, w.ctx(admin, w.b), school_id=w.b.id, membership_id=staff.membership.id)


def _read_own(w: World, function, *args, **kwargs):
    with w.sessions() as s:
        return function(s, *args, **kwargs)


def test_suspension_restoration_and_removal_preview(sessions: Sessions):
    w = World(sessions, "RM6")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    worker = w.person("worker", ("school.view", "academic.view"), w.a, w.b)
    reader = w.person("reader", ("membership.view",), trust=True)
    given = w.grant(admin, worker)
    member = worker.membership.id
    run(sessions, ov_service.grant_permission_override, w.root, membership_id=member,
        permission_code="policy.view", effect="ALLOW", scope_type="SCHOOL", school_id=w.a.id, reason="extra")

    at_school = _read_own(w, member_service.preview_member_removal_for_user,
                          actor_user_id=w.root.actor_user_id, organization_id=w.org,
                          membership_id=member, school_id=w.a.id)
    assert (at_school["role_assignments"], at_school["personal_additions"], at_school["delegations"]) == (1, 1, 1)
    assert at_school["blockers"] == []
    whole = _read_own(w, member_service.preview_member_removal_for_user,
                      actor_user_id=w.root.actor_user_id, organization_id=w.org, membership_id=member)
    assert whole["role_assignments"] == 2
    with pytest.raises(AccessDenied):
        _read_own(w, member_service.preview_member_removal_for_user,
                  actor_user_id=reader.user_id, organization_id=w.org, membership_id=member)

    version = sql(sessions, "SELECT row_version FROM organization_membership WHERE id = :i", i=member)[0][0]
    change = lambda actor, suspend, v: run(sessions, member_service.set_member_suspension_for_user,
        actor_user_id=actor, organization_id=w.org, membership_id=member, suspend=suspend, expected_row_version=v)
    with pytest.raises(AccessDenied):
        change(reader.user_id, True, version)
    with pytest.raises(Conflict):
        change(worker.user_id if False else w.root.actor_user_id, False, version)
    assert w.allows(worker, code="academic.view")
    suspended = change(w.root.actor_user_id, True, version)
    assert suspended["membership_status"] == "SUSPENDED" and not w.allows(worker, code="academic.view")
    assert w.listed(given)["effective_state"] == "INEFFECTIVE"
    # A delegation revoked while suspended stays revoked; restoring revives only what is still valid.
    w.revoke(w.root, w.listed(given))
    restored = change(w.root.actor_user_id, False, suspended["row_version"])
    assert restored["membership_status"] == "ACTIVE" and w.allows(worker, code="academic.view")
    assert w.listed(given)["effective_state"] == "REVOKED"

    run(sessions, member_service.remove_school_staff_for_user, actor_user_id=w.root.actor_user_id,
        organization_id=w.org, school_id=w.a.id, membership_id=member)
    after = _read_own(w, member_service.preview_member_removal_for_user,
                      actor_user_id=w.root.actor_user_id, organization_id=w.org,
                      membership_id=member, school_id=w.a.id)
    assert (after["role_assignments"], after["personal_additions"], after["delegations"]) == (0, 0, 0)
    assert after["blockers"]
    assert w.allows(worker, school=w.b, code="academic.view")

    root_member = sql(sessions, "SELECT id, row_version FROM organization_membership WHERE organization_id = :o AND user_id = :u", o=w.org, u=w.root.actor_user_id)[0]
    with pytest.raises(Conflict):
        run(sessions, member_service.set_member_suspension_for_user, actor_user_id=w.root.actor_user_id,
            organization_id=w.org, membership_id=root_member[0], suspend=True, expected_row_version=root_member[1])


def test_audit_filters_by_actor_and_institution_date(sessions: Sessions):
    w = World(sessions, "RM7")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    colleague = w.person("colleague", ("school.view",), w.a)
    row = w.grant(admin, colleague)
    # 18:30 UTC is midnight in India: one second either side belongs to different dates.
    event = sql(sessions, "SELECT id FROM audit_event WHERE subject_kind = 'permission_delegation' AND subject_id = :i", i=row["id"])[0][0]

    def search(**kwargs):
        items, _ = _read(w, del_service.search_authorization_audit, w.root,
                         subject_type="permission_delegation", **kwargs)
        return [i["id"] for i in items]

    for stamp, day in (("2026-03-09 18:29:59", date(2026, 3, 9)), ("2026-03-09 18:30:00", date(2026, 3, 10))):
        sql(sessions, "UPDATE audit_event SET occurred_at = :t WHERE id = :i", t=stamp, i=event)
        other = date(2026, 3, 19) - timedelta(days=day.day)
        assert search(from_date=day, to_date=day) == [event]
        assert search(from_date=other, to_date=other) == []
    assert search(actor_user_id=admin.user_id) == [event]
    assert search(actor_user_id=colleague.user_id) == []
    with pytest.raises(InvalidInput):
        search(from_date=date(2026, 3, 10), to_date=date(2026, 3, 9))
