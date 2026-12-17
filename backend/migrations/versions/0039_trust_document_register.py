"""TRUST-017: Trust institutional documents and compliance register on the shared SCH-029 tables.

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

_STATUS = lambda: mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
_ID = lambda: mysql.BIGINT(unsigned=True)

NEW_PERMISSIONS = (
    ("trust_document.view", "trust_document", "view",
     "View the Trust document register and its metadata (not file content)"),
    ("trust_document.manage", "trust_document", "manage",
     "Record, update, renew, link, replace and retire Trust documents"),
    ("trust_document.download", "trust_document", "download",
     "Download Trust document file content, including earlier versions"),
)

_SCHOOL_CATEGORIES = (
    "AFFILIATION_EVIDENCE", "RECOGNITION_CERTIFICATE", "BUILDING_SAFETY", "FIRE_SAFETY", "SANITATION",
    "DRINKING_WATER", "APPOINTMENT_LETTER", "BRAND_LOGO", "COMPLIANCE_OTHER", "CUSTOM",
)
_TRUST_CATEGORIES = (
    "LEGAL_REGISTRATION", "TRUST_DEED", "TAX_STATUTORY", "GOVERNANCE_EVIDENCE", "REGULATORY_CERTIFICATE",
    "FINANCIAL_COMPLIANCE", "INSURANCE", "GENERAL_INSTITUTIONAL", "CUSTOM",
)


def _in(column: str, values) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


_SCOPE_CATEGORY = (
    f"(scope_type = 'SCHOOL' AND {_in('category', _SCHOOL_CATEGORIES)}) "
    f"OR (scope_type = 'TENANT' AND {_in('category', _TRUST_CATEGORIES)})"
)
_CUSTOM_LABEL = (
    "scope_type = 'SCHOOL' OR category <> 'CUSTOM' "
    "OR (category_label IS NOT NULL AND CHAR_LENGTH(TRIM(category_label)) > 0)"
)
_OLD_KINDS = ("SCHOOL_AFFILIATION", "INSTITUTIONAL_APPOINTMENT")
_NEW_KINDS = _OLD_KINDS + ("LEGAL_PROFILE", "GOVERNING_BODY", "GOVERNANCE_MEMBER")
_OLD_TARGET = (
    "(resource_kind = 'SCHOOL_AFFILIATION' AND affiliation_id IS NOT NULL AND appointment_id IS NULL) "
    "OR (resource_kind = 'INSTITUTIONAL_APPOINTMENT' AND appointment_id IS NOT NULL AND affiliation_id IS NULL)"
)


def _only(kind: str, column: str) -> str:
    others = [c for c in ("affiliation_id", "appointment_id", "legal_profile_id", "body_id", "person_id") if c != column]
    return f"(resource_kind = '{kind}' AND {column} IS NOT NULL AND " + " AND ".join(f"{c} IS NULL" for c in others) + ")"


_NEW_TARGET = " OR ".join(
    (
        _only("SCHOOL_AFFILIATION", "affiliation_id"),
        _only("INSTITUTIONAL_APPOINTMENT", "appointment_id"),
        _only("LEGAL_PROFILE", "legal_profile_id"),
        _only("GOVERNING_BODY", "body_id"),
        _only("GOVERNANCE_MEMBER", "person_id"),
    )
)
_SCOPE_TARGET = (
    "resource_kind = 'INSTITUTIONAL_APPOINTMENT' "
    "OR (resource_kind = 'SCHOOL_AFFILIATION' AND school_id IS NOT NULL) "
    "OR (resource_kind IN ('LEGAL_PROFILE', 'GOVERNING_BODY', 'GOVERNANCE_MEMBER') AND school_id IS NULL)"
)


def upgrade() -> None:
    # Documents: Trust categories, a descriptive label, a description, records that hold no file yet.
    op.add_column("institutional_document", sa.Column("category_label", sa.String(length=80), nullable=True))
    op.add_column("institutional_document", sa.Column("description", sa.String(length=500), nullable=True))
    op.drop_constraint("category", "institutional_document", type_="check")
    op.create_check_constraint("scope_category", "institutional_document", _SCOPE_CATEGORY)
    op.create_check_constraint("custom_label", "institutional_document", _CUSTOM_LABEL)
    op.drop_constraint("ver_positive", "institutional_document", type_="check")
    op.create_check_constraint("ver_nonneg", "institutional_document", "current_version_number >= 0")
    op.create_index("ix_inst_doc_expiry", "institutional_document", ["organization_id", "scope_type", "status", "expiry_date"])

    # Links: a Trust link has no School, and can target a legal profile revision, body, member or appointment.
    op.alter_column("institutional_document_link", "school_id", existing_type=_ID(), nullable=True)
    op.alter_column("institutional_document_link", "document_version_id", existing_type=_ID(), nullable=True)
    for column in ("legal_profile_id", "body_id", "person_id"):
        op.add_column("institutional_document_link", sa.Column(column, _ID(), nullable=True))
    op.create_foreign_key(
        "fk_inst_doc_link_legal", "institutional_document_link", "organization_legal_profile",
        ["organization_id", "legal_profile_id"], ["organization_id", "id"],
    )
    op.create_foreign_key(
        "fk_inst_doc_link_body", "institutional_document_link", "institutional_body",
        ["organization_id", "body_id"], ["organization_id", "id"],
    )
    op.create_foreign_key(
        "fk_inst_doc_link_person", "institutional_document_link", "institutional_person",
        ["organization_id", "person_id"], ["organization_id", "id"],
    )
    op.drop_constraint("resource_kind", "institutional_document_link", type_="check")
    op.drop_constraint("target", "institutional_document_link", type_="check")
    op.create_check_constraint("resource_kind", "institutional_document_link", _in("resource_kind", _NEW_KINDS))
    op.create_check_constraint("target", "institutional_document_link", _NEW_TARGET)
    op.create_check_constraint("scope_target", "institutional_document_link", _SCOPE_TARGET)
    op.create_index("ix_inst_doc_link_legal", "institutional_document_link", ["organization_id", "legal_profile_id"])
    op.create_index("ix_inst_doc_link_body", "institutional_document_link", ["organization_id", "body_id"])
    op.create_index("ix_inst_doc_link_person", "institutional_document_link", ["organization_id", "person_id"])

    # Append-only history of registration and validity details.
    op.create_table(
        "institutional_document_validity",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("organization_id", _ID(), nullable=False),
        sa.Column("document_id", _ID(), nullable=False),
        sa.Column("entry_no", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("entry_kind", _STATUS(), nullable=False),
        sa.Column("recorded_on", sa.Date(), nullable=False),
        sa.Column("renewed_on", sa.Date(), nullable=True),
        sa.Column("renewal_reference", sa.String(length=120), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("previous_reference_number", sa.String(length=100), nullable=True),
        sa.Column("previous_issue_date", sa.Date(), nullable=True),
        sa.Column("previous_effective_from", sa.Date(), nullable=True),
        sa.Column("previous_expiry_date", sa.Date(), nullable=True),
        sa.Column("previous_renewal_due_on", sa.Date(), nullable=True),
        sa.Column("previous_version_id", _ID(), nullable=True),
        sa.Column("new_reference_number", sa.String(length=100), nullable=True),
        sa.Column("new_issue_date", sa.Date(), nullable=True),
        sa.Column("new_effective_from", sa.Date(), nullable=True),
        sa.Column("new_expiry_date", sa.Date(), nullable=True),
        sa.Column("new_renewal_due_on", sa.Date(), nullable=True),
        sa.Column("new_version_id", _ID(), nullable=True),
        sa.Column("recorded_by_user_id", _ID(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_inst_doc_validity_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["institutional_document.organization_id", "institutional_document.id"],
            name="fk_inst_doc_validity_doc",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "document_id", "previous_version_id"],
            [
                "institutional_document_version.organization_id",
                "institutional_document_version.document_id",
                "institutional_document_version.id",
            ],
            name="fk_inst_doc_validity_prev",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "document_id", "new_version_id"],
            [
                "institutional_document_version.organization_id",
                "institutional_document_version.document_id",
                "institutional_document_version.id",
            ],
            name="fk_inst_doc_validity_new",
        ),
        sa.ForeignKeyConstraint(["recorded_by_user_id"], ["user_account.id"], name="fk_inst_doc_validity_user"),
        sa.UniqueConstraint("organization_id", "document_id", "entry_no", name="uq_inst_doc_validity_no"),
        sa.CheckConstraint("entry_kind IN ('RENEWAL', 'CORRECTION')", name="kind"),
        sa.CheckConstraint("entry_no >= 1", name="entry_positive"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="not_blank"),
        sa.CheckConstraint("entry_kind <> 'RENEWAL' OR renewed_on IS NOT NULL", name="renewal_date"),
        sa.CheckConstraint(
            "new_expiry_date IS NULL OR new_effective_from IS NULL OR new_expiry_date >= new_effective_from",
            name="new_dates",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_inst_doc_validity_doc", "institutional_document_validity", ["organization_id", "document_id", "entry_no"])

    bind = op.get_bind()
    for code, resource, action, description in NEW_PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        if perm_id is None:
            bind.execute(
                text("INSERT INTO permission (code, resource, action, description) VALUES (:c, :r, :a, :d)"),
                {"c": code, "r": resource, "a": action, "d": description},
            )
            perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        roles = bind.execute(
            text(
                "SELECT id, organization_id FROM role "
                "WHERE is_system_role = 1 AND role_code = 'TENANT_SUPER_ADMIN' AND scope_type = 'TENANT'"
            )
        ).all()
        for role_id, org_id in roles:
            held = bind.execute(
                text("SELECT id FROM role_permission WHERE organization_id = :o AND role_id = :r AND permission_id = :p"),
                {"o": org_id, "r": role_id, "p": perm_id},
            ).scalar()
            if held is None:
                bind.execute(
                    text(
                        "INSERT INTO role_permission (organization_id, role_id, permission_id, grant_status, row_version) "
                        "VALUES (:o, :r, :p, 'ACTIVE', 1)"
                    ),
                    {"o": org_id, "r": role_id, "p": perm_id},
                )


def downgrade() -> None:
    bind = op.get_bind()
    refusals = (
        ("Trust-scope documents", "SELECT id FROM institutional_document WHERE scope_type = 'TENANT' LIMIT 1"),
        ("documents holding no file", "SELECT id FROM institutional_document WHERE current_version_number = 0 LIMIT 1"),
        (
            "data in the added document columns",
            "SELECT id FROM institutional_document WHERE category_label IS NOT NULL OR description IS NOT NULL LIMIT 1",
        ),
        ("Trust document links", "SELECT id FROM institutional_document_link WHERE school_id IS NULL OR resource_kind IN "
         "('LEGAL_PROFILE', 'GOVERNING_BODY', 'GOVERNANCE_MEMBER') LIMIT 1"),
        ("document validity history", "SELECT id FROM institutional_document_validity LIMIT 1"),
    )
    for label, query in refusals:
        if bind.execute(text(query)).scalar() is not None:
            raise RuntimeError(f"Refusing to downgrade 0039: {label} exist.")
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
            raise RuntimeError(f"Refusing to downgrade 0039: a custom role holds {code}.")
    for code, _, _, _ in NEW_PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        if perm_id is not None:
            bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
            bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})

    op.drop_index("ix_inst_doc_validity_doc", table_name="institutional_document_validity")
    op.drop_table("institutional_document_validity")

    op.drop_constraint("scope_target", "institutional_document_link", type_="check")
    op.drop_constraint("target", "institutional_document_link", type_="check")
    op.drop_constraint("resource_kind", "institutional_document_link", type_="check")
    for name in ("fk_inst_doc_link_legal", "fk_inst_doc_link_body", "fk_inst_doc_link_person"):
        op.drop_constraint(name, "institutional_document_link", type_="foreignkey")
    for name in ("ix_inst_doc_link_legal", "ix_inst_doc_link_body", "ix_inst_doc_link_person"):
        op.drop_index(name, table_name="institutional_document_link")
    for column in ("person_id", "body_id", "legal_profile_id"):
        op.drop_column("institutional_document_link", column)
    op.create_check_constraint("resource_kind", "institutional_document_link", _in("resource_kind", _OLD_KINDS))
    op.create_check_constraint("target", "institutional_document_link", _OLD_TARGET)
    op.alter_column("institutional_document_link", "document_version_id", existing_type=_ID(), nullable=False)
    op.alter_column("institutional_document_link", "school_id", existing_type=_ID(), nullable=False)

    op.drop_index("ix_inst_doc_expiry", table_name="institutional_document")
    op.drop_constraint("ver_nonneg", "institutional_document", type_="check")
    op.create_check_constraint("ver_positive", "institutional_document", "current_version_number >= 1")
    op.drop_constraint("custom_label", "institutional_document", type_="check")
    op.drop_constraint("scope_category", "institutional_document", type_="check")
    op.create_check_constraint("category", "institutional_document", _in("category", _SCHOOL_CATEGORIES))
    op.drop_column("institutional_document", "description")
    op.drop_column("institutional_document", "category_label")
