"""Government student identifiers and regulatory mappings (STU-021).

Three tables and nothing else. Reports, exports, the dashboard and the data-exchange contracts (STU-015, STU-029) read
the existing student, record, enrollment, placement, lifecycle and identifier tables and add no copy of them; the
campus placement rules (STU-017) already live in the enrollment placement tables.

* An *identifier type* is the institution's own definition of one kind of government identifier: a code, the issuing
  authority, and the shape of a valid value (length bounds and a character class, never a free-form pattern). No type
  exists until the school or trust defines it, and none is mandatory for any student.
* An *identifier* is one value of one type for one student, at one school or for the whole trust. A value is never
  edited: a correction supersedes the row and adds the next, so the chain stays readable. Verification is recorded on
  the row, with a reference. Nothing is ever generated.
* A *mapping* names which student facts feed which target fields of an authority's reporting context, and whether each
  is required. A version is a draft until activated with the reference of the instruction it implements; an active
  version is immutable and a change is the next version. No mapping ships built in.

No account is granted DELETE on any of these tables.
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
from sqlalchemy.dialects.mysql import BIGINT, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked

CHARACTER_CLASSES = ("NUMERIC", "ALPHANUMERIC", "ANY")
IDENTIFIER_STATUSES = ("CURRENT", "SUPERSEDED")
VERIFICATION_STATUSES = ("UNVERIFIED", "VERIFIED", "REJECTED")
MAPPING_STATUSES = ("DRAFT", "ACTIVE", "RETIRED")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class StudentGovernmentIdType(Tracked, Base):
    """The institution's definition of one government identifier type. ``school_id`` null means the whole trust."""

    __tablename__ = "student_government_id_type"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_govid_type_school"
        ),
        UniqueConstraint("organization_id", "id", name="uq_govid_type_org_id"),
        UniqueConstraint("organization_id", "scope_key", "type_code", name="uq_govid_type_code"),
        CheckConstraint(_in("character_class", CHARACTER_CLASSES), name="class"),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint("min_length >= 1 AND max_length <= 64 AND min_length <= max_length", name="lengths"),
        CheckConstraint("CHAR_LENGTH(TRIM(authority_name)) > 0", name="authority_not_blank"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int | None] = mapped_column(ID)
    scope_key: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), Computed("COALESCE(school_id, 0)", persisted=True), nullable=True
    )
    type_code: Mapped[str] = mapped_column(String(40))
    display_name: Mapped[str] = mapped_column(String(120))
    authority_name: Mapped[str] = mapped_column(String(160))
    authority_reference: Mapped[str | None] = mapped_column(String(160))
    min_length: Mapped[int] = mapped_column(Integer)
    max_length: Mapped[int] = mapped_column(Integer)
    character_class: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class StudentGovernmentIdentifier(Tracked, Base):
    """One value of one government identifier type for one student. Values are never edited."""

    __tablename__ = "student_government_identifier"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_govid_school"
        ),
        ForeignKeyConstraint(
            ["organization_id", "student_id"], ["student.organization_id", "student.id"], name="fk_govid_student"
        ),
        ForeignKeyConstraint(
            ["organization_id", "type_id"],
            ["student_government_id_type.organization_id", "student_government_id_type.id"],
            name="fk_govid_type",
        ),
        ForeignKeyConstraint(
            ["organization_id", "replaces_identifier_id"],
            ["student_government_identifier.organization_id", "student_government_identifier.id"],
            name="fk_govid_replaces",
        ),
        UniqueConstraint("organization_id", "id", name="uq_govid_org_id"),
        # One current value per student, type and scope.
        UniqueConstraint(
            "organization_id", "student_id", "type_id", "scope_key", "current_marker", name="uq_govid_current"
        ),
        # A value belongs to one student per type while it is current.
        UniqueConstraint("organization_id", "type_id", "identifier_value", "current_marker", name="uq_govid_value"),
        CheckConstraint(_in("status", IDENTIFIER_STATUSES), name="status"),
        CheckConstraint(_in("verification_status", VERIFICATION_STATUSES), name="verification"),
        CheckConstraint("CHAR_LENGTH(TRIM(identifier_value)) > 0", name="value_not_blank"),
        CheckConstraint("(status = 'SUPERSEDED') = (superseded_on IS NOT NULL)", name="superseded"),
        CheckConstraint("superseded_on IS NULL OR superseded_on >= effective_from", name="dates"),
        CheckConstraint("(replaces_identifier_id IS NULL) = (reason IS NULL)", name="correction_reason"),
        CheckConstraint(
            "(verification_status = 'UNVERIFIED') = (verified_at IS NULL)"
            " AND (verification_status = 'UNVERIFIED') = (verified_by_user_id IS NULL)",
            name="verified_by",
        ),
        CheckConstraint(
            "verification_status <> 'VERIFIED' OR (verification_reference IS NOT NULL"
            " AND CHAR_LENGTH(TRIM(verification_reference)) > 0)",
            name="verified_reference",
        ),
        Index("ix_govid_student", "organization_id", "student_id", "type_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int | None] = mapped_column(ID)  # null = held for the whole trust
    scope_key: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), Computed("COALESCE(school_id, 0)", persisted=True), nullable=True
    )
    student_id: Mapped[int] = mapped_column(ID)
    type_id: Mapped[int] = mapped_column(ID)
    identifier_value: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(STATUS, default="CURRENT")
    verification_status: Mapped[str] = mapped_column(STATUS, default="UNVERIFIED")
    verification_reference: Mapped[str | None] = mapped_column(String(160))
    verified_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    verified_at: Mapped[datetime | None] = mapped_column(INSTANT)
    effective_from: Mapped[date] = mapped_column(Date)
    superseded_on: Mapped[date | None] = mapped_column(Date)
    issuing_authority_reference: Mapped[str | None] = mapped_column(String(160))
    replaces_identifier_id: Mapped[int | None] = mapped_column(ID)
    reason: Mapped[str | None] = mapped_column(String(240))
    recorded_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    current_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'CURRENT', 1, NULL)", persisted=True)
    )


