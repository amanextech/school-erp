"""Align authorization schema for Principal autonomy, School-owned roles,
governing Principal protection, workspace contexts, and School timezone override.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-15
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

NEW_PERMISSIONS = (
    ("school_principal.manage", "school_principal", "manage", "Appoint and remove a school's governing Principal"),
    ("campus.manage_shared", "campus", "manage_shared", "Change shared campuses and their lifecycle"),
)


def upgrade() -> None:
    # 1. School-owned custom roles (existing rows stay TENANT-scoped).
    op.add_column(
        "role",
        sa.Column(
            "scope_type",
            mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin"),
            server_default=sa.text("'TENANT'"),
            nullable=False,
        ),
    )
    op.add_column(
        "role",
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_role_school",
        "role",
        "school",
        ["organization_id", "school_id"],
        ["organization_id", "id"],
    )
    op.create_check_constraint(
        "scope",
        "role",
        "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
    )
    op.create_index("ix_role_school", "role", ["organization_id", "school_id"])

    # 2. Governing Principal assignment marker (existing rows stay 0; never inferred).
    op.add_column(
        "role_assignment",
        sa.Column("is_governing_principal", sa.Boolean(), server_default=sa.text("0"), nullable=False),
    )
    op.create_check_constraint(
        "governing_school",
        "role_assignment",
        "is_governing_principal = 0 OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
    )

    # 3. Nullable School timezone override (inherits organization.timezone when NULL).
    op.add_column(
        "school",
        sa.Column("timezone", sa.String(length=64), nullable=True),
    )

    # 4. Server-issued workspace context table bound to auth_session.
    op.create_table(
        "workspace_context",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("context_token_hash", sa.String(length=64), nullable=False),
        sa.Column("session_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("scope_type", mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin"), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("status", mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin"), nullable=False),
        sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("revoked_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_context")),
        sa.UniqueConstraint("context_token_hash", name="uq_workspace_context_token_hash"),
        sa.ForeignKeyConstraint(["session_id"], ["auth_session.id"], name=op.f("fk_workspace_context_session_id_auth_session")),
        sa.ForeignKeyConstraint(["user_id"], ["user_account.id"], name=op.f("fk_workspace_context_user_id_user_account")),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name=op.f("fk_workspace_context_organization_id_organization")),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_workspace_context_school",
        ),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name=op.f("ck_workspace_context_scope"),
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name=op.f("ck_workspace_context_status")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_workspace_context_session", "workspace_context", ["session_id", "status"])
    op.create_index("ix_workspace_context_user", "workspace_context", ["user_id", "organization_id"])

    # 4b. Resource-specific shared Campus administrator delegation.
    op.create_table(
        "campus_administrator",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("campus_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("membership_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("status", mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin"), nullable=False),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("revoked_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column(
            "live_marker",
            mysql.TINYINT(),
            sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True),
            nullable=True,
        ),
        sa.Column("created_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_campus_administrator")),
        sa.ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_campus_administrator_campus",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_campus_administrator_membership",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["user_account.id"],
            name=op.f("fk_campus_administrator_created_by_user_id_user_account"),
        ),
        sa.UniqueConstraint(
            "organization_id", "campus_id", "membership_id", "live_marker",
            name="uq_campus_admin_live",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name=op.f("ck_campus_administrator_status")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_campus_administrator_member", "campus_administrator", ["organization_id", "membership_id"])

    # 5. Seed new permissions and grant them to existing protected TENANT_SUPER_ADMIN system roles.
    bind = op.get_bind()
    for code, resource, action, description in NEW_PERMISSIONS:
        existing_id = bind.execute(
            text("SELECT id FROM permission WHERE code = :code"), {"code": code}
        ).scalar()
        if existing_id is None:
            bind.execute(
                text(
                    "INSERT INTO permission (code, resource, action, description) "
                    "VALUES (:code, :resource, :action, :description)"
                ),
                {"code": code, "resource": resource, "action": action, "description": description},
            )
            perm_id = bind.execute(
                text("SELECT id FROM permission WHERE code = :code"), {"code": code}
            ).scalar()
        else:
            perm_id = existing_id

        admin_roles = bind.execute(
            text("SELECT id, organization_id FROM role WHERE is_system_role = 1")
        ).all()
        for role_id, org_id in admin_roles:
            has_grant = bind.execute(
                text(
                    "SELECT id FROM role_permission "
                    "WHERE organization_id = :org AND role_id = :role AND permission_id = :perm"
                ),
                {"org": org_id, "role": role_id, "perm": perm_id},
            ).scalar()
            if has_grant is None:
                bind.execute(
                    text(
                        "INSERT INTO role_permission "
                        "(organization_id, role_id, permission_id, grant_status, row_version) "
                        "VALUES (:org, :role, :perm, 'ACTIVE', 1)"
                    ),
                    {"org": org_id, "role": role_id, "perm": perm_id},
                )


def downgrade() -> None:
    bind = op.get_bind()
    has_school_roles = bind.execute(
        text("SELECT id FROM role WHERE scope_type = 'SCHOOL' LIMIT 1")
    ).scalar()
    if has_school_roles is not None:
        raise RuntimeError("Cannot downgrade 0026 while school-owned roles exist.")
    has_governing = bind.execute(
        text("SELECT id FROM role_assignment WHERE is_governing_principal = 1 LIMIT 1")
    ).scalar()
    if has_governing is not None:
        raise RuntimeError("Cannot downgrade 0026 while governing principal assignments exist.")
    has_tz = bind.execute(
        text("SELECT id FROM school WHERE timezone IS NOT NULL LIMIT 1")
    ).scalar()
    if has_tz is not None:
        raise RuntimeError("Cannot downgrade 0026 while school timezone overrides exist.")

    has_campus_admins = bind.execute(
        text("SELECT id FROM campus_administrator LIMIT 1")
    ).scalar()
    if has_campus_admins is not None:
        raise RuntimeError("Cannot downgrade 0026 while campus administrator delegations exist.")
    has_workspace_contexts = bind.execute(
        text("SELECT id FROM workspace_context LIMIT 1")
    ).scalar()
    if has_workspace_contexts is not None:
        raise RuntimeError("Cannot downgrade 0026 while workspace contexts exist.")

    op.drop_table("campus_administrator")
    op.drop_index("ix_workspace_context_user", table_name="workspace_context")
    op.drop_index("ix_workspace_context_session", table_name="workspace_context")
    op.drop_table("workspace_context")
    op.drop_column("school", "timezone")
    op.drop_constraint(op.f("ck_role_assignment_governing_school"), "role_assignment", type_="check")
    op.drop_column("role_assignment", "is_governing_principal")
    op.drop_index("ix_role_school", table_name="role")
    op.drop_constraint(op.f("ck_role_scope"), "role", type_="check")
    op.drop_constraint("fk_role_school", "role", type_="foreignkey")
    op.drop_column("role", "school_id")
    op.drop_column("role", "scope_type")
