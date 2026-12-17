"""STU-IMPL-001 migration rehearsal: 0999 -> 0998 -> 0997 install, refuse to lose data on
downgrade, and round-trip cleanly to the activated baseline (0035) on a disposable database."""

from __future__ import annotations

import pytest
from alembic import command
from sqlalchemy import Engine, text

from app.db.config import DatabaseSettings
from tests import org_support as sup
from tests.org_support import Sessions
from app.db.migration_graph import BASELINE
from tests.test_db_migrations import HEAD, _count, _head_config, _revisions, _tables

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

STUDENT_TABLES = {
    "student", "student_school_record", "student_identity_version", "student_personal_detail",
    "student_sensitive_detail", "student_document", "student_document_version", "student_duplicate_case",
}


def test_student_revisions_round_trip_and_refuse_to_drop_records(
    sessions: Sessions, migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    config = _head_config(migrator_test_settings)
    command.upgrade(config, "head")
    assert HEAD == "0997" and _revisions(migrator_engine) == ["0997"]
    assert STUDENT_TABLES <= _tables(migrator_engine)
    assert _count(migrator_engine, "SELECT COUNT(*) FROM permission WHERE code LIKE 'student%'") == 10
    command.check(config)  # models and migrations agree

    tenant = sup.make_tenant(sessions, "MigStudent")
    school_id = tenant.schools[0].id
    org_id = tenant.organization.id
    with migrator_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO student (organization_id, origin_school_id, status) VALUES (:o, :s, 'ACTIVE')"),
            {"o": org_id, "s": school_id},
        )
    # Each revision refuses to drop a populated table, and leaves the schema where it was.
    with pytest.raises(RuntimeError, match="Cannot downgrade 0999"):
        command.downgrade(config, BASELINE)
    assert _revisions(migrator_engine) == ["0999"]
    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == ["0997"]
    with migrator_engine.begin() as connection:
        connection.execute(text("DELETE FROM student"))

    # Empty: a clean round trip to the activated baseline and back.
    command.downgrade(config, BASELINE)
    assert _revisions(migrator_engine) == [BASELINE]
    assert not (STUDENT_TABLES & _tables(migrator_engine))
    assert _count(migrator_engine, "SELECT COUNT(*) FROM permission WHERE code LIKE 'student%'") == 0
    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == ["0997"]
    assert _count(migrator_engine, "SELECT COUNT(*) FROM permission WHERE code LIKE 'student%'") == 10
