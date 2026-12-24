"""External identity bindings, server-side sessions, and user invitations."""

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
from sqlalchemy.dialects.mysql import INTEGER, VARBINARY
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
        UniqueConstraint("user_id", "id", name="uq_auth_session_user_id"),
        ForeignKeyConstraint(
            ["user_id", "external_identity_id"],
            ["external_identity.user_id", "external_identity.id"],
            name="fk_auth_session_external_identity",
        ),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
        CheckConstraint("(status = 'REVOKED') = (revoked_at IS NOT NULL)", name="revoked"),
        CheckConstraint("expires_at > issued_at", name="period"),
        CheckConstraint(
            "auth_method IS NULL OR auth_method IN"
            " ('PASSWORD', 'MOBILE_OTP', 'EMAIL_OTP', 'EXTERNAL_IDP')",
            name="auth_method",
        ),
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
    # Authoritative evidence of the last successful live credential proof (password or a
    # verified-contact OTP) on this session; login time itself is ``issued_at``.
    # NULL = never re-proved.
    last_reauthenticated_at: Mapped[datetime | None] = mapped_column(INSTANT)
    # How the session was established: PASSWORD, MOBILE_OTP, EMAIL_OTP or EXTERNAL_IDP.
    # NULL only for sessions issued before migration 0016.
    auth_method: Mapped[str | None] = mapped_column(String(24))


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
        CheckConstraint(
            "invited_by_membership_id IS NOT NULL OR invited_by_user_id IS NOT NULL",
            name="inviter",
        ),
        Index("ix_user_invitation_org_status", "organization_id", "status"),
        CheckConstraint("(invited_email IS NULL) <> (invited_mobile IS NULL)", name="one_contact"),
        Index("ix_user_invitation_email", "organization_id", "invited_email"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    # Exactly one of the two: who the invitation is for.
    invited_email: Mapped[str | None] = mapped_column(String(254))
    invited_mobile: Mapped[str | None] = mapped_column(String(20))
    role_id: Mapped[int] = mapped_column(ID)
    scope_type: Mapped[str] = mapped_column(STATUS)
    school_id: Mapped[int | None] = mapped_column(ID)
    invited_by_membership_id: Mapped[int | None] = mapped_column(ID)
    # Set when a platform operator (who has no membership) issued the invitation.
    invited_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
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


class MobileRegistrationIntent(Tracked, Base):
    """Expiring pending mobile registration before OTP verification (AUTH-006/007)."""

    __tablename__ = "mobile_registration_intent"
    __table_args__ = (
        UniqueConstraint("intent_token_hash", name="uq_mobile_reg_intent_token_hash"),
        CheckConstraint(
            "status IN ('PENDING_OTP', 'COMPLETED', 'EXPIRED', 'CANCELLED')",
            name="status",
        ),
        CheckConstraint(
            "(status = 'COMPLETED') = (completed_at IS NOT NULL AND completed_user_id IS NOT NULL)",
            name="completed",
        ),
        CheckConstraint("expires_at > created_at", name="period"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(first_name)) > 0 AND CHAR_LENGTH(TRIM(last_name)) > 0",
            name="names_not_blank",
        ),
        CheckConstraint(
            "CHAR_LENGTH(mobile_number) BETWEEN 8 AND 16 AND LEFT(mobile_number, 1) = '+'",
            name="mobile_e164",
        ),
        Index("ix_mobile_reg_intent_mobile_status", "mobile_number", "status"),
        Index("ix_mobile_reg_intent_expires", "expires_at"),
        TABLE_OPTIONS,
    )

    intent_token_hash: Mapped[bytes] = mapped_column(TOKEN_HASH)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    mobile_number: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(STATUS, default="PENDING_OTP")
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    completed_at: Mapped[datetime | None] = mapped_column(INSTANT)
    completed_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    otp_challenge_id: Mapped[int | None] = mapped_column(ID)
    # Legal document versions acknowledged before the contact was collected
    # (PRIVACY-LEGAL-001-BE): recorded against the account when it is created.
    legal_acceptance_json: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON(none_as_null=True)
    )


