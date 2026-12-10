"""Add mobile_otp_challenge table for single-use keyed-HMAC OTP verification (AUTH-007).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS = mysql.VARCHAR(charset="utf8mb4", collation="utf8mb4_nopad_bin", length=24)


def upgrade() -> None:
    op.create_table(
        "mobile_otp_challenge",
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
        sa.Column("mobile_number", sa.String(length=20), nullable=False),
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
            name=op.f("ck_mobile_otp_challenge_status"),
        ),
        sa.CheckConstraint(
            "purpose IN ('REGISTRATION', 'LOGIN')",
            name=op.f("ck_mobile_otp_challenge_purpose"),
        ),
        sa.CheckConstraint(
            "(status = 'CONSUMED') = (consumed_at IS NOT NULL)",
            name=op.f("ck_mobile_otp_challenge_consumed"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name=op.f("ck_mobile_otp_challenge_period"),
        ),
        sa.CheckConstraint(
            "max_attempts BETWEEN 1 AND 10",
            name=op.f("ck_mobile_otp_challenge_max_attempts"),
        ),
        sa.CheckConstraint(
            "attempts_used <= max_attempts",
            name=op.f("ck_mobile_otp_challenge_attempts_bound"),
        ),
        sa.CheckConstraint(
            "(purpose = 'REGISTRATION' AND registration_intent_id IS NOT NULL AND user_id IS NULL)"
            " OR (purpose = 'LOGIN' AND registration_intent_id IS NULL)",
            name=op.f("ck_mobile_otp_challenge_purpose_binding"),
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(mobile_number) BETWEEN 8 AND 16 AND LEFT(mobile_number, 1) = '+'",
            name=op.f("ck_mobile_otp_challenge_mobile_e164"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user_account.id"],
            name=op.f("fk_mobile_otp_challenge_user_id_user_account"),
        ),
        sa.ForeignKeyConstraint(
            ["registration_intent_id"],
            ["mobile_registration_intent.id"],
            name=op.f("fk_mobile_otp_challenge_registration_intent_id_mobile_registration_intent"),
        ),
        sa.PrimaryKeyConstraint("id"),
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
        mariadb_engine="InnoDB",
    )
    op.create_index(
        "ix_mobile_otp_purpose_mobile_status",
        "mobile_otp_challenge",
        ["purpose", "mobile_number", "status"],
    )
    op.create_index(
        "ix_mobile_otp_intent",
        "mobile_otp_challenge",
        ["registration_intent_id", "status"],
    )
    op.create_index(
        "ix_mobile_otp_expires",
        "mobile_otp_challenge",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_table("mobile_otp_challenge")
