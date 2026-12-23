"""Populated 0048 -> 0050 rehearsal: preservation, downgrade refusal and downgrade."""

from __future__ import annotations

import pytest
from alembic import command
from sqlalchemy import Engine, text

from app.db.config import DatabaseSettings
from tests.test_db_migrations import (
    _head_config,
    _reset_disposable_schema,
    _revisions,
    _tables,
)

pytestmark = pytest.mark.integration

ADDED_TABLES = {"staff_record_access", "school_teacher_access_setting"}
ADDED_COLUMNS = {
    "student_guardian_relationship": {
        "contact_restriction", "restriction_reason", "restricted_at", "restricted_by_user_id",
    },
    "organization_membership": {"work_email", "work_phone"},
}

SEED = (
    "INSERT INTO organization (id, organization_type, onboarding_status, legal_name, display_name,"
    " status, timezone, row_version) VALUES (1, 'TRUST', 'COMPLETE', 'Synthetic', 'Synthetic',"
    " 'ACTIVE', 'Asia/Kolkata', 1)",
    "INSERT INTO school (id, organization_id, organization_type, school_code, legal_name,"
    " display_name, status, row_version) VALUES (10, 1, 'TRUST', 'S1', 'School', 'School', 'ACTIVE', 1)",
    "INSERT INTO user_account (id, account_status, row_version) VALUES (5, 'ACTIVE', 1)",
    "INSERT INTO organization_membership (id, organization_id, user_id, membership_status,"
    " row_version) VALUES (7, 1, 5, 'ACTIVE', 1)",
    "INSERT INTO student (id, organization_id, origin_school_id, status, row_version)"
    " VALUES (20, 1, 10, 'ACTIVE', 1)",
    "INSERT INTO related_person (id, organization_id, origin_school_id, full_name, status,"
    " row_version) VALUES (30, 1, 10, 'Synthetic Parent', 'ACTIVE', 1)",
    "INSERT INTO student_guardian_relationship (id, organization_id, student_id, person_id,"
    " relationship_type, status, is_primary, started_on, verification_status, row_version)"
    " VALUES (40, 1, 20, 30, 'MOTHER', 'ACTIVE', 0, '2025-06-01', 'UNVERIFIED', 1)",
)


def _snapshot(engine: Engine):
    """Every row of every table, leaving out what 0049 and 0050 add."""
    found = {}
    with engine.connect() as conn:
        for table in sorted(_tables(engine) - {"alembic_version"} - ADDED_TABLES):
            rows = conn.execute(text(f"SELECT * FROM `{table}`")).mappings().all()
            skip = ADDED_COLUMNS.get(table, set())
            found[table] = sorted(
                repr([(k, v) for k, v in row.items() if k not in skip]) for row in rows
            )
    return found


def _run(engine: Engine, *statements: str) -> None:
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


def test_0048_to_0050_preserves_data_and_downgrades_only_when_unused(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    cfg = _head_config(migrator_test_settings)
    _reset_disposable_schema(migrator_engine)
    try:
        command.upgrade(cfg, "0048")
        _run(migrator_engine, *SEED)
        before = _snapshot(migrator_engine)

        command.upgrade(cfg, "0050")
        assert _revisions(migrator_engine) == ["0050"]
        assert _snapshot(migrator_engine) == before
        with migrator_engine.connect() as conn:
            assert conn.scalar(text(
                "SELECT contact_restriction FROM student_guardian_relationship WHERE id = 40"
            )) == "NONE"

        recorded = (
            (
                "UPDATE student_guardian_relationship SET contact_restriction = 'WITHHOLD',"
                " restriction_reason = 'r', restricted_at = UTC_TIMESTAMP(6),"
                " restricted_by_user_id = 5 WHERE id = 40",
                "UPDATE student_guardian_relationship SET contact_restriction = 'NONE',"
                " restriction_reason = NULL, restricted_at = NULL, restricted_by_user_id = NULL"
                " WHERE id = 40",
            ),
            (
                "UPDATE organization_membership SET work_phone = '+919800000000' WHERE id = 7",
                "UPDATE organization_membership SET work_phone = NULL WHERE id = 7",
            ),
            (
                "INSERT INTO school_teacher_access_setting (organization_id, school_id,"
                " guardian_contacts_enabled, row_version) VALUES (1, 10, 0, 1)",
                "DELETE FROM school_teacher_access_setting",
            ),
        )
        for make, undo in recorded:
            _run(migrator_engine, make)
            with pytest.raises(RuntimeError, match="0050"):
                command.downgrade(cfg, "0049")
            _run(migrator_engine, undo)
        command.downgrade(cfg, "0049")

        _run(
            migrator_engine,
            "INSERT INTO staff_record_access (organization_id, school_id, membership_id, effect,"
            " target_kind, student_id, starts_on, reason, granted_by_user_id, row_version)"
            " VALUES (1, 10, 7, 'DENY', 'STUDENT', 20, '2026-01-01', 'r', 5, 1)",
        )
        with pytest.raises(RuntimeError, match="0049"):
            command.downgrade(cfg, "0048")
        _run(migrator_engine, "DELETE FROM staff_record_access")
        command.downgrade(cfg, "0048")
        assert _revisions(migrator_engine) == ["0048"]
        assert not ADDED_TABLES & _tables(migrator_engine)
        # The membership and guardian rows were touched above; compare without their timestamps.
        strip = lambda snap: {t: r for t, r in snap.items() if t not in ADDED_COLUMNS}  # noqa: E731
        assert strip(_snapshot(migrator_engine)) == strip(before)

        command.upgrade(cfg, "head")
        command.check(cfg)
    finally:
        _reset_disposable_schema(migrator_engine)
        command.upgrade(cfg, "head")
