"""Institutional identifiers and the General Register (STU-004, STU-005, STU-018, STU-019).

Numbers come from the School Foundation numbering engine (SCH-031: ``numbering_scheme``,
``numbering_counter``, ``numbering_allocation``); nothing here counts. Admission numbers and GR
numbers are separate reference types and therefore separate counters. This module keeps what
the engine does not: which student holds an issued number, the history of corrections, the
register entry of each school record, and the regulatory decision gate for a returning student.

* A *student identifier* is one issued number (admission or GR) at one school. Its value is never
  edited and never reused within the school and registry: a correction ends the row and adds the
  next, so the full chain stays readable.
* A *register entry* belongs to exactly one school record, so a readmission (a new record) is a
  new entry that points back at the earlier one. A GR number is shared by entries only when an
  explicit rule or decision says so.
* A *register policy* and a *readmission decision* hold the regulatory choice. No default exists:
  without an active rule or an authorized decision the register refuses to proceed.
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
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked

REGISTRIES = frozenset({"ADMISSION_NO", "GR_NO"})
IDENTIFIER_STATUSES = frozenset({"CURRENT", "SUPERSEDED"})
IDENTIFIER_SOURCES = frozenset({"ALLOCATED", "MANUAL", "CORRECTION"})
ENTRY_STATUSES = frozenset({"ACTIVE", "WITHDRAWN", "TRANSFERRED"})
READMISSION_RULES = frozenset({"REUSE_PREVIOUS", "ALLOCATE_NEW", "NOT_APPLICABLE"})
READMISSION_BASES = frozenset({"POLICY", "DECISION", "NOT_APPLICABLE"})
POLICY_RULES = frozenset({"REUSE_PREVIOUS", "ALLOCATE_NEW", "CASE_BY_CASE"})
DECISIONS = frozenset({"REUSE_PREVIOUS", "ALLOCATE_NEW"})


class StudentIdentifier(Tracked, Base):
    __tablename__ = "student_identifier"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_identifier_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "student_school_record_id", "school_id", "student_id"],
            [
                "student_school_record.organization_id",
                "student_school_record.id",
                "student_school_record.school_id",
                "student_school_record.student_id",
            ],
            name="fk_identifier_record",
        ),
        ForeignKeyConstraint(
            ["organization_id", "replaces_identifier_id"],
            ["student_identifier.organization_id", "student_identifier.id"],
            name="fk_identifier_replaces",
        ),
        UniqueConstraint("organization_id", "id", name="uq_identifier_org_id"),
        # A value is issued once per school and registry, ever: no reuse, even after a correction.
        UniqueConstraint(
            "organization_id", "school_id", "registry_type", "identifier_value", name="uq_identifier_value"
        ),
        # One current number per registry for each school record.
        UniqueConstraint(
            "organization_id", "student_school_record_id", "registry_type", "current_marker", name="uq_identifier_current"
        ),
        UniqueConstraint("allocation_id", name="uq_identifier_allocation"),
        CheckConstraint("registry_type IN ('ADMISSION_NO', 'GR_NO')", name="registry"),
        CheckConstraint("status IN ('CURRENT', 'SUPERSEDED')", name="status"),
        CheckConstraint("source IN ('ALLOCATED', 'MANUAL', 'CORRECTION')", name="source"),
        CheckConstraint("(status = 'SUPERSEDED') = (superseded_on IS NOT NULL)", name="superseded"),
        CheckConstraint("superseded_on IS NULL OR superseded_on >= effective_on", name="dates"),
        CheckConstraint("CHAR_LENGTH(TRIM(identifier_value)) > 0", name="value_not_blank"),
        CheckConstraint(
            "(source = 'ALLOCATED' AND allocation_id IS NOT NULL AND replaces_identifier_id IS NULL AND reason IS NULL)"
            " OR (source = 'MANUAL' AND allocation_id IS NULL AND replaces_identifier_id IS NULL AND reason IS NOT NULL)"
            " OR (source = 'CORRECTION' AND allocation_id IS NULL AND replaces_identifier_id IS NOT NULL"
            " AND reason IS NOT NULL)",
            name="provenance",
        ),
        Index("ix_identifier_student", "organization_id", "school_id", "student_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    student_school_record_id: Mapped[int] = mapped_column(ID)
    registry_type: Mapped[str] = mapped_column(STATUS)
    identifier_value: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(STATUS, default="CURRENT")
    source: Mapped[str] = mapped_column(STATUS)
    allocation_id: Mapped[int | None] = mapped_column(ID, ForeignKey("numbering_allocation.id"))
    effective_on: Mapped[date] = mapped_column(Date)
    superseded_on: Mapped[date | None] = mapped_column(Date)
    replaces_identifier_id: Mapped[int | None] = mapped_column(ID)
    reason: Mapped[str | None] = mapped_column(String(240))
    issued_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    current_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'CURRENT', 1, NULL)", persisted=True)
    )


class SchoolRegisterPolicy(Tracked, Base):
    """The school's approved rule for the GR number of a returning student. Absent means
    undefined, and an undefined rule is never given a default."""

    __tablename__ = "school_register_policy"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_reg_policy_school",
        ),
        UniqueConstraint("organization_id", "id", name="uq_reg_policy_org_id"),
        UniqueConstraint("organization_id", "school_id", "live_marker", name="uq_reg_policy_live"),
        CheckConstraint(
            "readmission_gr_rule IN ('REUSE_PREVIOUS', 'ALLOCATE_NEW', 'CASE_BY_CASE')", name="rule"
        ),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint("(status = 'RETIRED') = (retired_on IS NOT NULL)", name="retired"),
        CheckConstraint("CHAR_LENGTH(TRIM(basis_reference)) > 0", name="basis_not_blank"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    readmission_gr_rule: Mapped[str] = mapped_column(STATUS)
    basis_reference: Mapped[str] = mapped_column(String(240))
    effective_from: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    retired_on: Mapped[date | None] = mapped_column(Date)
    decided_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True)
    )


class GeneralRegisterEntry(Tracked, Base):
    __tablename__ = "general_register_entry"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_register_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "student_school_record_id", "school_id", "student_id"],
            [
                "student_school_record.organization_id",
                "student_school_record.id",
                "student_school_record.school_id",
                "student_school_record.student_id",
            ],
            name="fk_register_record",
        ),
        ForeignKeyConstraint(
            ["organization_id", "admission_identifier_id"],
            ["student_identifier.organization_id", "student_identifier.id"],
            name="fk_register_admission",
        ),
        ForeignKeyConstraint(
            ["organization_id", "gr_identifier_id"],
            ["student_identifier.organization_id", "student_identifier.id"],
            name="fk_register_gr",
        ),
        ForeignKeyConstraint(
            ["organization_id", "previous_entry_id"],
            ["general_register_entry.organization_id", "general_register_entry.id"],
            name="fk_register_previous",
        ),
        ForeignKeyConstraint(
            ["organization_id", "readmission_policy_id"],
            ["school_register_policy.organization_id", "school_register_policy.id"],
            name="fk_register_policy",
        ),
        UniqueConstraint("organization_id", "id", name="uq_register_org_id"),
        UniqueConstraint("organization_id", "id", "school_id", "student_id", name="uq_register_scope"),
        UniqueConstraint("organization_id", "student_school_record_id", name="uq_register_record"),
        CheckConstraint("status IN ('ACTIVE', 'WITHDRAWN', 'TRANSFERRED')", name="status"),
        CheckConstraint("(status = 'ACTIVE') = (exit_on IS NULL)", name="exit"),
        CheckConstraint("exit_reference IS NULL OR exit_on IS NOT NULL", name="exit_reference"),
        CheckConstraint("exit_on IS NULL OR exit_on >= registered_on", name="dates"),
        CheckConstraint(
            "readmission_rule IS NULL OR readmission_rule IN ('REUSE_PREVIOUS', 'ALLOCATE_NEW', 'NOT_APPLICABLE')",
            name="rule",
        ),
        CheckConstraint(
            "readmission_basis IS NULL OR readmission_basis IN ('POLICY', 'DECISION', 'NOT_APPLICABLE')",
            name="basis",
        ),
        CheckConstraint(
            "(previous_entry_id IS NULL) = (readmission_rule IS NULL)"
            " AND (previous_entry_id IS NULL) = (readmission_basis IS NULL)"
            " AND ((readmission_rule = 'NOT_APPLICABLE') = (readmission_basis = 'NOT_APPLICABLE')"
            " OR readmission_rule IS NULL)"
            " AND ((readmission_basis = 'POLICY') = (readmission_policy_id IS NOT NULL)"
            " OR readmission_basis IS NULL)",
            name="readmission",
        ),
        CheckConstraint("(finalized_at IS NULL) = (finalized_by_user_id IS NULL)", name="finalized"),
        Index("ix_register_student", "organization_id", "school_id", "student_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    student_school_record_id: Mapped[int] = mapped_column(ID)
    registered_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    exit_on: Mapped[date | None] = mapped_column(Date)
    exit_reference: Mapped[str | None] = mapped_column(String(80))
    admission_identifier_id: Mapped[int | None] = mapped_column(ID)
    gr_identifier_id: Mapped[int | None] = mapped_column(ID)
    previous_entry_id: Mapped[int | None] = mapped_column(ID)
    readmission_rule: Mapped[str | None] = mapped_column(STATUS)
    readmission_basis: Mapped[str | None] = mapped_column(STATUS)
    readmission_policy_id: Mapped[int | None] = mapped_column(ID)
    finalized_at: Mapped[datetime | None] = mapped_column(INSTANT)
    finalized_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class RegisterReadmissionDecision(Tracked, Base):
    """An authorized decision about the GR number of a returning student, for one earlier entry."""

    __tablename__ = "register_readmission_decision"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "previous_entry_id", "school_id", "student_id"],
            [
                "general_register_entry.organization_id",
                "general_register_entry.id",
                "general_register_entry.school_id",
                "general_register_entry.student_id",
            ],
            name="fk_readm_decision_previous",
        ),
        ForeignKeyConstraint(
            ["organization_id", "consumed_by_entry_id"],
            ["general_register_entry.organization_id", "general_register_entry.id"],
            name="fk_readm_decision_consumed",
        ),
        UniqueConstraint(
            "organization_id", "previous_entry_id", "live_marker", name="uq_readm_decision_live"
        ),
        UniqueConstraint("organization_id", "consumed_by_entry_id", name="uq_readm_decision_consumed"),
        CheckConstraint("decision IN ('REUSE_PREVIOUS', 'ALLOCATE_NEW')", name="decision"),
        CheckConstraint("status IN ('ACTIVE', 'SUPERSEDED')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(reason)) > 0 AND CHAR_LENGTH(TRIM(basis_reference)) > 0", name="justified"
        ),
        CheckConstraint("consumed_by_entry_id IS NULL OR status = 'ACTIVE'", name="consumed_active"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int] = mapped_column(ID)
    student_id: Mapped[int] = mapped_column(ID)
    previous_entry_id: Mapped[int] = mapped_column(ID)
    decision: Mapped[str] = mapped_column(STATUS)
    reason: Mapped[str] = mapped_column(String(500))
    basis_reference: Mapped[str] = mapped_column(String(240))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    consumed_by_entry_id: Mapped[int | None] = mapped_column(ID)
    decided_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True)
    )
