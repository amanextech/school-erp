"""Accounts and memberships (L1)."""

import pytest
from org_support import (
    PRINCIPAL_PERMISSIONS,
    Sessions,
    administrator_role,
    deactivate_account,
    give,
    make_person,
    make_principal,
    make_tenant,
    platform_of,
    run,
    tenant_context,
)
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from app.authz import repository, service
from app.errors import AccessDenied, Conflict, InvalidInput
from app.organizations import repository as organizations
from app.platform import service as platform_service

pytestmark = pytest.mark.integration


def _set_status(sessions, context, membership, status, version=None):
    return run(
        sessions,
        service.set_membership_status,
        context,
        membership_id=membership.id,
        status=status,
        expected_row_version=version or membership.row_version,
    )


def test_a_new_member_has_an_identity_but_no_access(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    person = make_person(sessions, tenant, "new")
    assert person.user_id and person.membership.membership_status == "ACTIVE"
    for read in (organizations.get_organization, organizations.list_schools, repository.list_roles):
        with pytest.raises(AccessDenied):
            run(sessions, read, person.context)


def test_identity_holds_no_credential(sessions: Sessions, migrator_engine: Engine) -> None:
    with migrator_engine.connect() as connection:
        columns = set(
            connection.scalars(
                text(
                    "SELECT column_name FROM information_schema.columns"
                    " WHERE table_schema = DATABASE() AND table_name = 'user_account'"
                )
            )
        )
    assert not {c for c in columns if "password" in c or "credential" in c or "secret" in c}


def test_one_email_never_links_accounts_across_organizations(sessions: Sessions) -> None:
    a, b = make_tenant(sessions, "A"), make_tenant(sessions, "B")
    first = run(sessions, service.add_member, a.context, login_email="same@person.test")
    second = run(sessions, service.add_member, b.context, login_email="same@person.test")
    assert first.user_id != second.user_id


def test_an_email_is_used_once_per_organization(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    run(sessions, service.add_member, tenant.context, login_email="same@person.test")
    for duplicate in ("same@person.test", "SAME@person.test", " same@person.test "):
        with pytest.raises(Conflict):
            run(sessions, service.add_member, tenant.context, login_email=duplicate)
    for invalid in ("", "no-at-sign", "a@b@c", "a b@c.test"):
        with pytest.raises(InvalidInput):
            run(sessions, service.add_member, tenant.context, login_email=invalid)


def test_verified_email_is_globally_unique_in_the_database(
    sessions: Sessions, migrator_engine: Engine
) -> None:
    insert = text(
        "INSERT INTO user_account (login_email, email_verified_at, account_status, row_version)"
        " VALUES ('v@person.test', :verified, 'ACTIVE', 1)"
    )
    with migrator_engine.begin() as connection:
        connection.execute(insert, {"verified": None})
        connection.execute(insert, {"verified": None})  # unverified may repeat
        connection.execute(insert, {"verified": "2026-01-01"})
    with pytest.raises(IntegrityError), migrator_engine.begin() as connection:
        connection.execute(insert, {"verified": "2026-02-01"})


def test_one_person_in_two_organizations_gets_each_ones_rights_only(
    sessions: Sessions, migrator_engine: Engine
) -> None:
    """Linking is Milestone 1B, so the second membership is set up directly."""
    a, b = make_tenant(sessions, "A"), make_tenant(sessions, "B")
    principal = make_principal(sessions, a, "principal", 0)
    with migrator_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO organization_membership (organization_id, user_id,"
                " membership_status, joined_at, row_version)"
                " VALUES (:o, :u, 'ACTIVE', UTC_TIMESTAMP(6), 1)"
            ),
            {"o": b.organization.id, "u": principal.user_id},
        )
    assert run(sessions, organizations.list_schools, principal.context)
    elsewhere = tenant_context(b.organization.id, principal.user_id)
    with pytest.raises(AccessDenied):
        run(sessions, organizations.list_schools, elsewhere)


def test_database_allows_one_live_membership_per_person(
    sessions: Sessions, migrator_engine: Engine
) -> None:
    tenant = make_tenant(sessions, "A")
    with pytest.raises(IntegrityError), migrator_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO organization_membership (organization_id, user_id,"
                " membership_status, joined_at, row_version)"
                " VALUES (:o, :u, 'ACTIVE', UTC_TIMESTAMP(6), 1)"
            ),
            {"o": tenant.organization.id, "u": tenant.admin.user_id},
        )


def test_suspension_denies_at_once_and_can_be_lifted(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    suspended = _set_status(sessions, tenant.context, principal.membership, "SUSPENDED")
    with pytest.raises(AccessDenied):
        run(sessions, organizations.list_schools, principal.context)
    _set_status(sessions, tenant.context, suspended, "ACTIVE")
    assert len(run(sessions, organizations.list_schools, principal.context)) == 1


def test_removal_is_final_and_keeps_the_history(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    removed = _set_status(sessions, tenant.context, principal.membership, "REVOKED")
    assert removed.revoked_at is not None
    with pytest.raises(AccessDenied):
        run(sessions, organizations.list_schools, principal.context)
    with pytest.raises(Conflict):
        _set_status(sessions, tenant.context, removed, "ACTIVE")

    again = run(sessions, service.reinstate_member, tenant.context, membership_id=removed.id)
    assert again.id != removed.id and again.user_id == removed.user_id
    with pytest.raises(AccessDenied):  # no role comes back with them
        run(sessions, organizations.list_schools, principal.context)
    members = run(sessions, repository.list_members, tenant.context)
    assert [m.membership_status for m, _ in members if m.user_id == removed.user_id] == [
        "REVOKED",
        "ACTIVE",
    ]
    history = run(sessions, repository.list_role_assignments, tenant.context)
    assert [r.status for r in history if r.membership_id == removed.id] == ["REVOKED"]


def test_a_deactivated_account_is_denied_everywhere(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    deactivate_account(sessions, principal.user_id)
    with pytest.raises(AccessDenied):
        run(sessions, organizations.list_schools, principal.context)
    other = make_person(sessions, tenant, "other")
    role = administrator_role(sessions, tenant)
    with pytest.raises(Conflict):  # nor can it be given anything new
        give(sessions, tenant.context, principal, role)
    give(sessions, tenant.context, other, role)


def test_members_are_listed_only_within_the_callers_reach(sessions: Sessions) -> None:
    a, b = make_tenant(sessions, "A"), make_tenant(sessions, "B")
    first = make_principal(sessions, a, "first", 0)
    second = make_principal(sessions, a, "second", 1)
    make_person(sessions, b, "stranger")

    everyone = run(sessions, repository.list_members, a.context)
    assert {m.organization_id for m, _ in everyone} == {a.organization.id}
    visible = {m.user_id for m, _ in run(sessions, repository.list_members, first.context)}
    assert visible == {first.user_id}
    assert second.user_id not in visible

    without = make_principal(sessions, a, "limited", 0, permissions=PRINCIPAL_PERMISSIONS[:2])
    with pytest.raises(AccessDenied):
        run(sessions, repository.list_members, without.context)
