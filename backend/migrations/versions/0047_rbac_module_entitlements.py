"""RBAC-IMPL-004: Centralized module_catalogue and organization_module_entitlement tables.

Self-contained migration (zero ``app.*`` imports) following ``0046``.
Seeds ONLY the product-provided technical module catalogue (7 modules: 5 mandatory foundations +
2 optional modules ``STUDENT_MANAGEMENT`` and ``STUDENT_FEES``).
Seeds ZERO commercial institutional entitlements (AC-025-91).

Revision ID: 0047
Revises: 0046
Create Date: 2026-12-21
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None

ID = mysql.BIGINT(unsigned=True)
INSTANT = mysql.DATETIME(fsp=6)
STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")

# Immutable migration-specific v1 seed snapshot (reproducible regardless of later code edits).
_SEED_MODULES_V1 = (
    ("CORE_AUTH", "Authentication & Account Management", "Login, sessions, passwords, OTP, recovery, and account security.", 1, None),
    ("TRUST_FOUNDATION", "Trust Foundation", "Organization profile, legal identity, governance, branding, and policies.", 1, None),
    ("SCHOOL_FOUNDATION", "School Foundation", "Schools, campuses, academic structures, calendars, capacity, and documents.", 1, None),
    ("RBAC_GOVERNANCE", "Authorization & Governance", "Roles, templates, individual overrides, delegations, SoD, approvals, and audit.", 1, None),
    ("PLATFORM_ADMIN", "Platform Administration", "Platform operator registry, support access grants, emergency suspension, and entitlements.", 1, None),
    ("STUDENT_MANAGEMENT", "Student Management", "Student profiles, register, enrollment, lifecycle, transfers, certificates, and reports.", 0, "STUDENT_SUITE"),
    ("STUDENT_FEES", "Student Fees", "Student fee structures, invoicing, collections, and fee reporting (separate technical module).", 0, "STUDENT_SUITE"),
)


def upgrade() -> None:
    op.create_table(
        "module_catalogue",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("module_code", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("is_mandatory", mysql.TINYINT(), nullable=False, server_default=sa.text("0")),
        sa.Column("commercial_package_code", sa.String(64), nullable=True),
        sa.Column("status", STATUS, nullable=False, server_default="ACTIVE"),
        sa.Column("created_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column(
            "updated_at",
            INSTANT,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"),
        ),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False, server_default=sa.text("1")),
        sa.UniqueConstraint("module_code", name="uq_module_catalogue_code"),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="ck_module_catalogue_status"),
        sa.CheckConstraint("is_mandatory IN (0, 1)", name="ck_module_catalogue_is_mandatory"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )

    module_tbl = sa.table(
        "module_catalogue",
        sa.column("module_code", sa.String(64)),
        sa.column("display_name", sa.String(120)),
        sa.column("description", sa.String(500)),
        sa.column("is_mandatory", mysql.TINYINT()),
        sa.column("commercial_package_code", sa.String(64)),
        sa.column("status", STATUS),
    )
    op.bulk_insert(
        module_tbl,
        [
            {
                "module_code": code,
                "display_name": name,
                "description": desc,
                "is_mandatory": mandatory,
                "commercial_package_code": pkg,
                "status": "ACTIVE",
            }
            for code, name, desc, mandatory, pkg in _SEED_MODULES_V1
        ],
    )

    op.create_table(
        "organization_module_entitlement",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("module_id", ID, nullable=False),
        sa.Column("scope_type", STATUS, nullable=False),
        sa.Column("school_id", ID, nullable=True),
        sa.Column("status", STATUS, nullable=False, server_default="ACTIVE"),
        sa.Column("starts_at", INSTANT, nullable=False),
        sa.Column("ends_at", INSTANT, nullable=True),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("granted_by_operator_id", ID, nullable=False),
        sa.Column("revoked_at", INSTANT, nullable=True),
        sa.Column("revoked_by_operator_id", ID, nullable=True),
        sa.Column("revocation_reason", sa.String(500), nullable=True),
        sa.Column("created_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column(
            "updated_at",
            INSTANT,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"),
        ),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False, server_default=sa.text("1")),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_org_mod_ent_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_org_mod_ent_school",
        ),
        sa.ForeignKeyConstraint(["module_id"], ["module_catalogue.id"], name="fk_org_mod_ent_module"),
        sa.ForeignKeyConstraint(
            ["granted_by_operator_id"], ["platform_operator.id"], name="fk_org_mod_ent_grantor"
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by_operator_id"], ["platform_operator.id"], name="fk_org_mod_ent_revoker"
        ),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) "
            "OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="ck_organization_module_entitlement_scope_school",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'REVOKED', 'RESTRICTED')",
            name="ck_organization_module_entitlement_status",
        ),
        sa.CheckConstraint(
            "ends_at IS NULL OR ends_at > starts_at",
            name="ck_organization_module_entitlement_period",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_index(
        "ix_org_mod_ent_lookup",
        "organization_module_entitlement",
        ["organization_id", "module_id", "scope_type", "school_id", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_org_mod_ent_lookup", table_name="organization_module_entitlement")
    op.drop_table("organization_module_entitlement")
    op.drop_table("module_catalogue")
