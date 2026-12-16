"""School regulatory profile, affiliation history, and shared institutional committees.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-15
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

_STATUS_COL = lambda: mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin")

NEW_PERMISSIONS = (
    (
        "school_regulatory.view",
        "school_regulatory",
        "view",
        "View school statutory profile, external identifiers and affiliations",
    ),
    (
        "school_regulatory.manage",
        "school_regulatory",
        "manage",
        "Manage school statutory profile, external identifiers and affiliations",
    ),
    (
        "school_regulatory.verify",
        "school_regulatory",
        "verify",
        "Record verification status on school regulatory and affiliation records",
    ),
    ("committee.view", "committee", "view", "View school committees and appointment register"),
    ("committee.manage", "committee", "manage", "Manage school committees and committee appointments"),
)


def _tracked_cols() -> list[sa.Column]:
    return [
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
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
    ]


def upgrade() -> None:
    # 1. Reusable Institutional Identifier
    op.create_table(
        "institutional_identifier",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("scope_type", _STATUS_COL(), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column(
            "scope_key",
            mysql.BIGINT(unsigned=True),
            sa.Computed("IF(scope_type = 'TENANT', 0, school_id)", persisted=True),
            nullable=True,
        ),
        sa.Column("identifier_type", _STATUS_COL(), nullable=False),
        sa.Column("identifier_value", sa.String(length=120), nullable=False),
        sa.Column("issuing_authority", sa.String(length=160), nullable=False),
        sa.Column("jurisdiction", sa.String(length=80), nullable=True),
        sa.Column("verification_status", _STATUS_COL(), nullable=False),
        sa.Column("verified_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("verified_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("verification_notes", sa.String(length=500), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("change_reason", sa.String(length=500), nullable=False),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_institutional_identifier"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_inst_id_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_inst_id_school",
        ),
        sa.ForeignKeyConstraint(["verified_by_user_id"], ["user_account.id"], name="fk_inst_id_verifier"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_inst_id_creator"),
        sa.UniqueConstraint(
            "organization_id",
            "scope_key",
            "identifier_type",
            "identifier_value",
            "effective_from",
            name="uq_inst_id_scope_val_eff",
        ),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        sa.CheckConstraint(
            "identifier_type IN ('UDISE_PLUS', 'BOARD_SCHOOL_CODE', 'AFFILIATION_NO', 'RECOGNITION_NO', "
            "'TRUST_REG_NO', 'TAX_PAN', 'TAX_TAN', 'TAX_80G', 'TAX_12A', 'OTHER_INSTITUTIONAL')",
            name="type",
        ),
        sa.CheckConstraint(
            "verification_status IN ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="ver_status",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'HISTORICAL', 'RETIRED')", name="status"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(identifier_value)) > 0 AND CHAR_LENGTH(TRIM(issuing_authority)) > 0 "
            "AND CHAR_LENGTH(TRIM(change_reason)) > 0",
            name="not_blank",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_inst_id_lookup",
        "institutional_identifier",
        ["organization_id", "scope_type", "school_id", "identifier_type", "status"],
    )

    # 2. School Statutory & Regulatory Profile (SCH-021)
    op.create_table(
        "school_regulatory_profile",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("establishment_year", mysql.SMALLINT(unsigned=True), nullable=True),
        sa.Column("establishment_date", sa.Date(), nullable=True),
        sa.Column("establishment_precision", _STATUS_COL(), nullable=False),
        sa.Column("management_classification", sa.String(length=64), nullable=True),
        sa.Column("school_classification", sa.String(length=64), nullable=True),
        sa.Column("regulatory_authorities_json", sa.JSON(), nullable=True),
        sa.Column("declared_grade_coverage", sa.String(length=160), nullable=True),
        sa.Column("verification_status", _STATUS_COL(), nullable=False),
        sa.Column("verified_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("verified_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("verification_notes", sa.String(length=500), nullable=True),
        sa.Column("change_reason", sa.String(length=500), nullable=False),
        sa.Column("updated_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_school_regulatory_profile"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_reg_profile_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_reg_profile_school",
        ),
        sa.ForeignKeyConstraint(["verified_by_user_id"], ["user_account.id"], name="fk_reg_profile_verifier"),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["user_account.id"], name="fk_reg_profile_updater"),
        sa.UniqueConstraint("organization_id", "school_id", name="uq_reg_profile_school"),
        sa.CheckConstraint("establishment_precision IN ('YEAR_ONLY', 'EXACT_DATE', 'UNKNOWN')", name="est_prec"),
        sa.CheckConstraint(
            "establishment_year IS NULL OR (establishment_year >= 1700 AND establishment_year <= 2200)",
            name="est_year",
        ),
        sa.CheckConstraint(
            "verification_status IN ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="ver_status",
        ),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(change_reason)) > 0", name="not_blank"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 3. School Affiliation & Recognition History (SCH-022)
    op.create_table(
        "school_affiliation",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("record_kind", _STATUS_COL(), nullable=False),
        sa.Column("academic_board_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("authority_name", sa.String(length=160), nullable=False),
        sa.Column("affiliation_number", sa.String(length=100), nullable=False),
        sa.Column("category", sa.String(length=80), nullable=True),
        sa.Column("applicable_levels_json", sa.JSON(), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("renewal_due_on", sa.Date(), nullable=True),
        sa.Column("conditions_text", sa.String(length=1000), nullable=True),
        sa.Column("supporting_doc_ref", sa.String(length=240), nullable=True),
        sa.Column("verification_status", _STATUS_COL(), nullable=False),
        sa.Column("verified_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("verified_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("superseded_by_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("change_reason", sa.String(length=500), nullable=False),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_school_affiliation"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_school_affiliation_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_school_affiliation_school",
        ),
        sa.ForeignKeyConstraint(["academic_board_id"], ["academic_board.id"], name="fk_school_affiliation_board"),
        sa.UniqueConstraint("organization_id", "school_id", "id", name="uq_school_affiliation_scope_id"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "superseded_by_id"],
            ["school_affiliation.organization_id", "school_affiliation.school_id", "school_affiliation.id"],
            name="fk_school_affiliation_superseded",
        ),
        sa.ForeignKeyConstraint(["verified_by_user_id"], ["user_account.id"], name="fk_school_affiliation_verifier"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_school_affiliation_creator"),
        sa.CheckConstraint("record_kind IN ('AFFILIATION', 'RECOGNITION')", name="kind"),
        sa.CheckConstraint(
            "verification_status IN ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="ver_status",
        ),
        sa.CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RENEWED', 'EXPIRED', 'RETIRED')", name="status"),
        sa.CheckConstraint("valid_until IS NULL OR valid_until >= effective_from", name="dates"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(authority_name)) > 0 AND CHAR_LENGTH(TRIM(affiliation_number)) > 0 "
            "AND CHAR_LENGTH(TRIM(change_reason)) > 0",
            name="not_blank",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_school_affiliation_lookup",
        "school_affiliation",
        ["organization_id", "school_id", "record_kind", "status"],
    )

    # 4. Shared Institutional Body (SCH-028 + future Trust)
    op.create_table(
        "institutional_body",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("scope_type", _STATUS_COL(), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column(
            "scope_key",
            mysql.BIGINT(unsigned=True),
            sa.Computed("IF(scope_type = 'TENANT', 0, school_id)", persisted=True),
            nullable=True,
        ),
        sa.Column("body_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("body_type", _STATUS_COL(), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_institutional_body"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_inst_body_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_inst_body_school",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_inst_body_creator"),
        sa.UniqueConstraint("organization_id", "id", name="uq_inst_body_org_id"),
        sa.UniqueConstraint("organization_id", "scope_key", "body_code", name="uq_inst_body_code"),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        sa.CheckConstraint(
            "body_type IN ('SMC', 'PTA', 'ACADEMIC_COMMITTEE', 'DISCIPLINARY_COMMITTEE', "
            "'FINANCE_COMMITTEE', 'GOVERNING_BODY', 'CUSTOM')",
            name="type",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(body_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0", name="not_blank"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_inst_body_lookup", "institutional_body", ["organization_id", "scope_type", "school_id", "status"])

    # 5. Institutional Person Reference
    op.create_table(
        "institutional_person",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("person_type", _STATUS_COL(), nullable=False),
        sa.Column("membership_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("full_name", sa.String(length=160), nullable=False),
        sa.Column("contact_email", sa.String(length=254), nullable=True),
        sa.Column("contact_phone", sa.String(length=32), nullable=True),
        sa.Column("notes", sa.String(length=300), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_institutional_person"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_inst_person_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_inst_person_membership",
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_inst_person_org_id"),
        sa.CheckConstraint(
            "(person_type = 'INSTITUTIONAL_MEMBER' AND membership_id IS NOT NULL) "
            "OR (person_type = 'EXTERNAL_PERSON' AND membership_id IS NULL)",
            name="person_type",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(full_name)) > 0", name="not_blank"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_inst_person_org", "institutional_person", ["organization_id", "person_type", "membership_id"])

    # 6. Institutional Appointment Register
    op.create_table(
        "institutional_appointment",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("body_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("person_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("designation", sa.String(length=100), nullable=False),
        sa.Column("is_office_bearer", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("appointed_on", sa.Date(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("tenure_label", sa.String(length=80), nullable=True),
        sa.Column("supporting_doc_ref", sa.String(length=240), nullable=True),
        sa.Column("end_reason", sa.String(length=300), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_institutional_appointment"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_inst_appt_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "body_id"],
            ["institutional_body.organization_id", "institutional_body.id"],
            name="fk_inst_appt_body",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "person_id"],
            ["institutional_person.organization_id", "institutional_person.id"],
            name="fk_inst_appt_person",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_inst_appt_creator"),
        sa.CheckConstraint("status IN ('ACTIVE', 'ENDED', 'CANCELLED')", name="status"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(designation)) > 0", name="not_blank"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_inst_appt_lookup", "institutional_appointment", ["organization_id", "body_id", "person_id", "status"])

    # 7. Seed 5 new permissions and grant ONLY to system roles (is_system_role = 1)
    bind = op.get_bind()
    for code, resource, action, description in NEW_PERMISSIONS:
        existing_id = bind.execute(text("SELECT id FROM permission WHERE code = :code"), {"code": code}).scalar()
        if existing_id is None:
            bind.execute(
                text(
                    "INSERT INTO permission (code, resource, action, description) "
                    "VALUES (:code, :res, :act, :descr)"
                ),
                {"code": code, "res": resource, "act": action, "descr": description},
            )
            perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :code"), {"code": code}).scalar()
        else:
            perm_id = existing_id

        system_roles = bind.execute(
            text(
                "SELECT id, organization_id FROM role "
                "WHERE is_system_role = 1 AND role_code = 'TENANT_SUPER_ADMIN' AND scope_type = 'TENANT'"
            )
        ).all()
        for role_id, org_id in system_roles:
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
    for tbl in (
        "institutional_appointment",
        "institutional_person",
        "institutional_body",
        "school_affiliation",
        "school_regulatory_profile",
        "institutional_identifier",
    ):
        if bind.execute(text(f"SELECT id FROM {tbl} LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade 0030 while {tbl} records exist.")

    for code, _, _, _ in NEW_PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :code"), {"code": code}).scalar()
        if perm_id is not None:
            custom_grant = bind.execute(
                text(
                    "SELECT rp.id FROM role_permission rp "
                    "JOIN role r ON r.id = rp.role_id "
                    "WHERE rp.permission_id = :perm AND r.is_system_role = 0 LIMIT 1"
                ),
                {"perm": perm_id},
            ).scalar()
            if custom_grant is not None:
                raise RuntimeError(f"Cannot downgrade 0030 while custom roles hold {code}.")
            bind.execute(text("DELETE FROM role_permission WHERE permission_id = :perm"), {"perm": perm_id})
            bind.execute(text("DELETE FROM permission WHERE id = :perm"), {"perm": perm_id})

    op.drop_table("institutional_appointment")
    op.drop_table("institutional_person")
    op.drop_table("institutional_body")
    op.drop_table("school_affiliation")
    op.drop_table("school_regulatory_profile")
    op.drop_table("institutional_identifier")
