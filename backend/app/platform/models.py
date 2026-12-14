"""Platform operators, bootstrap, support-access grants, emergency suspension and
recovery."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import BINARY, CHAR, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Created, Tracked

OWNER = "PLATFORM_OWNER"
SUPPORT = "PLATFORM_SUPPORT"
# Emergency suspension of customer accounts. Held only when given explicitly:
# a Platform Owner does not have it by being an owner.
SECURITY = "PLATFORM_SECURITY"
# LEGAL-001 / PRIVACY-001: held only when given explicitly, never implied by ownership.
# Drafting and publishing legal documents are separate roles (one person may be given
# both); handling data-rights requests about platform accounts is a third.
LEGAL_EDITOR = "PLATFORM_LEGAL_EDITOR"
LEGAL_PUBLISHER = "PLATFORM_LEGAL_PUBLISHER"
PRIVACY = "PLATFORM_PRIVACY"
PLATFORM_ROLES = frozenset({OWNER, SUPPORT, SECURITY, LEGAL_EDITOR, LEGAL_PUBLISHER, PRIVACY})

MAX_SUPPORT_DAYS = 7

# A suspension must first be reviewed within this many hours (M1A-CLOSE-01).
REVIEW_HOURS = 24


class PlatformOperator(Tracked, Base):
    __tablename__ = "platform_operator"
    __table_args__ = (
        UniqueConstraint("user_id"),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        TABLE_OPTIONS,
    )

    user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")


class PlatformRoleAssignment(Tracked, Base):
    __tablename__ = "platform_role_assignment"
    __table_args__ = (
        UniqueConstraint(
            "operator_id", "role_code", "live_marker", name="uq_platform_role_assignment_live"
        ),
        CheckConstraint(
            "role_code IN ('PLATFORM_OWNER', 'PLATFORM_SUPPORT', 'PLATFORM_SECURITY',"
            " 'PLATFORM_LEGAL_EDITOR', 'PLATFORM_LEGAL_PUBLISHER', 'PLATFORM_PRIVACY')",
            name="role",
        ),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
        TABLE_OPTIONS,
    )

    operator_id: Mapped[int] = mapped_column(ID, ForeignKey("platform_operator.id"))
    role_code: Mapped[str] = mapped_column(STATUS)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True)
    )


class PlatformBootstrap(Base):
    """A single row: its primary key makes bootstrap one-time."""

    __tablename__ = "platform_bootstrap"
    __table_args__ = (CheckConstraint("id = 1", name="single"), TABLE_OPTIONS)

    id: Mapped[int] = mapped_column(TINYINT, primary_key=True, autoincrement=False)
    operator_id: Mapped[int] = mapped_column(ID, ForeignKey("platform_operator.id"))
    completed_at: Mapped[datetime] = mapped_column(
        INSTANT, server_default=text("CURRENT_TIMESTAMP(6)")
    )


class SupportAccessGrant(Tracked, Base):
    """Temporary, customer-authorized access for one operator (004-F-02)."""

    __tablename__ = "support_access_grant"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"], ["school.organization_id", "school.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "authorized_by_membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_support_access_grant_authorizer",
        ),
        ForeignKeyConstraint(
            ["organization_id", "revoked_by_membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_support_access_grant_revoker",
        ),
        ForeignKeyConstraint(
            ["organization_id", "renews_grant_id"],
            ["support_access_grant.organization_id", "support_access_grant.id"],
            name="fk_support_access_grant_renews",
        ),
        UniqueConstraint("organization_id", "id"),
        Index("ix_support_access_grant_renews", "organization_id", "renews_grant_id"),
        # The request key: a replayed authorization cannot create a second grant.
        UniqueConstraint("organization_id", "correlation_id"),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL)"
            " OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint(
            "expires_at > starts_at AND expires_at <= starts_at + INTERVAL 7 DAY", name="period"
        ),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
        CheckConstraint("(status = 'REVOKED') = (revoked_at IS NOT NULL)", name="revoked"),
        CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason"),
        Index("ix_support_access_grant_operator", "operator_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    scope_type: Mapped[str] = mapped_column(STATUS)
    school_id: Mapped[int | None] = mapped_column(ID)
    operator_id: Mapped[int] = mapped_column(ID, ForeignKey("platform_operator.id"))
    authorized_by_membership_id: Mapped[int] = mapped_column(ID)
    reason: Mapped[str] = mapped_column(String(500))
    starts_at: Mapped[datetime] = mapped_column(INSTANT)
    starts_at_explicit: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    revoked_at: Mapped[datetime | None] = mapped_column(INSTANT)
    revoked_by_membership_id: Mapped[int | None] = mapped_column(ID)
    correlation_id: Mapped[str] = mapped_column(CHAR(36))
    # The earlier grant this one follows. Renewal is always a new record.
    renews_grant_id: Mapped[int | None] = mapped_column(ID)


class SupportAccessGrantAction(Created, Base):
    __tablename__ = "support_access_grant_action"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "grant_id"],
            ["support_access_grant.organization_id", "support_access_grant.id"],
            name="fk_support_access_grant_action_grant",
        ),
        UniqueConstraint(
            "organization_id",
            "grant_id",
            "permission_id",
            name="uq_support_access_grant_action",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    grant_id: Mapped[int] = mapped_column(ID)
    permission_id: Mapped[int] = mapped_column(ID, ForeignKey("permission.id"))


class EmergencySuspension(Tracked, Base):
    """A security emergency stops an account everywhere, without changing it.

    Identity, memberships and role assignments stay as they were, so releasing the
    suspension restores exactly what the customer has granted by then.
    """

    __tablename__ = "emergency_suspension"
    __table_args__ = (
        UniqueConstraint("user_id", "live_marker", name="uq_emergency_suspension_live"),
        CheckConstraint("status IN ('ACTIVE', 'RELEASED')", name="status"),
        CheckConstraint(
            "(status = 'RELEASED') = (released_at IS NOT NULL)"
            " AND (status = 'RELEASED') = (released_by_operator_id IS NOT NULL)"
            " AND (status = 'RELEASED') = (review_note IS NOT NULL)",
            name="released",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(incident_reference)) > 0 AND CHAR_LENGTH(TRIM(reason)) > 0",
            name="justified",
        ),
        # Only suspensions released before reviews existed have no deadline.
        CheckConstraint("review_due_at IS NOT NULL OR status = 'RELEASED'", name="review_due"),
        CheckConstraint(
            "review_due_at IS NULL OR review_due_at <= created_at + INTERVAL 24 HOUR",
            name="review_period",
        ),
        # A release is the decision of a recorded review. With the foreign keys below
        # and the review's own check, the releaser is never the operator who suspended.
        CheckConstraint(
            "status <> 'RELEASED' OR review_due_at IS NULL OR release_review_id IS NOT NULL",
            name="release_reviewed",
        ),
        CheckConstraint(
            "release_review_id IS NULL OR status = 'RELEASED'", name="release_review"
        ),
        UniqueConstraint("id", "suspended_by_operator_id", name="uq_emergency_suspension_by"),
        ForeignKeyConstraint(
            ["release_review_id", "id", "released_by_operator_id"],
            [
                "suspension_review.id",
                "suspension_review.emergency_suspension_id",
                "suspension_review.reviewer_operator_id",
            ],
            name="fk_emergency_suspension_release_review",
            use_alter=True,
        ),
        Index(
            "ix_emergency_suspension_release_review",
            "release_review_id",
            "id",
            "released_by_operator_id",
        ),
        TABLE_OPTIONS,
    )

    # The customer whose incident this is.
    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    incident_reference: Mapped[str] = mapped_column(String(80))
    reason: Mapped[str] = mapped_column(String(500))
    # Withholds the reason from the customer; the suspension itself stays visible.
    confidential: Mapped[bool] = mapped_column(Boolean(create_constraint=False), default=False)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    suspended_by_operator_id: Mapped[int] = mapped_column(
        ID, ForeignKey("platform_operator.id")
    )
    released_at: Mapped[datetime | None] = mapped_column(INSTANT)
    released_by_operator_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("platform_operator.id")
    )
    review_note: Mapped[str | None] = mapped_column(String(500))
    # Fixed at suspension. Passing it releases nothing; it makes the review overdue.
    review_due_at: Mapped[datetime | None] = mapped_column(INSTANT)
    release_review_id: Mapped[int | None] = mapped_column(ID)
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True)
    )


class SuspensionReview(Base):
    """One independent operator's decision on a suspension. Never edited."""

    __tablename__ = "suspension_review"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        ForeignKeyConstraint(
            ["emergency_suspension_id", "suspended_by_operator_id"],
            ["emergency_suspension.id", "emergency_suspension.suspended_by_operator_id"],
            name="fk_suspension_review_suspension",
        ),
        CheckConstraint(
            "reviewer_operator_id <> suspended_by_operator_id", name="independent"
        ),
        CheckConstraint("outcome IN ('CONTINUE', 'RELEASE')", name="outcome"),
        CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason"),
        UniqueConstraint(
            "id",
            "emergency_suspension_id",
            "reviewer_operator_id",
            name="uq_suspension_review_decision",
        ),
        Index(
            "ix_suspension_review_suspension",
            "emergency_suspension_id",
            "suspended_by_operator_id",
        ),
        # No RETURNING: reviewed_at is not insertable by any application account.
        {**TABLE_OPTIONS, "implicit_returning": False},
    )

    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    emergency_suspension_id: Mapped[int] = mapped_column(ID)
    suspended_by_operator_id: Mapped[int] = mapped_column(ID)
    reviewer_operator_id: Mapped[int] = mapped_column(ID, ForeignKey("platform_operator.id"))
    outcome: Mapped[str] = mapped_column(STATUS)
    reason: Mapped[str] = mapped_column(String(500))
    correlation_id: Mapped[str] = mapped_column(CHAR(36))
    reviewed_at: Mapped[datetime] = mapped_column(
        INSTANT, server_default=text("(utc_timestamp(6))")
    )


