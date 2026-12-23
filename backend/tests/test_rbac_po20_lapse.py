"""RBAC-PO20-IMPLEMENTATION-001: a continuing delegation never revives after a qualifying loss.

Every authority change goes through the real service; time-driven cases use real elapsed time.
Service calls unless a test says it uses the authenticated HTTP API.
"""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from org_support import (
    Sessions,
    give,
    make_person,
    make_role,
    race,
    review,
    run,
    security_operator,
    sql,
    suspend_account,
    tenant_context,
)
from test_rbac_dbbe_001_authorization import ADMIN_PERMS, PERM, World

from app.approvals import service as approval_service
from app.authn import accounts
from app.authz import clock
from app.authz import delegations as del_service
from app.authz import overrides as ov_service
from app.authz import service as authz_service
from app.authz.context import ScopeType

pytestmark = pytest.mark.integration


def _secs(n: float) -> datetime:
    return datetime.now(UTC) + timedelta(seconds=n)


def _version(w, table, row_id):
    return sql(w.sessions, f"SELECT row_version FROM {table} WHERE id = :i", i=row_id)[0][0]


def _setup(w, **recipient_dates):
    """A Trust-independent School administrator and one continuing delegation."""
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    recipient = w.person("cont", ("school.view",), w.a)
    row = w.grant(admin, recipient, is_continuing=True, ends_at=None, **recipient_dates)
    assert w.allows(recipient)
    return admin, recipient, row


def _db(w, row):
    return sql(w.sessions, "SELECT status, revocation_reason, revoked_by_user_id FROM permission_delegation"
                           " WHERE id = :i", i=row["id"])[0]


def _events(w, row, suffix):
    return sql(w.sessions, "SELECT actor_id, actor_type, changes_json FROM audit_event WHERE action_code ="
                           " :a AND subject_id = :i AND subject_kind = 'permission_delegation'",
               a=f"permission_delegation.{row.get('delegation_kind', 'GENERAL_PERMISSION').lower()}.{suffix}",
               i=row["id"])


def _state(w, row):
    listed = w.listed(row)
    return listed["effective_state"], listed["ineffective_reason"]


def _assert_ended(w, row, cause):
    status, reason, by = _db(w, row)
    assert status == "REVOKED" and cause in reason and "PO-20" in reason, (status, reason)
    assert by is not None
    assert len(_events(w, row, "lapsed")) == 1 and not _events(w, row, "revoked")


def _revoke_assignment(w, assignment):
    run(w.sessions, authz_service.revoke_assignment, w.root, assignment_id=assignment.id)


def _give(w, person, code, permissions, **dates):
    role = make_role(w.sessions, w.tenant, code, permissions)
    return give(w.sessions, w.root, person, role, school=w.a, **dates), role


def _deny(w, person, code, **dates):
    return run(w.sessions, ov_service.grant_permission_override, w.root,
               membership_id=person.membership.id, permission_code=code, effect="DENY",
               scope_type="SCHOOL", school_id=w.a.id, reason="restricted", **dates)


def _lift(w, person, override):
    run(w.sessions, ov_service.revoke_permission_override, w.root, membership_id=person.membership.id,
        override_id=override["id"], expected_row_version=override["row_version"], reason="lifted")


def _member(w, person, status):
    run(w.sessions, authz_service.set_membership_status, w.root, membership_id=person.membership.id,
        status=status, expected_row_version=_version(w, "organization_membership", person.membership.id))


def _account(w, person, status):
    run(w.sessions, accounts.set_user_account_status, user_id=person.user_id, status=status,
        expected_row_version=_version(w, "user_account", person.user_id), reason="test")


def _role(w, role_id, **changes):
    run(w.sessions, authz_service.update_role_bundle, w.root, role_id=role_id,
        expected_row_version=_version(w, "role", role_id), **changes)


# -- 1-3: permission and administration authority ------------------------------


