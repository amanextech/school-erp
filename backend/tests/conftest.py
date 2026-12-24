"""Integration-test guard rails.

Database tests run only when SCHOOL_ERP_RUN_DB_TESTS=1 against a verified
disposable environment (never port 3306, school-erp-mariadb, or persistent
school_erp_dev / school_erp_test).
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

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
from app.db.safety import (
    UnsafeTargetError,
    load_disposable_identity,
    validate_disposable_target,
    validate_settings_consistency,
)
from app.platform import admin as platform_admin

# The authorization clock's witness file: never in the developer's home during tests.
os.environ.setdefault(
    "SCHOOL_ERP_AUTHZ_CLOCK_WITNESS",
    str(Path(tempfile.mkdtemp(prefix="authz-clock-")) / "witness.json"),
)

# SECURITY-FOUNDATION-001: the real Cloudflare Siteverify check needs outbound HTTPS, so it is
# collected only on request (SCHOOL_ERP_TURNSTILE_PROVIDER_TEST=1) instead of being skipped,
# which keeps "a skipped test fails the run" meaningful for the regular suite.
collect_ignore = (
    []
    if os.environ.get("SCHOOL_ERP_TURNSTILE_PROVIDER_TEST") == "1"
    else ["test_turnstile_provider.py"]
)

def _guarded(settings: DatabaseSettings) -> DatabaseSettings:
    try:
        identity = load_disposable_identity()
        candidate = replace(settings, database=identity.test_database)
        validate_disposable_target(candidate, expected_role="test")
    except UnsafeTargetError as error:
        pytest.fail(str(error))
    return candidate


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
def app_engine(
    app_test_settings: DatabaseSettings,
    authority_test_settings: DatabaseSettings,
    migrator_test_settings: DatabaseSettings,
) -> Iterator[Engine]:
    try:
        validate_settings_consistency(
            app_test_settings, authority_test_settings, migrator_test_settings
        )
    except UnsafeTargetError as error:
        pytest.fail(str(error))
    engine = create_database_engine(app_test_settings)
    # Confirm the target before any test is allowed to write to it.
    with engine.connect() as connection:
        version, database = connection.execute(text("SELECT VERSION(), DATABASE()")).one()
    assert version.startswith("11.8.") and "MariaDB" in version, "unexpected server"
    assert database == app_test_settings.database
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
def fresh_authorization_clock() -> Iterator[None]:
    """Each test gets a new clock, so nothing one test arranged carries into the next."""
    from app.authz import clock

    clock.set_clock(None)
    yield
    clock.set_clock(None)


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
    "staff_teaching_assignment",
    "staff_record_access",
    "school_teacher_access_setting",
    # STUDENT FOUNDATION (children first)
    "student_government_identifier",
    "student_government_id_type",
    "student_regulatory_mapping",
    "student_privacy_request_event",
    "student_import_row",
    "student_identity_match_decision",
    "student_retention_hold",
    "student_privacy_request",
    "student_identity_match_case",
    "student_consent_decision",
    "student_retention_policy",
    "student_processing_purpose",
    "student_import_job",
    "student_readmission",
    "student_certificate_version",
    "student_certificate",
    "student_certificate_config",
    "student_withdrawal",
    "student_promotion_item",
    "student_promotion_batch",
    "student_transfer",
    "student_eligibility_exception",
    "student_subject_enrollment",
    "student_eligibility_rule",
    "student_enrollment_placement",
    "student_enrollment",
    "register_readmission_decision",
    "general_register_entry",
    "student_identifier",
    "school_register_policy",
    "student_emergency_contact",
    "student_guardian_relationship",
    "related_person",
    "student_duplicate_case",
    "student_document_version",
    "student_document",
    "student_sensitive_detail",
    "student_personal_detail",
    "student_identity_version",
    "student_school_record",
    "student",
    # STUDENT FOUNDATION (children first)
    "student_duplicate_case",
    "student_document_version",
    "student_document",
    "student_sensitive_detail",
    "student_personal_detail",
    "student_identity_version",
    "student_school_record",
    "student",
    # PRIVACY-LEGAL-001-BE evidence and synthetic document versions (the document and
    # purpose catalogues are seeded by migration and stay).
    "privacy_request_event",
    "privacy_request",
    "consent_record",
    "policy_acceptance",
    "legal_document_version",
    "institutional_document_link",
    "compliance_requirement",
    "institutional_document_validity",
    "institutional_branding_profile",
    "institutional_document_version",
    "institutional_document",
    "numbering_allocation",
    "numbering_counter",
    "numbering_scheme",
    "institutional_appointment",
    "institutional_person",
    "institutional_body",
    "school_affiliation",
    "school_regulatory_profile",
    "institutional_identifier",
    "organization_legal_profile",
    "academic_progression_rule",
    "school_setting",
    "policy_version",
    "workspace_context",
    # Session-bound codes (0052) go before the sessions they reference.
    "mobile_otp_challenge",
    "email_otp_challenge",
    "auth_session",
    "external_identity",
    # 0053: before the invitations, organizations and accounts they reference.
    "account_activation",
    "account_recovery_case",
    "transactional_outbox",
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
    "approval_decision",
    "academic_capacity_plan",
    "approval_request",
    "permission_delegation",
    "organization_module_entitlement",
    "approval_policy_rule",  # after approval_request: requests record the rule that governed them (0036)
    "support_access_grant_action",
    "support_access_grant",
    "user_permission_override",
    "rbac_sod_rule",
    "role_assignment",
    "role_permission",
    "role",
    "campus_administrator",
    "organization_membership",
    "platform_bootstrap",
    "platform_operator_invitation_role",
    "platform_operator_invitation",
    "platform_role_assignment",
    "platform_operator",
    "school_campus_assignment",
    "academic_facility_association",
    "academic_campus_association",
    "campus_facility",
    "campus_floor",
    "campus_building",
    "academic_calendar_entry",
    "academic_rollover_run",
    "bulk_import_batch",
    "academic_term",
    "school_working_pattern",
    "school_shift",
    "academic_year",
    "subject_group_item",
    "subject_group",
    "curriculum_offering",
    "academic_subject",
    "academic_medium_assignment",
    "teaching_medium",
    "academic_section",
    "academic_class",
    "academic_level",
    "academic_stream",
    "academic_department",
    "school_academic_config",
    "campus",
    "school",
    "organization",
    "password_credential",
    "password_recovery_token",
    "contact_link_challenge",
    "mobile_registration_intent",
    "email_registration_intent",
    "user_account",
)


def _empty_organization_tables(engine: Engine) -> None:
    with engine.begin() as connection:
        present = set(connection.scalars(text("SHOW TABLES")))
        columns = "SHOW COLUMNS FROM support_access_grant LIKE 'renews_grant_id'"
        if "support_access_grant" in present and connection.execute(text(columns)).first():
            connection.execute(text("UPDATE support_access_grant SET renews_grant_id = NULL"))
        if "academic_level" in present:
            connection.execute(text("UPDATE academic_level SET parent_level_id = NULL"))
            connection.execute(text("UPDATE academic_capacity_plan SET supersedes_plan_id = NULL"))
        if "institutional_document" in present:
            connection.execute(text("UPDATE institutional_document SET current_version_id = NULL"))
        if "compliance_requirement" in present:
            connection.execute(text("UPDATE compliance_requirement SET supersedes_id = NULL"))
        if "school_affiliation" in present:
            connection.execute(text("UPDATE school_affiliation SET superseded_by_id = NULL"))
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
        if "legal_document_version" in present:
            connection.execute(text("UPDATE legal_document_version SET supersedes_version_id = NULL"))
        columns = "SHOW COLUMNS FROM academic_template LIKE 'organization_id'"
        if "academic_template" in present and connection.execute(text(columns)).first():
            # Trust-owned templates (TRUST-018); the product-seeded catalogue stays.
            connection.execute(text("UPDATE school_academic_config SET source_template_version_id = NULL"))
            connection.execute(
                text(
                    "DELETE FROM academic_template_version WHERE template_id IN "
                    "(SELECT id FROM academic_template WHERE organization_id IS NOT NULL) ORDER BY id DESC"
                )
            )
            connection.execute(text("DELETE FROM academic_template WHERE organization_id IS NOT NULL"))
        for table in ORGANIZATION_TABLES:
            if table in present:
                # Self-referencing history tables: newest first, so no row outlives its referrer.
                order = " ORDER BY id DESC" if table in ("general_register_entry", "student_identifier", "student_subject_enrollment", "student_government_identifier", "role") else ""
                connection.execute(text(f"DELETE FROM {table}{order}"))


@pytest.fixture
def clean_organizations(migrator_engine: Engine) -> Iterator[None]:
    """Synthetic rows only, removed by the migration identity (the app cannot DELETE)."""
    _empty_organization_tables(migrator_engine)
    yield
    _empty_organization_tables(migrator_engine)


@pytest.fixture
def platform_owner(migrator_engine: Engine, clean_organizations: None) -> int:
    """The bootstrapped Platform Owner's user id, with the login email verified.

    Platform authority requires a verified email (``operator_identity_pending``). In the
    product the owner verifies it in the app; here the migrator records that state.
    Tests of the pending state clear ``email_verified_at`` themselves.
    """
    with Session(migrator_engine, expire_on_commit=False) as session:
        user_id = platform_admin.bootstrap(session, login_email="owner@platform.test").user_id
    with migrator_engine.begin() as connection:
        connection.execute(
            text("UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :i"),
            {"i": user_id},
        )
    return user_id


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


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Third-party provider and live Valkey server checks run only when asked for.

    They are deselected rather than skipped, so a skipped database test still fails CI.
    """
    external = []
    if os.environ.get("SCHOOL_ERP_TURNSTILE_PROVIDER_TEST") != "1":
        external += [item for item in items if item.get_closest_marker("external_provider")]
    if os.environ.get("SCHOOL_ERP_RUN_VALKEY_TESTS") != "1":
        # CI runs no Valkey server; the file's other tests use a fake client and still run.
        external += [item for item in items if item.name.startswith("test_valkey_integration_")]
    if external:
        config.hook.pytest_deselected(items=external)
        items[:] = [item for item in items if item not in external]


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Where database tests are mandatory (CI), a skipped test is a failure."""
    if os.environ.get("SCHOOL_ERP_REQUIRE_DB_TESTS") != "1":
        return
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    skipped = len(reporter.stats.get("skipped", [])) if reporter else 0
    if skipped or session.testscollected == 0:
        print(f"\nSCHOOL_ERP_REQUIRE_DB_TESTS: {skipped} tests were skipped; failing the run.")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture
def approval_policy(monkeypatch):
    """Register a TEST-ONLY approval policy; the production registry has none approved."""
    from app.approvals import policy
    from app.authz.context import ScopeType

    monkeypatch.setattr(policy, "_REGISTRY", dict(policy._REGISTRY))
    chosen = policy.ApprovalPolicy(
        request_type="TEST_SCHOOL_CHANGE",
        description="Test-only policy (not a product approval type).",
        target_kinds=frozenset({"TEST_TARGET"}),
        actions=frozenset({"TEST_CHANGE"}),
        create_permission="organization.view",
        approve_permission="school.manage",
        scopes=frozenset({ScopeType.TENANT, ScopeType.SCHOOL}),
    )
    policy.register_policy(chosen)
    return chosen
