"""SCH-029-R1/R2: compliance document requirements, auditable removal of evidence associations, and the
sensitivity of generic institutional identifiers (unclassified is treated as sensitive).

Additive. Existing document links stay current (no removal recorded) and nothing is rewritten.
The application account needs the grants in infrastructure/provision-database.ps1 for this revision.

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None

_STATUS = lambda: mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
_ID = lambda: mysql.BIGINT(unsigned=True)

PERMISSION = (
    "document_requirement.manage", "document_requirement", "manage",
    "Define, activate, supersede and retire compliance document requirements",
)

_TARGETS = ("affiliation_id", "appointment_id", "legal_profile_id", "body_id", "person_id")
_OLD_ARMS = (
    ("SCHOOL_AFFILIATION", "affiliation_id"),
    ("INSTITUTIONAL_APPOINTMENT", "appointment_id"),
    ("LEGAL_PROFILE", "legal_profile_id"),
    ("GOVERNING_BODY", "body_id"),
    ("GOVERNANCE_MEMBER", "person_id"),
)


def _target(arms, columns) -> str:
    return " OR ".join(
        f"(resource_kind = '{kind}' AND {column} IS NOT NULL AND "
        + " AND ".join(f"{c} IS NULL" for c in columns if c != column)
        + ")"
        for kind, column in arms
    )


def _kinds(arms) -> str:
    return "resource_kind IN (" + ", ".join(f"'{kind}'" for kind, _ in arms) + ")"


_NEW_ARMS = _OLD_ARMS + (("COMPLIANCE_REQUIREMENT", "requirement_id"),)


def _scope(school_kinds: str) -> str:
    return (
        "resource_kind = 'INSTITUTIONAL_APPOINTMENT' "
        f"OR ({school_kinds} AND school_id IS NOT NULL) "
        "OR (resource_kind IN ('LEGAL_PROFILE', 'GOVERNING_BODY', 'GOVERNANCE_MEMBER') AND school_id IS NULL)"
    )


_REMOVAL = (
    "(removed_at IS NULL AND removed_by_user_id IS NULL AND removal_reason IS NULL) "
    "OR (removed_at IS NOT NULL AND removed_by_user_id IS NOT NULL AND removal_reason IS NOT NULL "
    "AND CHAR_LENGTH(TRIM(removal_reason)) > 0 "
    "AND resource_kind IN ('SCHOOL_AFFILIATION', 'COMPLIANCE_REQUIREMENT'))"
)


def _replace_link_checks(arms, columns, school_kinds: str) -> None:
    for name in ("resource_kind", "target", "scope_target"):
        op.drop_constraint(name, "institutional_document_link", type_="check")
    op.create_check_constraint("resource_kind", "institutional_document_link", _kinds(arms))
    op.create_check_constraint("target", "institutional_document_link", _target(arms, columns))
    op.create_check_constraint("scope_target", "institutional_document_link", _scope(school_kinds))


_SENSITIVITY = (
    "sensitivity IS NULL OR (identifier_type = 'OTHER_INSTITUTIONAL' AND sensitivity IN ('PUBLIC', 'SENSITIVE'))"
)


def upgrade() -> None:
    # Existing rows stay NULL: nothing already recorded is assumed public.
    op.add_column("institutional_identifier", sa.Column("sensitivity", sa.String(length=12), nullable=True))
    op.create_check_constraint("sensitivity", "institutional_identifier", _SENSITIVITY)
    op.create_table(
        "compliance_requirement",
        sa.Column("id", _ID(), autoincrement=True, nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("organization_id", _ID(), nullable=False),
        sa.Column("school_id", _ID(), nullable=True),
        sa.Column(
            "requirement_code", mysql.VARCHAR(length=40, charset="utf8mb4", collation="utf8mb4_nopad_bin"), nullable=False
        ),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("designation", _STATUS(), nullable=False),
        sa.Column("verification_required", sa.Boolean(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", _STATUS(), nullable=False),
        sa.Column("supersedes_id", _ID(), nullable=True),
        sa.Column("change_reason", sa.String(length=500), nullable=False),
        sa.Column("created_by_user_id", _ID(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_compliance_requirement"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_compliance_req_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_compliance_req_school"
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_compliance_req_creator"),
        sa.UniqueConstraint("organization_id", "id", name="uq_compliance_req_org_id"),
        sa.CheckConstraint("designation IN ('MANDATORY', 'RECOMMENDED', 'NOT_APPLICABLE')", name="designation"),
        sa.CheckConstraint("designation <> 'NOT_APPLICABLE' OR school_id IS NOT NULL", name="not_applicable_scope"),
        sa.CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(requirement_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0 "
            "AND CHAR_LENGTH(TRIM(change_reason)) > 0",
            name="not_blank",
        ),
        mariadb_engine="InnoDB",
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
    )
    op.create_foreign_key(
        "fk_compliance_req_supersedes", "compliance_requirement", "compliance_requirement",
        ["organization_id", "supersedes_id"], ["organization_id", "id"],
    )
    op.create_index(
        "ix_compliance_req_code", "compliance_requirement",
        ["organization_id", "school_id", "requirement_code", "status"],
    )

    op.add_column("institutional_document_link", sa.Column("requirement_id", _ID(), nullable=True))
    op.add_column("institutional_document_link", sa.Column("removed_at", mysql.DATETIME(fsp=6), nullable=True))
    op.add_column("institutional_document_link", sa.Column("removed_by_user_id", _ID(), nullable=True))
    op.add_column("institutional_document_link", sa.Column("removal_reason", sa.String(length=500), nullable=True))
    op.create_foreign_key(
        "fk_inst_doc_link_req", "institutional_document_link", "compliance_requirement",
        ["organization_id", "requirement_id"], ["organization_id", "id"],
    )
    op.create_foreign_key(
        "fk_inst_doc_link_remover", "institutional_document_link", "user_account", ["removed_by_user_id"], ["id"]
    )
    op.create_index("ix_inst_doc_link_req", "institutional_document_link", ["organization_id", "requirement_id"])
    _replace_link_checks(
        _NEW_ARMS, _TARGETS + ("requirement_id",),
        "resource_kind IN ('SCHOOL_AFFILIATION', 'COMPLIANCE_REQUIREMENT')",
    )
    op.create_check_constraint("removal", "institutional_document_link", _REMOVAL)

    # The permission, held by each organization's protected Super Administrator role (which holds
    # everything). No other role, and no default Principal bundle, receives it.
    bind = op.get_bind()
    code, resource, action, description = PERMISSION
    perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
    if perm_id is None:
        bind.execute(
            text("INSERT INTO permission (code, resource, action, description) VALUES (:c, :r, :a, :d)"),
            {"c": code, "r": resource, "a": action, "d": description},
        )
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
    bind.execute(
        text(
            "INSERT INTO role_permission (organization_id, role_id, permission_id, grant_status, row_version) "
            "SELECT r.organization_id, r.id, :p, 'ACTIVE', 1 FROM role r "
            "WHERE r.is_system_role = 1 AND r.role_code = 'TENANT_SUPER_ADMIN' AND r.scope_type = 'TENANT' "
            "AND NOT EXISTS (SELECT 1 FROM role_permission x WHERE x.organization_id = r.organization_id "
            "AND x.role_id = r.id AND x.permission_id = :p)"
        ),
        {"p": perm_id},
    )


def downgrade() -> None:
    bind = op.get_bind()
    code = PERMISSION[0]
    refusals = (
        ("compliance requirements", "SELECT id FROM compliance_requirement LIMIT 1"),
        ("ended evidence associations", "SELECT id FROM institutional_document_link WHERE removed_at IS NOT NULL LIMIT 1"),
        ("classified identifiers", "SELECT id FROM institutional_identifier WHERE sensitivity IS NOT NULL LIMIT 1"),
    )
    for label, query in refusals:
        if bind.execute(text(query)).scalar() is not None:
            raise RuntimeError(f"Refusing to downgrade 0043: {label} exist.")
    perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
    if perm_id is not None:
        custom = bind.execute(
            text(
                "SELECT rp.id FROM role_permission rp JOIN role r ON r.id = rp.role_id "
                "WHERE rp.permission_id = :p AND r.is_system_role = 0 LIMIT 1"
            ),
            {"p": perm_id},
        ).scalar()
        if custom is not None:
            raise RuntimeError(f"Refusing to downgrade 0043: a custom role holds {code}.")
        bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
        bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})

    op.drop_constraint("removal", "institutional_document_link", type_="check")
    _replace_link_checks(_OLD_ARMS, _TARGETS, "resource_kind = 'SCHOOL_AFFILIATION'")
    op.drop_constraint("fk_inst_doc_link_remover", "institutional_document_link", type_="foreignkey")
    op.drop_constraint("fk_inst_doc_link_req", "institutional_document_link", type_="foreignkey")
    op.drop_index("ix_inst_doc_link_req", table_name="institutional_document_link")
    for column in ("removal_reason", "removed_by_user_id", "removed_at", "requirement_id"):
        op.drop_column("institutional_document_link", column)
    op.drop_table("compliance_requirement")
    op.drop_constraint("sensitivity", "institutional_identifier", type_="check")
    op.drop_column("institutional_identifier", "sensitivity")