class RecoveryCase(Tracked, Base):
    """An exceptional request to give an organization back its only administrator.

    Recording and approving it changes nothing about the suspension. Identity cannot
    be verified until Milestone 1B, so the database refuses any other value and there
    is no executed state.
    """

    __tablename__ = "recovery_case"
    __table_args__ = (
        ForeignKeyConstraint(
            ["emergency_suspension_id", "suspended_by_operator_id"],
            ["emergency_suspension.id", "emergency_suspension.suspended_by_operator_id"],
            name="fk_recovery_case_suspension",
        ),
        ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_recovery_case_membership",
        ),
        CheckConstraint("outcome IN ('RESTORE_ADMINISTRATOR', 'REPLACE_ADMINISTRATOR')", name="outcome"),
        CheckConstraint("status IN ('REQUESTED', 'APPROVED', 'REJECTED', 'EXECUTED')", name="status"),
        CheckConstraint(
            "(status = 'REQUESTED') = (decided_by_operator_id IS NULL)"
            " AND (status = 'REQUESTED') = (decided_at IS NULL)"
            " AND (status = 'REQUESTED') = (decision_reason IS NULL)",
            name="decided",
        ),
        CheckConstraint(
            "decided_by_operator_id IS NULL OR"
            " (decided_by_operator_id <> requested_by_operator_id"
            " AND decided_by_operator_id <> suspended_by_operator_id)",
            name="independent",
        ),
        CheckConstraint(
            "identity_status IN ('NOT_VERIFIED', 'VERIFIED')"
            " AND (identity_status = 'VERIFIED') = (identity_evidence_reference IS NOT NULL)",
            name="identity_unverified",
        ),
        CheckConstraint(
            "(status = 'EXECUTED') = (executed_by_operator_id IS NOT NULL AND executed_at IS NOT NULL)",
            name="executed",
        ),
        CheckConstraint(
            "executed_by_operator_id IS NULL OR ("
            "executed_by_operator_id <> suspended_by_operator_id"
            " AND executed_by_operator_id <> requested_by_operator_id)",
            name="executor_independent",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(case_reference)) > 0 AND CHAR_LENGTH(TRIM(justification)) > 0",
            name="justified",
        ),
        UniqueConstraint("organization_id", "id"),
        # A repeated request cannot open a second case under the same reference.
        UniqueConstraint("organization_id", "case_reference", name="uq_recovery_case_reference"),
        UniqueConstraint(
            "emergency_suspension_id",
            "organization_id",
            "live_marker",
            name="uq_recovery_case_live",
        ),
        Index(
            "ix_recovery_case_suspension", "emergency_suspension_id", "suspended_by_operator_id"
        ),
        Index("ix_recovery_case_membership", "organization_id", "membership_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    emergency_suspension_id: Mapped[int] = mapped_column(ID)
    suspended_by_operator_id: Mapped[int] = mapped_column(ID)
    # The suspended administrator. No new person can be named here.
    membership_id: Mapped[int] = mapped_column(ID)
    case_reference: Mapped[str] = mapped_column(String(80))
    justification: Mapped[str] = mapped_column(String(500))
    outcome: Mapped[str] = mapped_column(String(40), default="RESTORE_ADMINISTRATOR")
    status: Mapped[str] = mapped_column(STATUS, default="REQUESTED")
    requested_by_operator_id: Mapped[int] = mapped_column(
        ID, ForeignKey("platform_operator.id")
    )
    decided_by_operator_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("platform_operator.id")
    )
    decided_at: Mapped[datetime | None] = mapped_column(INSTANT)
    decision_reason: Mapped[str | None] = mapped_column(String(500))
    identity_status: Mapped[str] = mapped_column(STATUS, default="NOT_VERIFIED")
    identity_evidence_reference: Mapped[str | None] = mapped_column(String(120))
    executed_by_operator_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("platform_operator.id")
    )
    executed_at: Mapped[datetime | None] = mapped_column(INSTANT)
    execution_expires_at: Mapped[datetime | None] = mapped_column(INSTANT)
    replacement_invitation_id: Mapped[int | None] = mapped_column(ID)
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status <> 'REJECTED', 1, NULL)", persisted=True)
    )