@pytest.mark.parametrize("lost", [PERM, "role.assign"])
def test_denying_then_lifting_does_not_revive(sessions: Sessions, lost):
    w = World(sessions, f"P1{lost[:4]}")
    admin, recipient, row = _setup(w)
    _lift(w, admin, _deny(w, admin, lost))
    assert not w.allows(recipient)
    _assert_ended(w, row, "GRANTOR_ADMINISTRATION" if lost == "role.assign" else "GRANTOR_PERMISSION")
    assert _events(w, row, "lapsed")[0][0] == w.root.actor_user_id


@pytest.mark.parametrize("how", ["update_bundle", "set_permissions", "deactivate_role"])
def test_role_changes_end_the_delegation(sessions: Sessions, how):
    w = World(sessions, f"P2{how[:5]}")
    _, recipient, row = _setup(w)
    role_id = w.assignments["dadmin"].role_id
    fewer = [p for p in ADMIN_PERMS if p != PERM]

    def put(permissions):
        if how == "set_permissions":
            run(w.sessions, authz_service.set_role_permissions, w.root, role_id=role_id,
                permissions=permissions, expected_row_version=_version(w, "role", role_id))
        else:
            _role(w, role_id, permissions=permissions)

    if how == "deactivate_role":
        _role(w, role_id, status="INACTIVE")
        _role(w, role_id, status="ACTIVE")
    else:
        put(fewer)
        put(list(ADMIN_PERMS))
    assert not w.allows(recipient)
    assert _db(w, row)[0] == "REVOKED" and len(_events(w, row, "lapsed")) == 1


# -- 4-7: memberships ----------------------------------------------------------


@pytest.mark.parametrize("who", ["grantor", "recipient"])
def test_membership_suspension_and_reinstatement(sessions: Sessions, who):
    w = World(sessions, f"P4{who[:3]}")
    admin, recipient, row = _setup(w)
    person = admin if who == "grantor" else recipient
    _member(w, person, "SUSPENDED")
    _member(w, person, "ACTIVE")
    assert not w.allows(recipient)
    _assert_ended(w, row, f"{who.upper()}_MEMBERSHIP")


@pytest.mark.parametrize("who", ["grantor", "recipient"])
@pytest.mark.parametrize("path", ["revoke_assignment", "remove_school_staff"])
def test_school_membership_removal_and_reassignment(sessions: Sessions, who, path):
    w = World(sessions, f"P5{who[:3]}{path[:3]}")
    admin, recipient, row = _setup(w)
    person, name = (admin, "dadmin") if who == "grantor" else (recipient, "cont")
    if path == "revoke_assignment":
        _revoke_assignment(w, w.assignments[name])
    else:
        run(w.sessions, authz_service.remove_school_staff, w.root, school_id=w.a.id,
            membership_id=person.membership.id)
    _give(w, person, "AGAIN", ADMIN_PERMS if who == "grantor" else ("school.view",))
    assert not w.allows(recipient)
    assert _db(w, row)[0] == "REVOKED" and len(_events(w, row, "lapsed")) == 1


def test_removing_one_of_two_sufficient_assignments_loses_nothing(sessions: Sessions):
    w = World(sessions, "P5two")
    admin, recipient, row = _setup(w)
    _give(w, admin, "SECOND", ADMIN_PERMS)
    _revoke_assignment(w, w.assignments["dadmin"])
    assert w.allows(recipient) and _db(w, row)[0] == "ACTIVE" and not _events(w, row, "lapsed")


# -- 8-9: account and emergency suspension -------------------------------------


def test_grantor_account_suspension_and_restoration(sessions: Sessions):
    """Administrative tooling has no user, so nothing is attributed: the audit record is the history."""
    w = World(sessions, "P8")
    admin, recipient, row = _setup(w)
    _account(w, admin, "INACTIVE")
    _account(w, admin, "ACTIVE")
    assert not w.allows(recipient)
    assert _state(w, row) == ("INEFFECTIVE", "AUTHORITY_LAPSED")
    assert _db(w, row)[0] == "ACTIVE" and not _events(w, row, "lapsed")
    # A later unrelated change by a user must not claim it.
    _role(w, w.assignments["cont"].role_id, display_name="Renamed")
    assert _db(w, row)[0] == "ACTIVE" and not _events(w, row, "lapsed")


