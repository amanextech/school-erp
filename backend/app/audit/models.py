"""The four event tables.

Tenant events always belong to an organization; platform events never need one. The
application identities may only insert, and not the ``id`` or ``occurred_at``
columns, so an event cannot be back-dated or placed over another.

``subject_kind`` / ``subject_id`` point at many tables, so no foreign key can check
them. ``app.audit.events`` builds both from the stored record itself and verifies the
kind and the owning organization.
"""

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
    text,
)
from sqlalchemy.dialects.mysql import CHAR, INTEGER
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS

SUCCESS = "SUCCESS"
DENIED = "DENIED"

_OUTCOME = "outcome IN ('SUCCESS', 'DENIED')"
_ACTOR = "actor_type IN ('USER', 'PLATFORM_OPERATOR', 'SUPPORT', 'SYSTEM', 'UNKNOWN')"
_KNOWN_ACTOR = "actor_type IN ('USER', 'PLATFORM_OPERATOR', 'SUPPORT', 'SYSTEM')"
# No INSERT ... RETURNING: MariaDB would demand INSERT on the returned columns too.
_OPTIONS = {**TABLE_OPTIONS, "implicit_returning": False}


class _Event:
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True, sort_order=-1)
    actor_type: Mapped[str] = mapped_column(STATUS)
    action_code: Mapped[str] = mapped_column(String(100))
    outcome: Mapped[str] = mapped_column(STATUS)
    correlation_id: Mapped[str] = mapped_column(CHAR(36))
    # Always the database clock in UTC, whatever the session's time zone.
    occurred_at: Mapped[datetime] = mapped_column(
        INSTANT, server_default=text("(utc_timestamp(6))"), sort_order=9
    )


class AuditEvent(_Event, Base):
    """A change to a tenant's data, or a use of support access to it."""

    __tablename__ = "audit_event"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"], ["school.organization_id", "school.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "support_grant_id"],
            ["support_access_grant.organization_id", "support_access_grant.id"],
            name="fk_audit_event_support_grant",
        ),
        CheckConstraint(_OUTCOME, name="outcome"),
        CheckConstraint(_KNOWN_ACTOR, name="actor_type"),
        CheckConstraint("(actor_type = 'SYSTEM') = (actor_id IS NULL)", name="actor"),
        CheckConstraint(
            "(actor_type = 'SUPPORT') = (support_grant_id IS NOT NULL)", name="support"
        ),
        Index("ix_audit_event_time", "organization_id", "id"),
        Index("ix_audit_event_school", "organization_id", "school_id", "id"),
        Index("ix_audit_event_subject", "organization_id", "subject_kind", "subject_id"),
        Index("ix_audit_event_correlation", "organization_id", "correlation_id"),
        Index("ix_audit_event_support_grant", "organization_id", "support_grant_id"),
        _OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int | None] = mapped_column(ID)
    actor_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    support_grant_id: Mapped[int | None] = mapped_column(ID)
    subject_kind: Mapped[str] = mapped_column(String(50))
    subject_id: Mapped[int] = mapped_column(ID)
    changes_json: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    # Reserved for the policy engine, which does not exist yet.
    policy_version_id: Mapped[int | None] = mapped_column(ID)


class _Security(_Event):
    category: Mapped[str] = mapped_column(String(40))
    reason_code: Mapped[str] = mapped_column(String(40))
    # Not foreign keys: a refused request may name things that do not exist.
    actor_id: Mapped[int | None] = mapped_column(ID)
    support_grant_id: Mapped[int | None] = mapped_column(ID)
    # How many identical refusals were dropped by rate limiting before this one.
    suppressed_before: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=0)


class SecurityEvent(_Security, Base):
    """A refusal or security-relevant change that the organization may see."""

    __tablename__ = "security_event"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"], ["school.organization_id", "school.id"]
        ),
        CheckConstraint(_OUTCOME, name="outcome"),
        CheckConstraint(_ACTOR, name="actor_type"),
        Index("ix_security_event_time", "organization_id", "id"),
        Index("ix_security_event_school", "organization_id", "school_id", "id"),
        _OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    school_id: Mapped[int | None] = mapped_column(ID)


class PlatformAuditEvent(_Event, Base):
    """A privileged platform operation. Holds no tenant record contents."""

    __tablename__ = "platform_audit_event"
    __table_args__ = (
        CheckConstraint(_OUTCOME, name="outcome"),
        CheckConstraint(_KNOWN_ACTOR, name="actor_type"),
        CheckConstraint("(actor_type = 'SYSTEM') = (actor_id IS NULL)", name="actor"),
        Index("ix_platform_audit_event_organization", "organization_id", "id"),
        Index("ix_platform_audit_event_correlation", "correlation_id"),
        _OPTIONS,
    )

    actor_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    organization_id: Mapped[int | None] = mapped_column(ID, ForeignKey("organization.id"))
    subject_kind: Mapped[str] = mapped_column(String(50))
    subject_id: Mapped[int] = mapped_column(ID)
    changes_json: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))


class PlatformSecurityEvent(_Security, Base):
    """Refusals that belong to no tenant, or that the platform must see."""

    __tablename__ = "platform_security_event"
    __table_args__ = (
        CheckConstraint(_OUTCOME, name="outcome"),
        CheckConstraint(_ACTOR, name="actor_type"),
        Index("ix_platform_security_event_actor", "actor_id", "id"),
        _OPTIONS,
    )

    # As claimed by the request; the organization may not exist.
    requested_organization_id: Mapped[int | None] = mapped_column(ID)
