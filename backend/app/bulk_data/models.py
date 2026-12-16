"""SQLAlchemy model for SCH-034: Bulk Master Data Import execution history."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked


class BulkImportBatch(Tracked, Base):
    """Idempotent execution log for Bulk Master Data Import (SCH-034)."""

    __tablename__ = "bulk_import_batch"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_bulk_import_school",
        ),
        UniqueConstraint(
            "organization_id",
            "school_id",
            "idempotency_key",
            name="uq_bulk_import_idemp",
        ),
        CheckConstraint("duplicate_mode IN ('FAIL_ON_DUPLICATE', 'SKIP_EXISTING')", name="dup_mode"),
        CheckConstraint("status IN ('COMPLETED', 'FAILED')", name="status"),
        CheckConstraint(
            "total_rows >= 0 AND created_count >= 0 AND updated_count >= 0 AND skipped_count >= 0 AND failed_count >= 0",
            name="counts_nonneg",
        ),
        CheckConstraint("CHAR_LENGTH(TRIM(idempotency_key)) > 0", name="idemp_not_blank"),
        Index("ix_bulk_import_school_entity", "organization_id", "school_id", "entity_type"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    school_id: Mapped[int] = mapped_column(ID)
    idempotency_key: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str] = mapped_column(String(40))
    template_version: Mapped[str] = mapped_column(String(16))
    duplicate_mode: Mapped[str] = mapped_column(String(24))
    file_sha256: Mapped[str] = mapped_column(String(64))
    total_rows: Mapped[int] = mapped_column(Integer)
    created_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_count: Mapped[int] = mapped_column(Integer, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    result_summary_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(STATUS, default="COMPLETED")
    executed_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    executed_at: Mapped[datetime] = mapped_column(INSTANT)
