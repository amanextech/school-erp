"""Add password_recovery_token table for high-entropy single-use password reset (AUTH-011).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0014"
down_revision: str | Sequence[str] | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS = mysql.VARCHAR(charset="utf8mb4", collation="utf8mb4_nopad_bin", length=24)


def upgrade() -> None:
    op.create_table(
        "password_recovery_token",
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
        sa.Column("token_hash", mysql.VARBINARY(length=64), nullable=False),
        sa.Column("status", _STATUS, nullable=False),
        sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("cooldown_until", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("consumed_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'CONSUMED', 'EXPIRED', 'SUPERSEDED')",
            name=op.f("ck_password_recovery_token_status"),
        ),
        sa.CheckConstraint(
            "channel IN ('EMAIL', 'SMS')",
            name=op.f("ck_password_recovery_token_channel"),
        ),
        sa.CheckConstraint(
            "(status = 'CONSUMED') = (consumed_at IS NOT NULL)",
            name=op.f("ck_password_recovery_token_consumed"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name=op.f("ck_password_recovery_token_period"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user_account.id"],
            name=op.f("fk_password_recovery_token_user_id_user_account"),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_password_recovery_token_hash"),
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
        mariadb_engine="InnoDB",
    )
    op.create_index(
        "ix_password_recovery_user_status",
        "password_recovery_token",
        ["user_id", "status"],
    )
    op.create_index(
        "ix_password_recovery_expires",
        "password_recovery_token",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_table("password_recovery_token")
