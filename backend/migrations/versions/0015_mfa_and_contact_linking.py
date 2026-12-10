"""Add mfa_factor and contact_link_challenge tables (AUTH-019, AUTH-020).

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0015"
down_revision: str | Sequence[str] | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS = mysql.VARCHAR(charset="utf8mb4", collation="utf8mb4_nopad_bin", length=24)


def upgrade() -> None:
    op.create_table(
        "mfa_factor",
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
        sa.Column("user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("factor_type", _STATUS, nullable=False),
        sa.Column("status", _STATUS, nullable=False),
        sa.Column("secret_ciphertext", mysql.VARBINARY(length=256), nullable=False),
        sa.Column("last_used_step", mysql.BIGINT(), nullable=True),
        sa.Column("confirmed_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("revoked_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("revocation_reason", sa.String(length=240), nullable=True),
        sa.Column(
            "live_marker",
            mysql.TINYINT(),
            sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True),
            nullable=True,
        ),
        sa.CheckConstraint(
            "status IN ('PENDING_CONFIRMATION', 'ACTIVE', 'REVOKED')",
            name=op.f("ck_mfa_factor_status"),
        ),
        sa.CheckConstraint("factor_type IN ('TOTP')", name=op.f("ck_mfa_factor_factor_type")),
        sa.CheckConstraint(
            "(status = 'ACTIVE' AND confirmed_at IS NOT NULL AND revoked_at IS NULL)"
            " OR (status = 'PENDING_CONFIRMATION' AND confirmed_at IS NULL AND revoked_at IS NULL)"
            " OR (status = 'REVOKED' AND revoked_at IS NOT NULL)",
            name=op.f("ck_mfa_factor_lifecycle"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user_account.id"],
            name=op.f("fk_mfa_factor_user_id_user_account"),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "factor_type", "live_marker", name="uq_mfa_factor_active"),
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
        mariadb_engine="InnoDB",
    )
    op.create_index("ix_mfa_factor_user_status", "mfa_factor", ["user_id", "status"])

    op.create_table(
        "contact_link_challenge",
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
        sa.Column("user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("channel", _STATUS, nullable=False),
        sa.Column("target_value", sa.String(length=254), nullable=False),
        sa.Column("otp_salt", sa.String(length=64), nullable=False),
        sa.Column("otp_hmac", mysql.VARBINARY(length=64), nullable=False),
        sa.Column("status", _STATUS, nullable=False),
        sa.Column("attempts_used", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("max_attempts", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("consumed_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'CONSUMED', 'EXPIRED', 'SUPERSEDED', 'LOCKED')",
            name=op.f("ck_contact_link_challenge_status"),
        ),
        sa.CheckConstraint("channel IN ('EMAIL', 'SMS')", name=op.f("ck_contact_link_challenge_channel")),
        sa.CheckConstraint(
            "(status = 'CONSUMED') = (consumed_at IS NOT NULL)",
            name=op.f("ck_contact_link_challenge_consumed"),
        ),
        sa.CheckConstraint("expires_at > created_at", name=op.f("ck_contact_link_challenge_period")),
        sa.CheckConstraint("max_attempts BETWEEN 1 AND 10", name=op.f("ck_contact_link_challenge_max_attempts")),
        sa.CheckConstraint("attempts_used <= max_attempts", name=op.f("ck_contact_link_challenge_attempts_bound")),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(target_value)) >= 3", name=op.f("ck_contact_link_challenge_target_not_blank")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user_account.id"],
            name=op.f("fk_contact_link_challenge_user_id_user_account"),
        ),
        sa.PrimaryKeyConstraint("id"),
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
        mariadb_engine="InnoDB",
    )
    op.create_index(
        "ix_contact_link_user_channel_status",
        "contact_link_challenge",
        ["user_id", "channel", "status"],
    )
    op.create_index("ix_contact_link_expires", "contact_link_challenge", ["expires_at"])


def downgrade() -> None:
    op.drop_table("contact_link_challenge")
    op.drop_table("mfa_factor")
