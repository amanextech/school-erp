"""Platform authority and the one-time bootstrap (L5)."""

import pytest
from org_support import (
    verify_operator_email,
    Sessions,
    appoint_admin,
    make_organization,
    make_tenant,
    platform_of,
    race,
    run,
    security_operator,
    suspend_account,
    tenant_context,
)
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.authz import repository as access_repository
from app.authz import service as access_service
from app.authz.context import AuthContext, PlatformContext, SupportContext
from app.errors import AccessDenied, Conflict, InvalidInput, LastAdministrator
from app.organizations import repository, service
from app.platform import admin, cli
from app.platform import service as platform_service
from app.platform.models import OWNER, SUPPORT

pytestmark = pytest.mark.integration


@pytest.fixture
def migrator_sessions(migrator_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(migrator_engine, expire_on_commit=False)


def _create(sessions: Sessions, context):
    return run(
        sessions,
        service.create_organization,
        context,
        legal_name="x",
        display_name="x",
        timezone="Asia/Kolkata",
    )


def _count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return connection.scalar(text(f"SELECT COUNT(*) FROM {table}"))


# --- No tenant data by default ---


def test_a_platform_owner_reads_and_changes_no_tenant_data(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    owner = platform_of(sessions)
    # Wearing a tenant context, the owner is a stranger to the organization.
    as_member = tenant_context(tenant.organization.id, owner.actor_user_id)
    reads = (
        repository.get_organization,
        repository.list_schools,
        repository.list_campuses,
        repository.list_assignments,
        access_repository.list_members,
        access_repository.list_roles,
        access_repository.list_role_assignments,
    )
    for read in reads:
        for context in (owner, as_member):
            with pytest.raises(AccessDenied):
                run(sessions, read, context)
    for context in (owner, as_member):
        with pytest.raises(AccessDenied):
            run(sessions, service.create_campus, context, name="x")
        with pytest.raises(AccessDenied):
            run(sessions, access_service.add_member, context, login_email="x@y.test")


def test_a_forged_support_context_gives_nothing(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    owner = platform_of(sessions).actor_user_id
    for grant_id in (1, 999):
        context = SupportContext(
            actor_user_id=owner, organization_id=tenant.organization.id, grant_id=grant_id
        )
        with pytest.raises(AccessDenied):
            run(sessions, repository.list_schools, context)


def test_a_subclass_cannot_pose_as_a_context(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")

    class Forged(AuthContext):
        pass

    forged = Forged(
        actor_user_id=tenant.admin.user_id,
        organization_id=tenant.organization.id,
        scope=tenant.context.scope,
    )
    with pytest.raises(AccessDenied):
        run(sessions, repository.list_schools, forged)


# --- Only an operator provisions ---


def test_a_tenant_administrator_has_no_platform_authority(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    forged = PlatformContext(actor_user_id=tenant.admin.user_id)
    with pytest.raises(AccessDenied):
        _create(sessions, forged)
    with pytest.raises(AccessDenied):
        run(sessions, service.set_organization_status, forged, tenant.organization.id, "INACTIVE")
    with pytest.raises(AccessDenied):
        suspend_account(sessions, forged, tenant.organization.id, tenant.admin.user_id)


@pytest.mark.parametrize("who", ["nobody", "support operator"])
def test_provisioning_needs_the_owner_role(
    sessions: Sessions, migrator_sessions, who: str
) -> None:
    if who == "nobody":
        user_id = 999_999
    else:
        user_id = run(
            migrator_sessions, admin.add_operator, login_email="s@p.test", role_code=SUPPORT
        ).user_id
    context = PlatformContext(actor_user_id=user_id)
    with pytest.raises(AccessDenied):
        _create(sessions, context)
    organization = make_organization(sessions, "A")
    with pytest.raises(AccessDenied):
        run(
            sessions,
            platform_service.appoint_first_administrator,
            context,
            organization_id=organization.id,
            login_email="x@y.test",
        )


def test_the_first_administrator_is_appointed_only_once(sessions: Sessions) -> None:
    organization = make_organization(sessions, "A")
    appoint_admin(sessions, organization.id)
    with pytest.raises(Conflict, match="already had"):
        appoint_admin(sessions, organization.id, "intruder")


def test_a_new_organization_has_the_role_but_no_members(
    sessions: Sessions, migrator_engine: Engine
) -> None:
    make_organization(sessions, "A")
    assert _count(migrator_engine, "role") == 1
    assert _count(migrator_engine, "organization_membership") == 0


# --- Operators and bootstrap ---


def test_bootstrap_works_once(sessions: Sessions, migrator_sessions, migrator_engine) -> None:
    for email in ("owner@platform.test", "second@platform.test"):
        with pytest.raises(Conflict, match="already"):
            run(migrator_sessions, admin.bootstrap, login_email=email)
    assert _count(migrator_engine, "platform_operator") == 1


def test_bootstrap_stays_closed_even_without_the_owner(
    sessions: Sessions, migrator_sessions, migrator_engine: Engine
) -> None:
    with migrator_engine.begin() as connection:
        connection.execute(text("UPDATE platform_operator SET status = 'INACTIVE'"))
    with pytest.raises(Conflict):
        run(migrator_sessions, admin.bootstrap, login_email="again@platform.test")


@pytest.mark.parametrize("round_", range(3))
def test_simultaneous_bootstraps_create_one_owner(
    migrator_sessions, migrator_engine: Engine, clean_organizations: None, round_: int
) -> None:
    outcomes = race(
        [
            lambda n=n: run(migrator_sessions, admin.bootstrap, login_email=f"o{n}@p.test")
            for n in range(4)
        ]
    )
    assert outcomes.count("saved") == 1, outcomes
    assert set(outcomes) <= {"saved", "Conflict", "ConcurrentUpdate", "TransientConflict"}, outcomes
    assert _count(migrator_engine, "platform_operator") == 1
    assert _count(migrator_engine, "user_account") == 1


def test_bootstrap_creates_no_credential_or_tenant_access(
    sessions: Sessions, migrator_engine: Engine
) -> None:
    assert _count(migrator_engine, "organization_membership") == 0
    assert _count(migrator_engine, "role_assignment") == 0


def test_the_application_account_cannot_bootstrap_or_add_operators(
    app_engine: Engine, clean_organizations: None, migrator_engine: Engine
) -> None:
    app_sessions = sessionmaker(app_engine, expire_on_commit=False)
    with pytest.raises(OperationalError) as error:
        run(app_sessions, admin.bootstrap, login_email="x@y.test")
    assert error.value.orig.args[0] == 1142
    assert _count(migrator_engine, "user_account") == 0  # all or nothing


def test_the_last_platform_owner_cannot_be_deactivated(
    sessions: Sessions, migrator_sessions
) -> None:
    owner = platform_of(sessions).actor_user_id
    with pytest.raises(LastAdministrator):
        run(migrator_sessions, admin.set_operator_status, user_id=owner, status="INACTIVE")
    second = run(
        migrator_sessions, admin.add_operator, login_email="b@platform.test", role_code=OWNER
    )
    # An unverified owner holds no effective authority and cannot satisfy the last-owner guard.
    with pytest.raises(AccessDenied):
        _create(sessions, PlatformContext(actor_user_id=second.user_id))
    with pytest.raises(LastAdministrator):
        run(migrator_sessions, admin.set_operator_status, user_id=owner, status="INACTIVE")

    verify_operator_email(sessions, second.user_id)
    assert _create(sessions, PlatformContext(actor_user_id=second.user_id))
    run(migrator_sessions, admin.set_operator_status, user_id=owner, status="INACTIVE")
    with pytest.raises(AccessDenied):
        _create(sessions, platform_of(sessions))


def test_operator_input_is_validated(sessions: Sessions, migrator_sessions) -> None:
    with pytest.raises(InvalidInput):
        run(migrator_sessions, admin.add_operator, login_email="x@y.test", role_code="ROOT")
    with pytest.raises(Conflict):
        run(
            migrator_sessions,
            admin.add_operator,
            login_email="owner@platform.test",
            role_code=SUPPORT,
        )


def test_operator_accounts_are_managed_only_by_administrative_tooling(
    sessions: Sessions,
) -> None:
    tenant = make_tenant(sessions, "A")
    guard = security_operator(sessions)
    with pytest.raises(Conflict, match="administrative tooling"):
        suspend_account(sessions, guard, tenant.organization.id, guard.actor_user_id)


# --- Command line tool ---


@pytest.fixture
def cli_database(migrator_test_settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "migrator_settings", lambda: migrator_test_settings)


def test_command_line_bootstrap_reports_no_personal_data(
    cli_database, clean_organizations: None, capsys: pytest.CaptureFixture
) -> None:
    assert cli.main(["bootstrap", "--email", "private@platform.test"]) == 0
    assert cli.main(["bootstrap", "--email", "private@platform.test"]) == 1
    output = capsys.readouterr()
    assert "private@platform.test" not in output.out + output.err
    assert "Refused" in output.err


@pytest.mark.parametrize("change", [{"host": "db.example.test"}, {"database": "school_erp_prod"}])
def test_command_line_refuses_other_databases(
    migrator_test_settings, monkeypatch: pytest.MonkeyPatch, change: dict
) -> None:
    from dataclasses import replace

    monkeypatch.setattr(cli, "migrator_settings", lambda: replace(migrator_test_settings, **change))
    assert cli.main(["bootstrap", "--email", "x@y.test"]) == 2
