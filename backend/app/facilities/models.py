"""SQLAlchemy models for Campus Buildings, Floors, and Facilities (SCH-025)."""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, STATUS, TABLE_OPTIONS, Tracked

FACILITY_STATUSES = frozenset({"ACTIVE", "INACTIVE", "RETIRED"})
COMMON_FACILITY_TYPES = frozenset(
    {
        "CLASSROOM",
        "LABORATORY",
        "LIBRARY",
        "AUDITORIUM",
        "MULTIPURPOSE_HALL",
        "ADMIN_ROOM",
        "COMPUTER_LAB",
        "STAFF_ROOM",
        "OTHER",
    }
)


class CampusBuilding(Tracked, Base):
    """Physical building or block belonging to a Campus."""

    __tablename__ = "campus_building"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_campus_building_campus",
        ),
        UniqueConstraint(
            "organization_id",
            "campus_id",
            "building_code",
            name="uq_campus_building_code",
        ),
        UniqueConstraint(
            "organization_id",
            "campus_id",
            "id",
            name="uq_campus_building_campus_id",
        ),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE', 'RETIRED')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(building_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        Index("ix_campus_building_campus_status", "organization_id", "campus_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    campus_id: Mapped[int] = mapped_column(ID)
    building_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")


class CampusFloor(Tracked, Base):
    """Optional physical floor or subdivision within a CampusBuilding."""

    __tablename__ = "campus_floor"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "campus_id", "building_id"],
            ["campus_building.organization_id", "campus_building.campus_id", "campus_building.id"],
            name="fk_campus_floor_building",
        ),
        UniqueConstraint(
            "organization_id",
            "campus_id",
            "building_id",
            "floor_code",
            name="uq_campus_floor_code",
        ),
        UniqueConstraint(
            "organization_id",
            "campus_id",
            "building_id",
            "id",
            name="uq_campus_floor_building_id",
        ),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE', 'RETIRED')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(floor_code)) > 0 AND CHAR_LENGTH(TRIM(label)) > 0",
            name="not_blank",
        ),
        Index("ix_campus_floor_building_order", "organization_id", "campus_id", "building_id", "display_order"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    campus_id: Mapped[int] = mapped_column(ID)
    building_id: Mapped[int] = mapped_column(ID)
    floor_code: Mapped[str] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(120))
    display_order: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")


class CampusFacility(Tracked, Base):
    """Physical room or facility on a Campus, optionally linked to a building/floor."""

    __tablename__ = "campus_facility"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_campus_facility_campus",
        ),
        ForeignKeyConstraint(
            ["organization_id", "campus_id", "building_id"],
            ["campus_building.organization_id", "campus_building.campus_id", "campus_building.id"],
            name="fk_campus_facility_building",
        ),
        ForeignKeyConstraint(
            ["organization_id", "campus_id", "building_id", "floor_id"],
            [
                "campus_floor.organization_id",
                "campus_floor.campus_id",
                "campus_floor.building_id",
                "campus_floor.id",
            ],
            name="fk_campus_facility_floor",
        ),
        UniqueConstraint(
            "organization_id",
            "campus_id",
            "facility_code",
            name="uq_campus_facility_code",
        ),
        UniqueConstraint(
            "organization_id",
            "campus_id",
            "id",
            name="uq_campus_facility_campus_id",
        ),
        CheckConstraint("floor_id IS NULL OR building_id IS NOT NULL", name="floor_requires_building"),
        CheckConstraint("physical_capacity IS NULL OR physical_capacity > 0", name="positive_capacity"),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE', 'RETIRED')", name="status"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(facility_code)) > 0"
            " AND CHAR_LENGTH(TRIM(name)) > 0"
            " AND CHAR_LENGTH(TRIM(facility_type)) > 0",
            name="not_blank",
        ),
        Index("ix_campus_facility_campus_type", "organization_id", "campus_id", "facility_type", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    campus_id: Mapped[int] = mapped_column(ID)
    building_id: Mapped[int | None] = mapped_column(ID)
    floor_id: Mapped[int | None] = mapped_column(ID)
    facility_code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    facility_type: Mapped[str] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(String(500))
    physical_capacity: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
