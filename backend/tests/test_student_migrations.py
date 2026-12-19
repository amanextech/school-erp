"""Student migration rehearsal: 0999 -> ... -> 0994 -> 0993 -> 0992 install, refuse to lose
data on downgrade, and round-trip cleanly to the activated baseline (0035) on a disposable
database (STU-IMPL-001 and STU-IMPL-002; AC-21 and AC-22)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text

from app.db.config import DatabaseSettings
from app.db.migration_graph import BASELINE
from tests.test_db_migrations import (
    HEAD,
    _count,
    _head_config,
    _reset_disposable_schema,
    _revisions,
    _tables,
)

# The Student chain's own tip. These rehearsals pin it: downgrading from the merged head would
# unwind the Acer chain as well, and the refusals under test belong to Student revisions.
STUDENT_HEAD = "0989"

pytestmark = pytest.mark.integration

STUDENT_TABLES = {
    "student", "student_school_record", "student_identity_version", "student_personal_detail",
    "student_sensitive_detail", "student_document", "student_document_version", "student_duplicate_case",
    "related_person", "student_guardian_relationship", "student_emergency_contact",
    "student_identifier", "general_register_entry", "school_register_policy", "register_readmission_decision",
    "student_enrollment", "student_enrollment_placement", "student_eligibility_rule",
    "student_subject_enrollment", "student_eligibility_exception",
    "student_transfer", "student_promotion_batch", "student_promotion_item", "student_withdrawal",
    "student_certificate_config", "student_certificate", "student_certificate_version", "student_readmission",
    "student_import_job",
    "student_import_row",
    "student_identity_match_case",
    "student_identity_match_decision",
    "student_processing_purpose",
    "student_consent_decision",
    "student_privacy_request",
    "student_privacy_request_event",
    "student_retention_policy",
    "student_retention_hold",
    "student_government_id_type",
    "student_government_identifier",
    "student_regulatory_mapping",
}
PERMISSIONS = "SELECT COUNT(*) FROM permission WHERE code LIKE 'student%'"


def _run(engine: Engine, statement: str, **values) -> None:
    with engine.begin() as connection:
        connection.execute(text(statement), values)


@pytest.fixture
def student_schema(
    clean_organizations: None, migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> Iterator[Config]:
    """An empty database at the Student tip, put back on the integrated head whatever the outcome."""
    config = _head_config(migrator_test_settings)
    _reset_disposable_schema(migrator_engine)
    command.upgrade(config, STUDENT_HEAD)
    yield config
    _reset_disposable_schema(migrator_engine)
    command.upgrade(config, "head")


def _institution(engine: Engine, label: str) -> tuple[int, int]:
    """One organization and school, written directly: the services need the head schema and catalogue."""
    _run(engine, "INSERT INTO organization (legal_name, display_name, timezone, status, row_version)"
         " VALUES (:n, :n, 'Asia/Kolkata', 'ACTIVE', 1)", n=f"Synthetic Trust {label}")
    org = _count(engine, "SELECT MAX(id) FROM organization")
    _run(engine, "INSERT INTO school (organization_id, school_code, legal_name, display_name, status, row_version)"
         " VALUES (:o, 'S1', :n, :n, 'ACTIVE', 1)", o=org, n=f"Synthetic School {label}")
    return org, _count(engine, "SELECT MAX(id) FROM school")


def test_student_revisions_round_trip_and_refuse_to_drop_records(
    student_schema: Config, migrator_engine: Engine
) -> None:
    config = student_schema
    assert _revisions(migrator_engine) == [STUDENT_HEAD]
    assert STUDENT_TABLES <= _tables(migrator_engine)
    assert _count(migrator_engine, PERMISSIONS) == 68

    org, school = _institution(migrator_engine, "MigStudent")
    _run(migrator_engine, "INSERT INTO student (organization_id, origin_school_id, status) VALUES (:o, :s, 'ACTIVE')",
         o=org, s=school)
    student = _count(migrator_engine, "SELECT MAX(id) FROM student")
    _run(migrator_engine, "INSERT INTO related_person (organization_id, origin_school_id, full_name, status)"
         " VALUES (:o, :s, 'Synthetic Person', 'ACTIVE')", o=org, s=school)
    person = _count(migrator_engine, "SELECT MAX(id) FROM related_person")
    _run(migrator_engine, "INSERT INTO student_emergency_contact (organization_id, student_id, person_id,"
         " relationship_label, priority, status, started_on) VALUES (:o, :s, :p, 'Aunt', 1, 'ACTIVE', '2026-01-01')",
         o=org, s=student, p=person)

    # Each revision refuses to drop a populated table and leaves the schema where it was.
    _run(migrator_engine, "INSERT INTO student_government_id_type (organization_id, type_code, display_name,"
         " authority_name, min_length, max_length, character_class, status, row_version)"
         " VALUES (:o, 'SYNTH', 'Synthetic type', 'Synthetic authority', 4, 12, 'NUMERIC', 'ACTIVE', 1)", o=org)
    with pytest.raises(RuntimeError, match="Cannot downgrade 0989"):
        command.downgrade(config, BASELINE)
    assert _revisions(migrator_engine) == [STUDENT_HEAD]
    _run(migrator_engine, "DELETE FROM student_government_id_type")
    _run(migrator_engine, "INSERT INTO student_processing_purpose (organization_id, purpose_code, description,"
         " lawful_basis, policy_reference, status, row_version) VALUES (:o, 'SYNTH', 'Synthetic', 'CONSENT',"
         " 'Synthetic policy', 'ACTIVE', 1)", o=org)
    with pytest.raises(RuntimeError, match="Cannot downgrade 0990"):
        command.downgrade(config, BASELINE)
    assert _revisions(migrator_engine) == ["0990"]
    _run(migrator_engine, "DELETE FROM student_processing_purpose")
    with migrator_engine.begin() as connection:  # a stand-in row: only the guard is under test here
        connection.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        connection.execute(text(
            "INSERT INTO student_withdrawal (organization_id, school_id, student_id, record_id, leaving_on, reason)"
            " VALUES (:o, :s, :st, 1, '2026-04-01', 'Synthetic')"), {"o": org, "s": school, "st": student})
        connection.execute(text("SET FOREIGN_KEY_CHECKS = 1"))
    with pytest.raises(RuntimeError, match="Cannot downgrade 0991"):
        command.downgrade(config, BASELINE)
    assert _revisions(migrator_engine) == ["0991"]
    _run(migrator_engine, "DELETE FROM student_withdrawal")
    _run(migrator_engine, "INSERT INTO student_eligibility_rule (organization_id, school_id, rule_code, name, rule_type,"
         " threshold_years, effective_from) VALUES (:o, :s, 'R-1', 'Synthetic rule', 'MIN_AGE', 5, '2026-01-01')",
         o=org, s=school)
    with pytest.raises(RuntimeError, match="Cannot downgrade 0992"):
        command.downgrade(config, BASELINE)
    assert _revisions(migrator_engine) == ["0992"]
    _run(migrator_engine, "DELETE FROM student_eligibility_rule")
    with migrator_engine.begin() as connection:  # a stand-in row: only the guard is under test here
        connection.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        connection.execute(text(
            "INSERT INTO student_enrollment (organization_id, school_id, student_id, student_school_record_id,"
            " academic_year_id, config_id, status, started_on, activated_at)"
            " VALUES (:o, :s, :st, 1, 1, 1, 'ACTIVE', '2026-04-01', '2026-04-01 00:00:00')"),
            {"o": org, "s": school, "st": student})
        connection.execute(text("SET FOREIGN_KEY_CHECKS = 1"))
    with pytest.raises(RuntimeError, match="Cannot downgrade 0993"):
        command.downgrade(config, BASELINE)
    assert _revisions(migrator_engine) == ["0993"]
    _run(migrator_engine, "DELETE FROM student_enrollment")
    _run(migrator_engine, "INSERT INTO school_register_policy (organization_id, school_id, readmission_gr_rule,"
         " basis_reference, effective_from, status) VALUES (:o, :s, 'CASE_BY_CASE', 'Synthetic basis', '2026-01-01', 'ACTIVE')",
         o=org, s=school)
    with pytest.raises(RuntimeError, match="Cannot downgrade 0994"):
        command.downgrade(config, BASELINE)
    assert _revisions(migrator_engine) == ["0994"]
    _run(migrator_engine, "DELETE FROM school_register_policy")
    with pytest.raises(RuntimeError, match="Cannot downgrade 0995"):
        command.downgrade(config, BASELINE)
    assert _revisions(migrator_engine) == ["0995"]
    _run(migrator_engine, "DELETE FROM student_emergency_contact")
    _run(migrator_engine, "INSERT INTO student_guardian_relationship (organization_id, student_id, person_id,"
         " relationship_type, status, started_on) VALUES (:o, :s, :p, 'MOTHER', 'ACTIVE', '2026-01-01')",
         o=org, s=student, p=person)
    with pytest.raises(RuntimeError, match="Cannot downgrade 0996"):
        command.downgrade(config, BASELINE)
    assert _revisions(migrator_engine) == ["0996"]
    _run(migrator_engine, "DELETE FROM student_guardian_relationship")
    with pytest.raises(RuntimeError, match="Cannot downgrade 0996"):  # the person remains
        command.downgrade(config, BASELINE)
    _run(migrator_engine, "DELETE FROM related_person")
    with pytest.raises(RuntimeError, match="Cannot downgrade 0999"):  # the student remains
        command.downgrade(config, BASELINE)
    assert _revisions(migrator_engine) == ["0999"]
    command.upgrade(config, STUDENT_HEAD)
    assert _revisions(migrator_engine) == [STUDENT_HEAD]
    _run(migrator_engine, "DELETE FROM audit_event WHERE subject_kind LIKE 'student%'")
    for table in ("student_school_record", "student"):
        _run(migrator_engine, f"DELETE FROM {table}")

    # Empty: a clean round trip to the activated baseline and back.
    command.downgrade(config, BASELINE)
    assert _revisions(migrator_engine) == [BASELINE]
    assert not (STUDENT_TABLES & _tables(migrator_engine))
    assert _count(migrator_engine, PERMISSIONS) == 0
    command.upgrade(config, STUDENT_HEAD)
    assert _revisions(migrator_engine) == [STUDENT_HEAD]
    assert _count(migrator_engine, PERMISSIONS) == 68
    # The ASUS-tip to integrated-head path, and models agree with the merged migrations.
    command.upgrade(config, "head")
    assert _revisions(migrator_engine) == [HEAD]
    command.check(config)


def test_0994_keeps_existing_student_school_records_including_readmission_history(
    student_schema: Config, migrator_engine: Engine
) -> None:
    """STU-IMPL-003-R1: ``uq_student_record_scope`` is added over existing records without loss."""
    config = student_schema
    org, school = _institution(migrator_engine, "MigScope")
    command.downgrade(config, "0995")
    assert _revisions(migrator_engine) == ["0995"]
    _run(migrator_engine, "INSERT INTO student (organization_id, origin_school_id, status) VALUES (:o, :s, 'ACTIVE')",
         o=org, s=school)
    student = _count(migrator_engine, "SELECT MAX(id) FROM student")
    _run(migrator_engine, "INSERT INTO student_school_record (organization_id, student_id, school_id, status, origin,"
         " started_on, ended_on) VALUES (:o, :st, :s, 'ENDED', 'CREATED', '2025-04-01', '2025-12-31')",
         o=org, st=student, s=school)
    _run(migrator_engine, "INSERT INTO student_school_record (organization_id, student_id, school_id, status, origin,"
         " started_on) VALUES (:o, :st, :s, 'ACTIVE', 'READMISSION', '2026-04-01')", o=org, st=student, s=school)
    before = _count(migrator_engine, "SELECT COUNT(*) FROM student_school_record")
    command.upgrade(config, STUDENT_HEAD)  # adds the key over the existing rows
    assert _revisions(migrator_engine) == [STUDENT_HEAD] and before == 2
    # 0991: a school record created by a transfer is history that the older schema cannot represent.
    _run(migrator_engine, "UPDATE student_school_record SET origin = 'TRANSFER' WHERE status = 'ACTIVE'")
    with pytest.raises(RuntimeError, match="created by a transfer"):
        command.downgrade(config, "0992")
    assert _revisions(migrator_engine) == ["0991"]
    _run(migrator_engine, "UPDATE student_school_record SET origin = 'READMISSION' WHERE origin = 'TRANSFER'")
    assert _count(migrator_engine, f"SELECT COUNT(*) FROM student_school_record WHERE student_id = {student}") == 2
    assert _count(migrator_engine, "SELECT COUNT(DISTINCT origin) FROM student_school_record") == 2
    command.downgrade(config, "0995")  # empty register tables: the key is removed, the records stay
    assert _count(migrator_engine, "SELECT COUNT(*) FROM student_school_record") == 2
    command.upgrade(config, STUDENT_HEAD)
    _run(migrator_engine, "DELETE FROM student_school_record")
    _run(migrator_engine, "DELETE FROM student")
    command.upgrade(config, "head")  # leave the database at the integrated head
    assert _revisions(migrator_engine) == [HEAD]
