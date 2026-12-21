"""SQLAlchemy models for the shared approval engine (TRUST-013)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import INTEGER, VARCHAR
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
        ForeignKeyConstraint(
            ["organization_id", "policy_rule_id"],
            ["approval_policy_rule.organization_id", "approval_policy_rule.id"],
            name="fk_approval_request_policy_rule",
        ),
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
    # 0036: the configured rule that governed this request when it was made (evidence). NULL for
    # requests that predate 0036 or that use a registered server policy; never inferred afterwards.
    policy_rule_id: Mapped[int | None] = mapped_column(ID)


class ApprovalDecision(Created, Base):
    """Append-only decision and execution history for an ``ApprovalRequest``."""

    __tablename__ = "approval_decision"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "approval_request_id"],
            ["approval_request.organization_id", "approval_request.id"],
            name="fk_approval_decision_request",
        ),
        ForeignKeyConstraint(
            ["organization_id", "delegation_id"],
            ["permission_delegation.organization_id", "permission_delegation.id"],
            name="fk_approval_decision_delegation",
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
    delegation_id: Mapped[int | None] = mapped_column(ID)


class ApprovalPolicyRule(Tracked, Base):
    """Configurable Trust or School-specific approval policy rule (SCH-014).

    Zero rules are seeded or activated by default; authorized administrators
    configure and activate rules per School or Trust.
    """

    __tablename__ = "approval_policy_rule"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_approval_policy_rule_school",
        ),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint("is_mandatory = 0 OR scope_type = 'TENANT'", name="mandatory_scope"),
        UniqueConstraint("organization_id", "id", name="uq_approval_policy_rule_org_id"),
        CheckConstraint("required_steps >= 1 AND required_steps <= 3", name="steps"),
        CheckConstraint("validity_hours >= 1 AND validity_hours <= 720", name="validity"),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(rule_code)) > 0 AND CHAR_LENGTH(TRIM(target_kind)) > 0 AND CHAR_LENGTH(TRIM(action_code)) > 0",
            name="not_blank",
        ),
        CheckConstraint(
            "target_kind = UPPER(target_kind) AND action_code = UPPER(action_code)",
            name="canonical_case",
        ),
        Index(
            "ix_approval_policy_lookup",
            "organization_id",
            "scope_type",
            "school_id",
            "target_kind",
            "action_code",
            "status",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    scope_type: Mapped[str] = mapped_column(STATUS)
    school_id: Mapped[int | None] = mapped_column(ID)
    rule_code: Mapped[str] = mapped_column(String(64))
    # NR-03: security discriminators compare case-sensitively in the database exactly as in Python,
    # and are stored only in canonical upper case (CHECK canonical_case).
    target_kind: Mapped[str] = mapped_column(VARCHAR(64, charset="utf8mb4", collation="utf8mb4_nopad_bin"))
    action_code: Mapped[str] = mapped_column(VARCHAR(64, charset="utf8mb4", collation="utf8mb4_nopad_bin"))
    create_permission: Mapped[str] = mapped_column(String(64))
    approve_permission: Mapped[str] = mapped_column(String(64))
    required_steps: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    allow_delegation: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    threshold_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    validity_hours: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=72)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="DRAFT")
    change_reason: Mapped[str] = mapped_column(String(500))
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    # 0036 (004-D-04): a mandatory Trust rule takes precedence over every School rule for the same
    # request type. Set at creation only; the application account cannot update it.
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
