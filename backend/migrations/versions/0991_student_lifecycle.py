"""Student lifecycle: transfers, promotion, withdrawal, certificates, readmission (STU-009 .. STU-013).

Revision ID: 0991
Revises: 0992
Create Date: 2026-12-22

ASUS (Student Foundation) line. Candidate migration; not activated on any persistent database.
Adds eight student-side tables and one value ('TRANSFER') to ``student_school_record.origin``. No
identity, numbering, register, enrollment or document table is duplicated: every row points at those
by composite key that includes the organization, so a link across trusts or schools is refused by the
database. Withdrawal, certificate version and readmission rows are immutable history.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0991"
down_revision = "0992"
branch_labels = None
depends_on = None

ID = mysql.BIGINT(unsigned=True)
INSTANT = mysql.DATETIME(fsp=6)
STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
TABLE_KWARGS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}

# Children first, so a drop never meets a live foreign key.
TABLES = (
    "student_readmission", "student_certificate_version", "student_certificate", "student_certificate_config",
    "student_withdrawal", "student_promotion_item", "student_promotion_batch", "student_transfer",
)

PERMISSIONS = (
    ("student_transfer.view", "student_transfer", "view", "View student transfer requests that involve the school"),
    ("student_transfer.request", "student_transfer", "request",
     "Request, or cancel the request for, a transfer of a student to another school of the trust"),
    ("student_transfer.decide", "student_transfer", "decide",
     "Accept or reject an incoming student transfer for the destination school"),
    ("student_transfer.complete", "student_transfer", "complete",
     "Complete an accepted transfer: close the source record and open the destination record"),
    ("student_promotion.preview", "student_promotion", "preview",
     "Preview and prepare a bulk promotion of students into the next academic year"),
    ("student_promotion.review", "student_promotion", "review",
     "Approve or reject a promotion that needs review, with a recorded reason"),
    ("student_promotion.execute", "student_promotion", "execute",
     "Execute a prepared promotion batch (creates planned enrollments)"),
    ("student_withdrawal.manage", "student_withdrawal", "manage",
     "Withdraw a student from the school with a leaving date and reason"),
    ("student_certificate.view", "student_certificate", "view",
     "View issued leaving and transfer certificates and their versions"),
    ("student_certificate.issue", "student_certificate", "issue",
     "Issue a leaving or transfer certificate for a student who has left the school"),
    ("student_certificate.correct", "student_certificate", "correct",
     "Correct, reissue or void an issued certificate with a recorded reason"),
    ("student_certificate.configure", "student_certificate", "configure",
     "Configure and approve the school's certificate formats"),
    ("student_readmission.manage", "student_readmission", "manage",
     "Readmit a student who has left the school, with a recorded decision"),
    ("student_lifecycle.view", "student_lifecycle", "view",
     "View a student's lifecycle history at the school (transfers, withdrawals, certificates, readmissions)"),
)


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


def _org() -> sa.Column:
    return sa.Column("organization_id", ID, nullable=False)


def _seed(bind) -> None:
    roles = bind.execute(text(
        "SELECT id, organization_id FROM role "
        "WHERE is_system_role = 1 AND role_code = 'TENANT_SUPER_ADMIN' AND scope_type = 'TENANT'")).all()
    for code, resource, action, description in PERMISSIONS:
        if bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar() is None:
            bind.execute(text("INSERT INTO permission (code, resource, action, description) VALUES (:c, :r, :a, :d)"),
                         {"c": code, "r": resource, "a": action, "d": description})
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        for role_id, org_id in roles:
            bind.execute(text(
                "INSERT INTO role_permission (organization_id, role_id, permission_id, grant_status, row_version) "
                "VALUES (:org, :role, :perm, 'ACTIVE', 1)"), {"org": org_id, "role": role_id, "perm": perm_id})


def _unseed(bind) -> None:
    for code, _, _, _ in PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        if perm_id is None:
            continue
        custom = bind.execute(text(
            "SELECT rp.id FROM role_permission rp JOIN role r ON r.id = rp.role_id "
            "WHERE rp.permission_id = :p AND r.is_system_role = 0 LIMIT 1"), {"p": perm_id}).scalar()
        if custom is not None:
            raise RuntimeError(f"Cannot downgrade 0991 while custom roles hold {code}.")
        bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
        bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})


def _record_fk(name: str, school_col: str, record_col: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", record_col, school_col, "student_id"],
        ["student_school_record.organization_id", "student_school_record.id",
         "student_school_record.school_id", "student_school_record.student_id"],
        name=name)


def upgrade() -> None:
    op.drop_constraint("ck_student_school_record_origin", "student_school_record", type_="check")
    op.create_check_constraint(
        op.f("ck_student_school_record_origin"), "student_school_record",
        "origin IN ('CREATED', 'READMISSION', 'TRANSFER')")

    op.create_table(
        "student_transfer", *_std(), _org(),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("source_school_id", ID, nullable=False),
        sa.Column("destination_school_id", ID, nullable=False),
        sa.Column("source_record_id", ID, nullable=False),
        sa.Column("destination_record_id", ID, nullable=True),
        sa.Column("destination_enrollment_id", ID, nullable=True),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'REQUESTED'")),
        sa.Column("reason", sa.String(240), nullable=False),
        sa.Column("effective_on", sa.Date(), nullable=False),
        sa.Column("requested_by_user_id", ID, nullable=True),
        sa.Column("decision_reason", sa.String(240), nullable=True),
        sa.Column("decided_by_user_id", ID, nullable=True),
        sa.Column("decided_at", INSTANT, nullable=True),
        sa.Column("completed_by_user_id", ID, nullable=True),
        sa.Column("completed_at", INSTANT, nullable=True),
        sa.Column("cancel_reason", sa.String(240), nullable=True),
        sa.Column("live_marker", mysql.TINYINT(),
                  sa.Computed("IF(status IN ('REQUESTED', 'ACCEPTED'), 1, NULL)", persisted=True), nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_transfer_organization"),
        sa.ForeignKeyConstraint(["organization_id", "student_id"], ["student.organization_id", "student.id"],
                                name="fk_transfer_student"),
        sa.ForeignKeyConstraint(["organization_id", "source_school_id"], ["school.organization_id", "school.id"],
                                name="fk_transfer_source"),
        sa.ForeignKeyConstraint(["organization_id", "destination_school_id"],
                                ["school.organization_id", "school.id"], name="fk_transfer_destination"),
        _record_fk("fk_transfer_source_record", "source_school_id", "source_record_id"),
        _record_fk("fk_transfer_destination_record", "destination_school_id", "destination_record_id"),
        sa.ForeignKeyConstraint(["organization_id", "destination_enrollment_id"],
                                ["student_enrollment.organization_id", "student_enrollment.id"],
                                name="fk_transfer_destination_enrollment"),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["user_account.id"], name="fk_transfer_requested_by"),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["user_account.id"], name="fk_transfer_decided_by"),
        sa.ForeignKeyConstraint(["completed_by_user_id"], ["user_account.id"], name="fk_transfer_completed_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_transfer_org_id"),
        sa.UniqueConstraint("organization_id", "student_id", "live_marker", name="uq_transfer_live"),
        sa.CheckConstraint("status IN ('REQUESTED', 'ACCEPTED', 'REJECTED', 'COMPLETED', 'CANCELLED')", name="status"),
        sa.CheckConstraint("source_school_id <> destination_school_id", name="different_schools"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        sa.CheckConstraint(
            "status IN ('REQUESTED', 'CANCELLED') OR (decided_at IS NOT NULL AND decided_by_user_id IS NOT NULL)",
            name="decided"),
        sa.CheckConstraint(
            "(status = 'COMPLETED') = (completed_at IS NOT NULL AND destination_record_id IS NOT NULL"
            " AND completed_by_user_id IS NOT NULL)", name="completed"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_transfer_source", "student_transfer", ["organization_id", "source_school_id", "status"])
    op.create_index("ix_transfer_destination", "student_transfer",
                    ["organization_id", "destination_school_id", "status"])

    op.create_table(
        "student_promotion_batch", *_std(), _org(),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("source_year_id", ID, nullable=False),
        sa.Column("target_year_id", ID, nullable=False),
        sa.Column("scope_class_id", ID, nullable=True),
        sa.Column("scope_section_id", ID, nullable=True),
        sa.Column("batch_reference", sa.String(80), nullable=True),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'DRAFT'")),
        sa.Column("total_items", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("promoted_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_by_user_id", ID, nullable=True),
        sa.Column("executed_by_user_id", ID, nullable=True),
        sa.Column("executed_at", INSTANT, nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_promo_batch_organization"),
        sa.ForeignKeyConstraint(["organization_id", "school_id"], ["school.organization_id", "school.id"],
                                name="fk_promo_batch_school"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "source_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_promo_batch_source_year"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "target_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_promo_batch_target_year"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_promo_batch_created_by"),
        sa.ForeignKeyConstraint(["executed_by_user_id"], ["user_account.id"], name="fk_promo_batch_executed_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_promo_batch_org_id"),
        sa.UniqueConstraint("organization_id", "school_id", "id", name="uq_promo_batch_scope"),
        sa.CheckConstraint("status IN ('DRAFT', 'COMPLETED', 'COMPLETED_WITH_ERRORS', 'CANCELLED')", name="status"),
        sa.CheckConstraint("source_year_id <> target_year_id", name="different_years"),
        sa.CheckConstraint(
            "(status IN ('COMPLETED', 'COMPLETED_WITH_ERRORS')) = (executed_at IS NOT NULL)", name="executed"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_promo_batch_school", "student_promotion_batch", ["organization_id", "school_id", "status"])

    op.create_table(
        "student_promotion_item", *_std(), _org(),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("batch_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("enrollment_id", ID, nullable=False),
        sa.Column("config_id", ID, nullable=False),
        sa.Column("source_class_id", ID, nullable=True),
        sa.Column("target_class_id", ID, nullable=True),
        sa.Column("target_stream_id", ID, nullable=True),
        sa.Column("target_section_id", ID, nullable=True),
        sa.Column("rule_id", ID, nullable=True),
        sa.Column("outcome", STATUS, nullable=False),
        sa.Column("reason_codes", sa.String(240), nullable=True),
        sa.Column("decision", STATUS, nullable=True),
        sa.Column("decision_rule", sa.String(60), nullable=True),
        sa.Column("decision_reason", sa.String(240), nullable=True),
        sa.Column("decided_by_user_id", ID, nullable=True),
        sa.Column("decided_at", INSTANT, nullable=True),
        sa.Column("execution_status", STATUS, nullable=False, server_default=sa.text("'PENDING'")),
        sa.Column("execution_code", sa.String(40), nullable=True),
        sa.Column("result_enrollment_id", ID, nullable=True),
        sa.Column("executed_at", INSTANT, nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_promo_item_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "batch_id"],
            ["student_promotion_batch.organization_id", "student_promotion_batch.school_id",
             "student_promotion_batch.id"], name="fk_promo_item_batch"),
        sa.ForeignKeyConstraint(
            ["organization_id", "enrollment_id", "school_id", "student_id", "config_id"],
            ["student_enrollment.organization_id", "student_enrollment.id", "student_enrollment.school_id",
             "student_enrollment.student_id", "student_enrollment.config_id"], name="fk_promo_item_enrollment"),
        sa.ForeignKeyConstraint(["organization_id", "result_enrollment_id"],
                                ["student_enrollment.organization_id", "student_enrollment.id"],
                                name="fk_promo_item_result"),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["user_account.id"], name="fk_promo_item_decided_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_promo_item_org_id"),
        sa.UniqueConstraint("organization_id", "batch_id", "enrollment_id", name="uq_promo_item_enrollment"),
        sa.CheckConstraint(
            "outcome IN ('ELIGIBLE', 'BLOCKED', 'REQUIRES_REVIEW', 'ALREADY_PLANNED', 'ALREADY_PROCESSED')",
            name="outcome"),
        sa.CheckConstraint("execution_status IN ('PENDING', 'PROMOTED', 'FAILED', 'SKIPPED')", name="execution"),
        sa.CheckConstraint("decision IS NULL OR decision IN ('APPROVED', 'REJECTED')", name="decision"),
        sa.CheckConstraint(
            "(decision IS NULL) = (decided_at IS NULL AND decided_by_user_id IS NULL AND decision_reason IS NULL)",
            name="decided"),
        sa.CheckConstraint("(execution_status = 'PROMOTED') = (result_enrollment_id IS NOT NULL)", name="result"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_promo_item_batch", "student_promotion_item", ["organization_id", "batch_id", "outcome"])
    op.create_index("ix_promo_item_student", "student_promotion_item", ["organization_id", "school_id", "student_id"])

    op.create_table(
        "student_withdrawal", *_std(), _org(),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("record_id", ID, nullable=False),
        sa.Column("leaving_on", sa.Date(), nullable=False),
        sa.Column("reason", sa.String(240), nullable=False),
        sa.Column("institutional_reference", sa.String(80), nullable=True),
        sa.Column("remarks", sa.String(240), nullable=True),
        sa.Column("ended_enrollment_id", ID, nullable=True),
        sa.Column("cancelled_planned_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("withdrawn_by_user_id", ID, nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_withdrawal_organization"),
        sa.ForeignKeyConstraint(["organization_id", "student_id"], ["student.organization_id", "student.id"],
                                name="fk_withdrawal_student"),
        _record_fk("fk_withdrawal_record", "school_id", "record_id"),
        sa.ForeignKeyConstraint(["withdrawn_by_user_id"], ["user_account.id"], name="fk_withdrawal_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_withdrawal_org_id"),
        sa.UniqueConstraint("organization_id", "id", "school_id", "student_id", name="uq_withdrawal_scope"),
        sa.UniqueConstraint("organization_id", "record_id", name="uq_withdrawal_record"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_withdrawal_school", "student_withdrawal", ["organization_id", "school_id", "leaving_on"])

    op.create_table(
        "student_certificate_config", *_std(), _org(),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("certificate_type", STATUS, nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("field_keys_json", sa.Text(), nullable=False),
        sa.Column("notice_text", sa.String(500), nullable=True),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'DRAFT'")),
        sa.Column("approval_reference", sa.String(160), nullable=True),
        sa.Column("approved_by_user_id", ID, nullable=True),
        sa.Column("approved_at", INSTANT, nullable=True),
        sa.Column("created_by_user_id", ID, nullable=True),
        sa.Column("live_marker", mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True),
                  nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_cert_config_organization"),
        sa.ForeignKeyConstraint(["organization_id", "school_id"], ["school.organization_id", "school.id"],
                                name="fk_cert_config_school"),
        sa.ForeignKeyConstraint(["approved_by_user_id"], ["user_account.id"], name="fk_cert_config_approved_by"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_cert_config_created_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_cert_config_org_id"),
        sa.UniqueConstraint("organization_id", "school_id", "certificate_type", "live_marker",
                            name="uq_cert_config_live"),
        sa.CheckConstraint("certificate_type IN ('LEAVING', 'TRANSFER')", name="type"),
        sa.CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint("JSON_VALID(field_keys_json)", name="fields_json"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(title)) > 0", name="title_not_blank"),
        sa.CheckConstraint(
            "status = 'DRAFT' OR (approved_at IS NOT NULL AND approved_by_user_id IS NOT NULL"
            " AND approval_reference IS NOT NULL)", name="approved"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_cert_config_school", "student_certificate_config",
                    ["organization_id", "school_id", "certificate_type", "status"])

    op.create_table(
        "student_certificate", *_std(), _org(),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("record_id", ID, nullable=False),
        sa.Column("certificate_type", STATUS, nullable=False),
        sa.Column("departure_kind", STATUS, nullable=False),
        sa.Column("withdrawal_id", ID, nullable=True),
        sa.Column("transfer_id", ID, nullable=True),
        sa.Column("config_id", ID, nullable=False),
        sa.Column("allocation_id", ID, nullable=False),
        sa.Column("certificate_number", sa.String(120), nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ISSUED'")),
        sa.Column("current_version_number", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("issued_on", sa.Date(), nullable=False),
        sa.Column("issued_by_user_id", ID, nullable=True),
        sa.Column("void_reason", sa.String(240), nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_certificate_organization"),
        _record_fk("fk_certificate_record", "school_id", "record_id"),
        sa.ForeignKeyConstraint(
            ["organization_id", "withdrawal_id", "school_id", "student_id"],
            ["student_withdrawal.organization_id", "student_withdrawal.id", "student_withdrawal.school_id",
             "student_withdrawal.student_id"], name="fk_certificate_withdrawal"),
        sa.ForeignKeyConstraint(["organization_id", "transfer_id"],
                                ["student_transfer.organization_id", "student_transfer.id"],
                                name="fk_certificate_transfer"),
        sa.ForeignKeyConstraint(["organization_id", "config_id"],
                                ["student_certificate_config.organization_id", "student_certificate_config.id"],
                                name="fk_certificate_config"),
        sa.ForeignKeyConstraint(["allocation_id"], ["numbering_allocation.id"], name="fk_certificate_allocation"),
        sa.ForeignKeyConstraint(["issued_by_user_id"], ["user_account.id"], name="fk_certificate_issued_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_certificate_org_id"),
        sa.UniqueConstraint("organization_id", "id", "school_id", "student_id", name="uq_certificate_scope"),
        sa.UniqueConstraint("organization_id", "record_id", "certificate_type", name="uq_certificate_record_type"),
        sa.UniqueConstraint("organization_id", "school_id", "certificate_number", name="uq_certificate_number"),
        sa.UniqueConstraint("allocation_id", name="uq_certificate_allocation"),
        sa.CheckConstraint("certificate_type IN ('LEAVING', 'TRANSFER')", name="type"),
        sa.CheckConstraint("status IN ('ISSUED', 'VOIDED')", name="status"),
        sa.CheckConstraint("departure_kind IN ('WITHDRAWAL', 'TRANSFER')", name="departure"),
        sa.CheckConstraint(
            "(departure_kind = 'WITHDRAWAL' AND withdrawal_id IS NOT NULL AND transfer_id IS NULL)"
            " OR (departure_kind = 'TRANSFER' AND transfer_id IS NOT NULL AND withdrawal_id IS NULL)",
            name="departure_link"),
        sa.CheckConstraint("(status = 'VOIDED') = (void_reason IS NOT NULL)", name="voided"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_certificate_student", "student_certificate", ["organization_id", "school_id", "student_id"])

    op.create_table(
        "student_certificate_version", *_std(), _org(),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("certificate_id", ID, nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("version_kind", STATUS, nullable=False),
        sa.Column("reason", sa.String(240), nullable=True),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("snapshot_sha256", sa.String(64), nullable=False),
        sa.Column("issued_on", sa.Date(), nullable=False),
        sa.Column("issued_by_user_id", ID, nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_certificate_version_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "certificate_id", "school_id", "student_id"],
            ["student_certificate.organization_id", "student_certificate.id", "student_certificate.school_id",
             "student_certificate.student_id"], name="fk_certificate_version_certificate"),
        sa.ForeignKeyConstraint(["issued_by_user_id"], ["user_account.id"], name="fk_certificate_version_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_certificate_version_org_id"),
        sa.UniqueConstraint("organization_id", "certificate_id", "version_number", name="uq_certificate_version_number"),
        sa.CheckConstraint("version_kind IN ('ISSUE', 'CORRECTION', 'REISSUE')", name="kind"),
        sa.CheckConstraint("JSON_VALID(snapshot_json)", name="snapshot_json"),
        sa.CheckConstraint("CHAR_LENGTH(snapshot_sha256) = 64", name="hash"),
        sa.CheckConstraint(
            "(version_kind = 'ISSUE') = (version_number = 1)"
            " AND (version_kind = 'ISSUE' OR (reason IS NOT NULL AND CHAR_LENGTH(TRIM(reason)) > 0))",
            name="kind_reason"),
        **TABLE_KWARGS,
    )

    op.create_table(
        "student_readmission", *_std(), _org(),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("previous_record_id", ID, nullable=False),
        sa.Column("new_record_id", ID, nullable=False),
        sa.Column("new_enrollment_id", ID, nullable=True),
        sa.Column("reason", sa.String(240), nullable=False),
        sa.Column("admission_number_decision", STATUS, nullable=False),
        sa.Column("previous_admission_number", sa.String(120), nullable=True),
        sa.Column("previous_gr_number", sa.String(120), nullable=True),
        sa.Column("gr_state", sa.String(32), nullable=False),
        sa.Column("decided_by_user_id", ID, nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_readmission_organization"),
        sa.ForeignKeyConstraint(["organization_id", "student_id"], ["student.organization_id", "student.id"],
                                name="fk_readmission_student"),
        _record_fk("fk_readmission_previous", "school_id", "previous_record_id"),
        _record_fk("fk_readmission_new", "school_id", "new_record_id"),
        sa.ForeignKeyConstraint(["organization_id", "new_enrollment_id"],
                                ["student_enrollment.organization_id", "student_enrollment.id"],
                                name="fk_readmission_enrollment"),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["user_account.id"], name="fk_readmission_decided_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_readmission_org_id"),
        sa.UniqueConstraint("organization_id", "new_record_id", name="uq_readmission_new_record"),
        sa.UniqueConstraint("organization_id", "previous_record_id", name="uq_readmission_previous_record"),
        sa.CheckConstraint("previous_record_id <> new_record_id", name="different_records"),
        sa.CheckConstraint("admission_number_decision IN ('ALLOCATE_NEW', 'DEFER')", name="admission_decision"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_readmission_student", "student_readmission", ["organization_id", "school_id", "student_id"])

    _seed(op.get_bind())


def downgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(text(f"SELECT id FROM `{table}` LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade 0991 while {table} records exist.")
    if bind.execute(text("SELECT id FROM student_school_record WHERE origin = 'TRANSFER' LIMIT 1")).scalar() is not None:
        raise RuntimeError("Cannot downgrade 0991 while school records created by a transfer exist.")
    _unseed(bind)
    for table in TABLES:
        op.drop_table(table)
    op.drop_constraint(op.f("ck_student_school_record_origin"), "student_school_record", type_="check")
    # Restore the name 0999 gave it, so the schema returns to exactly its 0992 form.
    op.create_check_constraint(
        op.f("ck_student_school_record_ck_student_school_record_origin"), "student_school_record",
        "origin IN ('CREATED', 'READMISSION')")
