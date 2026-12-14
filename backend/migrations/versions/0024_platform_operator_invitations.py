"""Platform Operator invitation persistence (PLAT-026, migration 0024).

Creates ``platform_operator_invitation`` and ``platform_operator_invitation_role``
for 48-hour, single-use, token-hashed Platform Operator onboarding invitations,
separate from tenant-owned ``user_invitation``.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-13
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
_TABLE_KW = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_unicode_ci",
}


def upgrade() -> None:
    op.create_table(
        "platform_operator_invitation",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("invited_email", sa.String(254), nullable=False),
        sa.Column("status", _STATUS, nullable=False, server_default=sa.text("'PENDING'")),
        sa.Column("token_hash", mysql.BINARY(32), nullable=False),
        sa.Column("invited_by_user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("accepted_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("accepted_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("revoked_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("revoked_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("revocation_reason", sa.String(240), nullable=True),
        sa.Column("replaced_by_invitation_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column(
            "live_email_marker",
            mysql.TINYINT(),
            sa.Computed("IF(status = 'PENDING', 1, NULL)", persisted=True),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
        ),
        sa.Column(
            "updated_at",
            mysql.DATETIME(fsp=6),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
        ),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False, server_default=sa.text("1")),
        sa.ForeignKeyConstraint(["invited_by_user_id"], ["user_account.id"]),
        sa.ForeignKeyConstraint(["accepted_by_user_id"], ["user_account.id"]),
        sa.ForeignKeyConstraint(["revoked_by_user_id"], ["user_account.id"]),
        sa.ForeignKeyConstraint(["replaced_by_invitation_id"], ["platform_operator_invitation.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_platform_op_inv_token_hash"),
        sa.UniqueConstraint(
            "invited_email", "live_email_marker", name="uq_platform_op_inv_live_email"
        ),
        sa.CheckConstraint("status IN ('PENDING', 'ACCEPTED', 'REVOKED')", name="ck_platform_op_inv_status"),
        sa.CheckConstraint(
            "(status = 'REVOKED') = (revoked_at IS NOT NULL)", name="ck_platform_op_inv_revoked"
        ),
        sa.CheckConstraint(
            "(status = 'ACCEPTED') = (accepted_at IS NOT NULL)"
            " AND (status = 'ACCEPTED') = (accepted_by_user_id IS NOT NULL)",
            name="ck_platform_op_inv_accepted",
        ),
        sa.CheckConstraint("expires_at > created_at", name="ck_platform_op_inv_period"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(invited_email)) > 0", name="ck_platform_op_inv_not_blank"),
        **_TABLE_KW,
    )
    op.create_index(
        "ix_platform_op_inv_status", "platform_operator_invitation", ["status", "expires_at"]
    )
    op.create_index("ix_platform_op_inv_email", "platform_operator_invitation", ["invited_email"])

    op.create_table(
        "platform_operator_invitation_role",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("invitation_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("role_code", _STATUS, nullable=False),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
        ),
        sa.ForeignKeyConstraint(["invitation_id"], ["platform_operator_invitation.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invitation_id", "role_code", name="uq_platform_op_inv_role"),
        sa.CheckConstraint(
            "role_code IN ('PLATFORM_OWNER', 'PLATFORM_SUPPORT', 'PLATFORM_SECURITY',"
            " 'PLATFORM_LEGAL_EDITOR', 'PLATFORM_LEGAL_PUBLISHER', 'PLATFORM_PRIVACY')",
            name="ck_platform_op_inv_role_code",
        ),
        **_TABLE_KW,
    )


def downgrade() -> None:
    db = op.get_bind()
    has_rows = db.execute(sa.text("SELECT 1 FROM platform_operator_invitation LIMIT 1")).scalar()
    if has_rows is not None:
        raise RuntimeError(
            "Refusing to downgrade 0024 while platform_operator_invitation records exist."
        )
    op.drop_table("platform_operator_invitation_role")
    op.drop_table("platform_operator_invitation")