def test_grantor_emergency_suspension_and_release(sessions: Sessions):
    w = World(sessions, "P9")
    admin, recipient, row = _setup(w)
    guard, other = security_operator(sessions), security_operator(sessions)
    suspension = suspend_account(sessions, guard, w.org, admin.user_id)
    review(sessions, other, suspension)
    assert not w.allows(recipient)
    _assert_ended(w, row, "GRANTOR_SUSPENSION")
    actor_id, actor_type, _ = _events(w, row, "lapsed")[0]
    assert (actor_id, actor_type) == (guard.actor_user_id, "PLATFORM_OPERATOR")


# -- 10-11: time alone ---------------------------------------------------------


def test_time_gap_in_the_grantors_authority_is_never_healed(sessions: Sessions):
    w = World(sessions, "P10g")
    admin, recipient, row = _setup(w)
    _give(w, admin, "UNTIL", ADMIN_PERMS, ends_at=_secs(5))
    _give(w, admin, "LATER", ADMIN_PERMS, starts_at=_secs(9))
    _revoke_assignment(w, w.assignments["dadmin"])
    assert w.allows(recipient) and _db(w, row)[0] == "ACTIVE", "nothing is lost yet"
    time.sleep(12)
    assert not w.allows(recipient), "authority is back, the old delegation is not"
    assert _state(w, row) == ("INEFFECTIVE", "AUTHORITY_LAPSED")
    assert _db(w, row)[0] == "ACTIVE", "reading writes nothing"


def test_time_gap_in_the_recipients_school_membership(sessions: Sessions):
    w = World(sessions, "P10r")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    recipient = make_person(sessions, w.tenant, "brief")
    _give(w, recipient, "FIRST", ("school.view",), ends_at=_secs(6))
    row = w.grant(admin, recipient, is_continuing=True, ends_at=None)
    _give(w, recipient, "NEXT", ("school.view",), starts_at=_secs(9))
    assert w.allows(recipient)
    time.sleep(12)
    assert not w.allows(recipient) and _state(w, row) == ("INEFFECTIVE", "AUTHORITY_LAPSED")


def test_scheduled_and_temporary_denial_leaves_a_permanent_gap(sessions: Sessions):
    w = World(sessions, "P11")
    admin, recipient, row = _setup(w)
    _deny(w, admin, PERM, starts_at=_secs(4), ends_at=_secs(7))
    assert w.allows(recipient) and _db(w, row)[0] == "ACTIVE"
    time.sleep(10)
    assert not w.allows(recipient) and _state(w, row) == ("INEFFECTIVE", "AUTHORITY_LAPSED")


def test_a_scheduled_denial_withdrawn_before_it_starts_loses_nothing(sessions: Sessions):
    w = World(sessions, "P11w")
    admin, recipient, row = _setup(w)
    _lift(w, admin, _deny(w, admin, PERM, starts_at=_secs(60)))
    assert w.allows(recipient) and _db(w, row)[0] == "ACTIVE"


def test_a_role_edit_records_an_earlier_gap_before_history_is_rewritten(sessions: Sessions):
    w = World(sessions, "P11e")
    admin, recipient, row = _setup(w)
    _give(w, admin, "UNTIL", ADMIN_PERMS, ends_at=_secs(5))
    _, later = _give(w, admin, "LATER", ADMIN_PERMS, starts_at=_secs(8))
    _revoke_assignment(w, w.assignments["dadmin"])
    time.sleep(11)
    _role(w, later.id, display_name="Renamed")
    assert not w.allows(recipient)
    status, reason, _ = _db(w, row)
    assert status == "REVOKED" and "HISTORICAL" in reason, reason


def test_editing_an_old_role_does_not_invent_a_past_gap(sessions: Sessions):
    w = World(sessions, "P11f")
    admin, recipient, row = _setup(w)
    _, old = _give(w, admin, "OLD", ADMIN_PERMS, ends_at=_secs(5))
    time.sleep(7)
    _role(w, old.id, permissions=["school.view"])
    assert w.allows(recipient) and _db(w, row)[0] == "ACTIVE"