class NotificationObligation(Created, Base):
    """A customer must be told. Delivery is Milestone 1B; nothing here sends."""

    __tablename__ = "notification_obligation"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "emergency_suspension_id",
            "event_type",
            "case_key",
            name="uq_notification_obligation_case_event",
        ),
        ForeignKeyConstraint(
            ["organization_id", "recovery_case_id"],
            ["recovery_case.organization_id", "recovery_case.id"],
            name="fk_notification_obligation_recovery_case",
        ),
        CheckConstraint(
            "event_type IN ('EMERGENCY_SUSPENSION', 'EMERGENCY_RELEASE',"
            " 'RECOVERY_REQUESTED', 'RECOVERY_APPROVED', 'RECOVERY_REJECTED', 'RECOVERY_EXECUTED')",
            name="event_type",
        ),
        Index("ix_notification_obligation_recovery_case", "organization_id", "recovery_case_id"),
        CheckConstraint("recipient_scope IN ('TENANT_ADMINISTRATORS')", name="recipient"),
        CheckConstraint("status IN ('PENDING', 'DELIVERED', 'FAILED')", name="status"),
        CheckConstraint("(status = 'DELIVERED') = (delivered_at IS NOT NULL)", name="delivered"),
        Index("ix_notification_obligation_status", "status", "id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    emergency_suspension_id: Mapped[int] = mapped_column(
        ID, ForeignKey("emergency_suspension.id")
    )
    event_type: Mapped[str] = mapped_column(String(40))
    recovery_case_id: Mapped[int | None] = mapped_column(ID)
    case_key: Mapped[int] = mapped_column(
        ID, Computed("IFNULL(recovery_case_id, 0)", persisted=True), nullable=True
    )
    recipient_scope: Mapped[str] = mapped_column(String(40), default="TENANT_ADMINISTRATORS")
    status: Mapped[str] = mapped_column(STATUS, default="PENDING")
    delivered_at: Mapped[datetime | None] = mapped_column(INSTANT)