class MobileOtpChallenge(Tracked, Base):
    """Single-use, keyed-HMAC OTP challenge bound to purpose and E.164 mobile (AUTH-007)."""

    __tablename__ = "mobile_otp_challenge"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'CONSUMED', 'EXPIRED', 'SUPERSEDED', 'LOCKED')",
            name="status",
        ),
        CheckConstraint(
            "purpose IN ('REGISTRATION', 'LOGIN', 'REAUTH', 'PASSWORD_CHANGE', 'INVITATION')",
            name="purpose"
        ),
        CheckConstraint("(status = 'CONSUMED') = (consumed_at IS NOT NULL)", name="consumed"),
        CheckConstraint("expires_at > created_at", name="period"),
        CheckConstraint("max_attempts BETWEEN 1 AND 10", name="max_attempts"),
        CheckConstraint("attempts_used <= max_attempts", name="attempts_bound"),
        CheckConstraint(
            "(purpose = 'REGISTRATION' AND registration_intent_id IS NOT NULL AND user_id IS NULL"
            " AND session_id IS NULL)"
            " OR (purpose = 'LOGIN' AND registration_intent_id IS NULL AND session_id IS NULL)"
            " OR (purpose IN ('REAUTH', 'PASSWORD_CHANGE', 'INVITATION')"
            " AND registration_intent_id IS NULL"
            " AND user_id IS NOT NULL AND session_id IS NOT NULL)",
            name="purpose_binding",
        ),
        CheckConstraint(
            "CHAR_LENGTH(mobile_number) BETWEEN 8 AND 16 AND LEFT(mobile_number, 1) = '+'",
            name="mobile_e164",
        ),
        Index("ix_mobile_otp_purpose_mobile_status", "purpose", "mobile_number", "status"),
        Index("ix_mobile_otp_intent", "registration_intent_id", "status"),
        Index("ix_mobile_otp_expires", "expires_at"),
        TABLE_OPTIONS,
    )

    purpose: Mapped[str] = mapped_column(STATUS)
    mobile_number: Mapped[str] = mapped_column(String(20))
    user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    registration_intent_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("mobile_registration_intent.id")
    )
    # Set only for REAUTH and PASSWORD_CHANGE codes: usable by that session alone.
    session_id: Mapped[int | None] = mapped_column(ID, ForeignKey("auth_session.id"))
    otp_salt: Mapped[str] = mapped_column(String(64))
    otp_hmac: Mapped[bytes] = mapped_column(TOKEN_HASH)
    status: Mapped[str] = mapped_column(STATUS, default="PENDING")
    attempts_used: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=0)
    max_attempts: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=5)
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    resend_available_at: Mapped[datetime] = mapped_column(INSTANT)
    consumed_at: Mapped[datetime | None] = mapped_column(INSTANT)


class EmailRegistrationIntent(Tracked, Base):
    """Expiring pending email registration before OTP verification (AUTH-008/009)."""

    __tablename__ = "email_registration_intent"
    __table_args__ = (
        UniqueConstraint("intent_token_hash", name="uq_email_reg_intent_token_hash"),
        CheckConstraint(
            "status IN ('PENDING_OTP', 'COMPLETED', 'EXPIRED', 'CANCELLED')",
            name="status",
        ),
        CheckConstraint(
            "(status = 'COMPLETED') = (completed_at IS NOT NULL AND completed_user_id IS NOT NULL)",
            name="completed",
        ),
        CheckConstraint("expires_at > created_at", name="period"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(first_name)) > 0 AND CHAR_LENGTH(TRIM(last_name)) > 0",
            name="names_not_blank",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(email)) >= 3 AND INSTR(email, '@') > 1",
            name="email_not_blank",
        ),
        Index("ix_email_reg_intent_email_status", "email", "status"),
        Index("ix_email_reg_intent_expires", "expires_at"),
        TABLE_OPTIONS,
    )

    intent_token_hash: Mapped[bytes] = mapped_column(TOKEN_HASH)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254))
    status: Mapped[str] = mapped_column(STATUS, default="PENDING_OTP")
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    completed_at: Mapped[datetime | None] = mapped_column(INSTANT)
    completed_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    otp_challenge_id: Mapped[int | None] = mapped_column(ID)
    # Legal document versions acknowledged before the contact was collected
    # (PRIVACY-LEGAL-001-BE): recorded against the account when it is created.
    legal_acceptance_json: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON(none_as_null=True)
    )


