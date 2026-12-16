"""Private institutional documents, School branding, and reference-number sequences.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-15
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

_STATUS_COL = lambda: mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin")

NEW_PERMISSIONS = (
    ("document.view", "document", "view", "View institutional document metadata and compliance register"),
    ("document.manage", "document", "manage", "Upload, version, link and retire institutional documents"),
    ("document.download", "document", "download", "Download institutional document file bytes"),
    ("document.verify", "document", "verify", "Record verification status on compliance documents"),
    ("branding.view", "branding", "view", "View institutional branding profiles"),
    ("branding.manage", "branding", "manage", "Manage and activate institutional branding profiles"),
    ("numbering.view", "numbering", "view", "View reference-number schemes and non-consuming previews"),
    ("numbering.manage", "numbering", "manage", "Configure and activate reference-number schemes"),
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
    # 1. Harden 0030 governance tables for School-scoped persons and composite-FK document linking
    op.create_unique_constraint("uq_school_affiliation_org_id", "school_affiliation", ["organization_id", "id"])
    op.create_unique_constraint("uq_inst_appt_org_id", "institutional_appointment", ["organization_id", "id"])

    op.add_column(
        "institutional_person",
        sa.Column("scope_type", _STATUS_COL(), server_default=sa.text("'TENANT'"), nullable=False),
    )
    op.add_column(
        "institutional_person",
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_inst_person_school",
        "institutional_person",
        "school",
        ["organization_id", "school_id"],
        ["organization_id", "id"],
    )
    op.create_check_constraint(
        "scope",
        "institutional_person",
        "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
    )
    op.drop_index("ix_inst_person_org", table_name="institutional_person")
    op.create_index(
        "ix_inst_person_org",
        "institutional_person",
        ["organization_id", "scope_type", "school_id", "person_type", "membership_id"],
    )

    # Backfill unambiguous single-school ownership from existing 0030 appointments.
    # Multi-school or unappointed people remain TENANT-scoped (school_id = NULL).
    bind = op.get_bind()
    bind.execute(
        text(
            "UPDATE institutional_person ip "
            "JOIN ("
            "  SELECT ia.organization_id, ia.person_id, "
            "         MIN(ib.school_id) AS only_school_id, "
            "         COUNT(DISTINCT ib.school_id) AS school_cnt "
            "  FROM institutional_appointment ia "
            "  JOIN institutional_body ib "
            "    ON ib.organization_id = ia.organization_id AND ib.id = ia.body_id "
            "  GROUP BY ia.organization_id, ia.person_id "
            "  HAVING school_cnt = 1 "
            "     AND SUM(CASE WHEN ib.school_id IS NULL THEN 1 ELSE 0 END) = 0"
            ") single_sch "
            "  ON single_sch.organization_id = ip.organization_id "
            " AND single_sch.person_id = ip.id "
            "SET ip.scope_type = 'SCHOOL', ip.school_id = single_sch.only_school_id"
        )
    )

    # 2. Institutional Document & Compliance Register (OPS-006 / SCH-029)
    op.create_table(
        "institutional_document",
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
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("issuing_authority", sa.String(length=160), nullable=True),
        sa.Column("reference_number", sa.String(length=100), nullable=True),
        sa.Column("issue_date", sa.Date(), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("renewal_due_on", sa.Date(), nullable=True),
        sa.Column("renewal_reminder_days", mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column("responsible_membership_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("retention_classification", sa.String(length=40), nullable=False),
        sa.Column("current_version_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("current_version_number", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("verification_status", _STATUS_COL(), nullable=False),
        sa.Column("verified_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("verified_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("verification_notes", sa.String(length=500), nullable=True),
        sa.Column("conditions_text", sa.String(length=1000), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_institutional_document"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_inst_doc_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_inst_doc_school",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "responsible_membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_inst_doc_resp_member",
        ),
        sa.ForeignKeyConstraint(["verified_by_user_id"], ["user_account.id"], name="fk_inst_doc_verifier"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_inst_doc_creator"),
        sa.UniqueConstraint("organization_id", "id", name="uq_inst_doc_org_id"),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        sa.CheckConstraint(
            "category IN ('AFFILIATION_EVIDENCE', 'RECOGNITION_CERTIFICATE', 'BUILDING_SAFETY', "
            "'FIRE_SAFETY', 'SANITATION', 'DRINKING_WATER', 'APPOINTMENT_LETTER', 'BRAND_LOGO', "
            "'COMPLIANCE_OTHER', 'CUSTOM')",
            name="category",
        ),
        sa.CheckConstraint(
            "verification_status IN ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="ver_status",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'ARCHIVED', 'RETIRED')", name="status"),
        sa.CheckConstraint("expiry_date IS NULL OR effective_from IS NULL OR expiry_date >= effective_from", name="dates"),
        sa.CheckConstraint("current_version_number >= 1", name="ver_positive"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(title)) > 0", name="not_blank"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_inst_doc_lookup",
        "institutional_document",
        ["organization_id", "scope_type", "school_id", "category", "status"],
    )

    # 3. Institutional Document Versions
    op.create_table(
        "institutional_document_version",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("document_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("version_number", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("display_filename", sa.String(length=160), nullable=False),
        sa.Column("storage_key", sa.String(length=128), nullable=False),
        sa.Column("media_type", sa.String(length=100), nullable=False),
        sa.Column("file_size_bytes", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("sha256_hex", sa.String(length=64), nullable=False),
        sa.Column("scan_status", _STATUS_COL(), nullable=False),
        sa.Column("verification_status", _STATUS_COL(), nullable=False),
        sa.Column("verified_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("verified_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("change_reason", sa.String(length=500), nullable=False),
        sa.Column("uploaded_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_institutional_document_version"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_inst_doc_ver_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["institutional_document.organization_id", "institutional_document.id"],
            name="fk_inst_doc_ver_doc",
        ),
        sa.ForeignKeyConstraint(["verified_by_user_id"], ["user_account.id"], name="fk_inst_doc_ver_verifier"),
        sa.ForeignKeyConstraint(["uploaded_by_user_id"], ["user_account.id"], name="fk_inst_doc_ver_uploader"),
        sa.UniqueConstraint("organization_id", "id", name="uq_inst_doc_ver_org_id"),
        sa.UniqueConstraint("organization_id", "document_id", "id", name="uq_inst_doc_ver_org_doc_id"),
        sa.UniqueConstraint("organization_id", "document_id", "version_number", name="uq_inst_doc_ver_num"),
        sa.UniqueConstraint("storage_key", name="uq_inst_doc_ver_storage_key"),
        sa.CheckConstraint("version_number >= 1", name="ver_positive"),
        sa.CheckConstraint("file_size_bytes >= 1", name="size_positive"),
        sa.CheckConstraint("scan_status IN ('UNSCANNED', 'CLEAN', 'REJECTED')", name="scan_status"),
        sa.CheckConstraint(
            "verification_status IN ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')",
            name="ver_status",
        ),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(change_reason)) > 0", name="not_blank"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_foreign_key(
        "fk_inst_doc_curr_ver",
        "institutional_document",
        "institutional_document_version",
        ["organization_id", "id", "current_version_id"],
        ["organization_id", "document_id", "id"],
    )

    # 4. Institutional Document Links (SCH-022 & SCH-028 evidence)
    op.create_table(
        "institutional_document_link",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("document_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("document_version_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("resource_kind", sa.String(length=32), nullable=False),
        sa.Column("affiliation_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("appointment_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("link_role", _STATUS_COL(), nullable=False),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_institutional_document_link"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_inst_doc_link_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_inst_doc_link_school",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["institutional_document.organization_id", "institutional_document.id"],
            name="fk_inst_doc_link_doc",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "document_id", "document_version_id"],
            [
                "institutional_document_version.organization_id",
                "institutional_document_version.document_id",
                "institutional_document_version.id",
            ],
            name="fk_inst_doc_link_ver",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "affiliation_id"],
            ["school_affiliation.organization_id", "school_affiliation.id"],
            name="fk_inst_doc_link_affil",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "appointment_id"],
            ["institutional_appointment.organization_id", "institutional_appointment.id"],
            name="fk_inst_doc_link_appt",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_inst_doc_link_creator"),
        sa.CheckConstraint("resource_kind IN ('SCHOOL_AFFILIATION', 'INSTITUTIONAL_APPOINTMENT')", name="resource_kind"),
        sa.CheckConstraint(
            "(resource_kind = 'SCHOOL_AFFILIATION' AND affiliation_id IS NOT NULL AND appointment_id IS NULL) "
            "OR (resource_kind = 'INSTITUTIONAL_APPOINTMENT' AND appointment_id IS NOT NULL AND affiliation_id IS NULL)",
            name="target",
        ),
        sa.CheckConstraint(
            "link_role IN ('EVIDENCE', 'CERTIFICATE', 'RENEWAL_PROOF', 'APPOINTMENT_LETTER', 'AUTHORIZATION', 'OTHER')",
            name="link_role",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index("ix_inst_doc_link_affil", "institutional_document_link", ["organization_id", "affiliation_id"])
    op.create_index("ix_inst_doc_link_appt", "institutional_document_link", ["organization_id", "appointment_id"])

    # 5. Institutional Branding Profiles (SCH-030)
    op.create_table(
        "institutional_branding_profile",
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
        sa.Column("version_number", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("profile_name", sa.String(length=160), nullable=False),
        sa.Column("official_title_override", sa.String(length=200), nullable=True),
        sa.Column("primary_color_hex", sa.String(length=7), nullable=True),
        sa.Column("secondary_color_hex", sa.String(length=7), nullable=True),
        sa.Column("logo_document_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("logo_version_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("letterhead_json", sa.JSON(), nullable=True),
        sa.Column("header_text", sa.String(length=500), nullable=True),
        sa.Column("footer_text", sa.String(length=500), nullable=True),
        sa.Column("contact_override_json", sa.JSON(), nullable=True),
        sa.Column("signatories_json", sa.JSON(), nullable=True),
        sa.Column("allow_school_override", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        # What a replacement succeeded, so withdrawing it before it applies leaves no gap.
        sa.Column("replaces_profile_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("replaced_effective_to", sa.Date(), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("change_reason", sa.String(length=500), nullable=False),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_institutional_branding_profile"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_branding_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_branding_school",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "logo_document_id"],
            ["institutional_document.organization_id", "institutional_document.id"],
            name="fk_branding_logo_doc",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "logo_document_id", "logo_version_id"],
            [
                "institutional_document_version.organization_id",
                "institutional_document_version.document_id",
                "institutional_document_version.id",
            ],
            name="fk_branding_logo_ver",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_branding_creator"),
        sa.UniqueConstraint("organization_id", "scope_key", "version_number", name="uq_branding_scope_ver"),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        sa.CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint("version_number >= 1", name="ver_positive"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(profile_name)) > 0 AND CHAR_LENGTH(TRIM(change_reason)) > 0", name="not_blank"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_branding_lookup",
        "institutional_branding_profile",
        ["organization_id", "scope_type", "school_id", "status", "effective_from"],
    )

    # 6. Numbering Schemes, Counters & Allocations (SCH-031)
    op.create_table(
        "numbering_scheme",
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
        sa.Column("scheme_code", sa.String(length=40), nullable=False),
        sa.Column("reference_type", _STATUS_COL(), nullable=False),
        sa.Column("version_number", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("prefix", sa.String(length=32), nullable=False),
        sa.Column("suffix", sa.String(length=32), nullable=False),
        sa.Column("padding_width", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("start_number", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("format_pattern", sa.String(length=120), nullable=False),
        sa.Column("reset_policy", _STATUS_COL(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_numbering_scheme"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_numbering_scheme_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_numbering_scheme_school",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_numbering_scheme_creator"),
        sa.UniqueConstraint("organization_id", "id", name="uq_numbering_scheme_org_id"),
        sa.UniqueConstraint("organization_id", "scope_key", "scheme_code", "version_number", name="uq_numbering_scheme_ver"),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        sa.CheckConstraint(
            "reference_type IN ('ADMISSION_NO', 'GR_NO', 'STUDENT_ID', 'FEE_RECEIPT', 'CERTIFICATE', 'CUSTOM')",
            name="ref_type",
        ),
        sa.CheckConstraint("reset_policy IN ('NEVER', 'ACADEMIC_YEAR', 'CALENDAR_YEAR')", name="reset_policy"),
        sa.CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint("version_number >= 1", name="ver_positive"),
        sa.CheckConstraint("padding_width >= 1 AND padding_width <= 12", name="pad_range"),
        sa.CheckConstraint("start_number >= 1", name="start_positive"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(scheme_code)) > 0 AND CHAR_LENGTH(TRIM(format_pattern)) > 0", name="not_blank"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_numbering_scheme_lookup",
        "numbering_scheme",
        ["organization_id", "scope_type", "school_id", "reference_type", "status"],
    )

    op.create_table(
        "numbering_counter",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("scope_key", mysql.BIGINT(unsigned=True), nullable=False),
        # F-06 / NR-08 (RESIDUAL-REMEDIATION-002): the counter's logical identity is the
        # reference purpose (organization, school, reference_type, reset period), never a
        # scheme code, so new scheme codes or versions cannot restart a sequence.
        sa.Column("reference_type", _STATUS_COL(), nullable=False),
        sa.Column("scheme_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("reset_scope_key", sa.String(length=32), nullable=False),
        sa.Column("next_number", mysql.BIGINT(unsigned=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_numbering_counter"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_numbering_counter_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "scheme_id"],
            ["numbering_scheme.organization_id", "numbering_scheme.id"],
            name="fk_numbering_counter_scheme",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "scope_key",
            "reference_type",
            "reset_scope_key",
            name="uq_numbering_counter_logical",
        ),
        sa.CheckConstraint("next_number >= 1", name="next_positive"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(reset_scope_key)) > 0", name="not_blank"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    op.create_table(
        "numbering_allocation",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("scheme_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("reference_type", _STATUS_COL(), nullable=False),
        sa.Column("scheme_version_number", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("reset_scope_key", sa.String(length=32), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("academic_year_code", sa.String(length=40), nullable=True),
        sa.Column("sequence_number", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("allocated_value", sa.String(length=120), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("resource_kind", sa.String(length=40), nullable=False),
        sa.Column("resource_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("allocated_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_numbering_allocation"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_numbering_alloc_org"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_numbering_alloc_school",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "scheme_id"],
            ["numbering_scheme.organization_id", "numbering_scheme.id"],
            name="fk_numbering_alloc_scheme",
        ),
        sa.ForeignKeyConstraint(["allocated_by_user_id"], ["user_account.id"], name="fk_numbering_alloc_actor"),
        sa.UniqueConstraint(
            "organization_id",
            "school_id",
            "reference_type",
            "allocated_value",
            name="uq_numbering_alloc_scope_val",
        ),
        sa.UniqueConstraint(
            "organization_id", "school_id", "reference_type", "idempotency_key", name="uq_numbering_alloc_idem"
        ),
        sa.CheckConstraint("status IN ('ALLOCATED', 'VOIDED')", name="status"),
        sa.CheckConstraint("sequence_number >= 1", name="seq_positive"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(allocated_value)) > 0 AND CHAR_LENGTH(TRIM(idempotency_key)) > 0", name="not_blank"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_numbering_alloc_lookup",
        "numbering_allocation",
        ["organization_id", "school_id", "resource_kind", "resource_id"],
    )

    # 7. Seed 8 new permissions and grant ONLY to system roles (is_system_role = 1)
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
        "numbering_allocation",
        "numbering_counter",
        "numbering_scheme",
        "institutional_branding_profile",
        "institutional_document_link",
        "institutional_document_version",
        "institutional_document",
    ):
        if bind.execute(text(f"SELECT id FROM {tbl} LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade 0031 while {tbl} records exist.")

    if bind.execute(text("SELECT id FROM institutional_person WHERE school_id IS NOT NULL LIMIT 1")).scalar() is not None:
        raise RuntimeError("Cannot downgrade 0031 while School-scoped institutional_person records exist.")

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
                raise RuntimeError(f"Cannot downgrade 0031 while custom roles hold {code}.")
            bind.execute(text("DELETE FROM role_permission WHERE permission_id = :perm"), {"perm": perm_id})
            bind.execute(text("DELETE FROM permission WHERE id = :perm"), {"perm": perm_id})

    op.drop_table("numbering_allocation")
    op.drop_table("numbering_counter")
    op.drop_table("numbering_scheme")
    op.drop_table("institutional_branding_profile")
    op.drop_table("institutional_document_link")
    op.drop_constraint("fk_inst_doc_curr_ver", "institutional_document", type_="foreignkey")
    op.drop_table("institutional_document_version")
    op.drop_table("institutional_document")

    op.drop_constraint("fk_inst_person_school", "institutional_person", type_="foreignkey")
    op.drop_constraint("scope", "institutional_person", type_="check")
    op.drop_index("ix_inst_person_org", table_name="institutional_person")
    op.drop_column("institutional_person", "school_id")
    op.drop_column("institutional_person", "scope_type")
    op.create_index("ix_inst_person_org", "institutional_person", ["organization_id", "person_type", "membership_id"])

    op.drop_constraint("uq_inst_appt_org_id", "institutional_appointment", type_="unique")
    op.drop_constraint("uq_school_affiliation_org_id", "school_affiliation", type_="unique")
