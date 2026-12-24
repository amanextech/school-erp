"""Populated 0050 -> 0051 rehearsal: which existing roles gain the Principal's rule authority."""

from __future__ import annotations

import pytest
from alembic import command
from sqlalchemy import Engine, text

from app.db.config import DatabaseSettings
from tests.test_db_migrations import _head_config, _reset_disposable_schema, _revisions

pytestmark = pytest.mark.integration

_ROLE = (
    "INSERT INTO role (id, organization_id, role_code, display_name, is_system_role, scope_type,"
    " school_id, status, template_code, source_template_version, row_version)"
    " VALUES ({id}, 1, 'R{id}', 'Role {id}', 0, '{scope}', {school}, 'ACTIVE', {template}, 1, 1)"
)
_TEMPLATE_HAS_IT = (
    "SELECT t.version, COUNT(x.id) FROM role_template t"
    " LEFT JOIN role_template_permission x ON x.template_id = t.id AND x.permission_id ="
    " (SELECT id FROM permission WHERE code = 'approval_policy.manage')"
    " WHERE t.template_code = 'SCHOOL_PRINCIPAL' GROUP BY t.version"
)


def _run(engine: Engine, *statements: str) -> None:
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


def _holders(engine: Engine) -> dict[int, str]:
    with engine.connect() as conn:
        return dict(
            conn.execute(
                text(
                    "SELECT rp.role_id, rp.grant_status FROM role_permission rp"
                    " JOIN permission p ON p.id = rp.permission_id"
                    " WHERE p.code = 'approval_policy.manage'"
                )
            ).all()
        )


def test_0051_grants_only_principal_template_roles_without_trust_reach(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    cfg = _head_config(migrator_test_settings)
    _reset_disposable_schema(migrator_engine)
    try:
        command.upgrade(cfg, "0050")
        _run(
            migrator_engine,
            # As a database migrated before this change holds it.
            "DELETE x FROM role_template_permission x JOIN role_template t ON t.id = x.template_id"
            " JOIN permission p ON p.id = x.permission_id WHERE t.template_code = 'SCHOOL_PRINCIPAL'"
            " AND p.code = 'approval_policy.manage'",
            "UPDATE role_template SET version = 1 WHERE template_code = 'SCHOOL_PRINCIPAL'",
            "INSERT INTO organization (id, organization_type, onboarding_status, legal_name,"
            " display_name, status, timezone, row_version) VALUES (1, 'TRUST', 'COMPLETE',"
            " 'Synthetic', 'Synthetic', 'ACTIVE', 'Asia/Kolkata', 1)",
            "INSERT INTO school (id, organization_id, organization_type, school_code, legal_name,"
            " display_name, status, row_version) VALUES (10, 1, 'TRUST', 'S1', 'School', 'School',"
            " 'ACTIVE', 1)",
            "INSERT INTO user_account (id, account_status, row_version) VALUES (5, 'ACTIVE', 1)",
            "INSERT INTO organization_membership (id, organization_id, user_id, membership_status,"
            " row_version) VALUES (7, 1, 5, 'ACTIVE', 1)",
            _ROLE.format(id=101, scope="SCHOOL", school=10, template="'SCHOOL_PRINCIPAL'"),
            _ROLE.format(id=102, scope="TENANT", school="NULL", template="'SCHOOL_PRINCIPAL'"),
            _ROLE.format(id=103, scope="TENANT", school="NULL", template="'SCHOOL_PRINCIPAL'"),
            _ROLE.format(id=104, scope="SCHOOL", school=10, template="'SCHOOL_PRINCIPAL'"),
            _ROLE.format(id=105, scope="SCHOOL", school=10, template="NULL"),
            # 103 is held Trust-wide; 104 has had the permission removed.
            "INSERT INTO role_assignment (organization_id, membership_id, role_id, scope_type,"
            " school_id, starts_at, status, row_version)"
            " VALUES (1, 7, 103, 'TENANT', NULL, UTC_TIMESTAMP(6), 'ACTIVE', 1)",
            "INSERT INTO role_permission (organization_id, role_id, permission_id, grant_status,"
            " row_version) SELECT 1, 104, id, 'REVOKED', 1 FROM permission"
            " WHERE code = 'approval_policy.manage'",
        )

        command.upgrade(cfg, "0051")
        assert _revisions(migrator_engine) == ["0051"]
        assert _holders(migrator_engine) == {101: "ACTIVE", 102: "ACTIVE", 104: "REVOKED"}
        with migrator_engine.connect() as conn:
            assert conn.execute(text(_TEMPLATE_HAS_IT)).one() == (2, 1)

        with pytest.raises(RuntimeError, match="0051"):
            command.downgrade(cfg, "0050")
        _run(
            migrator_engine,
            "DELETE rp FROM role_permission rp JOIN permission p ON p.id = rp.permission_id"
            " WHERE p.code = 'approval_policy.manage' AND rp.role_id IN (101, 102, 104)",
        )
        command.downgrade(cfg, "0050")
        with migrator_engine.connect() as conn:
            assert conn.execute(text(_TEMPLATE_HAS_IT)).one() == (1, 0)

        command.upgrade(cfg, "head")
        command.check(cfg)
    finally:
        _reset_disposable_schema(migrator_engine)
        command.upgrade(cfg, "head")