class EmailOtpChallenge(Tracked, Base):
    """Single-use, keyed-HMAC OTP challenge bound to purpose and normalized email (AUTH-009)."""

    __tablename__ = "email_otp_challenge"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'CONSUMED', 'EXPIRED', 'SUPERSEDED', 'LOCKED')",
            name="status",
        ),
        CheckConstraint(
            "purpose IN ('REGISTRATION', 'LOGIN', 'REAUTH', 'PASSWORD_CHANGE')", name="purpose"
        ),
        CheckConstraint("(status = 'CONSUMED') = (consumed_at IS NOT NULL)", name="consumed"),
        CheckConstraint("expires_at > created_at", name="period"),
        CheckConstraint("max_attempts BETWEEN 1 AND 10", name="max_attempts"),
        CheckConstraint("attempts_used <= max_attempts", name="attempts_bound"),
        CheckConstraint(
            "(purpose = 'REGISTRATION' AND registration_intent_id IS NOT NULL AND user_id IS NULL"
            " AND session_id IS NULL)"
            " OR (purpose = 'LOGIN' AND registration_intent_id IS NULL AND session_id IS NULL)"
            " OR (purpose IN ('REAUTH', 'PASSWORD_CHANGE') AND registration_intent_id IS NULL"
            " AND user_id IS NOT NULL AND session_id IS NOT NULL)",
            name="purpose_binding",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(email)) >= 3 AND INSTR(email, '@') > 1",
            name="email_not_blank",
        ),
        Index("ix_email_otp_purpose_email_status", "purpose", "email", "status"),
        Index("ix_email_otp_intent", "registration_intent_id", "status"),
        Index("ix_email_otp_expires", "expires_at"),
        TABLE_OPTIONS,
    )

    purpose: Mapped[str] = mapped_column(STATUS)
    email: Mapped[str] = mapped_column(String(254))
    user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    registration_intent_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("email_registration_intent.id")
    )
    # Set only for REAUTH and PASSWORD_CHANGE codes: usable by that session alone.
    session_id: Mapped[int | None] = mapped_column(ID, ForeignKey("auth_session.id"))
    otp_salt: Mapped[str] = mapped_column(String(64))
    otp_hmac: Mapped[bytes] = mapped_column(TOKEN_HASH)
    status: Mapped[str] = mapped_column(STATUS, default="PENDING")
    attempts_used: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=0)
    max_attempts: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=5)
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    resend_available_at: Mapped[datetime] = mapped_column(INSTANT)
    consumed_at: Mapped[datetime | None] = mapped_column(INSTANT)


class PasswordRecoveryToken(Tracked, Base):
    """High-entropy, single-use password reset token bound to a UserAccount (AUTH-011)."""

    __tablename__ = "password_recovery_token"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_password_recovery_token_hash"),
        CheckConstraint(
            "status IN ('PENDING', 'CONSUMED', 'EXPIRED', 'SUPERSEDED')",
            name="status",
        ),
        CheckConstraint("channel IN ('EMAIL', 'SMS')", name="channel"),
        CheckConstraint("(status = 'CONSUMED') = (consumed_at IS NOT NULL)", name="consumed"),
        CheckConstraint("expires_at > created_at", name="period"),
        CheckConstraint("method IN ('LINK', 'CODE')", name="method"),
        Index("ix_password_recovery_user_status", "user_id", "status"),
        Index("ix_password_recovery_expires", "expires_at"),
        TABLE_OPTIONS,
    )

    user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    channel: Mapped[str] = mapped_column(STATUS)
    token_hash: Mapped[bytes] = mapped_column(TOKEN_HASH)
    status: Mapped[str] = mapped_column(STATUS, default="PENDING")
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    cooldown_until: Mapped[datetime] = mapped_column(INSTANT)
    consumed_at: Mapped[datetime | None] = mapped_column(INSTANT)
    # AUTH-034: a CODE recovery becomes a short-lived reset token once its code is proved.
    method: Mapped[str] = mapped_column(STATUS, default="LINK", server_default="LINK")
    otp_salt: Mapped[str | None] = mapped_column(String(64))
    otp_hmac: Mapped[bytes | None] = mapped_column(TOKEN_HASH)
    attempts_used: Mapped[int] = mapped_column(
        INTEGER(unsigned=True), default=0, server_default="0"
    )


class ContactLinkChallenge(Tracked, Base):
    """Single-use, keyed-HMAC OTP challenge to verify and link email/mobile (AUTH-020)."""

    __tablename__ = "contact_link_challenge"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'CONSUMED', 'EXPIRED', 'SUPERSEDED', 'LOCKED')",
            name="status",
        ),
        CheckConstraint("channel IN ('EMAIL', 'SMS')", name="channel"),
        CheckConstraint("(status = 'CONSUMED') = (consumed_at IS NOT NULL)", name="consumed"),
        CheckConstraint("expires_at > created_at", name="period"),
        CheckConstraint("max_attempts BETWEEN 1 AND 10", name="max_attempts"),
        CheckConstraint("attempts_used <= max_attempts", name="attempts_bound"),
        CheckConstraint("CHAR_LENGTH(TRIM(target_value)) >= 3", name="target_not_blank"),
        Index("ix_contact_link_user_channel_status", "user_id", "channel", "status"),
        Index("ix_contact_link_expires", "expires_at"),
        TABLE_OPTIONS,
    )

    user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    channel: Mapped[str] = mapped_column(STATUS)
    target_value: Mapped[str] = mapped_column(String(254))
    otp_salt: Mapped[str] = mapped_column(String(64))
    otp_hmac: Mapped[bytes] = mapped_column(TOKEN_HASH)
    status: Mapped[str] = mapped_column(STATUS, default="PENDING")
    attempts_used: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=0)
    max_attempts: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=5)
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    consumed_at: Mapped[datetime | None] = mapped_column(INSTANT)


