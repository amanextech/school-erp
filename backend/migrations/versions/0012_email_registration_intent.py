"""Add email_registration_intent table for pending email registration (AUTH-008).

Reuses existing ``user_account.login_email``, ``email_verified_at``, and
``verified_email`` uniqueness without modifying ``user_account``.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0012"
down_revision: str | Sequence[str] | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS = mysql.VARCHAR(charset="utf8mb4", collation="utf8mb4_nopad_bin", length=24)


def upgrade() -> None:
    op.create_table(
        "email_registration_intent",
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
        sa.Column("intent_token_hash", mysql.VARBINARY(length=64), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=False),
        sa.Column("last_name", sa.String(length=100), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("status", _STATUS, nullable=False),
        sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("completed_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("completed_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("otp_challenge_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING_OTP', 'COMPLETED', 'EXPIRED', 'CANCELLED')",
            name=op.f("ck_email_registration_intent_status"),
        ),
        sa.CheckConstraint(
            "(status = 'COMPLETED') = (completed_at IS NOT NULL AND completed_user_id IS NOT NULL)",
            name=op.f("ck_email_registration_intent_completed"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name=op.f("ck_email_registration_intent_period"),
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(first_name)) > 0 AND CHAR_LENGTH(TRIM(last_name)) > 0",
            name=op.f("ck_email_registration_intent_names_not_blank"),
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(email)) >= 3 AND INSTR(email, '@') > 1",
            name=op.f("ck_email_registration_intent_email_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["completed_user_id"],
            ["user_account.id"],
            name=op.f("fk_email_registration_intent_completed_user_id_user_account"),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("intent_token_hash", name="uq_email_reg_intent_token_hash"),
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
        mariadb_engine="InnoDB",
    )
    op.create_index(
        "ix_email_reg_intent_email_status",
        "email_registration_intent",
        ["email", "status"],
    )
    op.create_index(
        "ix_email_reg_intent_expires",
        "email_registration_intent",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_table("email_registration_intent")