# -- 12-14: conditions that only pause -----------------------------------------


@pytest.mark.parametrize("condition", ["account", "emergency", "deny", "school"])
def test_reversible_conditions_pause_and_resume(sessions: Sessions, condition):
    w = World(sessions, f"P12{condition[:4]}")
    _, recipient, row = _setup(w)
    if condition == "account":
        _account(w, recipient, "INACTIVE")
        assert not w.allows(recipient)
        _account(w, recipient, "ACTIVE")
    elif condition == "emergency":
        guard, other = security_operator(sessions), security_operator(sessions)
        suspension = suspend_account(sessions, guard, w.org, recipient.user_id)
        assert not w.allows(recipient)
        review(sessions, other, suspension)
    elif condition == "deny":
        override = _deny(w, recipient, PERM)
        assert not w.allows(recipient)
        _lift(w, recipient, override)
    else:
        # A direct status change: the School lifecycle workflow is not what is under test.
        sql(sessions, "UPDATE school SET status = 'INACTIVE' WHERE id = :i", i=w.a.id)
        _role(w, w.assignments["cont"].role_id, display_name="Renamed")
        sql(sessions, "UPDATE school SET status = 'ACTIVE' WHERE id = :i", i=w.a.id)
    assert w.allows(recipient) and _db(w, row)[0] == "ACTIVE" and not _events(w, row, "lapsed")


def test_a_real_loss_during_a_pause_is_not_concealed(sessions: Sessions):
    w = World(sessions, "P12c")
    admin, recipient, row = _setup(w)
    _account(w, recipient, "INACTIVE")
    _lift(w, admin, _deny(w, admin, PERM))
    _account(w, recipient, "ACTIVE")
    assert not w.allows(recipient)
    _assert_ended(w, row, "GRANTOR_PERMISSION")


def test_disabled_approval_policy_pauses_but_grantor_loss_ends(sessions: Sessions):
    w = World(sessions, "P14")
    rule = run(sessions, approval_service.create_approval_policy_rule, w.root, scope=ScopeType.SCHOOL,
               school_id=w.a.id, rule_code="PO20_RULE", target_kind="TEST_TARGET", action_code="TEST_ACT",
               create_permission="school.view", approve_permission="campus.manage", allow_delegation=True,
               effective_from=date(2026, 1, 1), change_reason="test")
    run(sessions, approval_service.activate_approval_policy_rule, w.root, rule_id=rule.id,
        expected_row_version=rule.row_version)
    admin = w.person("dadmin", (*ADMIN_PERMS, "campus.manage"), w.a)
    recipient = w.person("cont", ("school.view",), w.a)
    row = w.grant(admin, recipient, permission_code="campus.manage", is_continuing=True, ends_at=None,
                  delegation_kind=del_service.APPROVAL_AUTHORITY, approval_policy_rule_id=rule.id)
    sql(sessions, "UPDATE approval_policy_rule SET status = 'RETIRED' WHERE id = :i", i=rule.id)
    _role(w, w.assignments["cont"].role_id, display_name="Renamed")
    assert _state(w, row) == ("INEFFECTIVE", "APPROVAL_RULE_UNAVAILABLE")
    sql(sessions, "UPDATE approval_policy_rule SET status = 'ACTIVE' WHERE id = :i", i=rule.id)
    assert _state(w, row) == ("ACTIVE", None)
    _lift(w, admin, _deny(w, admin, "campus.manage"))
    assert _db(w, row)[0] == "REVOKED" and len(_events(w, row, "lapsed")) == 1


# -- 15: the authorization clock -----------------------------------------------


def _freeze(monkeypatch, marks, verified=False):
    monkeypatch.setattr(clock.AuthorizationClock, "marks",
                        lambda self, session: replace(marks, verified=verified))


def _marks(sessions):
    with sessions() as s, s.begin():
        return clock.current_marks(s)


