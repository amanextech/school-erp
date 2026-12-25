"""RBAC-DB-BE-REMEDIATION-001-R1: conditional authority, support access and unverified time."""

from __future__ import annotations

import dataclasses

import pytest
from org_support import Sessions, assign, run, sql
from test_access_support import _grant, world  # noqa: F401
from test_rbac_dbbe_001_authorization import World, _hours

from app.authz import overrides as ov_service
from app.errors import AccessDenied, NotFound
from app.facilities import service as facilities
from app.organizations import campuses
from tests.business_date import business_today

pytestmark = pytest.mark.integration


def _inventory(w, person, school=None):
    with w.sessions() as s, s.begin():
        return ov_service.effective_access_inventory(
            s, w.root, membership_id=person.membership.id, school_id=school.id if school else None
        )


def _may_manage(w, person, campus) -> bool:
    """The guard every facility change on a Campus passes through."""
    try:
        with w.sessions() as s, s.begin():
            facilities._require_campus_manage(s, w.ctx(person, w.a), w.org, campus.id)
        return True
    except AccessDenied:
        return False


def _make_administrator(w, person, campus):
    with w.sessions.kw["info"]["authority"]() as s:
        campuses.grant_campus_administrator_for_user(
            s, actor_user_id=w.tenant.admin.user_id, organization_id=w.org,
            campus_id=campus.id, membership_id=person.membership.id,
        )


def test_campus_administrator_authority_is_conditional_as_listed(sessions: Sessions):
    w = World(sessions, "R26")
    shared, lone = w.tenant.campuses[0], w.tenant.campuses[1]
    assign(sessions, w.tenant, 0, 0, business_today().isoformat())
    assign(sessions, w.tenant, 1, 0, business_today().isoformat())
    manager = w.person("manager", ("school.view", "campus.view", "campus.manage"), w.a)
    bare = w.person("bare", ("school.view",), w.a)
    assert not _may_manage(w, manager, shared), "shared campus: campus.manage alone is not enough"
    for person in (manager, bare):
        _make_administrator(w, person, shared)
        _make_administrator(w, person, lone)
    assert _may_manage(w, manager, shared)
    assert not _may_manage(w, bare, shared), "the designation alone is not permission"

    body = _inventory(w, bare)
    items = {i["permission_code"]: i for i in body["items"]}
    assert not items["campus.manage"]["allowed"] and not items["campus_assignment.manage"]["allowed"]
    listed = {(c["campus_id"], c["permission_code"]) for c in body["conditional_authority"]}
    assert listed == {(shared.id, "campus.manage"), (shared.id, "campus_assignment.manage"),
                      (lone.id, "campus_assignment.manage")}
    assert all(c["condition"] for c in body["conditional_authority"])


def test_support_access_is_not_shown_as_an_institutional_grant(sessions: Sessions, world):  # noqa: F811
    tenant, _, operator, _ = world

    def snapshot():
        with sessions() as s, s.begin():
            body = ov_service.effective_access_inventory(
                s, tenant.context, membership_id=tenant.admin.membership.id, school_id=None
            )
        return body, sql(sessions, "SELECT COUNT(*) FROM role_assignment WHERE organization_id = :o",
                         o=tenant.organization.id)

    before = snapshot()
    _grant(sessions, tenant, operator)
    assert snapshot() == before, "a support grant adds no role, permission or pathway to the institution"
    assert not sql(sessions, "SELECT id FROM organization_membership WHERE organization_id = :o AND user_id = :u",
                   o=tenant.organization.id, u=operator)


def test_override_state_under_an_unverified_clock(sessions: Sessions, monkeypatch):
    w = World(sessions, "R35")
    person = w.person("person", ("school.view",), w.a)

    def override(code, **kwargs):
        return run(
            sessions, ov_service.grant_permission_override, w.root, membership_id=person.membership.id,
            permission_code=code, effect="ALLOW", scope_type="SCHOOL", school_id=w.a.id, reason="t", **kwargs,
        )["id"]

    open_ended = override("campus.view")
    dated = override("policy.view", ends_at=_hours(3))
    later = override("academic.view", starts_at=_hours(2), ends_at=_hours(3))
    real = ov_service.current_marks

    def states():
        with sessions() as s, s.begin():
            rows = ov_service.list_permission_overrides(s, w.root, membership_id=person.membership.id, school_id=w.a.id)
        return {r["id"]: r["effective_state"] for r in rows}

    def allowed(code):
        with sessions() as s, s.begin():
            return ov_service.explain_effective_access(
                s, w.root, membership_id=person.membership.id, permission_code=code, school_id=w.a.id
            )["allowed"]

    with monkeypatch.context() as patch:
        patch.setattr(ov_service, "current_marks", lambda s: dataclasses.replace(real(s), verified=False))
        assert states() == {open_ended: "ACTIVE", dated: "UNVERIFIED_TIME", later: "SCHEDULED"}
    with monkeypatch.context() as patch:
        # The resolver reads its own marks: an unverified clock withholds the dated allowance.
        from app.authz import access

        patch.setattr(access, "current_marks", lambda s: dataclasses.replace(real(s), verified=False))
        assert allowed("campus.view") is True and allowed("policy.view") is False
    assert allowed("policy.view") is True
