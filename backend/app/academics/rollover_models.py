"""SQLAlchemy model for SCH-032: Academic Year Rollover execution history."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked


class AcademicRolloverRun(Tracked, Base):
    """Idempotent execution log for Academic Year Rollover & Configuration Cloning (SCH-032)."""

    __tablename__ = "academic_rollover_run"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id", "source_academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_rollover_src_year",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "source_config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_rollover_src_cfg",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "destination_academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_rollover_dst_year",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id", "destination_config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_rollover_dst_cfg",
        ),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "idempotency_key",
            name="uq_acad_rollover_idemp",
        ),
        CheckConstraint("status IN ('COMPLETED', 'FAILED')", name="status"),
        CheckConstraint("CHAR_LENGTH(TRIM(idempotency_key)) > 0", name="idemp_not_blank"),
        Index("ix_acad_rollover_school_year", "organization_id", "school_id", "source_academic_year_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    idempotency_key: Mapped[str] = mapped_column(String(64))
    source_academic_year_id: Mapped[int] = mapped_column(ID)
    source_config_id: Mapped[int] = mapped_column(ID)
    destination_academic_year_id: Mapped[int] = mapped_column(ID)
    destination_config_id: Mapped[int] = mapped_column(ID)
    selected_categories_json: Mapped[list[str]] = mapped_column(JSON)
    diagnostics_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(STATUS, default="COMPLETED")
    executed_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    executed_at: Mapped[datetime] = mapped_column(INSTANT)
