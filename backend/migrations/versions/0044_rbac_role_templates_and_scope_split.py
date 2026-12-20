"""RBAC-IMPL-001: Product-provided role templates, role provenance/description columns,
and fine-grained School-local vs Trust-level permission splits (membership.remove_school,
school_lifecycle.manage).

Candidate migration ONLY — do NOT activate on persistent school_erp_dev without explicit
Product Owner approval.

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None

_ID = lambda: mysql.BIGINT(unsigned=True)
_STATUS = lambda: mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin")

NEW_PERMISSIONS = (
    (
        "membership.remove_school",
        "membership",
        "remove_school",
        "Remove staff assignments from an assigned school",
    ),
    (
        "school_lifecycle.manage",
        "school_lifecycle",
        "manage",
        "Activate or deactivate a school (Trust-level governance)",
    ),
)


def upgrade() -> None:
    # 1. Add provenance & description columns to role (existing rows stay NULL / untouched)
    op.add_column("role", sa.Column("description", sa.String(length=500), nullable=True))
    op.add_column(
        "role",
        sa.Column("source_template_version", mysql.INTEGER(unsigned=True), nullable=True),
    )
    op.add_column("role", sa.Column("source_role_id", _ID(), nullable=True))
    op.create_foreign_key(
        "fk_role_source_role",
        "role",
        "role",
        ["organization_id", "source_role_id"],
        ["organization_id", "id"],
    )

    # 2. Create read-only product role_template & role_template_permission tables
    op.create_table(
        "role_template",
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
        sa.Column(
            "template_code",
            sa.String(length=64, collation="utf8mb4_nopad_bin"),
            nullable=False,
        ),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("scope_type", _STATUS(), nullable=False),
        sa.Column("version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("status", _STATUS(), nullable=False),
        sa.Column(
            "is_product_template",
            sa.Boolean(create_constraint=False),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_role_template"),
        sa.UniqueConstraint("template_code", name="uq_role_template_code"),
        sa.CheckConstraint("scope_type IN ('TENANT', 'SCHOOL')", name="scope"),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint("version >= 1", name="version"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(template_code)) > 0 AND CHAR_LENGTH(TRIM(display_name)) > 0"
            " AND CHAR_LENGTH(TRIM(description)) > 0",
            name="not_blank",
        ),
        mariadb_engine="InnoDB",
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
    )

    op.create_table(
        "role_template_permission",
        sa.Column("id", _ID(), autoincrement=True, nullable=False),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column("template_id", _ID(), nullable=False),
        sa.Column("permission_id", _ID(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_role_template_permission"),
        sa.ForeignKeyConstraint(
            ["template_id"], ["role_template.id"], name="fk_role_template_perm_template"
        ),
        sa.ForeignKeyConstraint(
            ["permission_id"], ["permission.id"], name="fk_role_template_perm_permission"
        ),
        sa.UniqueConstraint("template_id", "permission_id", name="uq_role_template_perm"),
        mariadb_engine="InnoDB",
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
    )

    # 3. Seed new fine-grained permissions and grant ONLY to TENANT_SUPER_ADMIN system roles
    conn = op.get_bind()
    for code, resource, action, desc in NEW_PERMISSIONS:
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

    # 4. Seed product-provided role templates from single source of truth
    from app.authz.templates import DEFAULT_ROLE_TEMPLATES

    perm_map = {
        row[0]: row[1]
        for row in conn.execute(text("SELECT code, id FROM permission")).all()
    }
    for tmpl in DEFAULT_ROLE_TEMPLATES:
        conn.execute(
            text(
                "INSERT INTO role_template "
                "(template_code, display_name, description, scope_type, version, status, "
                "is_product_template, row_version) "
                "VALUES (:code, :name, :desc, :scope, :ver, 'ACTIVE', 1, 1)"
            ),
            {
                "code": tmpl.template_code,
                "name": tmpl.display_name,
                "desc": tmpl.description,
                "scope": tmpl.scope_type,
                "ver": tmpl.version,
            },
        )
        tmpl_id = conn.execute(
            text("SELECT id FROM role_template WHERE template_code = :code"),
            {"code": tmpl.template_code},
        ).scalar_one()
        for pcode in sorted(tmpl.permissions):
            conn.execute(
                text(
                    "INSERT INTO role_template_permission (template_id, permission_id) "
                    "VALUES (:tid, :pid)"
                ),
                {"tid": tmpl_id, "pid": perm_map[pcode]},
            )


def downgrade() -> None:
    conn = op.get_bind()
    # Refuse destructive downgrade if any role carries new provenance data or custom grants
    used_prov = conn.execute(
        text(
            "SELECT COUNT(*) FROM role "
            "WHERE source_role_id IS NOT NULL OR source_template_version IS NOT NULL "
            "OR description IS NOT NULL"
        )
    ).scalar_one()
    if used_prov:
        raise RuntimeError(
            "Cannot downgrade 0044: roles contain description or provenance metadata."
        )
    custom_perm = conn.execute(
        text(
            "SELECT COUNT(*) FROM role_permission rp "
            "JOIN permission p ON p.id = rp.permission_id "
            "JOIN role r ON r.id = rp.role_id "
            "WHERE p.code IN ('membership.remove_school', 'school_lifecycle.manage') "
            "AND r.is_system_role = 0"
        )
    ).scalar_one()
    if custom_perm:
        raise RuntimeError(
            "Cannot downgrade 0044: custom roles reference membership.remove_school or "
            "school_lifecycle.manage."
        )

    for code, _, _, _ in NEW_PERMISSIONS:
        conn.execute(
            text(
                "DELETE rp FROM role_permission rp "
                "JOIN permission p ON p.id = rp.permission_id "
                "WHERE p.code = :code"
            ),
            {"code": code},
        )
        conn.execute(text("DELETE FROM permission WHERE code = :code"), {"code": code})

    op.drop_table("role_template_permission")
    op.drop_table("role_template")
    op.drop_constraint("fk_role_source_role", "role", type_="foreignkey")
    op.drop_column("role", "source_role_id")
    op.drop_column("role", "source_template_version")
    op.drop_column("role", "description")
