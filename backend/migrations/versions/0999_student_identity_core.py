"""Student identity core: student, school record, identity versions, personal and sensitive
details (STU-001, STU-002, STU-024), and their permissions.

Revision ID: 0999
Revises: 0035
Create Date: 2026-12-17

ASUS (Student Foundation) workstream: identifiers descend from 0999. Candidate migration;
not activated against any persistent database until the Product Owner approves.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0999"
down_revision = "0035"
branch_labels = None
depends_on = None

ID = mysql.BIGINT(unsigned=True)
INSTANT = mysql.DATETIME(fsp=6)
STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
TABLE_KWARGS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}

NEW_PERMISSIONS = (
    ("student.view", "student", "view", "View students and their personal details"),
    ("student.manage", "student", "manage", "Create students and change their personal details"),
    ("student_sensitive.view", "student_sensitive", "view", "View a student's sensitive personal details"),
    ("student_sensitive.manage", "student_sensitive", "manage", "Change a student's sensitive personal details"),
    (
        "student_identity.correct",
        "student_identity",
        "correct",
        "Correct a student's identity attributes with a recorded reason",
    ),
)
TABLES = (
    "student_sensitive_detail",
    "student_personal_detail",
    "student_identity_version",
    "student_school_record",
    "student",
)


def _created() -> list[sa.Column]:
    return [
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("created_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
    ]


def _tracked_tail() -> list[sa.Column]:
    return [
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False, server_default=sa.text("1")),
        sa.Column(
            "updated_at",
            INSTANT,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            onupdate=sa.text("CURRENT_TIMESTAMP(6)"),
        ),
    ]


def _student_fk(name: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", "student_id"], ["student.organization_id", "student.id"], name=name
    )


def upgrade() -> None:
    op.create_table(
        "student",
        *_created(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("origin_school_id", ID, nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("created_by_user_id", ID, nullable=True),
        *_tracked_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_student_organization_id_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "origin_school_id"],
            ["school.organization_id", "school.id"],
            name="fk_student_origin_school",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_student_created_by_user_id_user_account"),
        sa.UniqueConstraint("organization_id", "id", name="uq_student_org_id"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="ck_student_status"),
        **TABLE_KWARGS,
    )

    op.create_table(
        "student_school_record",
        *_created(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("origin", STATUS, nullable=False, server_default=sa.text("'CREATED'")),
        sa.Column("started_on", sa.Date(), nullable=False),
        sa.Column("ended_on", sa.Date(), nullable=True),
        sa.Column("created_by_user_id", ID, nullable=True),
        sa.Column("live_marker", mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True), nullable=True),
        *_tracked_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_student_school_record_organization_id_organization"),
        _student_fk("fk_student_record_student"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_student_record_school",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_student_school_record_created_by_user_id_user_account"),
        sa.UniqueConstraint("organization_id", "id", name="uq_student_record_org_id"),
        sa.UniqueConstraint("organization_id", "student_id", "school_id", "live_marker", name="uq_student_record_live"),
        sa.CheckConstraint("status IN ('ACTIVE', 'ENDED')", name="ck_student_school_record_status"),
        sa.CheckConstraint("origin IN ('CREATED', 'READMISSION')", name="ck_student_school_record_origin"),
        sa.CheckConstraint("(status = 'ENDED') = (ended_on IS NOT NULL)", name="ck_student_school_record_ended"),
        sa.CheckConstraint("ended_on IS NULL OR ended_on >= started_on", name="ck_student_school_record_dates"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_student_record_school", "student_school_record", ["organization_id", "school_id", "status"])

    op.create_table(
        "student_identity_version",
        *_created(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("version_number", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("full_name", sa.String(160), nullable=False),
        sa.Column("given_name", sa.String(100), nullable=True),
        sa.Column("family_name", sa.String(100), nullable=True),
        sa.Column("preferred_name", sa.String(100), nullable=True),
        sa.Column("date_of_birth", sa.Date(), nullable=True),
        sa.Column("change_kind", STATUS, nullable=False),
        sa.Column("correction_reason", sa.String(500), nullable=True),
        sa.Column("changed_by_user_id", ID, nullable=True),
        sa.Column("superseded_at", INSTANT, nullable=True),
        sa.Column("live_marker", mysql.TINYINT(), sa.Computed("IF(superseded_at IS NULL, 1, NULL)", persisted=True), nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_student_identity_version_organization_id_organization"),
        _student_fk("fk_student_identity_student"),
        sa.ForeignKeyConstraint(["changed_by_user_id"], ["user_account.id"], name="fk_student_identity_version_changed_by_user_id_user_account"),
        sa.UniqueConstraint("organization_id", "student_id", "version_number", name="uq_student_identity_number"),
        sa.UniqueConstraint("organization_id", "student_id", "live_marker", name="uq_student_identity_live"),
        sa.CheckConstraint("version_number >= 1", name="ck_student_identity_version_ver_positive"),
        sa.CheckConstraint("change_kind IN ('INITIAL', 'CORRECTION')", name="ck_student_identity_version_kind"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(full_name)) > 0", name="ck_student_identity_version_name_not_blank"),
        sa.CheckConstraint(
            "(change_kind = 'INITIAL' AND version_number = 1)"
            " OR (change_kind = 'CORRECTION' AND version_number > 1"
            " AND correction_reason IS NOT NULL AND CHAR_LENGTH(TRIM(correction_reason)) > 0)",
            name="ck_student_identity_version_correction_reason",
        ),
        **TABLE_KWARGS,
    )
    op.create_index("ix_student_identity_dob", "student_identity_version", ["organization_id", "date_of_birth"])

    op.create_table(
        "student_personal_detail",
        *_created(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("gender", STATUS, nullable=True),
        sa.Column("contact_phone", sa.String(32), nullable=True),
        sa.Column("contact_email", sa.String(254), nullable=True),
        sa.Column("address_json", sa.JSON(), nullable=True),
        sa.Column("updated_by_user_id", ID, nullable=True),
        *_tracked_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_student_personal_detail_organization_id_organization"),
        _student_fk("fk_student_personal_student"),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["user_account.id"], name="fk_student_personal_detail_updated_by_user_id_user_account"),
        sa.UniqueConstraint("organization_id", "student_id", name="uq_student_personal_student"),
        sa.CheckConstraint(
            "gender IS NULL OR gender IN ('FEMALE', 'MALE', 'OTHER', 'UNDISCLOSED')",
            name="ck_student_personal_detail_gender",
        ),
        **TABLE_KWARGS,
    )

    op.create_table(
        "student_sensitive_detail",
        *_created(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("blood_group", sa.String(3), nullable=True),
        sa.Column("special_needs_note", sa.String(500), nullable=True),
        sa.Column("updated_by_user_id", ID, nullable=True),
        *_tracked_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_student_sensitive_detail_organization_id_organization"),
        _student_fk("fk_student_sensitive_student"),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["user_account.id"], name="fk_student_sensitive_detail_updated_by_user_id_user_account"),
        sa.UniqueConstraint("organization_id", "student_id", name="uq_student_sensitive_student"),
        sa.CheckConstraint(
            "blood_group IS NULL OR blood_group IN ('A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-')",
            name="ck_student_sensitive_detail_blood_group",
        ),
        **TABLE_KWARGS,
    )

    # Permissions are granted only to each organization's protected administrator role.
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
    for table in TABLES:
        if bind.execute(text(f"SELECT id FROM `{table}` LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade 0999 while {table} records exist.")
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
            raise RuntimeError(f"Cannot downgrade 0999 while custom roles hold {code}.")
        bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
        bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})
    for table in TABLES:
        op.drop_table(table)
