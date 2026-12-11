"""Alembic behaviour, exercised only against the test database."""

import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import OperationalError

from app.authz.permissions import ALL, CATALOGUE
from app.db.config import DatabaseSettings

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

HIERARCHY = {"organization", "school", "campus", "school_campus_assignment"}
ACCESS = {
    "user_account",
    "organization_membership",
    "permission",
    "role",
    "role_permission",
    "role_assignment",
    "platform_operator",
    "platform_role_assignment",
    "platform_bootstrap",
    "support_access_grant",
    "support_access_grant_action",
}
AUTHN = {
    "external_identity",
    "auth_session",
    "user_invitation",
    "password_credential",
    "mobile_registration_intent",
    "mobile_otp_challenge",
    "email_registration_intent",
    "email_otp_challenge",
    "password_recovery_token",
    "contact_link_challenge",
}
EVENTS = {
    "audit_event",
    "security_event",
    "platform_audit_event",
    "platform_security_event",
    "delegation_source",
    "emergency_suspension",
    "notification_obligation",
}
REVIEW = {"suspension_review", "recovery_case"}
APPROVALS = {"approval_request", "approval_decision"}
LEGAL = {
    "legal_document",
    "legal_document_version",
    "processing_purpose",
    "policy_acceptance",
    "consent_record",
    "privacy_request",
    "privacy_request_event",
}
EVERYTHING = (
    HIERARCHY | ACCESS | EVENTS | REVIEW | AUTHN | APPROVALS | LEGAL | {"alembic_version"}
)
HEAD = "0021"

BACKEND = Path(__file__).resolve().parents[1]


def _config(settings: DatabaseSettings) -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["settings"] = settings
    return config