class StudentRegulatoryMapping(Tracked, Base):
    """One version of a mapping from student facts to the fields of an authority's reporting context."""

    __tablename__ = "student_regulatory_mapping"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_regmap_school"
        ),
        UniqueConstraint("organization_id", "id", name="uq_regmap_org_id"),
        UniqueConstraint(
            "organization_id", "scope_key", "mapping_code", "version_number", name="uq_regmap_version"
        ),
        # One active version per code and scope.
        UniqueConstraint(
            "organization_id", "scope_key", "mapping_code", "live_marker", name="uq_regmap_live"
        ),
        CheckConstraint(_in("status", MAPPING_STATUSES), name="status"),
        CheckConstraint("version_number >= 1", name="ver_positive"),
        CheckConstraint("JSON_VALID(fields_json)", name="fields_json"),
        CheckConstraint("effective_to IS NULL OR effective_from IS NOT NULL", name="period"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        CheckConstraint(
            "status = 'DRAFT' OR (basis_reference IS NOT NULL AND CHAR_LENGTH(TRIM(basis_reference)) > 0"
            " AND effective_from IS NOT NULL)",
            name="activation_basis",
        ),
        CheckConstraint("(status = 'DRAFT') = (activated_at IS NULL)", name="activated"),
        Index("ix_regmap_scope", "organization_id", "scope_key", "mapping_code"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int | None] = mapped_column(ID)  # null = configured for the whole trust
    scope_key: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True), Computed("COALESCE(school_id, 0)", persisted=True), nullable=True
    )
    mapping_code: Mapped[str] = mapped_column(String(64))
    version_number: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(160))
    authority_name: Mapped[str] = mapped_column(String(160))
    reporting_context: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(STATUS, default="DRAFT")
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    basis_reference: Mapped[str | None] = mapped_column(String(240))
    fields_json: Mapped[str] = mapped_column(Text)
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    activated_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    activated_at: Mapped[datetime | None] = mapped_column(INSTANT)
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True)
    )
