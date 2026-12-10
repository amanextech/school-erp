"""SQLAlchemy models for the shared approval engine (TRUST-013)."""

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
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Created, Tracked

PENDING = "PENDING"
APPROVED = "APPROVED"
REJECTED = "REJECTED"
CANCELLED = "CANCELLED"
EXPIRED = "EXPIRED"
EXECUTED = "EXECUTED"

APPROVAL_STATUSES = frozenset({PENDING, APPROVED, REJECTED, CANCELLED, EXPIRED})
DECISION_TYPES = frozenset({APPROVED, REJECTED, CANCELLED, EXPIRED, EXECUTED})


class ApprovalRequest(Tracked, Base):
    """Centralized, scope-bound approval request with separation of duties."""

    __tablename__ = "approval_request"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_approval_request_school",
        ),
        UniqueConstraint("organization_id", "id", name="uq_approval_request_org_id"),
        UniqueConstraint("organization_id", "correlation_id", name="uq_approval_request_corr"),
        Index("ix_approval_request_org_status", "organization_id", "status"),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL)"
            " OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED', 'EXPIRED')",
            name="status",
        ),
        CheckConstraint(
            "decided_by_user_id IS NULL OR decided_by_user_id <> requested_by_user_id",
            name="no_self_decision",
        ),
        CheckConstraint(
            "executed_at IS NULL OR status = 'APPROVED'",
            name="executed_only_approved",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(request_type)) > 0 AND CHAR_LENGTH(TRIM(target_kind)) > 0"
            " AND CHAR_LENGTH(TRIM(requested_action)) > 0 AND CHAR_LENGTH(TRIM(reason)) > 0"
            " AND CHAR_LENGTH(TRIM(required_permission)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    scope_type: Mapped[str] = mapped_column(String(16))
    school_id: Mapped[int | None] = mapped_column(ID)
    request_type: Mapped[str] = mapped_column(String(64))
    target_kind: Mapped[str] = mapped_column(String(64))
    target_id: Mapped[int | None] = mapped_column(ID)
    requested_action: Mapped[str] = mapped_column(String(64))
    payload_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(String(500))
    required_permission: Mapped[str] = mapped_column(String(64))
    requested_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    status: Mapped[str] = mapped_column(STATUS, default=PENDING)
    expires_at: Mapped[datetime | None] = mapped_column(INSTANT)
    decided_at: Mapped[datetime | None] = mapped_column(INSTANT)
    decided_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    decision_remarks: Mapped[str | None] = mapped_column(String(500))
    executed_at: Mapped[datetime | None] = mapped_column(INSTANT)
    executed_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    correlation_id: Mapped[str] = mapped_column(String(36))


class ApprovalDecision(Created, Base):
    """Append-only decision and execution history for an ``ApprovalRequest``."""

    __tablename__ = "approval_decision"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "approval_request_id"],
            ["approval_request.organization_id", "approval_request.id"],
            name="fk_approval_decision_request",
        ),
        CheckConstraint(
            "decision IN ('APPROVED', 'REJECTED', 'CANCELLED', 'EXPIRED', 'EXECUTED')",
            name="decision",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    approval_request_id: Mapped[int] = mapped_column(ID)
    actor_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    decision: Mapped[str] = mapped_column(String(24))
    remarks: Mapped[str | None] = mapped_column(String(500))