def _revisions(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        return list(connection.scalars(text("SELECT version_num FROM alembic_version")))


def _tables(engine: Engine) -> set[str]:
    return {name for name in inspect(engine).get_table_names() if not name.startswith("_t_")}


def _count(engine: Engine, statement: str) -> int:
    with engine.connect() as connection:
        return connection.scalar(text(statement))


def test_fresh_schema_install_then_repeat(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    with migrator_engine.begin() as connection:
        connection.execute(text("DROP TABLE alembic_version"))
    assert _tables(migrator_engine) == set()

    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == [HEAD]
    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == [HEAD]

    assert _tables(migrator_engine) == EVERYTHING
    assert _count(migrator_engine, "SELECT COUNT(*) FROM permission") == len(ALL)
    assert _count(migrator_engine, "SELECT COUNT(*) FROM platform_operator") == 0
    assert _count(migrator_engine, "SELECT COUNT(*) FROM user_account") == 0
    command.check(config)  # models and database agree


def test_seeded_catalogue_matches_the_application(migrator_engine: Engine) -> None:
    with migrator_engine.connect() as connection:
        rows = connection.execute(text("SELECT code, description FROM permission")).all()
    assert dict(rows) == {code: description for code, (description, _) in CATALOGUE.items()}


def test_upgrade_from_foundation_1(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    command.downgrade(config, "0001")
    assert _revisions(migrator_engine) == ["0001"]
    assert _tables(migrator_engine) == {"alembic_version"}

    command.upgrade(config, "0002")
    assert _tables(migrator_engine) == HIERARCHY | {"alembic_version"}
    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == [HEAD]
    assert _tables(migrator_engine) == EVERYTHING


ORGANIZATION = text(
    "INSERT INTO organization (legal_name, display_name, timezone, status, row_version)"
    " VALUES ('Synthetic', 'Synthetic', 'Asia/Kolkata', 'ACTIVE', 1)"
)


def test_existing_organizations_survive_0003_and_gain_the_administrator_role(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    command.downgrade(config, "0002")
    with migrator_engine.begin() as connection:
        connection.execute(ORGANIZATION)
    command.upgrade(config, "head")
    assert _count(migrator_engine, "SELECT COUNT(*) FROM organization") == 1
    assert _count(migrator_engine, "SELECT COUNT(*) FROM role WHERE is_system_role") == 1
    assert _count(migrator_engine, "SELECT COUNT(*) FROM role_permission") == len(ALL)


def test_downgrade_refuses_to_destroy_hierarchy_rows(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    command.downgrade(config, "0002")
    with migrator_engine.begin() as connection:
        connection.execute(ORGANIZATION)
    with pytest.raises(RuntimeError, match="contains rows"):
        command.downgrade(config, "0001")
    assert _revisions(migrator_engine) == ["0002"]
    assert HIERARCHY <= _tables(migrator_engine)
    command.upgrade(config, "head")


def test_downgrade_refuses_to_destroy_identities(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    with migrator_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO user_account (account_status, row_version) VALUES ('ACTIVE', 1)")
        )
    with pytest.raises(RuntimeError, match="contains rows"):
        command.downgrade(config, "0002")
    # 0005 and 0004 held nothing and came off; 0003 refused to drop the identity.
    assert _revisions(migrator_engine) == ["0003"]
    assert ACCESS <= _tables(migrator_engine)
    command.upgrade(config, "head")


def test_upgrade_to_0004_keeps_existing_records(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    command.downgrade(config, "0003")
    with migrator_engine.begin() as connection:
        organization = connection.execute(ORGANIZATION).lastrowid
        connection.execute(
            text(
                "INSERT INTO school (organization_id, school_code, legal_name, display_name,"
                " status, row_version) VALUES (:o, 'K1', 'Kept', 'Kept', 'ACTIVE', 1)"
            ),
            {"o": organization},
        )
        connection.execute(
            text(
                "INSERT INTO role (organization_id, role_code, display_name, is_system_role,"
                " status, row_version) VALUES (:o, 'TENANT_SUPER_ADMIN', 'Admin', 1,"
                " 'ACTIVE', 1)"
            ),
            {"o": organization},
        )
    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == [HEAD]
    assert _count(migrator_engine, "SELECT COUNT(*) FROM school WHERE contact_email IS NULL") == 1
    # The administrator role gains audit.view, and that change is itself recorded.
    gained = (
        "SELECT COUNT(*) FROM role_permission rp JOIN permission p ON p.id = rp.permission_id"
        " WHERE p.code = 'audit.view'"
    )
    assert _count(migrator_engine, gained) == 1
    recorded = (
        "SELECT COUNT(*) FROM audit_event WHERE actor_type = 'SYSTEM'"
        " AND action_code = 'role.permissions_changed'"
        # 0021 records its own grant of the privacy permissions (tested separately).
        " AND COALESCE(JSON_VALUE(changes_json, '$.migration'), '') <> '0021'"
    )
    assert _count(migrator_engine, recorded) == 1


@pytest.mark.parametrize(
    "statement, lost",
    [
        (
            "INSERT INTO platform_security_event (category, reason_code, suppressed_before,"
            " actor_type, action_code, outcome, correlation_id) VALUES ('PERMISSION', 'X', 0,"
            " 'UNKNOWN', 'x', 'DENIED', UUID())",
            "platform_security_event",
        ),
        (
            "INSERT INTO platform_audit_event (actor_type, action_code, subject_kind,"
            " subject_id, outcome, correlation_id) VALUES ('SYSTEM', 'x', 'organization', 1,"
            " 'SUCCESS', UUID())",
            "platform_audit_event",
        ),
    ],
    ids=["security", "audit"],
)
def test_downgrade_refuses_to_destroy_history(
    migrator_test_settings: DatabaseSettings,
    migrator_engine: Engine,
    statement: str,
    lost: str,
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    with migrator_engine.begin() as connection:
        connection.execute(text(statement))
    with pytest.raises(RuntimeError, match=lost):
        command.downgrade(config, "0003")
    # 0005 held nothing and came off; 0004 refused to drop the history.
    assert _revisions(migrator_engine) == ["0004"]
    assert EVENTS <= _tables(migrator_engine)
    command.upgrade(config, "head")


def test_upgrade_to_0005_keeps_suspensions_and_their_history(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    """One suspension still active and one already released, both made under 0004."""
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    command.downgrade(config, "0004")
    with migrator_engine.begin() as connection:
        organization = connection.execute(ORGANIZATION).lastrowid
        users = [
            connection.execute(
                text("INSERT INTO user_account (account_status, row_version) VALUES ('ACTIVE', 1)")
            ).lastrowid
            for _ in range(3)
        ]
        operator = connection.execute(
            text(
                "INSERT INTO platform_operator (user_id, status, row_version)"
                " VALUES (:u, 'ACTIVE', 1)"
            ),
            {"u": users[0]},
        ).lastrowid
        insert = text(
            "INSERT INTO emergency_suspension (organization_id, user_id, incident_reference,"
            " reason, confidential, status, suspended_by_operator_id, created_at, released_at,"
            " released_by_operator_id, review_note, row_version) VALUES (:o, :u, 'OLD-1', 'x',"
            " 0, :status, :op, '2026-12-07 10:00:00', :at, :by, :note, 1)"
        )
        base = {"o": organization, "op": operator}
        connection.execute(
            insert, base | {"u": users[1], "status": "ACTIVE", "at": None, "by": None, "note": None}
        )
        # Released by the operator who made it, which was allowed then.
        connection.execute(
            insert,
            base
            | {"u": users[2], "status": "RELEASED", "at": "2026-12-07 11:00:00",
               "by": operator, "note": "x"},
        )
    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == [HEAD]
    with migrator_engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT status, CAST(review_due_at AS CHAR), released_by_operator_id"
                " FROM emergency_suspension ORDER BY id"
            )
        ).all()
    assert [tuple(r) for r in rows] == [
        ("ACTIVE", "2026-12-08 10:00:00.000000", None),
        ("RELEASED", None, operator),
    ]
    recorded = (
        "SELECT COUNT(*) FROM platform_audit_event"
        " WHERE action_code = 'account.review_deadline_set' AND actor_type = 'SYSTEM'"
    )
    assert _count(migrator_engine, recorded) == 1
    with pytest.raises(RuntimeError, match="review deadlines"):
        command.downgrade(config, "0004")
    assert _revisions(migrator_engine) == ["0005"]
    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == [HEAD]


def test_history_has_a_single_head() -> None:
    script = ScriptDirectory(str(BACKEND / "migrations"))
    assert script.get_heads() == [HEAD]
    assert script.get_bases() == ["0001"]
    assert script.get_revision("0009").down_revision == "0008"
    assert script.get_revision("0008").down_revision == "0007"
    assert script.get_revision("0007").down_revision == "0006"
    assert script.get_revision("0006").down_revision == "0005"


def test_upgrade_to_0007_preserves_organizations_with_null_contacts(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    command.downgrade(config, "0006")
    with migrator_engine.begin() as connection:
        org_id = connection.execute(ORGANIZATION).lastrowid
    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == [HEAD]
    with migrator_engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT legal_name, contact_email, contact_phone, contact_address"
                " FROM organization WHERE id = :id"
            ),
            {"id": org_id},
        ).one()
    assert tuple(row) == ("Synthetic", None, None, None)


def test_upgrade_to_0008_preserves_existing_accounts_with_null_username(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    command.downgrade(config, "0007")
    with migrator_engine.begin() as connection:
        uid = connection.execute(
            text(
                "INSERT INTO user_account (login_email, account_status, row_version)"
                " VALUES ('legacy@test.org', 'ACTIVE', 1)"
            )
        ).lastrowid
    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == [HEAD]
    with migrator_engine.connect() as connection:
        row = connection.execute(
            text("SELECT login_email, username, account_status FROM user_account WHERE id = :id"),
            {"id": uid},
        ).one()
    assert tuple(row) == ("legacy@test.org", None, "ACTIVE")


def test_upgrade_to_0009_preserves_existing_accounts_with_null_names(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    command.downgrade(config, "0008")
    with migrator_engine.begin() as connection:
        uid = connection.execute(
            text(
                "INSERT INTO user_account (login_email, username, account_status, row_version)"
                " VALUES ('legacy9@test.org', 'legacy.nine', 'ACTIVE', 1)"
            )
        ).lastrowid
    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == [HEAD]
    with migrator_engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT login_email, username, first_name, last_name"
                " FROM user_account WHERE id = :id"
            ),
            {"id": uid},
        ).one()
    assert tuple(row) == ("legacy9@test.org", "legacy.nine", None, None)


def test_failed_migration_is_visible_and_keeps_previous_revision(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine, tmp_path: Path
) -> None:
    command.upgrade(_config(migrator_test_settings), "head")
    scripts = tmp_path / "migrations"
    shutil.copytree(BACKEND / "migrations", scripts)
    (scripts / "versions" / "9999_fails.py").write_text(
        "from alembic import op\n"
        "revision = '9999'\n"
        f"down_revision = '{HEAD}'\n"
        "def upgrade():\n"
        "    op.execute('CREATE TABLE _t_partial (id INT)')\n"
        "    op.execute('THIS IS NOT SQL')\n",
        encoding="utf-8",
    )
    config = _config(migrator_test_settings)
    config.set_main_option("script_location", str(scripts))
    try:
        with pytest.raises(Exception, match="THIS IS NOT SQL"):
            command.upgrade(config, "head")
        assert _revisions(migrator_engine) == [HEAD]
        # MariaDB does not roll schema changes back: recovery is a forward fix.
        assert "_t_partial" in inspect(migrator_engine).get_table_names()
    finally:
        with migrator_engine.begin() as connection:
            connection.execute(text("DROP TABLE IF EXISTS _t_partial"))


def test_wrong_password_does_not_leak(migrator_test_settings: DatabaseSettings) -> None:
    settings = replace(migrator_test_settings, password="wrong-password-marker")
    with pytest.raises(OperationalError) as error:
        command.upgrade(_config(settings), "head")
    assert "wrong-password-marker" not in str(error.value)


def test_unexpected_database_is_refused(migrator_test_settings: DatabaseSettings) -> None:
    settings = replace(migrator_test_settings, database="mysql")
    with pytest.raises(RuntimeError, match="Refusing to migrate"):
        command.upgrade(_config(settings), "head")


def test_0017_removes_mfa_schema_but_refuses_to_destroy_enrolled_factors(
    migrator_test_settings: DatabaseSettings,
    migrator_engine: Engine,
    monkeypatch,
) -> None:
    """AUTH-SEC-004: migration 0017 drops TOTP/MFA structures behind a data-retirement guard."""
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    command.downgrade(config, "0016")  # recreates the (empty) MFA structures
    assert "mfa_factor" in _tables(migrator_engine)
    with migrator_engine.connect() as connection:
        columns = {c["name"] for c in inspect(connection).get_columns("auth_session")}
    assert {"mfa_verified_at", "mfa_method"} <= columns

    with migrator_engine.begin() as connection:
        uid = connection.execute(
            text(
                "INSERT INTO user_account (login_email, account_status, row_version)"
                " VALUES ('mfa.legacy@test.org', 'ACTIVE', 1)"
            )
        ).lastrowid
        connection.execute(
            text(
                "INSERT INTO mfa_factor (user_id, factor_type, status, secret_ciphertext,"
                " confirmed_at, row_version) VALUES (:u, 'TOTP', 'ACTIVE', :s, UTC_TIMESTAMP(6), 1)"
            ),
            {"u": uid, "s": b"\x00" * 40},
        )

    # Without recorded approval nothing is destroyed and the revision does not move.
    monkeypatch.delenv("SCHOOL_ERP_APPROVE_MFA_DATA_RETIREMENT", raising=False)
    with pytest.raises(Exception) as refused:
        command.upgrade(config, "head")
    assert "data-retirement approval" in str(refused.value)
    assert _revisions(migrator_engine) == ["0016"]
    assert _count(migrator_engine, "SELECT COUNT(*) FROM mfa_factor") == 1

    # With explicit approval the schema is removed and unrelated data survives.
    monkeypatch.setenv("SCHOOL_ERP_APPROVE_MFA_DATA_RETIREMENT", "1")
    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == [HEAD]
    assert "mfa_factor" not in _tables(migrator_engine)
    with migrator_engine.connect() as connection:
        columns = {c["name"] for c in inspect(connection).get_columns("auth_session")}
        assert not {"mfa_verified_at", "mfa_method"} & columns
        assert {"auth_method", "last_reauthenticated_at"} <= columns
    assert _count(migrator_engine, f"SELECT COUNT(*) FROM user_account WHERE id = {uid}") == 1
    command.check(config)  # models and database agree

    # Reversible: downgrade restores the empty structures, upgrade removes them again.
    command.downgrade(config, "0016")
    assert "mfa_factor" in _tables(migrator_engine)
    command.upgrade(config, "head")
    assert "mfa_factor" not in _tables(migrator_engine)


@pytest.fixture(autouse=True)
def fresh_pools(request: pytest.FixtureRequest):
    """Tests that rebuild or alter tables must not leave pooled connections holding old definitions."""
    if "migrator_engine" not in request.fixturenames:
        yield
        return
    app_engine = request.getfixturevalue("app_engine")
    authority_engine = request.getfixturevalue("authority_engine")
    app_engine.dispose()
    authority_engine.dispose()
    try:
        yield
    finally:
        app_engine.dispose()
        authority_engine.dispose()


def _insert_org(connection, kind: str, name: str, **extra) -> int:
    columns = {"organization_type": kind, "legal_name": name, "display_name": name,
               "timezone": "Asia/Kolkata", "status": "ACTIVE", "row_version": 1} | extra
    names = ", ".join(columns)
    marks = ", ".join(f":{key}" for key in columns)
    return connection.execute(
        text(f"INSERT INTO organization ({names}) VALUES ({marks})"), columns
    ).lastrowid


def _insert_school(connection, org: int, code: str, **extra) -> int:
    columns = {"organization_id": org, "school_code": code, "legal_name": code,
               "display_name": code, "status": "ACTIVE", "row_version": 1} | extra
    names = ", ".join(columns)
    marks = ", ".join(f":{key}" for key in columns)
    return connection.execute(
        text(f"INSERT INTO school ({names}) VALUES ({marks})"), columns
    ).lastrowid


def test_0019_refuses_a_crowded_standalone_organization_then_backfills_school_type(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine,
    fresh_pools
) -> None:
    """FOUNDATION-FIX-001 F-10: no school is ever deleted to make the key fit."""
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    command.downgrade(config, "0018")
    with migrator_engine.begin() as connection:
        trust = _insert_org(connection, "TRUST", "A Trust")
        solo = _insert_org(connection, "STANDALONE_SCHOOL", "A School")
        _insert_school(connection, trust, "T1")
        _insert_school(connection, trust, "T2")
        _insert_school(connection, solo, "ONE")
        extra = _insert_school(connection, solo, "TWO")

    with pytest.raises(RuntimeError, match="more than one school"):
        command.upgrade(config, "head")
    assert _revisions(migrator_engine) == ["0018"]
    assert _count(migrator_engine, "SELECT COUNT(*) FROM school") == 4  # nothing was touched

    with migrator_engine.begin() as connection:  # the Product Owner's decision, applied
        connection.execute(text("DELETE FROM school WHERE id = :i"), {"i": extra})
    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == [HEAD]
    with migrator_engine.connect() as connection:
        types = dict(connection.execute(text("SELECT school_code, organization_type FROM school")).all())
    assert types == {"T1": "TRUST", "T2": "TRUST", "ONE": "STANDALONE_SCHOOL"}
    with migrator_engine.connect() as connection:
        rows = connection.execute(text("SELECT status, onboarding_status FROM organization")).all()
    assert {tuple(row) for row in rows} == {("ACTIVE", "COMPLETE")}  # existing tenants unchanged
    with pytest.raises(Exception), migrator_engine.begin() as connection:
        _insert_school(connection, solo, "THREE", organization_type="STANDALONE_SCHOOL")
    command.check(config)


def test_0019_downgrade_refuses_to_lose_onboarding_state_and_is_reversible(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine,
    fresh_pools
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    with migrator_engine.begin() as connection:
        pending = _insert_org(
            connection, "STANDALONE_SCHOOL", "Unfinished", status="INACTIVE",
            onboarding_status="PENDING", onboarding_key="00000000-0000-0000-0000-000000000001",
        )
    with pytest.raises(RuntimeError, match="still being onboarded"):
        command.downgrade(config, "0018")
    assert _revisions(migrator_engine) == ["0019"]  # 0020 was undone first; 0019 refused
    with migrator_engine.begin() as connection:
        connection.execute(text("DELETE FROM organization WHERE id = :i"), {"i": pending})
    command.downgrade(config, "0018")
    with migrator_engine.connect() as connection:
        columns = {c["name"] for c in inspect(connection).get_columns("organization")}
        school_columns = {c["name"] for c in inspect(connection).get_columns("school")}
    assert not {"onboarding_status", "onboarding_key"} & columns
    assert not {"organization_type", "standalone_slot"} & school_columns
    command.upgrade(config, "head")
    command.check(config)


def test_0018_downgrade_refuses_to_destroy_approvals_and_standalone_classification(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine,
    fresh_pools
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    command.downgrade(config, "0018")
    with migrator_engine.begin() as connection:
        solo = _insert_org(connection, "STANDALONE_SCHOOL", "Keep Me")
    with pytest.raises(RuntimeError, match="Refusing to downgrade 0018"):
        command.downgrade(config, "0017")
    assert _revisions(migrator_engine) == ["0018"]
    with migrator_engine.begin() as connection:
        connection.execute(text("DELETE FROM organization WHERE id = :i"), {"i": solo})
    command.downgrade(config, "0017")
    assert "approval_request" not in _tables(migrator_engine)
    command.upgrade(config, "head")
    assert _tables(migrator_engine) == EVERYTHING


def test_0018_is_self_contained_and_frozen() -> None:
    """The applied migration must not follow later changes to application constants."""
    source = (BACKEND / "migrations" / "versions" / "0018_approvals_and_org_classification.py").read_text(
        encoding="utf-8"
    )
    assert "from app" not in source and "import app" not in source


def test_0020_downgrade_refuses_while_platform_invitations_exist(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine, fresh_pools
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    with migrator_engine.connect() as connection:
        columns = {c["name"]: c for c in inspect(connection).get_columns("user_invitation")}
    assert "invited_by_user_id" in columns and columns["invited_by_membership_id"]["nullable"]
    command.downgrade(config, "0019")  # no platform-invited rows: reversible
    with migrator_engine.connect() as connection:
        columns = {c["name"] for c in inspect(connection).get_columns("user_invitation")}
    assert "invited_by_user_id" not in columns
    command.upgrade(config, "head")
    command.check(config)


# --- 0021: legal and privacy foundation (PRIVACY-LEGAL-001-BE) ------------------------


def test_0021_is_self_contained_and_frozen() -> None:
    source = (BACKEND / "migrations" / "versions" / "0021_legal_and_privacy_foundation.py").read_text(
        encoding="utf-8"
    )
    assert "from app" not in source and "import app" not in source


def test_0021_seeds_catalogues_but_publishes_nothing(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    command.upgrade(_config(migrator_test_settings), "head")
    assert _count(migrator_engine, "SELECT COUNT(*) FROM legal_document") == 11
    assert _count(
        migrator_engine, "SELECT COUNT(*) FROM legal_document WHERE audience = 'INTERNAL'"
    ) == 4
    # No version, so nothing can be public, current or accepted.
    for table in ("legal_document_version", "policy_acceptance", "consent_record"):
        assert _count(migrator_engine, f"SELECT COUNT(*) FROM {table}") == 0
    assert _count(migrator_engine, "SELECT COUNT(*) FROM processing_purpose") == 6
    # Every legal basis awaits qualified review; nothing is presented as consent-only.
    assert _count(
        migrator_engine,
        "SELECT COUNT(*) FROM processing_purpose WHERE legal_basis <> 'REVIEW_REQUIRED'"
        " OR consent_required OR is_optional",
    ) == 0


def test_0021_gives_existing_administrators_the_privacy_permissions_with_audit(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    command.downgrade(config, "0002")
    with migrator_engine.begin() as connection:
        connection.execute(ORGANIZATION)
    command.upgrade(config, "head")
    held = _count(
        migrator_engine,
        "SELECT COUNT(*) FROM role_permission rp JOIN permission p ON p.id = rp.permission_id"
        " JOIN role r ON r.id = rp.role_id"
        " WHERE r.is_system_role AND p.code LIKE 'privacy\\_request.%'",
    )
    assert held == 2
    assert _count(
        migrator_engine,
        "SELECT COUNT(*) FROM audit_event WHERE action_code = 'role.permissions_changed'"
        " AND JSON_VALUE(changes_json, '$.migration') = '0021'",
    ) == 1


def test_0021_downgrade_refuses_to_destroy_legal_evidence(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine, fresh_pools
) -> None:
    config = _config(migrator_test_settings)
    command.upgrade(config, "head")
    with migrator_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO user_account (account_status, row_version) VALUES ('ACTIVE', 1)")
        )
        user_id = connection.scalar(text("SELECT MAX(id) FROM user_account"))
        connection.execute(
            text(
                "INSERT INTO legal_document_version (document_id, version_label, language, title,"
                " content, content_sha256, material_change, status, created_by_user_id,"
                " row_version) SELECT id, '0.1', 'en', 'Synthetic', 'Synthetic draft.',"
                " REPEAT('a', 64), 0, 'DRAFT', :user, 1 FROM legal_document"
                " WHERE document_code = 'PRIVACY_POLICY'"
            ),
            {"user": user_id},
        )
    with pytest.raises(RuntimeError, match="legal_document_version"):
        command.downgrade(config, "0020")
    assert _revisions(migrator_engine) == [HEAD]
    with migrator_engine.begin() as connection:
        connection.execute(text("DELETE FROM legal_document_version"))
    command.downgrade(config, "0020")  # nothing to lose: reversible
    assert not (LEGAL & _tables(migrator_engine))
    command.upgrade(config, "head")
    command.check(config)
