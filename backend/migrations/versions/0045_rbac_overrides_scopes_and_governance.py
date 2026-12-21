"""RBAC-IMPL-002: Individual permission overrides (ALLOW/DENY), extensible resource scoping,
configurable separation-of-duties rules (0 seeded), and explicit permission-administrator
governance permission (access_admin.manage).

Self-contained and immutable: imports NO mutable runtime app.* seed constants.
Candidate migration ONLY — do NOT activate on persistent school_erp_dev without explicit
Product Owner approval.

Revision ID: 0045
Revises: 0044
Create Date: 2026-12-21
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None

_ID = lambda: mysql.BIGINT(unsigned=True)
_STATUS = lambda: mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin")

# Immutable inline permission seed (RBAC-023 carryover: Trust-only reserved governance).
NEW_PERMISSION = (
    "access_admin.manage",
    "access_admin",
    "manage",
    "Appoint and remove permission administrators (holders of role.manage or role.assign)",
)


def upgrade() -> None:
    # 1. Individual per-member permission ALLOW/DENY overrides (RBAC-012 / RBAC-013 / RBAC-014)
    op.create_table(
        "user_permission_override",
        sa.Column("id", _ID(), autoincrement=True, nullable=False),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("organization_id", _ID(), nullable=False),
        sa.Column("membership_id", _ID(), nullable=False),
        sa.Column("permission_id", _ID(), nullable=False),
        sa.Column("effect", _STATUS(), nullable=False),
        sa.Column("scope_type", _STATUS(), nullable=False),
        sa.Column("school_id", _ID(), nullable=True),
        sa.Column("resource_id", _ID(), nullable=True),
        sa.Column("status", _STATUS(), nullable=False),
        sa.Column("starts_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("ends_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("granted_by_user_id", _ID(), nullable=False),
        sa.Column("granted_by_source_assignment_id", _ID(), nullable=True),
        sa.Column("revoked_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("revoked_by_user_id", _ID(), nullable=True),
        sa.Column("revocation_reason", sa.String(length=500), nullable=True),
        sa.Column(
            "live_scope_key",
            sa.String(length=80),
            sa.Computed(
                "IF(status = 'ACTIVE', CONCAT(scope_type, ':', IFNULL(school_id, 0), ':', "
                "IFNULL(resource_id, 0), ':', effect), NULL)",
                persisted=True,
            ),
            nullable=True,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_user_permission_override"),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organization.id"], name="fk_user_perm_override_org"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_user_perm_override_membership",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_user_perm_override_school",
        ),
        sa.ForeignKeyConstraint(
            ["permission_id"], ["permission.id"], name="fk_user_perm_override_permission"
        ),
        sa.ForeignKeyConstraint(
            ["granted_by_user_id"], ["user_account.id"], name="fk_user_perm_override_grantor"
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by_user_id"], ["user_account.id"], name="fk_user_perm_override_revoker"
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_user_perm_override_org_id"),
        sa.UniqueConstraint(
            "organization_id",
            "membership_id",
            "permission_id",
            "live_scope_key",
            name="uq_user_perm_override_live",
        ),
        sa.CheckConstraint("effect IN ('ALLOW', 'DENY')", name="effect"),
        sa.CheckConstraint(
            "scope_type IN ('TENANT', 'SCHOOL', 'CAMPUS', 'DEPARTMENT', 'ACADEMIC_YEAR')",
            name="scope_type",
        ),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL AND resource_id IS NULL)"
            " OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL AND resource_id IS NULL)"
            " OR (scope_type IN ('CAMPUS', 'DEPARTMENT', 'ACADEMIC_YEAR')"
            " AND school_id IS NOT NULL AND resource_id IS NOT NULL)",
            name="scope_shape",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
        sa.CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="period"),
        sa.CheckConstraint("(status = 'REVOKED') = (revoked_at IS NOT NULL)", name="revoked"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        mariadb_engine="InnoDB",
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
    )
    op.create_index(
        "ix_user_perm_override_member",
        "user_permission_override",
        ["organization_id", "membership_id", "status"],
    )
    op.create_index(
        "ix_user_perm_override_school",
        "user_permission_override",
        ["organization_id", "school_id", "status"],
    )

    # 2. Configurable Separation-of-Duties rule table (RBAC-024; 0 rules seeded by default)
    op.create_table(
        "rbac_sod_rule",
        sa.Column("id", _ID(), autoincrement=True, nullable=False),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("organization_id", _ID(), nullable=False),
        sa.Column(
            "rule_code",
            sa.String(length=64, collation="utf8mb4_nopad_bin"),
            nullable=False,
        ),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("permission_a_code", sa.String(length=120), nullable=False),
        sa.Column("permission_b_code", sa.String(length=120), nullable=False),
        sa.Column("severity", _STATUS(), nullable=False),
        sa.Column("status", _STATUS(), nullable=False),
        sa.Column("created_by_user_id", _ID(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_rbac_sod_rule"),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organization.id"], name="fk_rbac_sod_rule_org"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["user_account.id"], name="fk_rbac_sod_rule_creator"
        ),
        sa.UniqueConstraint("organization_id", "rule_code", name="uq_rbac_sod_rule_org_code"),
        sa.CheckConstraint("severity IN ('ADVISORY', 'MANDATORY')", name="severity"),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint("permission_a_code <> permission_b_code", name="distinct_perms"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(rule_code)) > 0 AND CHAR_LENGTH(TRIM(display_name)) > 0"
            " AND CHAR_LENGTH(TRIM(description)) > 0",
            name="not_blank",
        ),
        mariadb_engine="InnoDB",
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
    )

    # 3. Seed access_admin.manage (Trust-only reserved governance) and grant ONLY to TENANT_SUPER_ADMIN
    conn = op.get_bind()
    code, resource, action, desc = NEW_PERMISSION
    conn.execute(
        text(
            "INSERT INTO permission (code, resource, action, description) "
            "VALUES (:code, :resource, :action, :description)"
        ),
        {"code": code, "resource": resource, "action": action, "description": desc},
    )
    perm_id = conn.execute(
        text("SELECT id FROM permission WHERE code = :code"), {"code": code}
    ).scalar_one()
    conn.execute(
        text(
            "INSERT INTO role_permission "
            "(organization_id, role_id, permission_id, grant_status, row_version) "
            "SELECT r.organization_id, r.id, :perm_id, 'ACTIVE', 1 "
            "FROM role r WHERE r.is_system_role = 1"
        ),
        {"perm_id": perm_id},
    )


def downgrade() -> None:
    conn = op.get_bind()
    ov_cnt = conn.execute(text("SELECT COUNT(*) FROM user_permission_override")).scalar_one()
    sod_cnt = conn.execute(text("SELECT COUNT(*) FROM rbac_sod_rule")).scalar_one()
    if ov_cnt or sod_cnt:
        raise RuntimeError(
            "Cannot downgrade 0045: user_permission_override or rbac_sod_rule contains records."
        )
    custom_cnt = conn.execute(
        text(
            "SELECT COUNT(*) FROM role_permission rp "
            "JOIN permission p ON p.id = rp.permission_id "
            "JOIN role r ON r.id = rp.role_id "
            "WHERE p.code = 'access_admin.manage' AND r.is_system_role = 0"
        )
    ).scalar_one()
    if custom_cnt:
        raise RuntimeError(
            "Cannot downgrade 0045: custom roles reference access_admin.manage."
        )
    conn.execute(
        text(
            "DELETE rp FROM role_permission rp "
            "JOIN permission p ON p.id = rp.permission_id "
            "WHERE p.code = 'access_admin.manage'"
        )
    )
    conn.execute(text("DELETE FROM permission WHERE code = 'access_admin.manage'"))
    op.drop_table("rbac_sod_rule")
    op.drop_table("user_permission_override")
