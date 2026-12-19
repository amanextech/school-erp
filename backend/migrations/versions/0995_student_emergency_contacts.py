"""Student emergency contacts (STU-027).

Revision ID: 0995
Revises: 0996
Create Date: 2026-12-18

ASUS (Student Foundation) line. Candidate migration; not activated on any persistent database.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

ID = mysql.BIGINT(unsigned=True)
INSTANT = mysql.DATETIME(fsp=6)
STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
TABLE_KWARGS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}


def _std() -> list[sa.Column]:
    return [
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("created_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
    ]


def _tail() -> list[sa.Column]:
    return [
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False, server_default=sa.text("1")),
        sa.Column("updated_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)"),
                  onupdate=sa.text("CURRENT_TIMESTAMP(6)")),
    ]


def _seed(bind, permissions) -> None:
    roles = bind.execute(text(
        "SELECT id, organization_id FROM role "
        "WHERE is_system_role = 1 AND role_code = 'TENANT_SUPER_ADMIN' AND scope_type = 'TENANT'")).all()
    for code, resource, action, description in permissions:
        if bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar() is None:
            bind.execute(text("INSERT INTO permission (code, resource, action, description) VALUES (:c, :r, :a, :d)"),
                         {"c": code, "r": resource, "a": action, "d": description})
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        for role_id, org_id in roles:
            bind.execute(text(
                "INSERT INTO role_permission (organization_id, role_id, permission_id, grant_status, row_version) "
                "VALUES (:org, :role, :perm, 'ACTIVE', 1)"), {"org": org_id, "role": role_id, "perm": perm_id})


def _unseed(bind, revision, permissions) -> None:
    for code, _, _, _ in permissions:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        if perm_id is None:
            continue
        custom = bind.execute(text(
            "SELECT rp.id FROM role_permission rp JOIN role r ON r.id = rp.role_id "
            "WHERE rp.permission_id = :p AND r.is_system_role = 0 LIMIT 1"), {"p": perm_id}).scalar()
        if custom is not None:
            raise RuntimeError(f"Cannot downgrade {revision} while custom roles hold {code}.")
        bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
        bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})


def _refuse_if_populated(bind, revision, tables) -> None:
    for table in tables:
        if bind.execute(text(f"SELECT id FROM `{table}` LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade {revision} while {table} records exist.")

revision = "0995"
down_revision = "0996"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "student_emergency_contact", *_std(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("person_id", ID, nullable=False),
        sa.Column("relationship_label", sa.String(60), nullable=False),
        sa.Column("priority", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("is_authorized_pickup", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("started_on", sa.Date(), nullable=False),
        sa.Column("ended_on", sa.Date(), nullable=True),
        sa.Column("created_by_user_id", ID, nullable=True),
        sa.Column("live_marker", mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True), nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_emergency_organization"),
        sa.ForeignKeyConstraint(["organization_id", "student_id"], ["student.organization_id", "student.id"], name="fk_emergency_student"),
        sa.ForeignKeyConstraint(["organization_id", "person_id"], ["related_person.organization_id", "related_person.id"], name="fk_emergency_person"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_emergency_created_by_user"),
        sa.UniqueConstraint("organization_id", "student_id", "priority", "live_marker", name="uq_emergency_priority"),
        sa.UniqueConstraint("organization_id", "student_id", "person_id", "live_marker", name="uq_emergency_person_live"),
        sa.CheckConstraint("priority >= 1", name="priority_positive"),
        sa.CheckConstraint("status IN ('ACTIVE', 'ENDED')", name="status"),
        sa.CheckConstraint("(status = 'ENDED') = (ended_on IS NOT NULL)", name="ended"),
        sa.CheckConstraint("ended_on IS NULL OR ended_on >= started_on", name="dates"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(relationship_label)) > 0", name="label_not_blank"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_emergency_person", "student_emergency_contact", ["organization_id", "person_id"])


def downgrade() -> None:
    _refuse_if_populated(op.get_bind(), "0995", ("student_emergency_contact",))
    op.drop_table("student_emergency_contact")
