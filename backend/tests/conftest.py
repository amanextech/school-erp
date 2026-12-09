"""Integration-test guard rails.

Database tests run only when SCHOOL_ERP_RUN_DB_TESTS=1, only against a loopback
host, and only in the school_erp_test database, whatever the environment names.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import replace

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.audit.denials import LIMITER
from app.db.config import (
    DatabaseSettings,
    app_settings,
    authority_settings,
    migrator_settings,
)
from app.db.engine import create_database_engine
from app.platform import admin as platform_admin

TEST_DATABASE = "school_erp_test"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _guarded(settings: DatabaseSettings) -> DatabaseSettings:
    if settings.host not in LOOPBACK_HOSTS:
        pytest.fail("Database tests only run against a loopback host.")
    return replace(settings, database=TEST_DATABASE)


@pytest.fixture(scope="session")
def db_enabled() -> None:
    if os.environ.get("SCHOOL_ERP_RUN_DB_TESTS") != "1":
        pytest.skip("Set SCHOOL_ERP_RUN_DB_TESTS=1 to run MariaDB integration tests.")


@pytest.fixture(scope="session")
def app_test_settings(db_enabled: None) -> DatabaseSettings:
    return _guarded(app_settings())


@pytest.fixture(scope="session")
def authority_test_settings(db_enabled: None) -> DatabaseSettings:
    return _guarded(authority_settings())


@pytest.fixture(scope="session")
def migrator_test_settings(db_enabled: None) -> DatabaseSettings:
    return _guarded(migrator_settings())


@pytest.fixture(scope="session")
def app_engine(app_test_settings: DatabaseSettings) -> Iterator[Engine]:
    engine = create_database_engine(app_test_settings)
    # Confirm the target before any test is allowed to write to it.
    with engine.connect() as connection:
        version, database = connection.execute(text("SELECT VERSION(), DATABASE()")).one()
    assert version.startswith("11.8.") and "MariaDB" in version, "unexpected server"
    assert database == TEST_DATABASE
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def migrator_engine(
    migrator_test_settings: DatabaseSettings, app_engine: Engine
) -> Iterator[Engine]:
    engine = create_database_engine(migrator_test_settings, pooled=False)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def authority_engine(
    authority_test_settings: DatabaseSettings, app_engine: Engine
) -> Iterator[Engine]:
    engine = create_database_engine(authority_test_settings)
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def fresh_denial_limits() -> None:
    """The denial rate limiter lives for the whole process."""
    LIMITER.reset()


@pytest.fixture
def scratch_table(migrator_engine: Engine) -> Iterator[str]:
    """The disposable table the application account may fully write (test database only).

    The name is fixed because the grant, made by provisioning, is per table.
    """
    name = "_t_scratch"
    with migrator_engine.begin() as connection:
        connection.execute(
            text(
                f"CREATE TABLE IF NOT EXISTS {name}"
                " (id INT PRIMARY KEY, note VARCHAR(100)) ENGINE=InnoDB"
            )
        )
        connection.execute(text(f"DELETE FROM {name}"))
    yield name
    with migrator_engine.begin() as connection:
        connection.execute(text(f"DELETE FROM {name}"))


# Every table holding test rows, children first. The permission catalogue is seeded
# by migration and stays.
ORGANIZATION_TABLES = (
    "auth_session",
    "external_identity",
    "user_invitation",
    "notification_obligation",
    "recovery_case",
    "suspension_review",
    "emergency_suspension",
    "delegation_source",
    "audit_event",
    "security_event",
    "platform_audit_event",
    "platform_security_event",
    "support_access_grant_action",
    "support_access_grant",
    "role_assignment",
    "role_permission",
    "role",
    "organization_membership",
    "platform_bootstrap",
    "platform_role_assignment",
    "platform_operator",
    "school_campus_assignment",
    "campus",
    "school",
    "organization",
    "password_credential",
    "user_account",
)


def _empty_organization_tables(engine: Engine) -> None:
    with engine.begin() as connection:
        present = set(connection.scalars(text("SHOW TABLES")))
        columns = "SHOW COLUMNS FROM support_access_grant LIKE 'renews_grant_id'"
        if "support_access_grant" in present and connection.execute(text(columns)).first():
            connection.execute(text("UPDATE support_access_grant SET renews_grant_id = NULL"))
        columns = "SHOW COLUMNS FROM emergency_suspension LIKE 'release_review_id'"
        if "emergency_suspension" in present and connection.execute(text(columns)).first():
            # Unlink releases from their reviews so both can be removed.
            connection.execute(
                text(
                    "UPDATE emergency_suspension SET review_due_at = NULL,"
                    " release_review_id = NULL WHERE status = 'RELEASED'"
                )
            )
            connection.execute(text("DELETE FROM notification_obligation"))
            connection.execute(text("DELETE FROM recovery_case"))
            connection.execute(text("DELETE FROM suspension_review"))
        for table in ORGANIZATION_TABLES:
            if table in present:
                connection.execute(text(f"DELETE FROM {table}"))


@pytest.fixture
def clean_organizations(migrator_engine: Engine) -> Iterator[None]:
    """Synthetic rows only, removed by the migration identity (the app cannot DELETE)."""
    _empty_organization_tables(migrator_engine)
    yield
    _empty_organization_tables(migrator_engine)


@pytest.fixture
def platform_owner(migrator_engine: Engine, clean_organizations: None) -> int:
    """The bootstrapped Platform Owner's user id."""
    with Session(migrator_engine, expire_on_commit=False) as session:
        return platform_admin.bootstrap(session, login_email="owner@platform.test").user_id


@pytest.fixture
def sessions(
    app_engine: Engine, authority_engine: Engine, migrator_engine: Engine, platform_owner: int
) -> sessionmaker[Session]:
    """Sessions with exactly the application account's privileges.

    ``org_support.run`` uses the authority account for the operations that need it.
    """
    info = {"platform_owner": platform_owner}
    authority = sessionmaker(authority_engine, expire_on_commit=False, info=info)
    migrator = sessionmaker(migrator_engine, expire_on_commit=False)
    return sessionmaker(
        app_engine,
        expire_on_commit=False,
        info={**info, "authority": authority, "migrator": migrator},
    )


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Where database tests are mandatory (CI), a skipped test is a failure."""
    if os.environ.get("SCHOOL_ERP_REQUIRE_DB_TESTS") != "1":
        return
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    skipped = len(reporter.stats.get("skipped", [])) if reporter else 0
    if skipped or session.testscollected == 0:
        print(f"\nSCHOOL_ERP_REQUIRE_DB_TESTS: {skipped} tests were skipped; failing the run.")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
