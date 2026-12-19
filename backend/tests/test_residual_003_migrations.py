"""SCHOOL-FOUNDATION-FINAL-RESIDUAL-REMEDIATION-003: migration safety on a disposable database.

Covers the candidate downgrade guards (0029-0034), preservation of representative 0028 records
through the candidate upgrade, recovery from partial DDL by restoring a backup, and the known
non-reversibility of the activated revision 0026 (which is recorded here, not corrected).

The backup used here is logical (SHOW CREATE TABLE plus every row), taken and restored through
the migration identity on the disposable database. Full dump/restore drills of the same database
are run separately by infrastructure/verify-environment.ps1.
"""

from __future__ import annotations

import re

import pytest
from alembic import command
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.db.config import DatabaseSettings
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_db_migrations import HEAD, _head_config, _reset_disposable_schema, _revisions, _tables, fresh_pools  # noqa: F401
from tests.test_residual_002_governance_documents import _actor

CANDIDATES = ("0029", "0030", "0031", "0032", "0033", "0034")
GUARDED_TABLES = {
    "0029": ("academic_progression_rule", "approval_policy_rule", "school_setting", "policy_version"),
    "0030": ("institutional_appointment", "institutional_person", "institutional_body", "school_affiliation",
             "school_regulatory_profile", "institutional_identifier"),
    "0031": ("numbering_allocation", "numbering_counter", "numbering_scheme", "institutional_branding_profile",
             "institutional_document_link", "institutional_document_version", "institutional_document"),
    "0032": ("school_shift", "school_working_pattern", "subject_group_item", "subject_group",
             "curriculum_offering", "academic_subject", "academic_medium_assignment", "teaching_medium"),
    "0033": ("academic_capacity_plan", "academic_facility_association", "academic_campus_association",
             "campus_facility", "campus_floor", "campus_building"),
    "0034": ("bulk_import_batch", "academic_rollover_run"),
}


def _previous(revision: str) -> str:
    return f"{int(revision) - 1:04d}"


@pytest.fixture
def restore_head(migrator_test_settings: DatabaseSettings, migrator_engine: Engine, fresh_pools):
    """Whatever a test leaves behind, hand the next one a clean schema at head."""
    yield
    _reset_disposable_schema(migrator_engine)
    command.upgrade(_head_config(migrator_test_settings), "head")


def _insert_row(connection, table: str, **values) -> int:
    """A minimal row for a guard test: every mandatory column filled with a placeholder, with
    constraint checks off for this session only. Only its existence matters to the guard."""
    columns = connection.execute(
        text(
            "SELECT COLUMN_NAME, DATA_TYPE FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE()"
            " AND TABLE_NAME = :t AND IS_NULLABLE = 'NO' AND COLUMN_DEFAULT IS NULL"
            " AND EXTRA NOT LIKE '%auto_increment%' AND (GENERATION_EXPRESSION IS NULL OR GENERATION_EXPRESSION = '')"
        ),
        {"t": table},
    ).all()
    filled = {}
    for name, kind in columns:
        if kind in ("int", "bigint", "smallint", "tinyint", "mediumint", "decimal"):
            filled[name] = 1
        elif kind == "date":
            filled[name] = "2026-04-01"
        elif kind in ("datetime", "timestamp"):
            filled[name] = "2026-04-01 00:00:00"
        elif kind == "time":
            filled[name] = "08:00:00"
        elif kind in ("binary", "varbinary", "blob"):
            filled[name] = b"x"
        elif kind == "longtext":  # MariaDB JSON
            filled[name] = "{}"
        else:
            filled[name] = "X"
    filled.update(values)
    names = ", ".join(f"`{n}`" for n in filled)
    params = ", ".join(f":{n}" for n in filled)
    return connection.execute(text(f"INSERT INTO `{table}` ({names}) VALUES ({params})"), filled).lastrowid


