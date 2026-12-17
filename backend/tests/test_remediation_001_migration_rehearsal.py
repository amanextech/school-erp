"""Populated 0028 -> 0034 migration rehearsal & physical schema verification."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from alembic import command
from sqlalchemy import Engine, inspect, text

from app.db.config import DatabaseSettings
from tests.test_db_migrations import HEAD, _head_config, _reset_disposable_schema, _revisions, _tables


def test_populated_0028_to_0034_rehearsal_and_physical_schema(
    migrator_test_settings: DatabaseSettings,
    migrator_engine: Engine,
) -> None:
    cfg = _head_config(migrator_test_settings)
    _reset_disposable_schema(migrator_engine)

    # 1. Install persistent baseline 0028 and populate synthetic data at 0028
    command.upgrade(cfg, "0028")
    assert _revisions(migrator_engine) == ["0028"]

    now = datetime.now(UTC).replace(tzinfo=None)
    with migrator_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO organization (id, organization_type, onboarding_status, legal_name, display_name, status, timezone, row_version, created_at, updated_at) "
                "VALUES (1, 'TRUST', 'COMPLETE', 'Rehearsal Trust', 'Rehearsal Trust', 'ACTIVE', 'Asia/Kolkata', 1, :now, :now)"
            ),
            {"now": now},
        )
        conn.execute(
            text(
                "INSERT INTO school (id, organization_id, organization_type, school_code, legal_name, display_name, status, row_version, created_at, updated_at) "
                "VALUES (10, 1, 'TRUST', 'SCH-A', 'School Alpha', 'School Alpha', 'ACTIVE', 1, :now, :now), "
                "(11, 1, 'TRUST', 'SCH-B', 'School Beta', 'School Beta', 'ACTIVE', 1, :now, :now)"
            ),
            {"now": now},
        )
        # System TENANT_SUPER_ADMIN role + non-system custom TENANT role + SCHOOL role
        conn.execute(
            text(
                "INSERT INTO role (id, organization_id, scope_type, school_id, role_code, display_name, is_system_role, status, row_version, created_at, updated_at) "
                "VALUES "
                "(100, 1, 'TENANT', NULL, 'TENANT_SUPER_ADMIN', 'Trust Super Admin', 1, 'ACTIVE', 1, :now, :now), "
                "(101, 1, 'TENANT', NULL, 'CUSTOM_TRUST_AUDITOR', 'Custom Trust Auditor', 0, 'ACTIVE', 1, :now, :now), "
                "(102, 1, 'SCHOOL', 10, 'SCHOOL_PRINCIPAL', 'School Principal', 0, 'ACTIVE', 1, :now, :now)"
            ),
            {"now": now},
        )

    # 2. Step-by-step upgrade 0028 -> 0029 -> 0030 -> 0031 -> 0032 -> 0033 -> 0034
    command.upgrade(cfg, "0029")
    assert _revisions(migrator_engine) == ["0029"]
    command.upgrade(cfg, "0030")
    assert _revisions(migrator_engine) == ["0030"]

    # Populate synthetic 0030 governance data to exercise F-42 backfill in 0031
    with migrator_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO institutional_body (id, organization_id, scope_type, school_id, body_type, body_code, name, status, row_version, created_at, updated_at) "
                "VALUES "
                "(1, 1, 'SCHOOL', 10, 'PTA', 'PTA-A', 'PTA Alpha', 'ACTIVE', 1, :now, :now), "
                "(2, 1, 'TENANT', NULL, 'GOVERNING_BODY', 'TRUST-GC', 'Trust Council', 'ACTIVE', 1, :now, :now), "
                "(3, 1, 'SCHOOL', 11, 'PTA', 'PTA-B', 'PTA Beta', 'ACTIVE', 1, :now, :now)"
            ),
            {"now": now},
        )
        conn.execute(
            text(
                "INSERT INTO institutional_person (id, organization_id, person_type, full_name, status, row_version, created_at, updated_at) "
                "VALUES "
                "(1, 1, 'EXTERNAL_PERSON', 'School Only Person', 'ACTIVE', 1, :now, :now), "
                "(2, 1, 'EXTERNAL_PERSON', 'Trust And School Person', 'ACTIVE', 1, :now, :now), "
                "(3, 1, 'EXTERNAL_PERSON', 'Unappointed Person', 'ACTIVE', 1, :now, :now), "
                "(4, 1, 'EXTERNAL_PERSON', 'Two Schools Person', 'ACTIVE', 1, :now, :now), "
                "(5, 1, 'EXTERNAL_PERSON', 'Trust Only Person', 'ACTIVE', 1, :now, :now), "
                "(6, 1, 'EXTERNAL_PERSON', 'Ended Appointment Person', 'ACTIVE', 1, :now, :now)"
            ),
            {"now": now},
        )
        conn.execute(
            text(
                "INSERT INTO institutional_appointment (id, organization_id, body_id, person_id, designation, is_office_bearer, appointed_on, effective_from, status, row_version, created_at, updated_at) "
                "VALUES "
                "(1, 1, 1, 1, 'Member', 0, '2026-04-01', '2026-04-01', 'ACTIVE', 1, :now, :now), "
                "(2, 1, 1, 2, 'Member', 0, '2026-04-01', '2026-04-01', 'ACTIVE', 1, :now, :now), "
                "(3, 1, 2, 2, 'Trustee', 1, '2026-04-01', '2026-04-01', 'ACTIVE', 1, :now, :now), "
                "(4, 1, 1, 4, 'Member', 0, '2026-04-01', '2026-04-01', 'ACTIVE', 1, :now, :now), "
                "(5, 1, 3, 4, 'Member', 0, '2026-04-01', '2026-04-01', 'ACTIVE', 1, :now, :now), "
                "(6, 1, 2, 5, 'Trustee', 0, '2026-04-01', '2026-04-01', 'ACTIVE', 1, :now, :now), "
                "(7, 1, 1, 6, 'Member', 0, '2020-04-01', '2020-04-01', 'ENDED', 1, :now, :now)"
            ),
            {"now": now},
        )

    command.upgrade(cfg, "0031")
    assert _revisions(migrator_engine) == ["0031"]

    # F-42 verification: School-only -> SCHOOL(10); Trust+School -> TENANT(NULL); Unappointed -> TENANT(NULL)
    with migrator_engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id, scope_type, school_id FROM institutional_person ORDER BY id")
        ).all()
        assert [(r[0], r[1], r[2]) for r in rows] == [
            (1, "SCHOOL", 10),
            (2, "TENANT", None),
            (3, "TENANT", None),
            (4, "TENANT", None),  # appointed in two Schools
            (5, "TENANT", None),  # Trust appointments only
            (6, "SCHOOL", 10),  # ended School appointment still counts (Product Owner item)
        ]

    command.upgrade(cfg, "0032")
    command.upgrade(cfg, "0033")
    command.upgrade(cfg, "0034")
    assert _revisions(migrator_engine) == ["0034"]

    # F-02 verification: TENANT_SUPER_ADMIN receives all new permissions including academic_capacity.approve;
    # non-system role 101 and school role 102 receive 0 auto-grants.
    with migrator_engine.connect() as conn:
        perm_count = conn.scalar(text("SELECT COUNT(*) FROM permission"))
        assert perm_count == 43
        super_grants = conn.scalar(
            text("SELECT COUNT(*) FROM role_permission WHERE role_id = 100")
        )
        custom_grants = conn.scalar(
            text("SELECT COUNT(*) FROM role_permission WHERE role_id IN (101, 102)")
        )
        has_cap_approve = conn.scalar(
            text(
                "SELECT COUNT(*) FROM role_permission rp "
                "JOIN permission p ON p.id = rp.permission_id "
                "WHERE rp.role_id = 100 AND p.code = 'academic_capacity.approve'"
            )
        )
        assert super_grants == 18  # all 18 candidate grants (0029..0033) applied to TENANT_SUPER_ADMIN
        assert custom_grants == 0
        assert has_cap_approve == 1

    # Physical schema & constraint inspection
    tables = _tables(migrator_engine)
    assert len(tables) == 94  # 93 domain tables + alembic_version
    assert len(tables - {"alembic_version"}) == 93

    with migrator_engine.connect() as conn:
        db_name = conn.scalar(text("SELECT DATABASE()"))
        check_cnt = conn.scalar(
            text(
                "SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS "
                "WHERE CONSTRAINT_SCHEMA = :db AND CONSTRAINT_TYPE = 'CHECK'"
            ),
            {"db": db_name},
        )
        fk_cnt = conn.scalar(
            text(
                "SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS "
                "WHERE CONSTRAINT_SCHEMA = :db AND CONSTRAINT_TYPE = 'FOREIGN KEY'"
            ),
            {"db": db_name},
        )
        uq_cnt = conn.scalar(
            text(
                "SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS "
                "WHERE CONSTRAINT_SCHEMA = :db AND CONSTRAINT_TYPE = 'UNIQUE'"
            ),
            {"db": db_name},
        )
        # F-26: verify charset/collation and unsigned row_version on key tables
        for tbl in (
            "school_setting",
            "academic_capacity_plan",
            "institutional_document",
            "institutional_document_link",
            "institutional_branding_profile",
            "numbering_counter",
            "numbering_allocation",
            "academic_rollover_run",
            "bulk_import_batch",
        ):
            ddl = conn.execute(text(f"SHOW CREATE TABLE `{tbl}`")).one()[1]
            assert "utf8mb4_unicode_ci" in ddl, f"{tbl} missing utf8mb4_unicode_ci"
            if "`row_version`" in ddl:
                assert "`row_version` int(10) unsigned" in ddl, f"{tbl} row_version not unsigned: {ddl}"

        # F-27: composite FKs present
        cap_ddl = conn.execute(text("SHOW CREATE TABLE `academic_capacity_plan`")).one()[1]
        assert "fk_acad_cap_plan_supersedes" in cap_ddl
        doc_ddl = conn.execute(text("SHOW CREATE TABLE `institutional_document`")).one()[1]
        assert "fk_inst_doc_curr_ver" in doc_ddl
        link_ddl = conn.execute(text("SHOW CREATE TABLE `institutional_document_link`")).one()[1]
        assert "fk_inst_doc_link_ver" in link_ddl
        brand_ddl = conn.execute(text("SHOW CREATE TABLE `institutional_branding_profile`")).one()[1]
        assert "fk_branding_logo_ver" in brand_ddl

        print(
            f"\nPHYSICAL_SCHEMA_METRICS: tables_total=94 tables_ex_alembic=93 perm_count={perm_count} "
            f"CHECK={check_cnt} FK={fk_cnt} UNIQUE={uq_cnt} super_grants={super_grants}"
        )

    # Populated 0034 -> 0028 downgrade refusal check (0030 has institutional_body/person data)
    with pytest.raises(RuntimeError):
        command.downgrade(cfg, "0028")

    # 0035 on populated data: seeded with the latest known moment, guarded, reversible.
    command.upgrade(cfg, "0035")
    with migrator_engine.connect() as connection:
        newest, started, ended = connection.execute(text(
            "SELECT COALESCE((SELECT MAX(created_at) FROM role_assignment), '1970-01-01'),"
            " started_through, ended_through FROM authorization_clock"
        )).one()
    assert str(started) == str(ended) and str(started).startswith(str(newest)[:19])
    command.downgrade(cfg, "0034")
    command.upgrade(cfg, "0035")

    # Reset cleanly back to the current head so verify-environment.ps1 post-checks pass.
    _reset_disposable_schema(migrator_engine)
    command.upgrade(cfg, "head")
    assert _revisions(migrator_engine) == [HEAD]
