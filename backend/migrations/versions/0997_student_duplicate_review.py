"""Student duplicate review cases: a recorded outcome, never a merge (STU-024).

Revision ID: 0997
Revises: 0998
Create Date: 2026-12-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0997"
down_revision = "0998"
branch_labels = None
depends_on = None

ID = mysql.BIGINT(unsigned=True)
INSTANT = mysql.DATETIME(fsp=6)
STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
TABLE_KWARGS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}

NEW_PERMISSIONS = (
    ("student_duplicate.review", "student_duplicate", "review", "Review and decide possible duplicate students"),
)


def upgrade() -> None:
    op.create_table(
        "student_duplicate_case",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("created_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("candidate_student_id", ID, nullable=False),
        sa.Column("match_basis", sa.String(24), nullable=False),
        sa.Column("similarity_permille", mysql.SMALLINT(unsigned=True), nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'OPEN'")),
        sa.Column("opened_by_user_id", ID, nullable=True),
        sa.Column("decided_by_user_id", ID, nullable=True),
        sa.Column("decided_at", INSTANT, nullable=True),
        sa.Column("decision_reason", sa.String(500), nullable=True),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False, server_default=sa.text("1")),
        sa.Column(
            "updated_at",
            INSTANT,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            onupdate=sa.text("CURRENT_TIMESTAMP(6)"),
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_student_duplicate_case_organization_id_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_student_dup_school"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "student_id"], ["student.organization_id", "student.id"], name="fk_student_dup_student"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "candidate_student_id"],
            ["student.organization_id", "student.id"],
            name="fk_student_dup_candidate",
        ),
        sa.ForeignKeyConstraint(["opened_by_user_id"], ["user_account.id"], name="fk_student_duplicate_case_opened_by_user_id_user_account"),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["user_account.id"], name="fk_student_duplicate_case_decided_by_user_id_user_account"),
        sa.UniqueConstraint(
            "organization_id", "school_id", "student_id", "candidate_student_id", name="uq_student_dup_pair"
        ),
        sa.CheckConstraint("student_id < candidate_student_id", name="ck_student_duplicate_case_pair_order"),
        sa.CheckConstraint(
            "status IN ('OPEN', 'NOT_DUPLICATE', 'CONFIRMED_DUPLICATE', 'WITHDRAWN')",
            name="ck_student_duplicate_case_status",
        ),
        sa.CheckConstraint("match_basis IN ('DOB_AND_NAME', 'NAME_ONLY')", name="ck_student_duplicate_case_basis"),
        sa.CheckConstraint(
            "(status = 'OPEN') = (decided_at IS NULL)"
            " AND (status = 'OPEN' OR (decided_by_user_id IS NOT NULL AND decision_reason IS NOT NULL))",
            name="ck_student_duplicate_case_decision",
        ),
        **TABLE_KWARGS,
    )
    op.create_index(
        "ix_student_dup_school_status", "student_duplicate_case", ["organization_id", "school_id", "status"]
    )

    bind = op.get_bind()
    system_roles = bind.execute(
        text(
            "SELECT id, organization_id FROM role "
            "WHERE is_system_role = 1 AND role_code = 'TENANT_SUPER_ADMIN' AND scope_type = 'TENANT'"
        )
    ).all()
    for code, resource, action, description in NEW_PERMISSIONS:
        if bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar() is None:
            bind.execute(
                text("INSERT INTO permission (code, resource, action, description) VALUES (:c, :r, :a, :d)"),
                {"c": code, "r": resource, "a": action, "d": description},
            )
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        for role_id, org_id in system_roles:
            bind.execute(
                text(
                    "INSERT INTO role_permission (organization_id, role_id, permission_id, grant_status, row_version) "
                    "VALUES (:org, :role, :perm, 'ACTIVE', 1)"
                ),
                {"org": org_id, "role": role_id, "perm": perm_id},
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(text("SELECT id FROM student_duplicate_case LIMIT 1")).scalar() is not None:
        raise RuntimeError("Cannot downgrade 0997 while student_duplicate_case records exist.")
    for code, _, _, _ in NEW_PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        if perm_id is None:
            continue
        custom = bind.execute(
            text(
                "SELECT rp.id FROM role_permission rp JOIN role r ON r.id = rp.role_id "
                "WHERE rp.permission_id = :p AND r.is_system_role = 0 LIMIT 1"
            ),
            {"p": perm_id},
        ).scalar()
        if custom is not None:
            raise RuntimeError(f"Cannot downgrade 0997 while custom roles hold {code}.")
        bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
        bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})
    op.drop_table("student_duplicate_case")
