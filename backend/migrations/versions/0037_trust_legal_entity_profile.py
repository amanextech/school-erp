"""TRUST-015: legal entity profile history, Trust-level legal permissions and extra statutory identifier types.

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None

_STATUS = lambda: mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
_CODE40 = lambda: mysql.VARCHAR(length=40, charset="utf8mb4", collation="utf8mb4_nopad_bin")

NEW_PERMISSIONS = (
    ("trust_legal.view", "trust_legal", "view",
     "View the organization's legal entity profile and statutory identifiers (masked)"),
    ("trust_legal.manage", "trust_legal", "manage",
     "Record legal entity amendments and manage statutory identifiers"),
    ("trust_legal.verify", "trust_legal", "verify",
     "Record verification of the legal entity profile and statutory identifiers"),
)
NEW_IDENTIFIER_TYPES = ("TAX_GSTIN", "FCRA_REG_NO", "CSR1_REG_NO")
_OLD_TYPES = (
    "UDISE_PLUS", "BOARD_SCHOOL_CODE", "AFFILIATION_NO", "RECOGNITION_NO", "TRUST_REG_NO",
    "TAX_PAN", "TAX_TAN", "TAX_80G", "TAX_12A", "OTHER_INSTITUTIONAL",
)


def _in(column: str, values) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in sorted(values)) + ")"


ENTITY_TYPES = (
    "PUBLIC_CHARITABLE_TRUST", "PRIVATE_TRUST", "REGISTERED_SOCIETY", "SECTION_8_COMPANY", "COMPANY",
    "LLP", "PARTNERSHIP_FIRM", "PROPRIETORSHIP", "GOVERNMENT_OR_LOCAL_BODY",
    "RELIGIOUS_OR_MINORITY_INSTITUTION", "OTHER",
)
REGISTRATION_STATUSES = ("REGISTERED", "APPLIED", "NOT_REQUIRED", "LAPSED", "CANCELLED")
AMENDMENT_KINDS = (
    "INITIAL", "NAME_CHANGE", "ENTITY_TYPE_CHANGE", "ADDRESS_CHANGE", "REGISTRATION_UPDATE",
    "RENEWAL", "CORRECTION", "OTHER_AMENDMENT",
)
VERIFICATION = ("INSTITUTION_PROVIDED", "INTERNALLY_REVIEWED", "EXTERNALLY_VERIFIED")


def upgrade() -> None:
    op.create_table(
        "organization_legal_profile",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("revision_no", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("status", _STATUS(), nullable=False),
        sa.Column("current_marker", mysql.TINYINT(), sa.Computed("IF(status = 'CURRENT', 1, NULL)", persisted=True), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("legal_name", sa.String(length=240), nullable=False),
        sa.Column("entity_type", _CODE40(), nullable=False),
        sa.Column("entity_type_other", sa.String(length=120), nullable=True),
        sa.Column("registration_status", _STATUS(), nullable=False),
        sa.Column("registration_number", sa.String(length=120), nullable=True),
        sa.Column("registration_date", sa.Date(), nullable=True),
        sa.Column("registering_authority", sa.String(length=160), nullable=True),
        sa.Column("jurisdiction", sa.String(length=120), nullable=True),
        sa.Column("registration_valid_until", sa.Date(), nullable=True),
        sa.Column("office_line1", sa.String(length=200), nullable=True),
        sa.Column("office_line2", sa.String(length=200), nullable=True),
        sa.Column("office_city", sa.String(length=100), nullable=True),
        sa.Column("office_state", sa.String(length=100), nullable=True),
        sa.Column("office_postal_code", sa.String(length=16), nullable=True),
        sa.Column("office_country_code", sa.String(length=2), nullable=True),
        sa.Column("amendment_kind", _STATUS(), nullable=False),
        sa.Column("amendment_date", sa.Date(), nullable=True),
        sa.Column("amendment_reference", sa.String(length=160), nullable=True),
        sa.Column("change_reason", sa.String(length=500), nullable=False),
        sa.Column("verification_status", _STATUS(), nullable=False),
        sa.Column("verified_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("verified_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("verification_notes", sa.String(length=500), nullable=True),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_organization_legal_profile"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_organization_legal_profile_organization_id_organization"),
        sa.ForeignKeyConstraint(["verified_by_user_id"], ["user_account.id"], name="fk_organization_legal_profile_verified_by_user_id_user_account"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_organization_legal_profile_created_by_user_id_user_account"),
        sa.UniqueConstraint("organization_id", "revision_no", name="uq_org_legal_revision"),
        sa.UniqueConstraint("organization_id", "id", name="uq_org_legal_org_id"),
        sa.UniqueConstraint("organization_id", "current_marker", name="uq_org_legal_current"),
        sa.CheckConstraint(_in("entity_type", ENTITY_TYPES), name="entity_type"),
        sa.CheckConstraint(_in("registration_status", REGISTRATION_STATUSES), name="registration_status"),
        sa.CheckConstraint(_in("amendment_kind", AMENDMENT_KINDS), name="amendment_kind"),
        sa.CheckConstraint(_in("status", ("CURRENT", "SUPERSEDED")), name="status"),
        sa.CheckConstraint(_in("verification_status", VERIFICATION), name="ver_status"),
        sa.CheckConstraint("revision_no >= 1", name="revision"),
        sa.CheckConstraint(
            "(status = 'CURRENT' AND effective_to IS NULL)"
            " OR (status = 'SUPERSEDED' AND effective_to IS NOT NULL AND effective_to >= effective_from)",
            name="dates",
        ),
        sa.CheckConstraint(
            "entity_type <> 'OTHER' OR (entity_type_other IS NOT NULL AND CHAR_LENGTH(TRIM(entity_type_other)) > 0)",
            name="other_described",
        ),
        sa.CheckConstraint(
            "registration_status <> 'REGISTERED' OR (registration_number IS NOT NULL"
            " AND CHAR_LENGTH(TRIM(registration_number)) > 0"
            " AND registering_authority IS NOT NULL AND CHAR_LENGTH(TRIM(registering_authority)) > 0)",
            name="registered_has_number",
        ),
        sa.CheckConstraint(
            "registration_valid_until IS NULL OR registration_date IS NULL"
            " OR registration_valid_until >= registration_date",
            name="validity",
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(legal_name)) > 0 AND CHAR_LENGTH(TRIM(change_reason)) > 0",
            name="not_blank",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_org_legal_lookup", "organization_legal_profile", ["organization_id", "status", "effective_from"])

    # Additional statutory identifier types (the registration number itself lives in the profile).
    op.drop_constraint("type", "institutional_identifier", type_="check")
    op.create_check_constraint(
        "type", "institutional_identifier", _in("identifier_type", _OLD_TYPES + NEW_IDENTIFIER_TYPES)
    )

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
    if bind.execute(text("SELECT id FROM organization_legal_profile LIMIT 1")).scalar() is not None:
        raise RuntimeError("Refusing to downgrade 0037: legal entity profile records exist.")
    types = ", ".join(f"'{t}'" for t in NEW_IDENTIFIER_TYPES)
    if bind.execute(text(f"SELECT id FROM institutional_identifier WHERE identifier_type IN ({types}) LIMIT 1")).scalar() is not None:
        raise RuntimeError("Refusing to downgrade 0037: identifiers of the added types exist.")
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
            raise RuntimeError(f"Refusing to downgrade 0037: a custom role holds {code}.")
    for code, _, _, _ in NEW_PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        if perm_id is not None:
            bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
            bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})
    op.drop_constraint("type", "institutional_identifier", type_="check")
    op.create_check_constraint("type", "institutional_identifier", _in("identifier_type", _OLD_TYPES))
    op.drop_table("organization_legal_profile")
