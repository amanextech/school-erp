"""FOUNDATION-FIX-002 / RISK-003: appointments and invitations link to ONE global account.

Synthetic identities, the disposable MariaDB test database only.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

import org_support as sup
from app.authn import service as authn
from app.errors import AccessDenied, Conflict
from app.platform import service as platform_service
from org_support import Sessions, run, sql
from test_trust_api import _bind_and_issue, _client_for


def _email(label: str) -> str:
    return f"{label}-{uuid4().hex[:8]}@fix002.test"


def _appoint(sessions: Sessions, organization_id: int, email: str):
    return run(
        sessions,
        platform_service.appoint_first_administrator,
        sup.platform_of(sessions),
        organization_id=organization_id,
        login_email=email,
    )


def _accept(sessions: Sessions, invitation_id: int, user_id: int):
    return run(
        sessions, authn.accept_invitation_by_id, invitation_id=invitation_id, accepting_user_id=user_id
    )


def _accounts(sessions: Sessions, email: str) -> int:
    return sql(sessions, "SELECT COUNT(*) FROM user_account WHERE login_email = :e", e=email)[0][0]


def _members(sessions: Sessions, organization_id: int) -> list:
    return sql(
        sessions,
        "SELECT user_id, membership_status FROM organization_membership WHERE organization_id = :o",
        o=organization_id,
    )


# --- Appointment followed by registration -------------------------------------------------


def test_appointment_creates_no_account_and_no_membership(sessions: Sessions) -> None:
    org = sup.make_organization(sessions, "A")
    email = _email("first")
    invitation = _appoint(sessions, org.id, email)
    assert invitation.status == "PENDING" and invitation.invited_by_membership_id is None
    assert invitation.invited_by_user_id == sup.platform_of(sessions).actor_user_id
    assert _accounts(sessions, email) == 0
    assert _members(sessions, org.id) == []


def test_appointment_then_registration_gives_one_account_with_access(sessions: Sessions) -> None:
    org = sup.make_organization(sessions, "A")
    email = _email("first")
    invitation = _appoint(sessions, org.id, email)
    registered = sup.verified_user(sessions, email)  # what verified registration produces
    _inv, membership, assignment = _accept(sessions, invitation.id, registered)
    assert membership.user_id == registered and assignment.membership_id == membership.id
    assert _accounts(sessions, email) == 1
    assert _members(sessions, org.id) == [(registered, "ACTIVE")]


def test_registration_then_appointment_links_the_existing_account(sessions: Sessions) -> None:
    org = sup.make_organization(sessions, "A")
    email = _email("early")
    registered = sup.verified_user(sessions, email)
    invitation = _appoint(sessions, org.id, email)
    # Nothing attached until the account's owner accepts.
    assert _members(sessions, org.id) == []
    _accept(sessions, invitation.id, registered)
    assert _members(sessions, org.id) == [(registered, "ACTIVE")]
    assert _accounts(sessions, email) == 1


def test_one_account_may_hold_memberships_in_several_organizations(sessions: Sessions) -> None:
    email = _email("multi")
    person = sup.verified_user(sessions, email)
    orgs = [sup.make_organization(sessions, label) for label in ("A", "B")]
    for org in orgs:
        _accept(sessions, _appoint(sessions, org.id, email).id, person)
    for org in orgs:
        assert _members(sessions, org.id) == [(person, "ACTIVE")]
    assert _accounts(sessions, email) == 1


# --- Unverified or unrelated accounts confer nothing ---------------------------------------


def test_an_unverified_or_entered_email_confers_nothing(sessions: Sessions) -> None:
    org = sup.make_organization(sessions, "A")
    email = _email("typed")
    invitation = _appoint(sessions, org.id, email)
    # An account whose login_email is the address but that never proved it.
    unproven = sql(
        sessions,
        "INSERT INTO user_account (login_email, account_status, row_version, created_at, updated_at)"
        " VALUES (:e, 'ACTIVE', 1, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))",
        e=email,
    )
    user_id = sql(sessions, "SELECT id FROM user_account WHERE login_email = :e", e=email)[0][0]
    with pytest.raises(AccessDenied):
        _accept(sessions, invitation.id, user_id)
    with sessions.kw["info"]["authority"]() as s:
        assert authn.list_invitations_for_user(s, user_id) == []
    assert _members(sessions, org.id) == []


def test_someone_else_cannot_accept_by_knowing_the_invitation_id(sessions: Sessions) -> None:
    org = sup.make_organization(sessions, "A")
    invitation = _appoint(sessions, org.id, _email("intended"))
    stranger = sup.verified_user(sessions, _email("stranger"))
    with pytest.raises(AccessDenied):
        _accept(sessions, invitation.id, stranger)
    with pytest.raises(AccessDenied):  # an id that does not exist looks the same
        _accept(sessions, invitation.id + 999, stranger)
    with sessions.kw["info"]["authority"]() as s:
        assert authn.list_invitations_for_user(s, stranger) == []
    assert _members(sessions, org.id) == []


def test_a_platform_operator_cannot_be_appointed(sessions: Sessions) -> None:
    org = sup.make_organization(sessions, "A")
    owner_email = sql(
        sessions,
        "SELECT u.login_email FROM user_account u JOIN platform_operator o ON o.user_id = u.id LIMIT 1",
    )[0][0]
    with pytest.raises(Conflict, match="Platform operator"):
        _appoint(sessions, org.id, owner_email)


# --- Invalid, expired, revoked, repeated ----------------------------------------------------


def _age(sessions: Sessions, invitation_id: int) -> None:
    sql(
        sessions,
        "UPDATE user_invitation SET created_at = created_at - INTERVAL 2 DAY,"
        " expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 DAY WHERE id = :i",
        i=invitation_id,
    )


def test_expired_revoked_and_repeated_acceptance_are_refused(sessions: Sessions) -> None:
    org = sup.make_organization(sessions, "A")
    email = _email("p")
    person = sup.verified_user(sessions, email)

    expired = _appoint(sessions, org.id, email)
    _age(sessions, expired.id)
    with sessions.kw["info"]["authority"]() as s:
        assert [i["state"] for i in authn.list_invitations_for_user(s, person)] == ["EXPIRED"]
    with pytest.raises(AccessDenied):
        _accept(sessions, expired.id, person)

    # Appointing again replaces a stale pending invitation; the superseded one is REVOKED.
    second = _appoint(sessions, org.id, email)
    third = _appoint(sessions, org.id, email)
    states = {
        row[0]: row[1] for row in sql(sessions, "SELECT id, status FROM user_invitation WHERE organization_id = :o", o=org.id)
    }
    assert states[second.id] == "REVOKED" and states[third.id] == "PENDING"
    with pytest.raises(AccessDenied):
        _accept(sessions, second.id, person)

    _accept(sessions, third.id, person)
    with pytest.raises(AccessDenied):  # single use
        _accept(sessions, third.id, person)
    assert _members(sessions, org.id) == [(person, "ACTIVE")]
    assert len(sql(sessions, "SELECT id FROM role_assignment WHERE organization_id = :o", o=org.id)) == 1


def test_an_inactive_organization_cannot_be_joined(sessions: Sessions) -> None:
    org = sup.make_organization(sessions, "A")
    email = _email("p")
    person = sup.verified_user(sessions, email)
    invitation = _appoint(sessions, org.id, email)
    sql(sessions, "UPDATE organization SET status = 'INACTIVE' WHERE id = :o", o=org.id)
    with pytest.raises(Conflict):
        _accept(sessions, invitation.id, person)
    assert _members(sessions, org.id) == []


def test_concurrent_acceptance_creates_exactly_one_membership(sessions: Sessions) -> None:
    org = sup.make_organization(sessions, "A")
    email = _email("race")
    person = sup.verified_user(sessions, email)
    invitation = _appoint(sessions, org.id, email)
    outcomes = sup.race([lambda: _accept(sessions, invitation.id, person) for _ in range(4)])
    assert outcomes.count("saved") == 1
    assert set(outcomes) <= {"saved", "AccessDenied", "ConcurrentUpdate", "TransientConflict"}
    assert _members(sessions, org.id) == [(person, "ACTIVE")]
    assert len(sql(sessions, "SELECT id FROM role_assignment WHERE organization_id = :o", o=org.id)) == 1


def test_concurrent_appointments_leave_a_single_pending_invitation(sessions: Sessions) -> None:
    org = sup.make_organization(sessions, "A")
    email = _email("race")
    sup.race([lambda: _appoint(sessions, org.id, email) for _ in range(3)])
    pending = sql(
        sessions, "SELECT COUNT(*) FROM user_invitation WHERE organization_id = :o AND status = 'PENDING'", o=org.id
    )[0][0]
    assert pending == 1


# --- Duplicate protection; suspended or removed people --------------------------------------


def test_the_same_verified_email_cannot_belong_to_two_accounts(sessions: Sessions) -> None:
    email = _email("dup")
    sup.verified_user(sessions, email)
    with pytest.raises(IntegrityError):
        sup.verified_user(sessions, email)


def test_a_deactivated_account_cannot_regain_access_by_registering_or_accepting(
    sessions: Sessions,
) -> None:
    org = sup.make_organization(sessions, "A")
    email = _email("gone")
    person = sup.verified_user(sessions, email)
    sup.deactivate_account(sessions, person)
    invitation = _appoint(sessions, org.id, email)
    with pytest.raises(AccessDenied):
        _accept(sessions, invitation.id, person)
    # Registering again would need the same verified address: the database refuses it.
    with pytest.raises(IntegrityError):
        sup.verified_user(sessions, email)
    assert _members(sessions, org.id) == []


def test_a_suspended_membership_cannot_be_reactivated_by_an_invitation(sessions: Sessions) -> None:
    from datetime import UTC, datetime, timedelta

    from app.authz.context import ScopeType

    tenant = sup.make_tenant(sessions, "A")
    email = sql(sessions, "SELECT login_email FROM user_account WHERE id = :u", u=tenant.admin.user_id)[0][0]
    role = sup.make_role(sessions, tenant, "R", ["school.view"])
    with sessions.kw["info"]["authority"]() as s:
        inv, _token = authn.create_invitation(
            s,
            tenant.context,
            invited_email=email,
            role_id=role.id,
            scope_type=ScopeType.TENANT,
            expires_at=datetime.now(UTC) + timedelta(days=3),
        )
    sql(
        sessions,
        "UPDATE organization_membership SET membership_status = 'SUSPENDED' WHERE user_id = :u",
        u=tenant.admin.user_id,
    )
    with pytest.raises(AccessDenied, match="invalid or unavailable"):
        _accept(sessions, inv.id, tenant.admin.user_id)


# --- Cross-tenant, audit -------------------------------------------------------------------


def test_an_invitation_never_leaks_to_other_tenants_or_accounts(sessions: Sessions) -> None:
    a = sup.make_organization(sessions, "A")
    b = sup.make_organization(sessions, "B")
    mail_a, mail_b = _email("a"), _email("b")
    user_a, user_b = sup.verified_user(sessions, mail_a), sup.verified_user(sessions, mail_b)
    inv_a, inv_b = _appoint(sessions, a.id, mail_a), _appoint(sessions, b.id, mail_b)
    with sessions.kw["info"]["authority"]() as s:
        assert [i["id"] for i in authn.list_invitations_for_user(s, user_a)] == [inv_a.id]
        assert [i["id"] for i in authn.list_invitations_for_user(s, user_b)] == [inv_b.id]
    with pytest.raises(AccessDenied):
        _accept(sessions, inv_b.id, user_a)
    _accept(sessions, inv_a.id, user_a)
    assert _members(sessions, b.id) == []


def test_appointment_and_acceptance_are_audited_without_the_email(sessions: Sessions) -> None:
    org = sup.make_organization(sessions, "A")
    email = _email("audit")
    person = sup.verified_user(sessions, email)
    first = _appoint(sessions, org.id, email)
    second = _appoint(sessions, org.id, email)
    _accept(sessions, second.id, person)
    actions = [
        r[0]
        for r in sql(
            sessions,
            "SELECT action_code FROM audit_event WHERE organization_id = :o ORDER BY id",
            o=org.id,
        )
    ]
    assert actions.count("organization.first_administrator_invited") == 2
    assert "invitation.revoked" in actions and "invitation.accepted" in actions
    platform = [
        r[0]
        for r in sql(
            sessions,
            "SELECT action_code FROM platform_audit_event WHERE organization_id = :o",
            o=org.id,
        )
    ]
    assert "organization.first_administrator_invited" in platform
    stored = sql(sessions, "SELECT CAST(changes_json AS CHAR) FROM audit_event WHERE organization_id = :o", o=org.id)
    assert all(email not in (row[0] or "") for row in stored)
    assert first.id != second.id


# --- HTTP: the real routes ----------------------------------------------------------------


def test_http_acceptance_requires_a_session_csrf_and_the_addressed_verified_email(
    sessions: Sessions,
) -> None:
    org = sup.make_organization(sessions, "A")
    email = _email("http")
    person = sup.verified_user(sessions, email)
    invitation = _appoint(sessions, org.id, email)
    other = sup.verified_user(sessions, _email("other"))

    anon = _client_for(sessions)
    assert anon.get("/api/v1/invitations/mine").status_code == 401
    assert anon.post(f"/api/v1/invitations/{invitation.id}/accept").status_code == 401

    stranger = _client_for(sessions)
    stranger.cookies.set("school_erp_session", _bind_and_issue(sessions, other, "other"))
    assert stranger.get("/api/v1/invitations/mine").json()["items"] == []
    assert stranger.post(f"/api/v1/invitations/{invitation.id}/accept").status_code == 403

    no_csrf = _client_for(sessions, auto_csrf=False)
    no_csrf.cookies.set("school_erp_session", _bind_and_issue(sessions, person, "me"))
    assert no_csrf.post(f"/api/v1/invitations/{invitation.id}/accept").status_code == 403

    me = _client_for(sessions)
    me.cookies.set("school_erp_session", _bind_and_issue(sessions, person, "me2"))
    listed = me.get("/api/v1/invitations/mine").json()
    assert listed["items"][0]["state"] == "AVAILABLE" and listed["items"][0]["is_super_admin"] is True
    assert me.post(f"/api/v1/invitations/{invitation.id}/accept").status_code == 200
    assert me.post(f"/api/v1/invitations/{invitation.id}/accept").status_code == 403
    assert me.get(f"/api/v1/organizations/{org.id}").status_code == 200
