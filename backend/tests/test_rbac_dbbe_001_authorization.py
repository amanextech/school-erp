"""RBAC-DB-BE-REMEDIATION-001, Package A: G-07, G-08, G-14..G-19 (PO-1..PO-19).

Each test states the approved behaviour. Run against the code as it stood before the
remediation, they reproduce the defects.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from org_support import (
    Sessions,
    give,
    make_person,
    make_role,
    make_tenant,
    race,
    run,
    school_context,
    sql,
)
from test_trust_api import _bind_and_issue, _client_for

from app.authz import delegations as del_service
from app.authz import overrides as ov_service
from app.authz import service as authz_service
from app.authz.access import resolve
from app.errors import AccessDenied, Conflict, NotFound

pytestmark = pytest.mark.integration

PERM = "campus.view"
ADMIN_PERMS = ("school.view", PERM, "role.view", "role.assign")
PLAIN_PERMS = ("school.view", PERM)


def _hours(n: float) -> datetime:
    return datetime.now(UTC) + timedelta(hours=n)


class World:
    """One Trust, two Schools, and people with exactly the authority a test names."""

    def __init__(self, sessions: Sessions, label: str):
        self.sessions = sessions
        self.tenant = make_tenant(sessions, label)
        self.org = self.tenant.organization.id
        self.a, self.b = self.tenant.schools[0], self.tenant.schools[1]
        self.root = self.tenant.admin.context
        self._n = 0
        self.assignments: dict[str, object] = {}

    def person(self, name: str, permissions=("school.view",), *schools, trust=False):
        """A member with one role, held at each named School (or Trust-wide)."""
        person = make_person(self.sessions, self.tenant, name)
        role = make_role(self.sessions, self.tenant, f"{name.upper()}_ROLE", permissions)
        for school in schools:
            self.assignments[name] = give(self.sessions, self.root, person, role, school=school)
        if trust:
            self.assignments[name] = give(self.sessions, self.root, person, role)
        return person

    def principal(self, name: str, school, permissions=ADMIN_PERMS, **dates):
        person = make_person(self.sessions, self.tenant, name)
        role = make_role(self.sessions, self.tenant, f"{name.upper()}_ROLE", permissions)
        self.assignments[name] = give(
            self.sessions, self.root, person, role, school=school, is_governing_principal=True, **dates
        )
        return person

    def ctx(self, person, school=None):
        return school_context(self.org, person.user_id, (school or self.a).id)

    def grant(self, grantor, recipient, **kwargs):
        context = kwargs.pop("context", None) or self.ctx(grantor)
        values = {
            "permission_code": PERM,
            "scope_type": "SCHOOL",
            "school_id": self.a.id,
            "reason": "cover",
            "ends_at": _hours(4),
        }
        values.update(kwargs)
        return run(
            self.sessions,
            del_service.grant_delegation,
            context,
            recipient_membership_id=recipient.membership.id,
            **values,
        )

    def revoke(self, context, row, **kwargs):
        return run(
            self.sessions,
            del_service.revoke_delegation,
            context,
            delegation_id=row["id"],
            expected_row_version=row["row_version"],
            reason="no longer needed",
            **kwargs,
        )

    def allows(self, person, school=None, code=PERM) -> bool:
        school = school or self.a
        with self.sessions() as s, s.begin():
            return resolve(s, self.ctx(person, school)).allows(code, school.id)

    def listed(self, row) -> dict:
        with self.sessions() as s, s.begin():
            items = del_service.list_delegations(s, self.root, include_revoked=True)
        return next(item for item in items if item["id"] == row["id"])

    def client(self, user_id: int, tag: str):
        client = _client_for(self.sessions)
        client.cookies.set("school_erp_session", _bind_and_issue(self.sessions, user_id, tag))
        return client


# -- G-17: who may create ------------------------------------------------------


@pytest.mark.parametrize("continuing", [False, True])
def test_holder_without_access_administration_cannot_delegate(sessions: Sessions, continuing):
    w = World(sessions, f"G17n{int(continuing)}")
    holder = w.person("holder", PLAIN_PERMS, w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    extra = {"is_continuing": True, "ends_at": None} if continuing else {}
    with pytest.raises(AccessDenied):
        w.grant(holder, recipient, **extra)


def test_administrator_needs_the_permission_itself(sessions: Sessions):
    w = World(sessions, "G17p")
    admin = w.person("dadmin", ("school.view", "role.view", "role.assign"), w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    with pytest.raises(AccessDenied):
        w.grant(admin, recipient)


def test_eligible_administrator_delegates_temporary_scheduled_and_continuing(sessions: Sessions):
    w = World(sessions, "G17ok")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    first = w.person("first", ("school.view",), w.a)
    second = w.person("second", ("school.view",), w.a)
    third = w.person("third", ("school.view",), w.a)
    assert w.grant(admin, first)["effective_state"] == "ACTIVE"
    assert w.grant(admin, second, starts_at=_hours(1), ends_at=_hours(5))["effective_state"] == "SCHEDULED"
    assert w.grant(admin, third, is_continuing=True, ends_at=None)["effective_state"] == "ACTIVE"
    assert w.allows(first) and w.allows(third) and not w.allows(second)


def test_delegation_derived_administration_does_not_count(sessions: Sessions):
    """A time-limited appointment by a time-limited administrator is derived authority."""
    w = World(sessions, "G17d")
    source = w.person("source", ADMIN_PERMS, w.a)
    derived = make_person(sessions, w.tenant, "derived")
    role = make_role(sessions, w.tenant, "DERIVED_ROLE", ADMIN_PERMS)
    give(sessions, w.root, derived, role, school=w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    assignment = sql(
        sessions,
        "SELECT id FROM role_assignment WHERE membership_id = :m",
        m=derived.membership.id,
    )[0][0]
    sql(
        sessions,
        "INSERT INTO delegation_source (organization_id, source_assignment_id, dependent_assignment_id)"
        " VALUES (:o, :s, :d)",
        o=w.org,
        s=w.assignments["source"].id,
        d=assignment,
    )
    assert source
    with pytest.raises(AccessDenied):
        w.grant(derived, recipient)


# -- G-16: who may revoke ------------------------------------------------------


def test_revocation_needs_the_grantor_or_role_assign(sessions: Sessions):
    w = World(sessions, "G16")
    grantor = w.person("grantor", ADMIN_PERMS, w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    peer = w.person("peer", PLAIN_PERMS, w.a)
    manager = w.person("manager", ("school.view", PERM, "role.view", "role.manage"), w.a)
    other_admin = w.person("other_admin", ("school.view", "role.assign"), w.a)
    row = w.grant(grantor, recipient)
    for actor in (peer, manager, recipient):
        with pytest.raises(AccessDenied):
            w.revoke(w.ctx(actor), row)
    assert w.revoke(w.ctx(other_admin), row)["status"] == "REVOKED"


def test_grantor_revokes_own_while_associated_and_not_after(sessions: Sessions):
    w = World(sessions, "G16own")
    grantor = w.person("grantor", ADMIN_PERMS, w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    second = w.person("second", ("school.view",), w.a)
    first_row = w.grant(grantor, recipient)
    kept = w.grant(grantor, second, is_continuing=True, ends_at=None)
    assert w.revoke(w.ctx(grantor), first_row)["status"] == "REVOKED"
    sql(sessions, "UPDATE role_assignment SET status = 'REVOKED' WHERE id = :i", i=w.assignments["grantor"].id)
    with pytest.raises(AccessDenied):
        w.revoke(w.ctx(grantor), kept)


def test_school_administrator_cannot_revoke_trust_originated_delegation(sessions: Sessions):
    w = World(sessions, "G16trust")
    trust_admin = w.person("trust_admin", ADMIN_PERMS, trust=True)
    school_admin = w.person("school_admin", ADMIN_PERMS, w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    row = w.grant(trust_admin, recipient)
    with pytest.raises(AccessDenied):
        w.revoke(w.ctx(school_admin), row)
    assert w.revoke(w.root, row)["status"] == "REVOKED"


def test_administrator_of_another_school_cannot_revoke(sessions: Sessions):
    w = World(sessions, "G16other")
    grantor = w.person("grantor", ADMIN_PERMS, w.a)
    stranger = w.person("stranger", ADMIN_PERMS, w.b)
    recipient = w.person("recipient", ("school.view",), w.a)
    row = w.grant(grantor, recipient)
    with pytest.raises(AccessDenied):
        w.revoke(w.ctx(stranger, w.b), row)


# -- G-18 and G-15: association and authority at grant and at use --------------


def test_recipient_must_belong_to_the_school(sessions: Sessions):
    w = World(sessions, "G18r")
    admin = w.person("dadmin", ADMIN_PERMS, trust=True)
    trust_only = w.person("trust_only", ("school.view",), trust=True)
    elsewhere = w.person("elsewhere", ("school.view",), w.b)
    both = w.person("both", ("school.view",), w.a, w.b)
    for outsider in (trust_only, elsewhere):
        with pytest.raises(Conflict):
            w.grant(admin, outsider)
    assert w.grant(admin, both)["effective_state"] == "ACTIVE"
    assert w.allows(both, w.a) and not w.allows(both, w.b)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("UPDATE role_assignment SET status = 'REVOKED' WHERE membership_id = :m", "RECIPIENT_NOT_IN_SCHOOL"),
        (
            "UPDATE role_assignment SET starts_at = UTC_TIMESTAMP(6) - INTERVAL 2 DAY,"
            " ends_at = UTC_TIMESTAMP(6) - INTERVAL 1 DAY WHERE membership_id = :m",
            "RECIPIENT_NOT_IN_SCHOOL",
        ),
        (
            "UPDATE role SET status = 'INACTIVE' WHERE id IN"
            " (SELECT role_id FROM role_assignment WHERE membership_id = :m)",
            "RECIPIENT_NOT_IN_SCHOOL",
        ),
        ("UPDATE organization_membership SET membership_status = 'SUSPENDED' WHERE id = :m", "RECIPIENT_INACTIVE"),
    ],
    ids=["revoked", "expired", "role-inactive", "suspended"],
)
def test_delegation_stops_when_the_recipient_leaves(sessions: Sessions, change, reason):
    w = World(sessions, f"G18x{len(change)}")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    row = w.grant(admin, recipient, is_continuing=True, ends_at=None)
    assert w.allows(recipient)
    sql(sessions, change, m=recipient.membership.id)
    assert not w.allows(recipient)
    listed = w.listed(row)
    assert listed["status"] == "ACTIVE"
    assert listed["effective_state"] == "INEFFECTIVE"
    assert listed["ineffective_reason"] == reason


@pytest.mark.parametrize("continuing", [False, True])
@pytest.mark.parametrize("loses", ["role.assign", PERM])
def test_delegation_stops_when_the_grantor_loses_authority(sessions: Sessions, continuing, loses):
    w = World(sessions, f"G18g{int(continuing)}{len(loses)}")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    extra = {"is_continuing": True, "ends_at": None} if continuing else {}
    row = w.grant(admin, recipient, **extra)
    assert w.allows(recipient)
    sql(
        sessions,
        "UPDATE role_permission rp JOIN permission p ON p.id = rp.permission_id"
        " JOIN role_assignment ra ON ra.role_id = rp.role_id"
        " SET rp.grant_status = 'REVOKED' WHERE ra.id = :i AND p.code = :c",
        i=w.assignments["dadmin"].id,
        c=loses,
    )
    assert not w.allows(recipient)
    assert w.listed(row)["ineffective_reason"] == "GRANTOR_AUTHORITY_LOST"


def test_denying_the_grantor_stops_the_delegation(sessions: Sessions):
    w = World(sessions, "G18deny")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    row = w.grant(admin, recipient)
    run(
        sessions,
        ov_service.grant_permission_override,
        w.root,
        membership_id=admin.membership.id,
        permission_code=PERM,
        effect="DENY",
        scope_type="SCHOOL",
        school_id=w.a.id,
        reason="restricted",
    )
    assert not w.allows(recipient)
    assert w.listed(row)["ineffective_reason"] == "GRANTOR_AUTHORITY_LOST"


# -- G-18: acting authority and the governing Principal ------------------------


def _acting(w: World, grantor, recipient, represented, **kwargs):
    return w.grant(
        grantor,
        recipient,
        delegation_kind=del_service.ACTING_AUTHORITY,
        acting_for_membership_id=represented.membership.id,
        **kwargs,
    )


def test_acting_authority_represents_only_the_appointed_principal(sessions: Sessions):
    w = World(sessions, "G18a")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    colleague = w.person("colleague", ADMIN_PERMS, w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    with pytest.raises(Conflict):  # nobody is appointed
        _acting(w, admin, recipient, colleague)
    head = w.principal("head", w.a)
    with pytest.raises(Conflict):
        _acting(w, admin, recipient, colleague)
    row = _acting(w, admin, recipient, head)
    assert w.allows(recipient) and not w.allows(recipient, code="role.view")
    sql(sessions, "UPDATE role_assignment SET status = 'REVOKED' WHERE id = :i", i=w.assignments["head"].id)
    assert not w.allows(recipient)
    assert w.listed(row)["ineffective_reason"] == "PRINCIPAL_NOT_APPOINTED"


def test_principal_of_another_school_cannot_be_represented(sessions: Sessions):
    w = World(sessions, "G18o")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    elsewhere = w.principal("elsewhere", w.b)
    with pytest.raises(Conflict):
        _acting(w, admin, recipient, elsewhere)


def test_principal_must_hold_the_permission(sessions: Sessions):
    w = World(sessions, "G18h")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    head = w.principal("head", w.a, permissions=("school.view",))
    with pytest.raises(AccessDenied):
        _acting(w, admin, recipient, head)


def test_contradictory_principal_records_are_refused(sessions: Sessions):
    w = World(sessions, "G18amb")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    head = w.principal("head", w.a)
    row = _acting(w, admin, recipient, head)
    second = w.person("second", ADMIN_PERMS, w.a)
    sql(
        sessions,
        "UPDATE role_assignment SET is_governing_principal = 1 WHERE id = :i",
        i=w.assignments["second"].id,
    )
    assert second
    assert not w.allows(recipient)
    assert w.listed(row)["ineffective_reason"] == "PRINCIPAL_AMBIGUOUS"
    another = w.person("another", ("school.view",), w.a)
    with pytest.raises(Conflict):
        _acting(w, admin, another, head)


# -- PO-17: one governing Principal per School --------------------------------


def _appoint(w: World, name: str, school, **dates):
    person = make_person(w.sessions, w.tenant, name)
    role = make_role(w.sessions, w.tenant, f"{name.upper()}_ROLE", ("school.view",))
    return person, role, give(
        w.sessions, w.root, person, role, school=school, is_governing_principal=True, **dates
    )


def test_overlapping_principals_are_refused(sessions: Sessions):
    w = World(sessions, "PO17")
    _appoint(w, "first", w.a)
    with pytest.raises(Conflict):
        _appoint(w, "second", w.a)
    with pytest.raises(Conflict):
        _appoint(w, "third", w.a, starts_at=_hours(48))


def test_succession_multi_school_and_history_are_preserved(sessions: Sessions):
    w = World(sessions, "PO17ok")
    first, role, row = _appoint(w, "first", w.a, ends_at=_hours(24))
    _appoint(w, "next", w.a, starts_at=_hours(24))
    give(sessions, w.root, first, role, school=w.b, is_governing_principal=True)
    sql(sessions, "UPDATE role_assignment SET status = 'REVOKED' WHERE school_id = :s", s=w.a.id)
    _appoint(w, "replacement", w.a)
    assert sql(
        sessions,
        "SELECT COUNT(*) FROM role_assignment WHERE school_id = :s AND is_governing_principal = 1",
        s=w.a.id,
    )[0][0] == 3


def test_concurrent_appointments_leave_one_principal(sessions: Sessions):
    w = World(sessions, "PO17race")
    jobs = []
    for name in ("left", "right"):
        person = make_person(sessions, w.tenant, name)
        role = make_role(sessions, w.tenant, f"{name.upper()}_ROLE", ("school.view",))
        jobs.append(
            lambda p=person, r=role: give(
                sessions, w.root, p, r, school=w.a, is_governing_principal=True
            )
        )
    assert race(jobs) == ["Conflict", "saved"]


# -- approval delegation -------------------------------------------------------


def test_approval_authority_is_not_delegable_by_an_ordinary_approver(sessions: Sessions):
    from datetime import date

    from app.approvals import service as approval_service
    from app.authz.context import ScopeType

    w = World(sessions, "PO16")
    rule = run(
        sessions,
        approval_service.create_approval_policy_rule,
        w.root,
        scope=ScopeType.SCHOOL,
        school_id=w.a.id,
        rule_code="CAP_RULE",
        target_kind="CAPACITY_PLAN",
        action_code="APPROVE",
        create_permission="academic.manage",
        approve_permission="academic_capacity.approve",
        allow_delegation=True,
        effective_from=date(2026, 1, 1),
        change_reason="delegable",
    )
    run(
        sessions,
        approval_service.activate_approval_policy_rule,
        w.root,
        rule_id=rule.id,
        expected_row_version=rule.row_version,
    )
    perms = ("school.view", "academic.view", "academic_capacity.approve")
    approver = w.person("approver", perms, w.a)
    administrator = w.person("administrator", ("school.view", "role.view", "role.assign"), w.a)
    eligible = w.person("eligible", (*perms, "role.assign"), w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    values = {
        "permission_code": "academic_capacity.approve",
        "delegation_kind": del_service.APPROVAL_AUTHORITY,
        "approval_policy_rule_id": rule.id,
    }
    for actor in (approver, administrator):
        with pytest.raises(AccessDenied):
            w.grant(actor, recipient, **values)
    row = w.grant(eligible, recipient, **values)
    assert row["effective_state"] == "ACTIVE"
    # The approver's own authority to decide is untouched.
    assert w.allows(approver, code="academic_capacity.approve")

    def usable() -> int | None:
        with sessions() as s, s.begin():
            return del_service.find_valid_approval_delegation(
                s, w.org, recipient.user_id, rule=rule, school_id=w.a.id, requester_user_id=0
            )

    assert usable() == row["id"]
    sql(
        sessions,
        "UPDATE role_assignment SET status = 'REVOKED' WHERE membership_id = :m",
        m=recipient.membership.id,
    )
    assert usable() is None


# -- G-19: the revoke routes ---------------------------------------------------


def test_revoke_routes_are_bound_to_kind_and_school(sessions: Sessions):
    w = World(sessions, "G19")
    head = w.principal("head", w.a)
    recipient = w.person("recipient", ("school.view",), w.a)
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    general = w.grant(admin, recipient)
    acting = _acting(w, admin, w.person("second", ("school.view",), w.a), head)
    client = w.client(w.tenant.admin.user_id, "g19")
    base = f"/api/v1/organizations/{w.org}"

    def post(path, row):
        return client.post(
            f"{base}/{path}",
            json={"expected_row_version": row["row_version"], "reason": "wrong route"},
        )

    assert post(f"delegations/{acting['id']}/revoke", acting).status_code == 404
    assert post(f"approval-delegations/{general['id']}/revoke", general).status_code == 404
    assert post(f"schools/{w.a.id}/acting-authority/{general['id']}/revoke", general).status_code == 404
    assert post(f"schools/{w.b.id}/acting-authority/{acting['id']}/revoke", acting).status_code == 404
    assert post(f"schools/{w.a.id}/acting-authority/{acting['id']}/revoke", acting).status_code == 200
    assert post(f"delegations/{general['id']}/revoke", general).status_code == 200


# -- G-07 and G-08: School-owned role lifecycle --------------------------------


def test_school_owned_role_deactivate_inspect_reactivate(sessions: Sessions):
    w = World(sessions, "G07")
    manager = w.person("manager", ("school.view", "role.view", "role.manage"), w.a)
    viewer = w.person("viewer", ("school.view", "role.view"), w.a)
    stranger = w.person("stranger", ("school.view", "role.view", "role.manage"), w.b)
    client = w.client(manager.user_id, "g07")
    base = f"/api/v1/organizations/{w.org}/roles"
    created = client.post(
        base,
        json={"role_code": "OWNED_ROLE", "display_name": "Owned", "permissions": ["school.view"], "scope_type": "SCHOOL", "school_id": w.a.id},
    )
    assert created.status_code == 201, created.text
    role = created.json()

    off = client.patch(
        f"{base}/{role['id']}", json={"expected_row_version": role["row_version"], "status": "INACTIVE"}
    )
    assert off.status_code == 200, off.text
    assert off.json()["status"] == "INACTIVE"
    assert sql(sessions, "SELECT status FROM role WHERE id = :i", i=role["id"])[0][0] == "INACTIVE"

    shown = client.get(f"{base}/{role['id']}", params={"school_id": w.a.id})
    assert shown.status_code == 200, shown.text
    listed = client.get(base, params={"school_id": w.a.id, "limit": 100}).json()["items"]
    assert role["id"] in [item["id"] for item in listed]

    for other, school, tag in ((viewer, w.a, "g07v"), (stranger, w.b, "g07s")):
        response = w.client(other.user_id, tag).get(f"{base}/{role['id']}", params={"school_id": school.id})
        assert response.status_code == 404, response.text

    target = make_person(sessions, w.tenant, "target")
    with pytest.raises(Conflict):
        run(
            sessions,
            authz_service.assign_role,
            w.root,
            membership_id=target.membership.id,
            role_id=role["id"],
            scope=__import__("app.authz.context", fromlist=["ScopeType"]).ScopeType.SCHOOL,
            school_id=w.a.id,
        )

    on = client.patch(
        f"{base}/{role['id']}", json={"expected_row_version": off.json()["row_version"], "status": "ACTIVE"}
    )
    assert on.status_code == 200, on.text
    assert on.json()["status"] == "ACTIVE"


# -- G-14: individual access data stays inside the School ----------------------


def test_school_administrator_sees_only_their_schools_individuals(sessions: Sessions):
    w = World(sessions, "G14")
    admin_a = w.person("admin_a", ("school.view", "role.view"), w.a)
    member_b = w.person("member_b", ("school.view",), w.b)
    both = w.person("both", ("school.view",), w.a, w.b)
    for target, school, scope, reason in (
        (both, w.b, "SCHOOL", "private to B"),
        (both, None, "TENANT", "private to the Trust"),
    ):
        run(
            sessions,
            ov_service.grant_permission_override,
            w.root,
            membership_id=target.membership.id,
            permission_code=PERM,
            effect="ALLOW",
            scope_type=scope,
            school_id=None if school is None else school.id,
            reason=reason,
        )

    def overrides(context, member, school):
        with sessions() as s, s.begin():
            return ov_service.list_permission_overrides(
                s, context, membership_id=member.membership.id, school_id=school.id
            )

    def explain(context, member, school):
        with sessions() as s, s.begin():
            return ov_service.explain_effective_access(
                s, context, membership_id=member.membership.id, permission_code=PERM, school_id=school.id
            )

    for read in (overrides, explain):
        with pytest.raises(NotFound):
            read(w.ctx(admin_a), member_b, w.a)

    [trust_row] = overrides(w.ctx(admin_a), both, w.a)
    assert trust_row["scope_type"] == "TENANT" and trust_row["reason"] is None
    explained = explain(w.ctx(admin_a), both, w.a)
    assert [(o["scope_type"], o["reason"]) for o in explained["allow_overrides"]] == [("TENANT", None)]
    [full] = overrides(w.root, both, w.a)
    assert full["reason"] == "private to the Trust"


def test_delegation_inspection_is_limited_to_the_viewers_school(sessions: Sessions):
    w = World(sessions, "G14d")
    admin_b = w.person("admin_b", ADMIN_PERMS, w.b)
    viewer_a = w.person("viewer_a", ("school.view", "role.view"), w.a)
    member_b = w.person("member_b", ("school.view",), w.b)
    w.grant(admin_b, member_b, school_id=w.b.id, context=w.ctx(admin_b, w.b))

    def listed(**kwargs):
        with sessions() as s, s.begin():
            return del_service.list_delegations(s, w.ctx(viewer_a), **kwargs)

    assert listed(school_id=w.a.id) == []
    assert listed(school_id=w.a.id, recipient_membership_id=member_b.membership.id) == []
    for foreign in ({}, {"school_id": w.b.id}, {"recipient_membership_id": member_b.membership.id}):
        with pytest.raises(AccessDenied):
            listed(**foreign)