def test_clock_outage_pauses_without_ending(sessions: Sessions, monkeypatch):
    w = World(sessions, "P15")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    recipient = make_person(sessions, w.tenant, "dated")
    _give(w, recipient, "DATED", ("school.view",), ends_at=_secs(3600))
    other = w.person("other", ("school.view",), w.a)
    row = w.grant(admin, recipient, is_continuing=True, ends_at=None)
    assert w.allows(recipient)
    _freeze(monkeypatch, _marks(sessions))
    assert not w.allows(recipient), "fails closed"
    _revoke_assignment(w, w.assignments["other"])
    _role(w, w.assignments["dadmin"].role_id, display_name="Renamed")
    assert _db(w, row)[0] == "ACTIVE" and other
    monkeypatch.undo()
    assert w.allows(recipient) and not _events(w, row, "lapsed")


def test_a_real_removal_during_an_outage_is_recorded(sessions: Sessions, monkeypatch):
    w = World(sessions, "P15r")
    admin, recipient, row = _setup(w)
    dated, _ = _give(w, admin, "DATED", ADMIN_PERMS, ends_at=_secs(3600))
    _revoke_assignment(w, w.assignments["dadmin"])
    _freeze(monkeypatch, _marks(sessions))
    _revoke_assignment(w, dated)
    monkeypatch.undo()
    _assert_ended(w, row, "GRANTOR")


@pytest.mark.parametrize("verified", [False, True])
def test_a_role_edit_is_refused_while_a_gap_cannot_yet_be_proven(sessions: Sessions, monkeypatch, verified):
    """``verified`` stands for an end still inside the clock's safety margin."""
    w = World(sessions, f"P15g{int(verified)}")
    admin, recipient, row = _setup(w)
    _give(w, admin, "UNTIL", ADMIN_PERMS, ends_at=_secs(5))
    _, later = _give(w, admin, "LATER", ADMIN_PERMS, starts_at=_secs(8))
    _revoke_assignment(w, w.assignments["dadmin"])
    before = _marks(sessions)
    time.sleep(11)
    _freeze(monkeypatch, before, verified)
    with pytest.raises(clock.TimeUnverified):
        _role(w, later.id, display_name="Renamed")
    assert _db(w, row)[0] == "ACTIVE"
    monkeypatch.undo()
    _role(w, later.id, display_name="Renamed")
    assert not w.allows(recipient) and _db(w, row)[0] == "REVOKED"


# -- 16-18: other kinds, and terminal states -----------------------------------


def test_temporary_and_acting_authority_behave_as_before(sessions: Sessions):
    w = World(sessions, "P16")
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    head = w.principal("head", w.a)
    temp_to = w.person("temp", ("school.view",), w.a)
    deputy = w.person("deputy", ("school.view",), w.a)
    temporary = w.grant(admin, temp_to)
    acting = w.grant(admin, deputy, delegation_kind=del_service.ACTING_AUTHORITY,
                     acting_for_membership_id=head.membership.id)
    _lift(w, admin, _deny(w, admin, PERM))
    _member(w, admin, "SUSPENDED")
    _member(w, admin, "ACTIVE")
    _lift(w, head, _deny(w, head, PERM))
    assert w.allows(temp_to) and w.allows(deputy)
    assert _db(w, temporary)[0] == _db(w, acting)[0] == "ACTIVE"


def test_ended_revoked_and_expired_stay_ended_and_a_new_grant_works(sessions: Sessions):
    w = World(sessions, "P18")
    admin, recipient, row = _setup(w)
    _lift(w, admin, _deny(w, admin, PERM))
    assert not w.allows(recipient)
    fresh = w.grant(admin, recipient, is_continuing=True, ends_at=None)
    assert fresh["id"] != row["id"] and w.allows(recipient) and _db(w, row)[0] == "REVOKED"
    w.revoke(w.ctx(admin), fresh)
    assert not w.allows(recipient) and len(_events(w, fresh, "revoked")) == 1
    assert not _events(w, fresh, "lapsed"), "a manual revocation is not an automatic one"
    short = w.grant(admin, recipient, ends_at=_secs(3))
    time.sleep(5)
    _member(w, admin, "SUSPENDED")
    _member(w, admin, "ACTIVE")
    assert not w.allows(recipient) and _state(w, short)[0] == "EXPIRED"


