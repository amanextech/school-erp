"""Tables of the organizational hierarchy.

Every tenant-owned row carries ``organization_id`` (NOT NULL), and rows point at
each other through composite keys that include it, so the database itself refuses
a link across tenants.
"""

from __future__ import annotations

from datetime import date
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
)
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, STATUS, TABLE_OPTIONS, Tracked

ACTIVE = "ACTIVE"
INACTIVE = "INACTIVE"
CANCELLED = "CANCELLED"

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
            "CHAR_LENGTH(TRIM(legal_name)) > 0 AND CHAR_LENGTH(TRIM(display_name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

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
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(school_code)) > 0 AND CHAR_LENGTH(TRIM(legal_name)) > 0"
            " AND CHAR_LENGTH(TRIM(display_name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_code: Mapped[str] = mapped_column(String(40))
    legal_name: Mapped[str] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(200))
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
