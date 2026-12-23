"""Populated 0047 -> 0048 rehearsal: preservation, downgrade refusal and downgrade."""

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

TEACHING = "('teaching_assignment.view', 'teaching_assignment.manage')"

SEED = (
    "INSERT INTO organization (id, organization_type, onboarding_status, legal_name, display_name,"
    " status, timezone, row_version) VALUES (1, 'TRUST', 'COMPLETE', 'Synthetic', 'Synthetic',"
    " 'ACTIVE', 'Asia/Kolkata', 1)",
    "INSERT INTO school (id, organization_id, organization_type, school_code, legal_name,"
    " display_name, status, row_version) VALUES (10, 1, 'TRUST', 'S1', 'School', 'School', 'ACTIVE', 1)",
    "INSERT INTO role (id, organization_id, role_code, display_name, is_system_role, status,"
    " row_version) VALUES (100, 1, 'TENANT_SUPER_ADMIN', 'Trust Super Admin', 1, 'ACTIVE', 1),"
    " (101, 1, 'CUSTOM', 'Custom', 0, 'ACTIVE', 1)",
    "INSERT INTO role_permission (organization_id, role_id, permission_id, grant_status, row_version)"
    " SELECT 1, r.id, p.id, 'ACTIVE', 1 FROM role r JOIN permission p ON p.code = 'school.view'",
)


def _snapshot(engine: Engine, limits: dict[str, int] | None = None):
    """Every row of every table; for the two tables that gain rows, only the earlier ids."""
    found = {}
    with engine.connect() as conn:
        for table in sorted(_tables(engine) - {"alembic_version", "staff_teaching_assignment"}):
            where = f" WHERE id <= {limits[table]}" if limits and table in limits else ""
            rows = conn.execute(text(f"SELECT * FROM `{table}`{where}")).all()
            found[table] = sorted(repr(tuple(row)) for row in rows)
    return found


def _scalar(engine: Engine, statement: str) -> int:
    with engine.connect() as conn:
        return conn.scalar(text(statement))


def test_0047_to_0048_preserves_data_and_downgrades_only_when_unused(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    cfg = _head_config(migrator_test_settings)
    _reset_disposable_schema(migrator_engine)
    try:
        command.upgrade(cfg, "0047")
        with migrator_engine.begin() as conn:
            for statement in SEED:
                conn.execute(text(statement))
        limits = {
            name: _scalar(migrator_engine, f"SELECT MAX(id) FROM {name}")
            for name in ("permission", "role_permission")
        }
        before = _snapshot(migrator_engine)

        command.upgrade(cfg, "0048")
        assert _revisions(migrator_engine) == ["0048"]
        assert _snapshot(migrator_engine, limits) == before
        # Exactly two permissions, granted to the system role only.
        with migrator_engine.connect() as conn:
            added = conn.execute(
                text(
                    "SELECT rp.role_id, p.code FROM role_permission rp JOIN permission p"
                    " ON p.id = rp.permission_id WHERE rp.id > :n ORDER BY p.code"
                ),
                {"n": limits["role_permission"]},
            ).all()
        assert [tuple(r) for r in added] == [
            (100, "teaching_assignment.manage"),
            (100, "teaching_assignment.view"),
        ]

        # A grant to a custom role blocks the downgrade.
        with migrator_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO role_permission (organization_id, role_id, permission_id, grant_status,"
                    f" row_version) SELECT 1, 101, id, 'ACTIVE', 1 FROM permission WHERE code IN {TEACHING}"
                )
            )
        with pytest.raises(RuntimeError, match="granted"):
            command.downgrade(cfg, "0047")
        with migrator_engine.begin() as conn:
            conn.execute(text("DELETE FROM role_permission WHERE role_id = 101 AND id > :n"),
                         {"n": limits["role_permission"]})

        # So does any assignment row (parents are irrelevant to the refusal).
        with migrator_engine.begin() as conn:
            conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
            conn.execute(
                text(
                    "INSERT INTO staff_teaching_assignment (organization_id, school_id,"
                    " teacher_name_snapshot, academic_year_id, academic_config_id, responsibility,"
                    " class_id, starts_on, ends_on, status, reason, end_code, ended_at,"
                    " created_by_user_id, row_version) VALUES (1, 10, 'Synthetic', 1, 1,"
                    " 'CLASS_TEACHER', 1, '2025-06-01', '2026-03-31', 'ENDED', 'Imported',"
                    " 'BACK_ENTRY', UTC_TIMESTAMP(6), 1, 1)"
                )
            )
            conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))
        with pytest.raises(RuntimeError, match="assignments exist"):
            command.downgrade(cfg, "0047")
        assert _revisions(migrator_engine) == ["0048"]

        # Once unused, the downgrade returns the data to exactly what it was.
        with migrator_engine.begin() as conn:
            conn.execute(text("DELETE FROM staff_teaching_assignment"))
        command.downgrade(cfg, "0047")
        assert _revisions(migrator_engine) == ["0047"]
        assert "staff_teaching_assignment" not in _tables(migrator_engine)
        assert _snapshot(migrator_engine) == before

        command.upgrade(cfg, "head")
        command.check(cfg)
    finally:
        _reset_disposable_schema(migrator_engine)
        command.upgrade(cfg, "head")
