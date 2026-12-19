"""Related persons and student guardian relationships (STU-003).

Revision ID: 0996
Revises: 0997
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

revision = "0996"
down_revision = "0997"
branch_labels = None
depends_on = None

NEW_PERMISSIONS = (
    ("student_relationship.view", "student_relationship", "view", "View parents, guardians and emergency contacts of students"),
    ("student_relationship.manage", "student_relationship", "manage", "Maintain related persons, guardian relationships and emergency contacts"),
    ("student_relationship.verify", "student_relationship", "verify", "Record verification of a guardian relationship"),
)


def upgrade() -> None:
    op.create_table(
        "related_person", *_std(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("origin_school_id", ID, nullable=False),
        sa.Column("full_name", sa.String(160), nullable=False),
        sa.Column("mobile_number", sa.String(32), nullable=True),
        sa.Column("email", sa.String(254), nullable=True),
        sa.Column("alternate_number", sa.String(32), nullable=True),
        sa.Column("address_json", sa.JSON(), nullable=True),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("created_by_user_id", ID, nullable=True),
        sa.Column("updated_by_user_id", ID, nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_related_person_organization_id_organization"),
        sa.ForeignKeyConstraint(["organization_id", "origin_school_id"], ["school.organization_id", "school.id"], name="fk_related_person_origin_school"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_related_person_created_by_user_id_user_account"),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["user_account.id"], name="fk_related_person_updated_by_user_id_user_account"),
        sa.UniqueConstraint("organization_id", "id", name="uq_related_person_org_id"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(full_name)) > 0", name="name_not_blank"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_related_person_origin", "related_person", ["organization_id", "origin_school_id"])

    op.create_table(
        "student_guardian_relationship", *_std(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("person_id", ID, nullable=False),
        sa.Column("relationship_type", STATUS, nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("started_on", sa.Date(), nullable=False),
        sa.Column("ended_on", sa.Date(), nullable=True),
        sa.Column("verification_status", STATUS, nullable=False, server_default=sa.text("'UNVERIFIED'")),
        sa.Column("verified_by_user_id", ID, nullable=True),
        sa.Column("verified_at", INSTANT, nullable=True),
        sa.Column("evidence_document_id", ID, nullable=True),
        sa.Column("created_by_user_id", ID, nullable=True),
        sa.Column("live_marker", mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True), nullable=True),
        sa.Column("primary_marker", mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE' AND is_primary = 1, 1, NULL)", persisted=True), nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_guardian_rel_organization"),
        sa.ForeignKeyConstraint(["organization_id", "student_id"], ["student.organization_id", "student.id"], name="fk_guardian_rel_student"),
        sa.ForeignKeyConstraint(["organization_id", "person_id"], ["related_person.organization_id", "related_person.id"], name="fk_guardian_rel_person"),
        sa.ForeignKeyConstraint(
            ["organization_id", "student_id", "evidence_document_id"],
            ["student_document.organization_id", "student_document.student_id", "student_document.id"],
            name="fk_guardian_rel_evidence"),
        sa.ForeignKeyConstraint(["verified_by_user_id"], ["user_account.id"], name="fk_guardian_rel_verified_by_user"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_guardian_rel_created_by_user"),
        sa.UniqueConstraint("organization_id", "student_id", "id", name="uq_guardian_rel_owner"),
        sa.UniqueConstraint("organization_id", "student_id", "person_id", "relationship_type", "live_marker", name="uq_guardian_rel_live"),
        sa.UniqueConstraint("organization_id", "student_id", "primary_marker", name="uq_guardian_rel_primary"),
        sa.CheckConstraint(
            "relationship_type IN ('MOTHER', 'FATHER', 'LEGAL_GUARDIAN', 'STEP_PARENT', 'GRANDPARENT', 'SIBLING', 'RELATIVE', 'OTHER')",
            name="type"),
        sa.CheckConstraint("status IN ('ACTIVE', 'ENDED')", name="status"),
        sa.CheckConstraint("verification_status IN ('UNVERIFIED', 'VERIFIED', 'REJECTED')", name="verification"),
        sa.CheckConstraint("(status = 'ENDED') = (ended_on IS NOT NULL)", name="ended"),
        sa.CheckConstraint("ended_on IS NULL OR ended_on >= started_on", name="dates"),
        sa.CheckConstraint(
            "(verification_status = 'UNVERIFIED') = (verified_at IS NULL)"
            " AND (verified_at IS NULL OR verified_by_user_id IS NOT NULL)", name="verification_trail"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_guardian_rel_person", "student_guardian_relationship", ["organization_id", "person_id"])
    op.create_index("ix_guardian_rel_student", "student_guardian_relationship", ["organization_id", "student_id", "status"])
    _seed(op.get_bind(), NEW_PERMISSIONS)


def downgrade() -> None:
    bind = op.get_bind()
    _refuse_if_populated(bind, "0996", ("student_guardian_relationship", "related_person"))
    _unseed(bind, "0996", NEW_PERMISSIONS)
    op.drop_table("student_guardian_relationship")
    op.drop_table("related_person")
