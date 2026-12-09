"""Add optional, unique, normalized username to user_account (AUTH-002).

Existing user accounts are preserved with ``username = NULL``.
Non-null usernames are enforced as lowercase 3-32 characters and globally
unique across the platform.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("user_account", sa.Column("username", sa.String(length=32), nullable=True))
    op.create_unique_constraint("uq_user_account_username", "user_account", ["username"])
    op.create_check_constraint(
        "ck_user_account_username_format",
        "user_account",
        "username IS NULL OR (CHAR_LENGTH(username) BETWEEN 3 AND 32 AND username = LOWER(username))",
    )


def downgrade() -> None:
    op.drop_constraint("ck_user_account_username_format", "user_account", type_="check")
    op.drop_constraint("uq_user_account_username", "user_account", type_="unique")
    op.drop_column("user_account", "username")