class PlatformOperatorInvitation(Tracked, Base):
    """Single-use, 48-hour invitation to onboard a Platform Operator (PLAT-026)."""

    __tablename__ = "platform_operator_invitation"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_platform_op_inv_token_hash"),
        UniqueConstraint(
            "invited_email", "live_email_marker", name="uq_platform_op_inv_live_email"
        ),
        CheckConstraint("status IN ('PENDING', 'ACCEPTED', 'REVOKED')", name="status"),
        CheckConstraint("(status = 'REVOKED') = (revoked_at IS NOT NULL)", name="revoked"),
        CheckConstraint(
            "(status = 'ACCEPTED') = (accepted_at IS NOT NULL)"
            " AND (status = 'ACCEPTED') = (accepted_by_user_id IS NOT NULL)",
            name="accepted",
        ),
        CheckConstraint("expires_at > created_at", name="period"),
        CheckConstraint("CHAR_LENGTH(TRIM(invited_email)) > 0", name="not_blank"),
        CheckConstraint(
            "delivery_status IS NULL OR delivery_status IN ('DISPATCHING', 'DISPATCHED', 'FAILED')",
            name="delivery_status",
        ),
        CheckConstraint("delivery_attempts >= 0", name="delivery_attempts"),
        Index("ix_platform_op_inv_status", "status", "expires_at"),
        Index("ix_platform_op_inv_email", "invited_email"),
        TABLE_OPTIONS,
    )

    invited_email: Mapped[str] = mapped_column(String(254))
    status: Mapped[str] = mapped_column(STATUS, default="PENDING")
    token_hash: Mapped[bytes] = mapped_column(BINARY(32))
    invited_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    accepted_at: Mapped[datetime | None] = mapped_column(INSTANT)
    accepted_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    revoked_at: Mapped[datetime | None] = mapped_column(INSTANT)
    revoked_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    revocation_reason: Mapped[str | None] = mapped_column(String(240))
    replaced_by_invitation_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("platform_operator_invitation.id")
    )
    delivery_status: Mapped[str | None] = mapped_column(String(20))
    delivery_attempts: Mapped[int] = mapped_column(default=0)
    last_delivery_attempt_at: Mapped[datetime | None] = mapped_column(INSTANT)
    last_delivery_error: Mapped[str | None] = mapped_column(String(240))
    live_email_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status = 'PENDING', 1, NULL)", persisted=True)
    )


class PlatformOperatorInvitationRole(Created, Base):
    """Intended Platform roles for a Platform Operator invitation (PLAT-026)."""

    __tablename__ = "platform_operator_invitation_role"
    __table_args__ = (
        UniqueConstraint("invitation_id", "role_code", name="uq_platform_op_inv_role"),
        CheckConstraint(
            "role_code IN ('PLATFORM_OWNER', 'PLATFORM_SUPPORT', 'PLATFORM_SECURITY',"
            " 'PLATFORM_LEGAL_EDITOR', 'PLATFORM_LEGAL_PUBLISHER', 'PLATFORM_PRIVACY')",
            name="role",
        ),
        TABLE_OPTIONS,
    )

    invitation_id: Mapped[int] = mapped_column(
        ID, ForeignKey("platform_operator_invitation.id")
    )
    role_code: Mapped[str] = mapped_column(STATUS)
