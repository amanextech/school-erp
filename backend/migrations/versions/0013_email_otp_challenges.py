"""Add email_otp_challenge table for single-use keyed-HMAC email OTP verification (AUTH-009).

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS = mysql.VARCHAR(charset="utf8mb4", collation="utf8mb4_nopad_bin", length=24)


def upgrade() -> None:
    op.create_table(
        "email_otp_challenge",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("purpose", _STATUS, nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("registration_intent_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("otp_salt", sa.String(length=64), nullable=False),
        sa.Column("otp_hmac", mysql.VARBINARY(length=64), nullable=False),
        sa.Column("status", _STATUS, nullable=False),
        sa.Column("attempts_used", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("max_attempts", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("resend_available_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("consumed_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'CONSUMED', 'EXPIRED', 'SUPERSEDED', 'LOCKED')",
            name=op.f("ck_email_otp_challenge_status"),
        ),
        sa.CheckConstraint(
            "purpose IN ('REGISTRATION', 'LOGIN')",
            name=op.f("ck_email_otp_challenge_purpose"),
        ),
        sa.CheckConstraint(
            "(status = 'CONSUMED') = (consumed_at IS NOT NULL)",
            name=op.f("ck_email_otp_challenge_consumed"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name=op.f("ck_email_otp_challenge_period"),
        ),
        sa.CheckConstraint(
            "max_attempts BETWEEN 1 AND 10",
            name=op.f("ck_email_otp_challenge_max_attempts"),
        ),
        sa.CheckConstraint(
            "attempts_used <= max_attempts",
            name=op.f("ck_email_otp_challenge_attempts_bound"),
        ),
        sa.CheckConstraint(
            "(purpose = 'REGISTRATION' AND registration_intent_id IS NOT NULL AND user_id IS NULL)"
            " OR (purpose = 'LOGIN' AND registration_intent_id IS NULL)",
            name=op.f("ck_email_otp_challenge_purpose_binding"),
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(email)) >= 3 AND INSTR(email, '@') > 1",
            name=op.f("ck_email_otp_challenge_email_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user_account.id"],
            name=op.f("fk_email_otp_challenge_user_id_user_account"),
        ),
        sa.ForeignKeyConstraint(
            ["registration_intent_id"],
            ["email_registration_intent.id"],
            name=op.f("fk_email_otp_challenge_registration_intent_id_email_registration_intent"),
        ),
        sa.PrimaryKeyConstraint("id"),
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
        mariadb_engine="InnoDB",
    )
    op.create_index(
        "ix_email_otp_purpose_email_status",
        "email_otp_challenge",
        ["purpose", "email", "status"],
    )
    op.create_index(
        "ix_email_otp_intent",
        "email_otp_challenge",
        ["registration_intent_id", "status"],
    )
    op.create_index(
        "ix_email_otp_expires",
        "email_otp_challenge",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_table("email_otp_challenge")
