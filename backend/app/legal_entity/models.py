"""``organization_legal_profile``: the append-only history of an organization's legal identity.

One row is one recorded statement of the legal identity, effective from a date. A change never
rewrites a row: it supersedes it and adds the next revision, so the earlier statement, its
reason and its audit evidence stay as they were. The organization's current legal name stays in
``organization.legal_name`` (the one live source); the current revision keeps it in step.

No identifier is required by the entity type: the registration number is only needed when the
registration status says the entity is registered.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Computed,
    Date,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import INTEGER, TINYINT, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked

# Institutional legal classifications. ``OTHER`` needs a description; nothing else is required.
ENTITY_TYPES = frozenset(
    {
        "PUBLIC_CHARITABLE_TRUST",
        "PRIVATE_TRUST",
        "REGISTERED_SOCIETY",
        "SECTION_8_COMPANY",
        "COMPANY",
        "LLP",
        "PARTNERSHIP_FIRM",
        "PROPRIETORSHIP",
        "GOVERNMENT_OR_LOCAL_BODY",
        "RELIGIOUS_OR_MINORITY_INSTITUTION",
        "OTHER",
    }
)
REGISTRATION_STATUSES = frozenset({"REGISTERED", "APPLIED", "NOT_REQUIRED", "LAPSED", "CANCELLED"})
AMENDMENT_KINDS = frozenset(
    {
        "INITIAL",
        "NAME_CHANGE",
        "ENTITY_TYPE_CHANGE",
        "ADDRESS_CHANGE",
        "REGISTRATION_UPDATE",
        "RENEWAL",
        "CORRECTION",
        "OTHER_AMENDMENT",
    }
)
PROFILE_STATUSES = frozenset({"CURRENT", "SUPERSEDED"})
VERIFICATION_STATUSES = frozenset({"INSTITUTION_PROVIDED", "INTERNALLY_REVIEWED", "EXTERNALLY_VERIFIED"})


# Binary and no-pad like STATUS, but long enough for the longest entity-type code.
CODE40 = VARCHAR(40, charset="utf8mb4", collation="utf8mb4_nopad_bin")


def _in(column: str, values: frozenset[str]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in sorted(values)) + ")"


class OrganizationLegalProfile(Tracked, Base):
    __tablename__ = "organization_legal_profile"
    __table_args__ = (
        UniqueConstraint("organization_id", "revision_no", name="uq_org_legal_revision"),
        UniqueConstraint("organization_id", "id", name="uq_org_legal_org_id"),
        # At most one CURRENT revision per organization, enforced by the database.
        UniqueConstraint("organization_id", "current_marker", name="uq_org_legal_current"),
        CheckConstraint(_in("entity_type", ENTITY_TYPES), name="entity_type"),
        CheckConstraint(_in("registration_status", REGISTRATION_STATUSES), name="registration_status"),
        CheckConstraint(_in("amendment_kind", AMENDMENT_KINDS), name="amendment_kind"),
        CheckConstraint(_in("status", PROFILE_STATUSES), name="status"),
        CheckConstraint(_in("verification_status", VERIFICATION_STATUSES), name="ver_status"),
        CheckConstraint("revision_no >= 1", name="revision"),
        CheckConstraint(
            "(status = 'CURRENT' AND effective_to IS NULL)"
            " OR (status = 'SUPERSEDED' AND effective_to IS NOT NULL AND effective_to >= effective_from)",
            name="dates",
        ),
        CheckConstraint(
            "entity_type <> 'OTHER' OR (entity_type_other IS NOT NULL"
            " AND CHAR_LENGTH(TRIM(entity_type_other)) > 0)",
            name="other_described",
        ),
        CheckConstraint(
            "registration_status <> 'REGISTERED' OR (registration_number IS NOT NULL"
            " AND CHAR_LENGTH(TRIM(registration_number)) > 0"
            " AND registering_authority IS NOT NULL AND CHAR_LENGTH(TRIM(registering_authority)) > 0)",
            name="registered_has_number",
        ),
        CheckConstraint(
            "registration_valid_until IS NULL OR registration_date IS NULL"
            " OR registration_valid_until >= registration_date",
            name="validity",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(legal_name)) > 0 AND CHAR_LENGTH(TRIM(change_reason)) > 0",
            name="not_blank",
        ),
        Index("ix_org_legal_lookup", "organization_id", "status", "effective_from"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    revision_no: Mapped[int] = mapped_column(INTEGER(unsigned=True))
    status: Mapped[str] = mapped_column(STATUS, default="CURRENT")
    current_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'CURRENT', 1, NULL)", persisted=True)
    )
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)

    legal_name: Mapped[str] = mapped_column(String(240))
    entity_type: Mapped[str] = mapped_column(CODE40)
    entity_type_other: Mapped[str | None] = mapped_column(String(120))

    registration_status: Mapped[str] = mapped_column(STATUS)
    registration_number: Mapped[str | None] = mapped_column(String(120))
    registration_date: Mapped[date | None] = mapped_column(Date)
    registering_authority: Mapped[str | None] = mapped_column(String(160))
    jurisdiction: Mapped[str | None] = mapped_column(String(120))
    registration_valid_until: Mapped[date | None] = mapped_column(Date)

    office_line1: Mapped[str | None] = mapped_column(String(200))
    office_line2: Mapped[str | None] = mapped_column(String(200))
    office_city: Mapped[str | None] = mapped_column(String(100))
    office_state: Mapped[str | None] = mapped_column(String(100))
    office_postal_code: Mapped[str | None] = mapped_column(String(16))
    office_country_code: Mapped[str | None] = mapped_column(String(2))

    amendment_kind: Mapped[str] = mapped_column(STATUS)
    amendment_date: Mapped[date | None] = mapped_column(Date)
    amendment_reference: Mapped[str | None] = mapped_column(String(160))
    change_reason: Mapped[str] = mapped_column(String(500))

    verification_status: Mapped[str] = mapped_column(STATUS, default="INSTITUTION_PROVIDED")
    verified_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    verified_at: Mapped[datetime | None] = mapped_column(INSTANT)
    verification_notes: Mapped[str | None] = mapped_column(String(500))
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
