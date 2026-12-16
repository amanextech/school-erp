"""Tables of the organizational hierarchy.

Every tenant-owned row carries ``organization_id`` (NOT NULL), and rows point at
each other through composite keys that include it, so the database itself refuses
a link across tenants.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked

ACTIVE = "ACTIVE"
INACTIVE = "INACTIVE"
CANCELLED = "CANCELLED"

TRUST_ORGANIZATION = "TRUST"
STANDALONE_SCHOOL_ORGANIZATION = "STANDALONE_SCHOOL"
ORGANIZATION_TYPES = frozenset({TRUST_ORGANIZATION, STANDALONE_SCHOOL_ORGANIZATION})

# A standalone school is created in two committed steps by two database identities
# (organization by authority, school by app), so it is born INACTIVE with onboarding
# PENDING and only becomes ACTIVE/COMPLETE once its one school exists.
ONBOARDING_PENDING = "PENDING"
ONBOARDING_COMPLETE = "COMPLETE"
ONBOARDING_STATUSES = frozenset({ONBOARDING_PENDING, ONBOARDING_COMPLETE})

# Organization, school and campus lifecycle.
LIFECYCLE_STATUSES = frozenset({ACTIVE, INACTIVE})
# CANCELLED means "recorded in error"; a real association is ended with ends_on.
ASSIGNMENT_STATUSES = frozenset({ACTIVE, CANCELLED})


class _Record(Tracked):
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)


class Organization(_Record, Base):
    """The tenant: a trust or standalone school operator."""

    __tablename__ = "organization"
    __table_args__ = (
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint(
            "organization_type IN ('TRUST', 'STANDALONE_SCHOOL')",
            name="organization_type",
        ),
        CheckConstraint("onboarding_status IN ('PENDING', 'COMPLETE')", name="onboarding_status"),
        # An organization that is still being onboarded is never operational, and only a
        # standalone school is onboarded in steps.
        CheckConstraint(
            "onboarding_status = 'COMPLETE'"
            " OR (status = 'INACTIVE' AND organization_type = 'STANDALONE_SCHOOL')",
            name="onboarding_inactive",
        ),
        UniqueConstraint("id", "organization_type", name="uq_organization_id_type"),
        UniqueConstraint("onboarding_key", name="uq_organization_onboarding_key"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(legal_name)) > 0 AND CHAR_LENGTH(TRIM(display_name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_type: Mapped[str] = mapped_column(
        String(32), default=TRUST_ORGANIZATION, server_default=text("'TRUST'")
    )
    onboarding_status: Mapped[str] = mapped_column(
        String(16), default=ONBOARDING_COMPLETE, server_default=text("'COMPLETE'")
    )
    # Derived from the caller's Idempotency-Key; makes onboarding retries single-flight.
    onboarding_key: Mapped[str | None] = mapped_column(String(36))
    legal_name: Mapped[str] = mapped_column(String(240))
    display_name: Mapped[str] = mapped_column(String(160))
    timezone: Mapped[str] = mapped_column(String(64))
    contact_email: Mapped[str | None] = mapped_column(String(254))
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    contact_address: Mapped[str | None] = mapped_column(String(500))


class School(_Record, Base):
    __tablename__ = "school"
    __table_args__ = (
        UniqueConstraint("organization_id", "school_code"),
        UniqueConstraint("organization_id", "id"),
        # The school repeats its organization's type, enforced by this key, so that the
        # database can refuse a second school for a standalone-school organization.
        ForeignKeyConstraint(
            ["organization_id", "organization_type"],
            ["organization.id", "organization.organization_type"],
            name="fk_school_organization_type",
        ),
        UniqueConstraint("organization_id", "standalone_slot", name="uq_school_standalone_single"),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(school_code)) > 0 AND CHAR_LENGTH(TRIM(legal_name)) > 0"
            " AND CHAR_LENGTH(TRIM(display_name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    organization_type: Mapped[str] = mapped_column(
        String(32), default=TRUST_ORGANIZATION, server_default=text("'TRUST'")
    )
    standalone_slot: Mapped[int | None] = mapped_column(
        TINYINT,
        Computed("IF(organization_type = 'STANDALONE_SCHOOL', 1, NULL)", persisted=True),
    )
    school_code: Mapped[str] = mapped_column(String(40))
    legal_name: Mapped[str] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(200))
    timezone: Mapped[str | None] = mapped_column(String(64))
    contact_email: Mapped[str | None] = mapped_column(String(254))
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    contact_address: Mapped[str | None] = mapped_column(String(500))


class Campus(_Record, Base):
    """A physical site. Sharing it between schools shares no school data."""

    __tablename__ = "campus"
    __table_args__ = (
        UniqueConstraint("organization_id", "campus_code"),
        UniqueConstraint("organization_id", "id"),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(name)) > 0"
            " AND (campus_code IS NULL OR CHAR_LENGTH(TRIM(campus_code)) > 0)",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    campus_code: Mapped[str | None] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(180))
    address_json: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))


class SchoolCampusAssignment(_Record, Base):
    """A school's use of a campus from ``starts_on`` up to, not including, ``ends_on``.

    The database allows only one open-ended active row per school and campus.
    Overlap between dated rows is enforced by ``service.assign_campus``.
    """

    __tablename__ = "school_campus_assignment"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"], ["school.organization_id", "school.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "campus_id"], ["campus.organization_id", "campus.id"]
        ),
        UniqueConstraint("organization_id", "school_id", "id"),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "campus_id",
            "open_marker",
            name="uq_school_campus_assignment_open",
        ),
        CheckConstraint("status IN ('ACTIVE', 'CANCELLED')", name="status"),
        CheckConstraint("ends_on IS NULL OR ends_on > starts_on", name="dates"),
        Index(
            "ix_school_campus_assignment_period",
            "organization_id",
            "school_id",
            "campus_id",
            "starts_on",
        ),
        Index("ix_school_campus_assignment_campus", "organization_id", "campus_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    campus_id: Mapped[int] = mapped_column(ID)
    starts_on: Mapped[date]
    ends_on: Mapped[date | None]
    # 1 while the row is active and open-ended, otherwise NULL (ignored by UNIQUE).
    open_marker: Mapped[int | None] = mapped_column(
        TINYINT,
        Computed("IF(status = 'ACTIVE' AND ends_on IS NULL, 1, NULL)", persisted=True),
    )


class CampusAdministrator(_Record, Base):
    """Explicit resource-specific delegation for managing a particular shared Campus."""

    __tablename__ = "campus_administrator"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_campus_administrator_campus",
        ),
        ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_campus_administrator_membership",
        ),
        UniqueConstraint(
            "organization_id",
            "campus_id",
            "membership_id",
            "live_marker",
            name="uq_campus_admin_live",
        ),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
        Index("ix_campus_administrator_member", "organization_id", "membership_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    campus_id: Mapped[int] = mapped_column(ID)
    membership_id: Mapped[int] = mapped_column(ID)
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    revoked_at: Mapped[datetime | None] = mapped_column(INSTANT)
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT,
        Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True),
    )
