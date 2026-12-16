"""SQLAlchemy models for configurable reference-number schemes, counters, and allocations."""

from __future__ import annotations

from datetime import date

from sqlalchemy import (
    CheckConstraint,
    Computed,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import BIGINT, INTEGER
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, STATUS, TABLE_OPTIONS, Tracked

REFERENCE_TYPES = frozenset(
    {"ADMISSION_NO", "GR_NO", "STUDENT_ID", "FEE_RECEIPT", "CERTIFICATE", "CUSTOM"}
)
RESET_POLICIES = frozenset({"NEVER", "ACADEMIC_YEAR", "CALENDAR_YEAR"})
SCHEME_STATUSES = frozenset({"DRAFT", "ACTIVE", "RETIRED"})
ALLOCATION_STATUSES = frozenset({"ALLOCATED", "VOIDED"})


class NumberingScheme(Tracked, Base):
    """Versioned, effective-dated reference-number configuration (SCH-031)."""

    __tablename__ = "numbering_scheme"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_numbering_scheme_school",
        ),
        UniqueConstraint("organization_id", "id", name="uq_numbering_scheme_org_id"),
        UniqueConstraint(
            "organization_id", "scope_key", "scheme_code", "version_number", name="uq_numbering_scheme_ver"
        ),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint(
            "reference_type IN ('ADMISSION_NO', 'GR_NO', 'STUDENT_ID', 'FEE_RECEIPT', 'CERTIFICATE', 'CUSTOM')",
            name="ref_type",
        ),
        CheckConstraint("reset_policy IN ('NEVER', 'ACADEMIC_YEAR', 'CALENDAR_YEAR')", name="reset_policy"),
        CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint("version_number >= 1", name="ver_positive"),
        CheckConstraint("padding_width >= 1 AND padding_width <= 12", name="pad_range"),
        CheckConstraint("start_number >= 1", name="start_positive"),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(scheme_code)) > 0 AND CHAR_LENGTH(TRIM(format_pattern)) > 0",
            name="not_blank",
        ),
        Index(
            "ix_numbering_scheme_lookup",
            "organization_id",
            "scope_type",
            "school_id",
            "reference_type",
            "status",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    scope_type: Mapped[str] = mapped_column(STATUS)
    school_id: Mapped[int | None] = mapped_column(ID)
    scope_key: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True),
        Computed("IF(scope_type = 'TENANT', 0, school_id)", persisted=True),
        nullable=True,
    )
    scheme_code: Mapped[str] = mapped_column(String(40))
    reference_type: Mapped[str] = mapped_column(STATUS)
    version_number: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    prefix: Mapped[str] = mapped_column(String(32), default="")
    suffix: Mapped[str] = mapped_column(String(32), default="")
    padding_width: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=4)
    start_number: Mapped[int] = mapped_column(BIGINT(unsigned=True), default=1)
    format_pattern: Mapped[str] = mapped_column(String(120))
    reset_policy: Mapped[str] = mapped_column(STATUS, default="NEVER")
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="DRAFT")
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class NumberingCounter(Tracked, Base):
    """Row-locked sequence counter per logical reference purpose and reset scope.

    Identity is (organization, school scope, reference_type, reset period), so a new
    scheme code or version for the same reference purpose continues the sequence
    (F-06 / NR-08). ``scheme_id`` records the scheme that last allocated from it.
    """

    __tablename__ = "numbering_counter"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "scheme_id"],
            ["numbering_scheme.organization_id", "numbering_scheme.id"],
            name="fk_numbering_counter_scheme",
        ),
        UniqueConstraint(
            "organization_id",
            "scope_key",
            "reference_type",
            "reset_scope_key",
            name="uq_numbering_counter_logical",
        ),
        CheckConstraint("next_number >= 1", name="next_positive"),
        CheckConstraint("CHAR_LENGTH(TRIM(reset_scope_key)) > 0", name="not_blank"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    scope_key: Mapped[int] = mapped_column(ID)
    reference_type: Mapped[str] = mapped_column(STATUS)
    scheme_id: Mapped[int] = mapped_column(ID)
    reset_scope_key: Mapped[str] = mapped_column(String(32))
    next_number: Mapped[int] = mapped_column(BIGINT(unsigned=True), default=1)


class NumberingAllocation(Tracked, Base):
    """Immutable historical record of an allocated reference number."""

    __tablename__ = "numbering_allocation"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_numbering_alloc_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "scheme_id"],
            ["numbering_scheme.organization_id", "numbering_scheme.id"],
            name="fk_numbering_alloc_scheme",
        ),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "reference_type",
            "allocated_value",
            name="uq_numbering_alloc_scope_val",
        ),
        UniqueConstraint(
            "organization_id", "school_id", "reference_type", "idempotency_key", name="uq_numbering_alloc_idem"
        ),
        CheckConstraint("status IN ('ALLOCATED', 'VOIDED')", name="status"),
        CheckConstraint("sequence_number >= 1", name="seq_positive"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(allocated_value)) > 0 AND CHAR_LENGTH(TRIM(idempotency_key)) > 0",
            name="not_blank",
        ),
        Index("ix_numbering_alloc_lookup", "organization_id", "school_id", "resource_kind", "resource_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    scheme_id: Mapped[int] = mapped_column(ID)
    reference_type: Mapped[str] = mapped_column(STATUS)
    scheme_version_number: Mapped[int] = mapped_column(INTEGER(unsigned=True))
    reset_scope_key: Mapped[str] = mapped_column(String(32))
    as_of_date: Mapped[date] = mapped_column(Date)
    academic_year_code: Mapped[str | None] = mapped_column(String(40))
    sequence_number: Mapped[int] = mapped_column(BIGINT(unsigned=True))
    allocated_value: Mapped[str] = mapped_column(String(120))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    resource_kind: Mapped[str] = mapped_column(String(40))
    resource_id: Mapped[int | None] = mapped_column(BIGINT(unsigned=True))
    status: Mapped[str] = mapped_column(STATUS, default="ALLOCATED")
    allocated_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
