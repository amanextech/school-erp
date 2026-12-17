"""Student documents: private metadata and versions over the shared storage (STU-002).

Revision ID: 0998
Revises: 0999
Create Date: 2026-12-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0998"
down_revision = "0999"
branch_labels = None
depends_on = None

ID = mysql.BIGINT(unsigned=True)
INSTANT = mysql.DATETIME(fsp=6)
STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
TABLE_KWARGS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}

NEW_PERMISSIONS = (
    ("student_document.view", "student_document", "view", "View student document metadata"),
    ("student_document.manage", "student_document", "manage", "Upload, version and retire student documents"),
    ("student_document.download", "student_document", "download", "Download student document file bytes"),
    ("student_document.verify", "student_document", "verify", "Record verification status on student documents"),
)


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


def upgrade() -> None:
    op.create_table(
        "student_document",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("created_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("current_version_id", ID, nullable=True),
        sa.Column("current_version_number", mysql.INTEGER(unsigned=True), nullable=False, server_default=sa.text("1")),
        sa.Column("verification_status", STATUS, nullable=False, server_default=sa.text("'INSTITUTION_PROVIDED'")),
        sa.Column("verified_by_user_id", ID, nullable=True),
        sa.Column("verified_at", INSTANT, nullable=True),
        sa.Column("created_by_user_id", ID, nullable=True),
        *_tracked_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_student_document_organization_id_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "student_id"],
            ["student.organization_id", "student.id"],
            name="fk_student_document_student",
        ),
        sa.ForeignKeyConstraint(["verified_by_user_id"], ["user_account.id"], name="fk_student_document_verified_by_user_id_user_account"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_student_document_created_by_user_id_user_account"),
        sa.UniqueConstraint("organization_id", "student_id", "id", name="uq_student_document_owner"),
        sa.CheckConstraint(
            "category IN ('BIRTH_CERTIFICATE', 'PREVIOUS_SCHOOL_RECORD', 'MEDICAL_RECORD', 'PHOTOGRAPH', 'OTHER')",
            name="ck_student_document_category",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="ck_student_document_status"),
        sa.CheckConstraint(
            "verification_status IN ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="ck_student_document_ver_status",
        ),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(title)) > 0", name="ck_student_document_not_blank"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_student_document_student", "student_document", ["organization_id", "student_id", "status"])

    op.create_table(
        "student_document_version",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("created_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("document_id", ID, nullable=False),
        sa.Column("version_number", mysql.INTEGER(unsigned=True), nullable=False, server_default=sa.text("1")),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("display_filename", sa.String(160), nullable=False),
        sa.Column("storage_key", sa.String(128), nullable=False),
        sa.Column("media_type", sa.String(100), nullable=False),
        sa.Column("file_size_bytes", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("sha256_hex", sa.String(64), nullable=False),
        sa.Column("scan_status", STATUS, nullable=False, server_default=sa.text("'UNSCANNED'")),
        sa.Column("change_reason", sa.String(500), nullable=False),
        sa.Column("uploaded_by_user_id", ID, nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_student_document_version_organization_id_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "student_id", "document_id"],
            ["student_document.organization_id", "student_document.student_id", "student_document.id"],
            name="fk_student_doc_ver_doc",
        ),
        sa.ForeignKeyConstraint(["uploaded_by_user_id"], ["user_account.id"], name="fk_student_document_version_uploaded_by_user_id_user_account"),
        sa.UniqueConstraint("organization_id", "document_id", "id", name="uq_student_doc_ver_doc_id"),
        sa.UniqueConstraint("organization_id", "document_id", "version_number", name="uq_student_doc_ver_num"),
        sa.UniqueConstraint("storage_key", name="uq_student_doc_ver_storage_key"),
        sa.CheckConstraint("version_number >= 1", name="ck_student_document_version_ver_positive"),
        sa.CheckConstraint("file_size_bytes >= 1", name="ck_student_document_version_size_positive"),
        sa.CheckConstraint("scan_status IN ('UNSCANNED', 'CLEAN', 'REJECTED')", name="ck_student_document_version_scan_status"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(change_reason)) > 0", name="ck_student_document_version_not_blank"),
        **TABLE_KWARGS,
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
    for table in ("student_document_version", "student_document"):
        if bind.execute(text(f"SELECT id FROM `{table}` LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade 0998 while {table} records exist.")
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
            raise RuntimeError(f"Cannot downgrade 0998 while custom roles hold {code}.")
        bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
        bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})
    op.drop_table("student_document_version")
    op.drop_table("student_document")