class TransactionalOutbox(Tracked, Base):
    """AUTH-032: a durable message that carries no code, link or password."""

    __tablename__ = "transactional_outbox"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_transactional_outbox_dedupe_key"),
        CheckConstraint("kind IN ('SECURITY_NOTICE', 'INVITATION', 'ALERT')", name="kind"),
        CheckConstraint("channel IN ('EMAIL', 'SMS')", name="channel"),
        CheckConstraint(
            "status IN ('PENDING', 'SENDING', 'SENT', 'FAILED', 'EXPIRED')", name="status"
        ),
        Index("ix_transactional_outbox_due", "status", "next_attempt_at"),
        TABLE_OPTIONS,
    )

    kind: Mapped[str] = mapped_column(STATUS)
    channel: Mapped[str] = mapped_column(STATUS)
    event: Mapped[str] = mapped_column(String(60))
    destination: Mapped[str] = mapped_column(String(254))
    user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    status: Mapped[str] = mapped_column(STATUS, default="PENDING")
    attempts: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(INSTANT)
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    last_outcome: Mapped[str | None] = mapped_column(String(40))
    dedupe_key: Mapped[str | None] = mapped_column(String(120))


class AccountActivation(Tracked, Base):
    """AUTH-033: proof of control of an invited address, before an account exists."""

    __tablename__ = "account_activation"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_account_activation_token_hash"),
        CheckConstraint(
            "status IN ('PENDING', 'CONSUMED', 'EXPIRED', 'SUPERSEDED', 'LOCKED')", name="status"
        ),
        CheckConstraint(
            "(invitation_id IS NULL) <> (operator_invitation_id IS NULL)", name="one_invitation"
        ),
        CheckConstraint("(status = 'CONSUMED') = (consumed_at IS NOT NULL)", name="consumed"),
        CheckConstraint("(email IS NULL) <> (mobile IS NULL)", name="one_contact"),
        Index("ix_account_activation_email", "email", "status"),
        Index("ix_account_activation_mobile", "mobile", "status"),
        TABLE_OPTIONS,
    )

    invitation_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_invitation.id"))
    operator_invitation_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("platform_operator_invitation.id")
    )
    email: Mapped[str | None] = mapped_column(String(254))
    mobile: Mapped[str | None] = mapped_column(String(20))
    token_hash: Mapped[bytes] = mapped_column(TOKEN_HASH)
    otp_salt: Mapped[str] = mapped_column(String(64))
    otp_hmac: Mapped[bytes] = mapped_column(TOKEN_HASH)
    status: Mapped[str] = mapped_column(STATUS, default="PENDING")
    attempts_used: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=0)
    code_expires_at: Mapped[datetime] = mapped_column(INSTANT)
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    cooldown_until: Mapped[datetime] = mapped_column(INSTANT)
    consumed_at: Mapped[datetime | None] = mapped_column(INSTANT)


class AccountRecoveryCase(Tracked, Base):
    """AUTH-034: two-person recovery of an account that has no verified contact."""

    __tablename__ = "account_recovery_case"
    __table_args__ = (
        UniqueConstraint("case_number", name="uq_account_recovery_case_case_number"),
        CheckConstraint(
            "status IN ('REQUESTED', 'VERIFIED', 'APPROVED', 'COMPLETED', 'CANCELLED')",
            name="status",
        ),
        CheckConstraint(
            "approved_by_user_id IS NULL OR (initiated_by_user_id IS NOT NULL"
            " AND approved_by_user_id <> initiated_by_user_id AND approved_by_user_id <> user_id)",
            name="separation",
        ),
        CheckConstraint(
            "initiated_by_user_id IS NULL OR initiated_by_user_id <> user_id", name="not_self"
        ),
        CheckConstraint(
            "status NOT IN ('APPROVED', 'COMPLETED') OR approved_at IS NOT NULL", name="approved"
        ),
        Index("ix_account_recovery_case_user", "user_id", "status"),
        TABLE_OPTIONS,
    )

    case_number: Mapped[str] = mapped_column(String(12))
    user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    organization_id: Mapped[int | None] = mapped_column(ID, ForeignKey("organization.id"))
    secret_hash: Mapped[bytes] = mapped_column(TOKEN_HASH)
    status: Mapped[str] = mapped_column(STATUS, default="REQUESTED")
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    initiated_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    identity_method: Mapped[str | None] = mapped_column(STATUS)
    evidence_reference: Mapped[str | None] = mapped_column(String(80))
    approved_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    approved_at: Mapped[datetime | None] = mapped_column(INSTANT)
    completed_at: Mapped[datetime | None] = mapped_column(INSTANT)
