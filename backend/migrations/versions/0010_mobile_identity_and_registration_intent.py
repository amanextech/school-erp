"""Add mobile identity columns to user_account and mobile_registration_intent table (AUTH-006).

Adds optional E.164 ``mobile_number``, ``mobile_verified_at``, and persisted
``verified_mobile`` uniqueness on ``user_account``, plus the expiring
``mobile_registration_intent`` table for pending registrations prior to
AUTH-007 OTP verification.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS = mysql.VARCHAR(charset="utf8mb4", collation="utf8mb4_nopad_bin", length=24)


def upgrade() -> None:
    op.add_column("user_account", sa.Column("mobile_number", sa.String(length=20), nullable=True))
    op.add_column(
        "user_account", sa.Column("mobile_verified_at", mysql.DATETIME(fsp=6), nullable=True)
    )
    op.add_column(
        "user_account",
        sa.Column(
            "verified_mobile",
            sa.String(length=20),
            sa.Computed("IF(mobile_verified_at IS NULL, NULL, mobile_number)", persisted=True),
            nullable=True,
        ),
    )
    op.create_unique_constraint(
        "uq_user_account_verified_mobile", "user_account", ["verified_mobile"]
    )
    op.create_check_constraint(
        "ck_user_account_mobile_e164",
        "user_account",
        "mobile_number IS NULL OR (CHAR_LENGTH(mobile_number) BETWEEN 8 AND 16 AND LEFT(mobile_number, 1) = '+')",
    )
    op.create_check_constraint(
        "ck_user_account_mobile_verified_requires_number",
        "user_account",
        "mobile_verified_at IS NULL OR mobile_number IS NOT NULL",
    )

    op.create_table(
        "mobile_registration_intent",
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
        sa.Column("mobile_number", sa.String(length=20), nullable=False),
        sa.Column("status", _STATUS, nullable=False),
        sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("completed_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("completed_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("otp_challenge_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING_OTP', 'COMPLETED', 'EXPIRED', 'CANCELLED')",
            name=op.f("ck_mobile_registration_intent_status"),
        ),
        sa.CheckConstraint(
            "(status = 'COMPLETED') = (completed_at IS NOT NULL AND completed_user_id IS NOT NULL)",
            name=op.f("ck_mobile_registration_intent_completed"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name=op.f("ck_mobile_registration_intent_period"),
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(first_name)) > 0 AND CHAR_LENGTH(TRIM(last_name)) > 0",
            name=op.f("ck_mobile_registration_intent_names_not_blank"),
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(mobile_number) BETWEEN 8 AND 16 AND LEFT(mobile_number, 1) = '+'",
            name=op.f("ck_mobile_registration_intent_mobile_e164"),
        ),
        sa.ForeignKeyConstraint(
            ["completed_user_id"],
            ["user_account.id"],
            name=op.f("fk_mobile_registration_intent_completed_user_id_user_account"),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("intent_token_hash", name="uq_mobile_reg_intent_token_hash"),
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
        mariadb_engine="InnoDB",
    )
    op.create_index(
        "ix_mobile_reg_intent_mobile_status",
        "mobile_registration_intent",
        ["mobile_number", "status"],
    )
    op.create_index(
        "ix_mobile_reg_intent_expires",
        "mobile_registration_intent",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_mobile_reg_intent_expires", table_name="mobile_registration_intent")
    op.drop_index("ix_mobile_reg_intent_mobile_status", table_name="mobile_registration_intent")
    op.drop_table("mobile_registration_intent")

    op.drop_constraint(
        "ck_user_account_mobile_verified_requires_number", "user_account", type_="check"
    )
    op.drop_constraint("ck_user_account_mobile_e164", "user_account", type_="check")
    op.drop_constraint("uq_user_account_verified_mobile", "user_account", type_="unique")
    op.drop_column("user_account", "verified_mobile")
    op.drop_column("user_account", "mobile_verified_at")
    op.drop_column("user_account", "mobile_number")