# -- 19-21: isolation, integrity, concurrency ----------------------------------


def test_other_schools_and_trusts_are_untouched(sessions: Sessions):
    w, x = World(sessions, "P19a"), World(sessions, "P19b")
    admin, recipient, row = _setup(w)
    _, x_recipient, x_row = _setup(x)
    in_b = w.person("badmin", ADMIN_PERMS, w.b)
    to_b = w.person("bcont", ("school.view",), w.b)
    b_row = w.grant(in_b, to_b, context=w.ctx(in_b, w.b), school_id=w.b.id, is_continuing=True,
                    ends_at=None)
    _member(w, admin, "SUSPENDED")
    assert _db(w, row)[0] == "REVOKED"
    assert _db(w, b_row)[0] == _db(x, x_row)[0] == "ACTIVE"
    assert w.allows(to_b, w.b) and x.allows(x_recipient)


def test_audit_failure_rolls_the_whole_change_back(sessions: Sessions, monkeypatch):
    from app.authz import delegation_lapse

    w = World(sessions, "P20")
    _, recipient, row = _setup(w)

    def broken(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(delegation_lapse, "tenant_event", broken)
    with pytest.raises(RuntimeError):
        _revoke_assignment(w, w.assignments["dadmin"])
    monkeypatch.undo()
    assert sql(sessions, "SELECT status FROM role_assignment WHERE id = :i",
               i=w.assignments["dadmin"].id)[0][0] == "ACTIVE"
    assert _db(w, row)[0] == "ACTIVE" and w.allows(recipient)


def test_concurrent_removals_end_it_once(sessions: Sessions):
    w = World(sessions, "P21")
    admin, _, row = _setup(w)
    second, _ = _give(w, admin, "SECOND", ADMIN_PERMS)
    first = w.assignments["dadmin"]
    outcomes = race([lambda: _revoke_assignment(w, first), lambda: _revoke_assignment(w, second)])
    assert outcomes == ["saved", "saved"], outcomes
    _assert_ended(w, row, "GRANTOR")


def test_trust_originated_delegation_over_http(sessions: Sessions):
    """Authenticated API: deny, lift, inspect and grant again."""
    w = World(sessions, "P22")
    trust_admin = w.person("tadmin", ADMIN_PERMS, trust=True)
    recipient = w.person("cont", ("school.view",), w.a)
    base = f"/api/v1/organizations/{w.org}"
    body = {"recipient_membership_id": recipient.membership.id, "permission_code": PERM,
            "scope_type": "SCHOOL", "school_id": w.a.id, "reason": "cover", "is_continuing": True}
    granter = w.client(trust_admin.user_id, "po20-granter")
    owner = w.client(tenant_context(w.org, w.root.actor_user_id).actor_user_id, "po20-owner")
    created = granter.post(f"{base}/delegations", json=body)
    assert created.status_code == 201, created.text
    member = f"{base}/members/{trust_admin.membership.id}/permission-overrides"
    denied = owner.post(member, json={"permission_code": PERM, "effect": "DENY", "scope_type": "TENANT",
                                      "reason": "review"})
    assert denied.status_code == 201, denied.text
    lifted = owner.post(f"{member}/{denied.json()['id']}/revoke",
                        json={"expected_row_version": denied.json()["row_version"], "reason": "done"})
    assert lifted.status_code == 200, lifted.text
    listed = owner.get(f"{base}/delegations", params={"include_revoked": True}).json()["items"]
    old = next(i for i in listed if i["id"] == created.json()["id"])
    assert old["effective_state"] == "REVOKED" and "PO-20" in old["revocation_reason"], old
    assert not w.allows(recipient)
    assert granter.post(f"{base}/delegations", json=body).status_code == 201
    assert w.allows(recipient)
