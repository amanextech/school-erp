"""Student lifecycle tables (STU-009 .. STU-013): transfers within a trust, promotion batches,
withdrawals, leaving / transfer certificates and readmissions.

Nothing here duplicates identity, numbering, enrollment or register data. Every row names its
organization and points at schools, school records and enrollments through composite keys that
include it, so the database refuses a link across organizations (cross-trust) or a record that
belongs to another school or student. History rows (withdrawal, certificate version, readmission)
are immutable; mutable workflow rows (transfer, promotion batch and item, certificate header and
configuration) keep their history in the immutable rows and the audit trail.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Computed,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Created, Tracked

TRANSFER_STATUSES = frozenset({"REQUESTED", "ACCEPTED", "REJECTED", "COMPLETED", "CANCELLED"})
LIVE_TRANSFER = ("REQUESTED", "ACCEPTED")
BATCH_STATUSES = frozenset({"DRAFT", "COMPLETED", "COMPLETED_WITH_ERRORS", "CANCELLED"})
PROMOTION_OUTCOMES = frozenset({"ELIGIBLE", "BLOCKED", "REQUIRES_REVIEW", "ALREADY_PLANNED", "ALREADY_PROCESSED"})
EXECUTION_STATUSES = frozenset({"PENDING", "PROMOTED", "FAILED", "SKIPPED"})
CERTIFICATE_TYPES = frozenset({"LEAVING", "TRANSFER"})
VERSION_KINDS = frozenset({"ISSUE", "CORRECTION", "REISSUE"})


class StudentTransfer(Tracked, Base):
    """One request to move a student from one school of the trust to another (STU-009)."""

    __tablename__ = "student_transfer"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "student_id"], ["student.organization_id", "student.id"], name="fk_transfer_student"
        ),
        ForeignKeyConstraint(
            ["organization_id", "source_school_id"], ["school.organization_id", "school.id"], name="fk_transfer_source"
        ),
        ForeignKeyConstraint(
            ["organization_id", "destination_school_id"],
            ["school.organization_id", "school.id"],
            name="fk_transfer_destination",
        ),
        ForeignKeyConstraint(
            ["organization_id", "source_record_id", "source_school_id", "student_id"],
            [
                "student_school_record.organization_id",
                "student_school_record.id",
                "student_school_record.school_id",
                "student_school_record.student_id",
            ],
            name="fk_transfer_source_record",
        ),
        ForeignKeyConstraint(
            ["organization_id", "destination_record_id", "destination_school_id", "student_id"],
            [
                "student_school_record.organization_id",
                "student_school_record.id",
                "student_school_record.school_id",
                "student_school_record.student_id",
            ],
            name="fk_transfer_destination_record",
        ),
        ForeignKeyConstraint(
            ["organization_id", "destination_enrollment_id"],
            ["student_enrollment.organization_id", "student_enrollment.id"],
            name="fk_transfer_destination_enrollment",
        ),
        ForeignKeyConstraint(["requested_by_user_id"], ["user_account.id"], name="fk_transfer_requested_by"),
        ForeignKeyConstraint(["decided_by_user_id"], ["user_account.id"], name="fk_transfer_decided_by"),
        ForeignKeyConstraint(["completed_by_user_id"], ["user_account.id"], name="fk_transfer_completed_by"),
        UniqueConstraint("organization_id", "id", name="uq_transfer_org_id"),
        # One open transfer per student (REQUESTED or ACCEPTED); a finished one stays as history.
        UniqueConstraint("organization_id", "student_id", "live_marker", name="uq_transfer_live"),
        CheckConstraint("status IN ('REQUESTED', 'ACCEPTED', 'REJECTED', 'COMPLETED', 'CANCELLED')", name="status"),
        CheckConstraint("source_school_id <> destination_school_id", name="different_schools"),
        CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        CheckConstraint(
            "status IN ('REQUESTED', 'CANCELLED') OR (decided_at IS NOT NULL AND decided_by_user_id IS NOT NULL)",
            name="decided",
        ),
        CheckConstraint(
            "(status = 'COMPLETED') = (completed_at IS NOT NULL AND destination_record_id IS NOT NULL"
            " AND completed_by_user_id IS NOT NULL)",
            name="completed",
        ),
        Index("ix_transfer_source", "organization_id", "source_school_id", "status"),
        Index("ix_transfer_destination", "organization_id", "destination_school_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    student_id: Mapped[int] = mapped_column(ID)
    source_school_id: Mapped[int] = mapped_column(ID)
    destination_school_id: Mapped[int] = mapped_column(ID)
    source_record_id: Mapped[int] = mapped_column(ID)
    destination_record_id: Mapped[int | None] = mapped_column(ID)
    destination_enrollment_id: Mapped[int | None] = mapped_column(ID)
    status: Mapped[str] = mapped_column(STATUS, default="REQUESTED")
    reason: Mapped[str] = mapped_column(String(240))
    effective_on: Mapped[date] = mapped_column(Date)
    requested_by_user_id: Mapped[int | None] = mapped_column(ID)
    decision_reason: Mapped[str | None] = mapped_column(String(240))
    decided_by_user_id: Mapped[int | None] = mapped_column(ID)
    decided_at: Mapped[datetime | None] = mapped_column(INSTANT)
    completed_by_user_id: Mapped[int | None] = mapped_column(ID)
    completed_at: Mapped[datetime | None] = mapped_column(INSTANT)
    cancel_reason: Mapped[str | None] = mapped_column(String(240))
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status IN ('REQUESTED', 'ACCEPTED'), 1, NULL)", persisted=True)
    )


class StudentPromotionBatch(Tracked, Base):
    """A reviewed set of promotions from one academic year to the next (STU-010)."""

    __tablename__ = "student_promotion_batch"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_promo_batch_school"
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "source_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_promo_batch_source_year",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "target_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_promo_batch_target_year",
        ),
        ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_promo_batch_created_by"),
        ForeignKeyConstraint(["executed_by_user_id"], ["user_account.id"], name="fk_promo_batch_executed_by"),
        UniqueConstraint("organization_id", "id", name="uq_promo_batch_org_id"),
        UniqueConstraint("organization_id", "school_id", "id", name="uq_promo_batch_scope"),
        CheckConstraint("status IN ('DRAFT', 'COMPLETED', 'COMPLETED_WITH_ERRORS', 'CANCELLED')", name="status"),
        CheckConstraint("source_year_id <> target_year_id", name="different_years"),
        CheckConstraint(
            "(status IN ('COMPLETED', 'COMPLETED_WITH_ERRORS')) = (executed_at IS NOT NULL)", name="executed"
        ),
        Index("ix_promo_batch_school", "organization_id", "school_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    source_year_id: Mapped[int] = mapped_column(ID)
    target_year_id: Mapped[int] = mapped_column(ID)
    scope_class_id: Mapped[int | None] = mapped_column(ID)
    scope_section_id: Mapped[int | None] = mapped_column(ID)
    batch_reference: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(STATUS, default="DRAFT")
    total_items: Mapped[int] = mapped_column(Integer, default=0)
    promoted_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    created_by_user_id: Mapped[int | None] = mapped_column(ID)
    executed_by_user_id: Mapped[int | None] = mapped_column(ID)
    executed_at: Mapped[datetime | None] = mapped_column(INSTANT)


class StudentPromotionItem(Tracked, Base):
    """One source enrollment in a batch: the previewed outcome, any reviewed exception and the result."""

    __tablename__ = "student_promotion_item"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "batch_id"],
            ["student_promotion_batch.organization_id", "student_promotion_batch.school_id", "student_promotion_batch.id"],
            name="fk_promo_item_batch",
        ),
        ForeignKeyConstraint(
            ["organization_id", "enrollment_id", "school_id", "student_id", "config_id"],
            [
                "student_enrollment.organization_id",
                "student_enrollment.id",
                "student_enrollment.school_id",
                "student_enrollment.student_id",
                "student_enrollment.config_id",
            ],
            name="fk_promo_item_enrollment",
        ),
        ForeignKeyConstraint(
            ["organization_id", "result_enrollment_id"],
            ["student_enrollment.organization_id", "student_enrollment.id"],
            name="fk_promo_item_result",
        ),
        ForeignKeyConstraint(["decided_by_user_id"], ["user_account.id"], name="fk_promo_item_decided_by"),
        UniqueConstraint("organization_id", "id", name="uq_promo_item_org_id"),
        UniqueConstraint("organization_id", "batch_id", "enrollment_id", name="uq_promo_item_enrollment"),
        CheckConstraint(
            "outcome IN ('ELIGIBLE', 'BLOCKED', 'REQUIRES_REVIEW', 'ALREADY_PLANNED', 'ALREADY_PROCESSED')",
            name="outcome",
        ),
        CheckConstraint("execution_status IN ('PENDING', 'PROMOTED', 'FAILED', 'SKIPPED')", name="execution"),
        CheckConstraint("decision IS NULL OR decision IN ('APPROVED', 'REJECTED')", name="decision"),
        CheckConstraint(
            "(decision IS NULL) = (decided_at IS NULL AND decided_by_user_id IS NULL AND decision_reason IS NULL)",
            name="decided",
        ),
        CheckConstraint("(execution_status = 'PROMOTED') = (result_enrollment_id IS NOT NULL)", name="result"),
        Index("ix_promo_item_batch", "organization_id", "batch_id", "outcome"),
        Index("ix_promo_item_student", "organization_id", "school_id", "student_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    batch_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    enrollment_id: Mapped[int] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    source_class_id: Mapped[int | None] = mapped_column(ID)
    target_class_id: Mapped[int | None] = mapped_column(ID)
    target_stream_id: Mapped[int | None] = mapped_column(ID)
    target_section_id: Mapped[int | None] = mapped_column(ID)
    rule_id: Mapped[int | None] = mapped_column(ID)
    outcome: Mapped[str] = mapped_column(STATUS)
    reason_codes: Mapped[str | None] = mapped_column(String(240))
    decision: Mapped[str | None] = mapped_column(STATUS)
    decision_rule: Mapped[str | None] = mapped_column(String(60))
    decision_reason: Mapped[str | None] = mapped_column(String(240))
    decided_by_user_id: Mapped[int | None] = mapped_column(ID)
    decided_at: Mapped[datetime | None] = mapped_column(INSTANT)
    execution_status: Mapped[str] = mapped_column(STATUS, default="PENDING")
    execution_code: Mapped[str | None] = mapped_column(String(40))
    result_enrollment_id: Mapped[int | None] = mapped_column(ID)
    executed_at: Mapped[datetime | None] = mapped_column(INSTANT)


class StudentWithdrawal(Created, Base):
    """The recorded departure of a student from a school (STU-011). Never edited or deleted."""

    __tablename__ = "student_withdrawal"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "student_id"], ["student.organization_id", "student.id"], name="fk_withdrawal_student"
        ),
        ForeignKeyConstraint(
            ["organization_id", "record_id", "school_id", "student_id"],
            [
                "student_school_record.organization_id",
                "student_school_record.id",
                "student_school_record.school_id",
                "student_school_record.student_id",
            ],
            name="fk_withdrawal_record",
        ),
        ForeignKeyConstraint(["withdrawn_by_user_id"], ["user_account.id"], name="fk_withdrawal_by"),
        UniqueConstraint("organization_id", "id", name="uq_withdrawal_org_id"),
        UniqueConstraint("organization_id", "id", "school_id", "student_id", name="uq_withdrawal_scope"),
        UniqueConstraint("organization_id", "record_id", name="uq_withdrawal_record"),
        CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        Index("ix_withdrawal_school", "organization_id", "school_id", "leaving_on"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    record_id: Mapped[int] = mapped_column(ID)
    leaving_on: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String(240))
    institutional_reference: Mapped[str | None] = mapped_column(String(80))
    remarks: Mapped[str | None] = mapped_column(String(240))
    ended_enrollment_id: Mapped[int | None] = mapped_column(ID)
    cancelled_planned_count: Mapped[int] = mapped_column(Integer, default=0)
    withdrawn_by_user_id: Mapped[int | None] = mapped_column(ID)


class StudentCertificateConfig(Tracked, Base):
    """A school's own configuration of one certificate type. A format is used only once the school records
    the approval reference for it; this code asserts no statutory format."""

    __tablename__ = "student_certificate_config"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_cert_config_school"
        ),
        ForeignKeyConstraint(["approved_by_user_id"], ["user_account.id"], name="fk_cert_config_approved_by"),
        ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_cert_config_created_by"),
        UniqueConstraint("organization_id", "id", name="uq_cert_config_org_id"),
        UniqueConstraint(
            "organization_id", "school_id", "certificate_type", "live_marker", name="uq_cert_config_live"
        ),
        CheckConstraint("certificate_type IN ('LEAVING', 'TRANSFER')", name="type"),
        CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint("JSON_VALID(field_keys_json)", name="fields_json"),
        CheckConstraint("CHAR_LENGTH(TRIM(title)) > 0", name="title_not_blank"),
        CheckConstraint(
            "status = 'DRAFT' OR (approved_at IS NOT NULL AND approved_by_user_id IS NOT NULL"
            " AND approval_reference IS NOT NULL)",
            name="approved",
        ),
        Index("ix_cert_config_school", "organization_id", "school_id", "certificate_type", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    certificate_type: Mapped[str] = mapped_column(STATUS)
    title: Mapped[str] = mapped_column(String(160))
    field_keys_json: Mapped[str] = mapped_column(Text)
    notice_text: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(STATUS, default="DRAFT")
    approval_reference: Mapped[str | None] = mapped_column(String(160))
    approved_by_user_id: Mapped[int | None] = mapped_column(ID)
    approved_at: Mapped[datetime | None] = mapped_column(INSTANT)
    created_by_user_id: Mapped[int | None] = mapped_column(ID)
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True)
    )


class StudentCertificate(Tracked, Base):
    """One issued certificate: a fixed number whose content is the latest immutable version."""

    __tablename__ = "student_certificate"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "record_id", "school_id", "student_id"],
            [
                "student_school_record.organization_id",
                "student_school_record.id",
                "student_school_record.school_id",
                "student_school_record.student_id",
            ],
            name="fk_certificate_record",
        ),
        ForeignKeyConstraint(
            ["organization_id", "withdrawal_id", "school_id", "student_id"],
            [
                "student_withdrawal.organization_id",
                "student_withdrawal.id",
                "student_withdrawal.school_id",
                "student_withdrawal.student_id",
            ],
            name="fk_certificate_withdrawal",
        ),
        ForeignKeyConstraint(
            ["organization_id", "transfer_id"],
            ["student_transfer.organization_id", "student_transfer.id"],
            name="fk_certificate_transfer",
        ),
        ForeignKeyConstraint(
            ["organization_id", "config_id"],
            ["student_certificate_config.organization_id", "student_certificate_config.id"],
            name="fk_certificate_config",
        ),
        ForeignKeyConstraint(["allocation_id"], ["numbering_allocation.id"], name="fk_certificate_allocation"),
        ForeignKeyConstraint(["issued_by_user_id"], ["user_account.id"], name="fk_certificate_issued_by"),
        UniqueConstraint("organization_id", "id", name="uq_certificate_org_id"),
        UniqueConstraint("organization_id", "id", "school_id", "student_id", name="uq_certificate_scope"),
        UniqueConstraint("organization_id", "record_id", "certificate_type", name="uq_certificate_record_type"),
        UniqueConstraint("organization_id", "school_id", "certificate_number", name="uq_certificate_number"),
        UniqueConstraint("allocation_id", name="uq_certificate_allocation"),
        CheckConstraint("certificate_type IN ('LEAVING', 'TRANSFER')", name="type"),
        CheckConstraint("status IN ('ISSUED', 'VOIDED')", name="status"),
        CheckConstraint("departure_kind IN ('WITHDRAWAL', 'TRANSFER')", name="departure"),
        CheckConstraint(
            "(departure_kind = 'WITHDRAWAL' AND withdrawal_id IS NOT NULL AND transfer_id IS NULL)"
            " OR (departure_kind = 'TRANSFER' AND transfer_id IS NOT NULL AND withdrawal_id IS NULL)",
            name="departure_link",
        ),
        CheckConstraint("(status = 'VOIDED') = (void_reason IS NOT NULL)", name="voided"),
        Index("ix_certificate_student", "organization_id", "school_id", "student_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    record_id: Mapped[int] = mapped_column(ID)
    certificate_type: Mapped[str] = mapped_column(STATUS)
    departure_kind: Mapped[str] = mapped_column(STATUS)
    withdrawal_id: Mapped[int | None] = mapped_column(ID)
    transfer_id: Mapped[int | None] = mapped_column(ID)
    config_id: Mapped[int] = mapped_column(ID)
    allocation_id: Mapped[int] = mapped_column(ID)
    certificate_number: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(STATUS, default="ISSUED")
    current_version_number: Mapped[int] = mapped_column(Integer, default=1)
    issued_on: Mapped[date] = mapped_column(Date)
    issued_by_user_id: Mapped[int | None] = mapped_column(ID)
    void_reason: Mapped[str | None] = mapped_column(String(240))


class StudentCertificateVersion(Created, Base):
    """An issued content of a certificate. Written once; a correction adds the next version."""

    __tablename__ = "student_certificate_version"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "certificate_id", "school_id", "student_id"],
            [
                "student_certificate.organization_id",
                "student_certificate.id",
                "student_certificate.school_id",
                "student_certificate.student_id",
            ],
            name="fk_certificate_version_certificate",
        ),
        ForeignKeyConstraint(["issued_by_user_id"], ["user_account.id"], name="fk_certificate_version_by"),
        UniqueConstraint("organization_id", "id", name="uq_certificate_version_org_id"),
        UniqueConstraint(
            "organization_id", "certificate_id", "version_number", name="uq_certificate_version_number"
        ),
        CheckConstraint("version_kind IN ('ISSUE', 'CORRECTION', 'REISSUE')", name="kind"),
        CheckConstraint("JSON_VALID(snapshot_json)", name="snapshot_json"),
        CheckConstraint("CHAR_LENGTH(snapshot_sha256) = 64", name="hash"),
        CheckConstraint(
            "(version_kind = 'ISSUE') = (version_number = 1)"
            " AND (version_kind = 'ISSUE' OR (reason IS NOT NULL AND CHAR_LENGTH(TRIM(reason)) > 0))",
            name="kind_reason",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    certificate_id: Mapped[int] = mapped_column(ID)
    version_number: Mapped[int] = mapped_column(Integer)
    version_kind: Mapped[str] = mapped_column(STATUS)
    reason: Mapped[str | None] = mapped_column(String(240))
    snapshot_json: Mapped[str] = mapped_column(Text)
    snapshot_sha256: Mapped[str] = mapped_column(String(64))
    issued_on: Mapped[date] = mapped_column(Date)
    issued_by_user_id: Mapped[int | None] = mapped_column(ID)


class StudentReadmission(Created, Base):
    """The authorized decision to take a student back at a school, with what was decided about numbers."""

    __tablename__ = "student_readmission"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "student_id"], ["student.organization_id", "student.id"], name="fk_readmission_student"
        ),
        ForeignKeyConstraint(
            ["organization_id", "previous_record_id", "school_id", "student_id"],
            [
                "student_school_record.organization_id",
                "student_school_record.id",
                "student_school_record.school_id",
                "student_school_record.student_id",
            ],
            name="fk_readmission_previous",
        ),
        ForeignKeyConstraint(
            ["organization_id", "new_record_id", "school_id", "student_id"],
            [
                "student_school_record.organization_id",
                "student_school_record.id",
                "student_school_record.school_id",
                "student_school_record.student_id",
            ],
            name="fk_readmission_new",
        ),
        ForeignKeyConstraint(
            ["organization_id", "new_enrollment_id"],
            ["student_enrollment.organization_id", "student_enrollment.id"],
            name="fk_readmission_enrollment",
        ),
        ForeignKeyConstraint(["decided_by_user_id"], ["user_account.id"], name="fk_readmission_decided_by"),
        UniqueConstraint("organization_id", "id", name="uq_readmission_org_id"),
        UniqueConstraint("organization_id", "new_record_id", name="uq_readmission_new_record"),
        UniqueConstraint("organization_id", "previous_record_id", name="uq_readmission_previous_record"),
        CheckConstraint("previous_record_id <> new_record_id", name="different_records"),
        CheckConstraint("admission_number_decision IN ('ALLOCATE_NEW', 'DEFER')", name="admission_decision"),
        CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        Index("ix_readmission_student", "organization_id", "school_id", "student_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    previous_record_id: Mapped[int] = mapped_column(ID)
    new_record_id: Mapped[int] = mapped_column(ID)
    new_enrollment_id: Mapped[int | None] = mapped_column(ID)
    reason: Mapped[str] = mapped_column(String(240))
    admission_number_decision: Mapped[str] = mapped_column(STATUS)
    previous_admission_number: Mapped[str | None] = mapped_column(String(120))
    previous_gr_number: Mapped[str | None] = mapped_column(String(120))
    gr_state: Mapped[str] = mapped_column(String(32))
    decided_by_user_id: Mapped[int | None] = mapped_column(ID)
