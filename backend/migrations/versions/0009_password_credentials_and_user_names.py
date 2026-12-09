"""Add password_credential table and optional first_name/last_name on user_account (AUTH-004).

Existing user accounts are preserved with ``first_name = NULL`` and
``last_name = NULL``. Passwords are stored exclusively in ``password_credential``
as Argon2id hashes, never in ``user_account``.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("user_account", sa.Column("first_name", sa.String(length=100), nullable=True))
    op.add_column("user_account", sa.Column("last_name", sa.String(length=100), nullable=True))
    op.create_check_constraint(
        "ck_user_account_first_name_not_blank",
        "user_account",
        "first_name IS NULL OR CHAR_LENGTH(TRIM(first_name)) > 0",
    )
    op.create_check_constraint(
        "ck_user_account_last_name_not_blank",
        "user_account",
        "last_name IS NULL OR CHAR_LENGTH(TRIM(last_name)) > 0",
    )

    op.create_table(
        "password_credential",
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
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("algorithm", sa.String(length=32), nullable=False),
        sa.Column("password_updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user_account.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", name="uq_password_credential_user"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(password_hash)) > 0", name="ck_password_credential_not_blank"),
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
        mariadb_engine="InnoDB",
    )


def downgrade() -> None:
    op.drop_table("password_credential")
    op.drop_constraint("ck_user_account_last_name_not_blank", "user_account", type_="check")
    op.drop_constraint("ck_user_account_first_name_not_blank", "user_account", type_="check")
    op.drop_column("user_account", "last_name")
    op.drop_column("user_account", "first_name")
