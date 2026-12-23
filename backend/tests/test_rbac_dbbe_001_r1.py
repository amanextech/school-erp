"""RBAC-DB-BE-REMEDIATION-001-R1: delegation and governing-Principal lifecycle (PO-13..PO-19)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from org_support import Sessions, give, make_person, make_role, run, sql, tenant_context
from test_rbac_dbbe_001_authorization import ADMIN_PERMS, PERM, World, _hours

from app.authz import delegations as del_service
from app.authz import overrides as ov_service
from app.authz import service as authz_service
from app.errors import Conflict, InvalidInput

pytestmark = pytest.mark.integration


def _state(w, row):
    listed = w.listed(row)
    return listed["effective_state"], listed["ineffective_reason"]


def _lost(reason="GRANTOR_AUTHORITY_LOST"):
    return ("INEFFECTIVE", reason)


WORKS = ("ACTIVE", None)


def _deny(w, person):
    return run(
        w.sessions, ov_service.grant_permission_override, w.root,
        membership_id=person.membership.id, permission_code=PERM, effect="DENY",
        scope_type="SCHOOL", school_id=w.a.id, reason="restricted",
    )


def _end_assignment(w, assignment):
    sql(w.sessions, "UPDATE role_assignment SET status = 'REVOKED' WHERE id = :i", i=assignment.id)


def _membership(w, person, status):
    sql(w.sessions, "UPDATE organization_membership SET membership_status = :s WHERE id = :i",
        s=status, i=person.membership.id)


def _pair(w):
    """A temporary and a continuing delegation from one administrator to two recipients."""
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    temp_to = w.person("temp", ("school.view",), w.a)
    cont_to = w.person("cont", ("school.view",), w.a)
    temporary = w.grant(admin, temp_to)
    continuing = w.grant(admin, cont_to, is_continuing=True, ends_at=None)
    return admin, (temp_to, temporary), (cont_to, continuing)


def test_continuing_delegation_is_revocable_and_conditional(sessions: Sessions):
    w = World(sessions, "R12")
    admin, _, (recipient, row) = _pair(w)
    assert row["ends_at"] is None and w.allows(recipient)
    w.revoke(w.ctx(admin), row)
    assert not w.allows(recipient) and _state(w, row)[0] == "REVOKED"


def _member_service(w, person, status):
    run(w.sessions, authz_service.set_membership_status, w.root, membership_id=person.membership.id,
        status=status, expected_row_version=_version(w.sessions, "organization_membership", person.membership.id))


def _revoke_service(w, name):
    run(w.sessions, authz_service.revoke_assignment, w.root, assignment_id=w.assignments[name].id)


def test_denial_and_suspension_pause_temporary_and_end_continuing(sessions: Sessions):
    """PO-20 supersedes the earlier behaviour in which both resumed."""
    w = World(sessions, "R16a")
    admin, (temp_to, temporary), (cont_to, continuing) = _pair(w)
    override = _deny(w, admin)
    assert _state(w, temporary) == _lost() and _state(w, continuing)[0] == "REVOKED"
    run(sessions, ov_service.revoke_permission_override, w.root,
        membership_id=admin.membership.id, override_id=override["id"], expected_row_version=override["row_version"], reason="lifted")
    assert _state(w, temporary) == WORKS and _state(w, continuing)[0] == "REVOKED"
    _member_service(w, admin, "SUSPENDED")
    assert _state(w, temporary) == _lost()
    _member_service(w, admin, "ACTIVE")
    assert w.allows(temp_to) and not w.allows(cont_to)


def test_replaced_grantor_assignment_revives_neither_delegation(sessions: Sessions):
    """A temporary delegation is tied to its source assignment; PO-20 ends the continuing one."""
    w = World(sessions, "R16b")
    admin, (temp_to, temporary), (cont_to, continuing) = _pair(w)
    _revoke_service(w, "dadmin")
    assert _state(w, temporary) == _lost() and _state(w, continuing)[0] == "REVOKED"
    role = make_role(sessions, w.tenant, "DADMIN_AGAIN", ADMIN_PERMS)
    give(sessions, w.root, admin, role, school=w.a)
    assert _state(w, temporary) == _lost() and not w.allows(temp_to)
    assert _state(w, continuing)[0] == "REVOKED" and not w.allows(cont_to)


def test_recipient_association_loss_and_return(sessions: Sessions):
    w = World(sessions, "R15")
    _, (temp_to, temporary), (cont_to, continuing) = _pair(w)
    for name, person in (("temp", temp_to), ("cont", cont_to)):
        _revoke_service(w, name)
        assert not w.allows(person)
        role = make_role(sessions, w.tenant, f"{name.upper()}_AGAIN", ("school.view",))
        give(sessions, w.root, person, role, school=w.a)
    assert _state(w, temporary) == WORKS and w.allows(temp_to)
    assert _state(w, continuing)[0] == "REVOKED" and not w.allows(cont_to)


def test_restoration_never_revives_revoked_or_expired(sessions: Sessions):
    w = World(sessions, "R16c")
    admin, (temp_to, temporary), (cont_to, continuing) = _pair(w)
    w.revoke(w.ctx(admin), continuing)
    sql(sessions, "UPDATE permission_delegation SET starts_at = starts_at - INTERVAL 2 DAY,"
        " ends_at = ends_at - INTERVAL 2 DAY WHERE id = :i", i=temporary["id"])
    _membership(w, admin, "SUSPENDED")
    _membership(w, admin, "ACTIVE")
    assert _state(w, temporary)[0] == "EXPIRED" and not w.allows(temp_to)
    assert _state(w, continuing)[0] == "REVOKED" and not w.allows(cont_to)


def test_trust_administrator_delegates_at_a_school_without_school_membership(sessions: Sessions):
    w = World(sessions, "R14")
    trust_admin = w.person("tadmin", ADMIN_PERMS, trust=True)
    recipient = w.person("recipient", ("school.view",), w.a)
    row = w.grant(trust_admin, recipient, context=tenant_context(w.org, trust_admin.user_id),
                  is_continuing=True, ends_at=None)
    assert _state(w, row) == WORKS and w.allows(recipient)
    _end_assignment(w, w.assignments["tadmin"])
    assert _state(w, row) == _lost() and not w.allows(recipient)


def _acting(w):
    admin = w.person("dadmin", ADMIN_PERMS, w.a)
    head = w.principal("head", w.a)
    deputy = w.person("deputy", ("school.view",), w.a)
    kwargs = {"delegation_kind": del_service.ACTING_AUTHORITY,
              "acting_for_membership_id": head.membership.id}
    return admin, head, deputy, kwargs


@pytest.mark.parametrize("extra", [{"ends_at": None}, {"ends_at": None, "is_continuing": True},
                                   {"is_continuing": True}])
def test_acting_authority_requires_an_expiry(sessions: Sessions, extra):
    w = World(sessions, f"R17{len(extra)}{int(extra.get('ends_at', 1) is None)}")
    admin, _, deputy, kwargs = _acting(w)
    with pytest.raises(InvalidInput):
        w.grant(admin, deputy, **kwargs, **extra)
    assert not sql(sessions, "SELECT id FROM permission_delegation WHERE organization_id = :o", o=w.org)


@pytest.mark.parametrize("loses", ["permission", "appointment"])
def test_acting_authority_follows_the_principal(sessions: Sessions, loses):
    w = World(sessions, f"R18{loses[:4]}")
    admin, head, deputy, kwargs = _acting(w)
    row = w.grant(admin, deputy, **kwargs)
    assert w.allows(deputy)
    if loses == "permission":
        _deny(w, head)
        expected = _lost("PRINCIPAL_AUTHORITY_LOST")
    else:
        _end_assignment(w, w.assignments["head"])
        expected = _lost("PRINCIPAL_NOT_APPOINTED")
    assert _state(w, row) == expected and not w.allows(deputy)


def _appoint(w, name, **dates):
    person = make_person(w.sessions, w.tenant, name)
    role = make_role(w.sessions, w.tenant, f"{name.upper()}_ROLE", ("school.view",))
    row = give(w.sessions, w.root, person, role, school=w.a, is_governing_principal=True, **dates)
    return person, role, row


def _version(sessions, table, row_id):
    return sql(sessions, f"SELECT row_version FROM {table} WHERE id = :i", i=row_id)[0][0]


def test_suspension_and_role_lifecycle_cannot_open_a_second_appointment(sessions: Sessions):
    w = World(sessions, "R20")
    first, role, _ = _appoint(w, "first")

    def member(status):
        run(sessions, authz_service.set_membership_status, w.root, membership_id=first.membership.id,
            status=status, expected_row_version=_version(sessions, "organization_membership", first.membership.id))

    def role_status(status):
        run(sessions, authz_service.update_role_bundle, w.root, role_id=role.id, status=status,
            expected_row_version=_version(sessions, "role", role.id))

    for change, value in ((member, "SUSPENDED"), (member, "ACTIVE"),
                          (role_status, "INACTIVE"), (role_status, "ACTIVE")):
        try:
            change(value)
        except Conflict:
            # The service may refuse to disturb a role that carries a Principal appointment.
            assert change is role_status
        with pytest.raises(Conflict):
            _appoint(w, f"{change.__name__}{value.lower()}")
    assert sql(sessions, "SELECT COUNT(*) FROM role_assignment WHERE school_id = :s"
               " AND is_governing_principal = 1 AND status = 'ACTIVE'", s=w.a.id)[0][0] == 1


def test_scheduled_appointment_is_exclusive_from_both_sides(sessions: Sessions):
    w = World(sessions, "R19")
    base = _hours(0)

    def at(hours):
        return base + timedelta(hours=hours)

    _appoint(w, "later", starts_at=at(48))
    with pytest.raises(Conflict):
        _appoint(w, "openended")
    with pytest.raises(Conflict):
        _appoint(w, "overlapping", ends_at=at(72))
    _appoint(w, "until", ends_at=at(24))
    with pytest.raises(Conflict):
        _appoint(w, "between", starts_at=at(12), ends_at=at(36))
    _appoint(w, "gap", starts_at=at(24), ends_at=at(48))


def test_ordinary_role_assignment_never_creates_a_governing_appointment(sessions: Sessions):
    w = World(sessions, "R19o")
    _, role, _ = _appoint(w, "first")
    other = make_person(sessions, w.tenant, "other")
    assert give(sessions, w.root, other, role, school=w.a).is_governing_principal is False