class _Unchecked:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def __enter__(self):
        self.connection = self.engine.connect()
        self.transaction = self.connection.begin()
        self.connection.execute(text("SET SESSION foreign_key_checks = 0, check_constraint_checks = 0"))
        return self.connection

    def __exit__(self, kind, error, traceback) -> None:
        if kind is None:
            self.transaction.commit()
        else:
            self.transaction.rollback()
        self.connection.execute(text("SET SESSION foreign_key_checks = 1, check_constraint_checks = 1"))
        self.connection.commit()
        self.connection.close()


def _permission_ids(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        return dict(connection.execute(text("SELECT code, id FROM permission")).all())


@pytest.mark.integration
@pytest.mark.parametrize("revision", CANDIDATES)
def test_candidate_downgrade_guards_protect_data_and_custom_grants(
    revision: str, migrator_test_settings: DatabaseSettings, migrator_engine: Engine, restore_head
) -> None:
    cfg = _head_config(migrator_test_settings)
    previous = _previous(revision)
    _reset_disposable_schema(migrator_engine)
    command.upgrade(cfg, previous)
    before = _permission_ids(migrator_engine)
    command.upgrade(cfg, revision)
    new_codes = sorted(set(_permission_ids(migrator_engine)) - set(before))

    def refuses(match: str) -> None:
        with pytest.raises(RuntimeError, match=match):
            command.downgrade(cfg, previous)
        assert _revisions(migrator_engine) == [revision]

    for table in GUARDED_TABLES[revision]:
        with _Unchecked(migrator_engine) as connection:
            row_id = _insert_row(connection, table)
        refuses(table)
        with _Unchecked(migrator_engine) as connection:
            connection.execute(text(f"DELETE FROM `{table}` WHERE id = :i"), {"i": row_id})

    if new_codes:
        with _Unchecked(migrator_engine) as connection:
            role_id = _insert_row(connection, "role", is_system_role=0, role_code="CUSTOM_X")
            grant_id = _insert_row(
                connection, "role_permission", role_id=role_id,
                permission_id=_permission_ids(migrator_engine)[new_codes[0]],
            )
        refuses(re.escape(new_codes[0]))
        with _Unchecked(migrator_engine) as connection:
            connection.execute(text("DELETE FROM role_permission WHERE id = :i"), {"i": grant_id})
            connection.execute(text("DELETE FROM role WHERE id = :i"), {"i": role_id})

    # Additions made to tables that already existed are protected too.
    if revision == "0031":
        with _Unchecked(migrator_engine) as connection:
            person = _insert_row(connection, "institutional_person", school_id=1, scope_type="SCHOOL")
        refuses("institutional_person")
        with _Unchecked(migrator_engine) as connection:
            connection.execute(text("DELETE FROM institutional_person WHERE id = :i"), {"i": person})
    if revision == "0032":
        with _Unchecked(migrator_engine) as connection:
            entry = _insert_row(connection, "academic_calendar_entry", is_working_day=1, entry_type="OTHER")
        refuses("academic_calendar_entry")
        with _Unchecked(migrator_engine) as connection:
            connection.execute(text("DELETE FROM academic_calendar_entry WHERE id = :i"), {"i": entry})

    command.downgrade(cfg, previous)  # nothing to lose: reversible
    assert _revisions(migrator_engine) == [previous]
    assert not (set(GUARDED_TABLES[revision]) - {"institutional_person", "institutional_body", "institutional_appointment",
                "school_affiliation", "school_regulatory_profile", "institutional_identifier"}) & _tables(migrator_engine)
    assert not set(new_codes) & set(_permission_ids(migrator_engine))
    command.upgrade(cfg, "head")
    command.check(cfg)


# ── Preservation and recovery with representative records ────────────────────────────────────


def _columns(connection, table: str) -> list[str]:
    return list(
        connection.execute(
            text(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE()"
                " AND TABLE_NAME = :t AND (GENERATION_EXPRESSION IS NULL OR GENERATION_EXPRESSION = '')"
                " ORDER BY ORDINAL_POSITION"
            ),
            {"t": table},
        ).scalars()
    )


def _rows(engine: Engine, columns_by_table: dict[str, list[str]]) -> dict[str, set[tuple]]:
    with engine.connect() as connection:
        return {
            table: {
                tuple(row)
                for row in connection.execute(
                    text(f"SELECT {', '.join(f'`{c}`' for c in columns)} FROM `{table}`")
                ).all()
            }
            for table, columns in columns_by_table.items()
        }


def _schema(engine: Engine) -> dict[str, str]:
    with engine.connect() as connection:
        return {
            table: re.sub(r" AUTO_INCREMENT=\d+", "", connection.execute(text(f"SHOW CREATE TABLE `{table}`")).one()[1])
            for table in sorted(_tables(engine))
        }


def _backup(engine: Engine) -> dict:
    ddl = _schema(engine)
    data = {}
    with engine.connect() as connection:
        for table in ddl:
            columns = _columns(connection, table)
            names = ", ".join(f"`{c}`" for c in columns)
            data[table] = (columns, [tuple(r) for r in connection.execute(text(f"SELECT {names} FROM `{table}`")).all()])
    return {"ddl": ddl, "data": data}


def _restore(engine: Engine, backup: dict) -> None:
    _reset_disposable_schema(engine)
    raw = engine.raw_connection()
    try:
        cursor = raw.cursor()
        cursor.execute("SET foreign_key_checks = 0")
        for ddl in backup["ddl"].values():
            cursor.execute(ddl)  # no parameters: the DDL text is sent as is
        for table, (columns, rows) in backup["data"].items():
            if rows:
                names = ", ".join(f"`{c}`" for c in columns)
                marks = ", ".join(["%s"] * len(columns))
                cursor.executemany(f"INSERT INTO `{table}` ({names}) VALUES ({marks})", rows)
        cursor.execute("SET foreign_key_checks = 1")
        raw.commit()
    finally:
        raw.close()


def _representative_records(sessions: Sessions) -> None:
    """Organization, Schools, Campuses, assignment, users, memberships, a custom role with grants,
    role assignments, academic configuration with hierarchy, academic year and audit history,
    all written by the application's own services."""
    tenant = sup.make_tenant(sessions, "Rehearse")
    sup.assign(sessions, tenant, 0, 0, "2026-04-01")
    _person, client, headers = _actor(
        sessions, tenant, "rehearse_mgr",
        ("school.view", "campus.view", "academic.view", "academic.manage", "academic_calendar.manage"),
        tenant.schools[0],
    )
    base = f"/api/v1/organizations/{tenant.organization.id}/schools/{tenant.schools[0].id}"
    boards = {b["board_code"]: b for b in client.get(f"{base}/academic-boards", headers=headers).json()["items"]}
    config = client.post(
        f"{base}/academic-configs/from-template",
        headers=headers,
        json={"template_version_id": boards["CBSE"]["templates"][0]["latest_version_id"], "config_code": "RH",
              "name": "Rehearsal", "effective_from": "2026-04-01"},
    )
    assert config.status_code == 201, config.text
    year = client.post(
        f"{base}/academic-years",
        headers=headers,
        json={"year_code": "RH26", "name": "2026-27", "starts_on": "2026-04-01", "ends_on": "2027-03-31",
              "academic_config_id": config.json()["id"]},
    )
    assert year.status_code == 201, year.text


REPRESENTED = ("organization", "school", "campus", "school_campus_assignment", "user_account",
               "organization_membership", "role", "role_permission", "role_assignment",
               "school_academic_config", "academic_level", "academic_class", "academic_section",
               "academic_year", "audit_event")


@pytest.mark.integration
@pytest.mark.usefixtures("clean_organizations")
def test_representative_0028_records_survive_the_candidate_upgrade_and_a_partial_failure(
    sessions: Sessions, migrator_test_settings: DatabaseSettings, migrator_engine: Engine, restore_head
) -> None:
    cfg = _head_config(migrator_test_settings)
    _representative_records(sessions)
    command.downgrade(cfg, "0035")  # 0037 and 0036 hold nothing in these records, so it is lossless here
    # 0035 refuses to drop a clock that has been used, so set this synthetic database back
    # by hand before the lossless downgrade of the (empty) candidate tables below it.
    with migrator_engine.begin() as connection:
        connection.execute(text("DROP TABLE authorization_clock"))
    command.stamp(cfg, "0034")
    command.downgrade(cfg, "0028")
    assert _revisions(migrator_engine) == ["0028"]
    with migrator_engine.connect() as connection:
        columns = {t: _columns(connection, t) for t in sorted(_tables(migrator_engine)) if t != "alembic_version"}
    before = _rows(migrator_engine, columns)
    for table in REPRESENTED:
        assert before[table], f"{table} has no representative record"
    backup = _backup(migrator_engine)

    # A controlled partial failure: an object in the way of the second table 0029 creates.
    with migrator_engine.begin() as connection:
        connection.execute(text("CREATE TABLE school_setting (id INT PRIMARY KEY) ENGINE=InnoDB"))
    with pytest.raises(SQLAlchemyError):
        command.upgrade(cfg, "head")
    assert _revisions(migrator_engine) == ["0028"]
    assert {"policy_definition", "policy_version"} <= _tables(migrator_engine), "expected partial DDL"

    _restore(migrator_engine, backup)
    assert _revisions(migrator_engine) == ["0028"]
    assert _schema(migrator_engine) == backup["ddl"]
    assert _rows(migrator_engine, columns) == before

    command.upgrade(cfg, "head")
    assert _revisions(migrator_engine) == [HEAD]
    command.check(cfg)
    after = _rows(migrator_engine, columns)
    for table, rows in before.items():
        assert rows <= after[table], f"{table}: existing records changed or were lost"
        if table not in ("permission", "role_permission", "audit_event"):
            assert after[table] == rows, f"{table}: unexpected new records"


@pytest.mark.integration
def test_0026_cannot_be_downgraded_and_a_backup_restores_the_partial_ddl(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine, restore_head
) -> None:
    """Documents a known limitation of an activated revision. It is not fixed here."""
    cfg = _head_config(migrator_test_settings)
    _reset_disposable_schema(migrator_engine)
    command.upgrade(cfg, "0026")
    with migrator_engine.begin() as connection:
        connection.execute(text("INSERT INTO user_account (account_status, row_version) VALUES ('ACTIVE', 1)"))
    backup = _backup(migrator_engine)

    with pytest.raises(OperationalError) as refused:
        command.downgrade(cfg, "0025")
    assert refused.value.orig.args[0] == 1553
    assert _revisions(migrator_engine) == ["0026"]
    partial = _schema(migrator_engine)
    changed = sorted(t for t in backup["ddl"] if partial.get(t) != backup["ddl"][t])
    assert changed, "the failed downgrade is expected to leave partial DDL behind"
    print(f"\n0026_PARTIAL_DDL: changed_or_dropped_tables={changed}")

    _restore(migrator_engine, backup)
    assert _revisions(migrator_engine) == ["0026"]
    assert _schema(migrator_engine) == backup["ddl"]
    command.upgrade(cfg, "head")
    assert _revisions(migrator_engine) == [HEAD]
    command.check(cfg)


def test_0035_downgrade_refuses_to_lose_the_authorization_clock(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine, restore_head
) -> None:
    cfg = _head_config(migrator_test_settings)
    _reset_disposable_schema(migrator_engine)
    command.upgrade(cfg, "0035")
    command.downgrade(cfg, "0034")  # seeded with no history: nothing to lose
    assert "authorization_clock" not in _tables(migrator_engine)
    command.upgrade(cfg, "0035")

    moment = "2026-12-16 10:00:00.000000"
    with migrator_engine.begin() as connection:
        connection.execute(
            text("UPDATE authorization_clock SET started_through = :m, ended_through = :m"),
            {"m": moment},
        )

    def state() -> tuple:
        with migrator_engine.connect() as connection:
            row = connection.execute(
                text("SELECT started_through, ended_through FROM authorization_clock")
            ).one()
            triggers = connection.execute(
                text(
                    "SELECT COUNT(*) FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA ="
                    " DATABASE() AND EVENT_OBJECT_TABLE = 'authorization_clock'"
                )
            ).scalar_one()
        return str(row.started_through), str(row.ended_through), triggers

    before = state()
    for target in ("0034", "0028"):
        with pytest.raises(RuntimeError, match="Refusing to downgrade 0035"):
            command.downgrade(cfg, target)
        assert _revisions(migrator_engine) == ["0035"]
        assert state() == before


# ── 0036: approval precedence evidence and historical records ───────────────────────────────


@pytest.mark.integration
def test_0036_preserves_rules_enforces_its_checks_and_refuses_to_lose_its_data(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine, restore_head
) -> None:
    cfg = _head_config(migrator_test_settings)
    _reset_disposable_schema(migrator_engine)
    command.upgrade(cfg, "0035")
    with _Unchecked(migrator_engine) as connection:
        rule = _insert_row(
            connection, "approval_policy_rule", scope_type="TENANT", school_id=None, status="ACTIVE",
            rule_code="R36", target_kind="K", action_code="A",
        )

    # The Acer tip, so that the downgrades below walk one history. Head is checked at the end.
    command.upgrade(cfg, "0041")
    assert _revisions(migrator_engine) == ["0041"]
    command.downgrade(cfg, "0036")  # 0037 holds nothing here, so it is lossless; the rest examines 0036 alone
    assert _revisions(migrator_engine) == ["0036"]
    with migrator_engine.connect() as connection:
        # An existing rule is untouched and is not mandatory: behaviour for existing rules is unchanged.
        assert connection.execute(
            text("SELECT is_mandatory, status, rule_code FROM approval_policy_rule WHERE id = :i"), {"i": rule}
        ).one() == (0, "ACTIVE", "R36")

    # Only a Trust (TENANT) rule can be mandatory, enforced by the database itself.
    with pytest.raises(SQLAlchemyError, match="mandatory_scope"), migrator_engine.begin() as connection:
        connection.execute(text("SET SESSION foreign_key_checks = 0"))  # isolate the CHECK from the School key
        connection.execute(text("UPDATE approval_policy_rule SET scope_type = 'SCHOOL', school_id = 1, is_mandatory = 1"
                                " WHERE id = :i"), {"i": rule})

    def refuses() -> None:
        with pytest.raises(RuntimeError, match="Refusing to downgrade 0036"):
            command.downgrade(cfg, "0035")
        assert _revisions(migrator_engine) == ["0036"]

    # Each thing that exists only in 0036 blocks the downgrade until it is deliberately removed.
    with migrator_engine.begin() as connection:
        connection.execute(text("UPDATE approval_policy_rule SET is_mandatory = 1 WHERE id = :i"), {"i": rule})
    refuses()
    with migrator_engine.begin() as connection:
        connection.execute(text("UPDATE approval_policy_rule SET is_mandatory = 0 WHERE id = :i"), {"i": rule})
    with _Unchecked(migrator_engine) as connection:
        request = _insert_row(connection, "approval_request", policy_rule_id=rule)
    refuses()
    with _Unchecked(migrator_engine) as connection:
        connection.execute(text("DELETE FROM approval_request WHERE id = :i"), {"i": request})
    for table in ("school_working_pattern", "school_shift"):
        with _Unchecked(migrator_engine) as connection:
            row = _insert_row(connection, table, is_historical=1, historical_reason="Register", status="RETIRED",
                              effective_to="2026-05-01")
        refuses()
        with _Unchecked(migrator_engine) as connection:
            connection.execute(text(f"DELETE FROM `{table}` WHERE id = :i"), {"i": row})

    command.downgrade(cfg, "0035")  # nothing of 0036's own left: lossless
    with migrator_engine.connect() as connection:
        assert "is_mandatory" not in _columns(connection, "approval_policy_rule")
        assert "policy_rule_id" not in _columns(connection, "approval_request")
        assert "is_historical" not in _columns(connection, "school_shift")
        assert connection.execute(text("SELECT COUNT(*) FROM approval_policy_rule WHERE id = :i"), {"i": rule}).scalar_one() == 1
    command.upgrade(cfg, "head")
    command.check(cfg)
