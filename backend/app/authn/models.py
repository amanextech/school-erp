"""External identity bindings, server-side sessions, and user invitations."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import VARBINARY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked

TOKEN_HASH = VARBINARY(64)


class ExternalIdentity(Tracked, Base):
    """Maps a verified external OIDC (issuer, subject) to one ``user_account``."""

    __tablename__ = "external_identity"
    __table_args__ = (
        UniqueConstraint("issuer", "subject", name="uq_external_identity_issuer_subject"),
        UniqueConstraint("user_id", "id", name="uq_external_identity_user"),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
        CheckConstraint("(status = 'REVOKED') = (revoked_at IS NOT NULL)", name="revoked"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(issuer)) > 0 AND CHAR_LENGTH(TRIM(subject)) > 0",
            name="not_blank",
        ),
        Index("ix_external_identity_user", "user_id", "status"),
        TABLE_OPTIONS,
    )

    user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    issuer: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    linked_at: Mapped[datetime] = mapped_column(INSTANT)
    revoked_at: Mapped[datetime | None] = mapped_column(INSTANT)
    revocation_reason: Mapped[str | None] = mapped_column(String(240))


class AuthSession(Tracked, Base):
    """Server-side authentication session; stores only the token's SHA-256 hash."""

    __tablename__ = "auth_session"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_auth_session_token_hash"),
        ForeignKeyConstraint(
            ["user_id", "external_identity_id"],
            ["external_identity.user_id", "external_identity.id"],
            name="fk_auth_session_external_identity",
        ),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
        CheckConstraint("(status = 'REVOKED') = (revoked_at IS NOT NULL)", name="revoked"),
        CheckConstraint("expires_at > issued_at", name="period"),
        Index("ix_auth_session_user_status", "user_id", "status"),
        Index("ix_auth_session_expires", "expires_at"),
        TABLE_OPTIONS,
    )

    user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    external_identity_id: Mapped[int | None] = mapped_column(ID)
    token_hash: Mapped[bytes] = mapped_column(TOKEN_HASH)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    issued_at: Mapped[datetime] = mapped_column(INSTANT)
    last_activity_at: Mapped[datetime] = mapped_column(INSTANT)
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    revoked_at: Mapped[datetime | None] = mapped_column(INSTANT)
    revocation_reason: Mapped[str | None] = mapped_column(String(240))
    mfa_verified_at: Mapped[datetime | None] = mapped_column(INSTANT)
    mfa_method: Mapped[str | None] = mapped_column(String(32))


class UserInvitation(Tracked, Base):
    """Single-use, expiring, tenant-scoped invitation to join an organization."""

    __tablename__ = "user_invitation"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_user_invitation_token_hash"),
        UniqueConstraint("organization_id", "id", name="uq_user_invitation_org_id"),
        ForeignKeyConstraint(
            ["organization_id", "role_id"],
            ["role.organization_id", "role.id"],
            name="fk_user_invitation_role",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_user_invitation_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "invited_by_membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_user_invitation_inviter",
        ),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL)"
            " OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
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
        Index("ix_user_invitation_org_status", "organization_id", "status"),
        Index("ix_user_invitation_email", "organization_id", "invited_email"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    invited_email: Mapped[str] = mapped_column(String(254))
    role_id: Mapped[int] = mapped_column(ID)
    scope_type: Mapped[str] = mapped_column(STATUS)
    school_id: Mapped[int | None] = mapped_column(ID)
    invited_by_membership_id: Mapped[int] = mapped_column(ID)
    token_hash: Mapped[bytes] = mapped_column(TOKEN_HASH)
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    status: Mapped[str] = mapped_column(STATUS, default="PENDING")
    revoked_at: Mapped[datetime | None] = mapped_column(INSTANT)
    revoked_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    accepted_at: Mapped[datetime | None] = mapped_column(INSTANT)
    accepted_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class PasswordCredential(Tracked, Base):
    """Dedicated password credential record linked to ``user_account.id``."""

    __tablename__ = "password_credential"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_password_credential_user"),
        CheckConstraint("CHAR_LENGTH(TRIM(password_hash)) > 0", name="not_blank"),
        TABLE_OPTIONS,
    )

    user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    password_hash: Mapped[str] = mapped_column(String(255))
    algorithm: Mapped[str] = mapped_column(String(32), default="argon2id")
    password_updated_at: Mapped[datetime] = mapped_column(INSTANT)
