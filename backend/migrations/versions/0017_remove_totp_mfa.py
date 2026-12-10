"""Remove the TOTP/MFA schema (AUTH-SEC-004).

Product Owner decision: the standalone authenticator-app MFA system is removed.
Drops ``mfa_factor`` and ``auth_session.mfa_verified_at`` / ``mfa_method``. Everything
else (sessions, accounts, verified contacts, OTP challenges, audit history, and the
genuine ``auth_method`` / ``last_reauthenticated_at`` columns) is untouched.

DATA GUARD. Enrolled factors are customer security data. This migration refuses to run
while ``mfa_factor`` holds any row (including revoked ones, which are history) unless the
operator explicitly records the data-retirement approval:

    SCHOOL_ERP_APPROVE_MFA_DATA_RETIREMENT=1

Disposable and empty environments migrate without it. Audit events that mention MFA are
never touched; they remain readable as history.

The downgrade recreates the empty structures (no factor data can be restored).

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-09
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0017"
down_revision: str | Sequence[str] | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS = mysql.VARCHAR(charset="utf8mb4", collation="utf8mb4_nopad_bin", length=24)


def upgrade() -> None:
    bind = op.get_bind()
    existing = bind.execute(sa.text("SELECT COUNT(*) FROM mfa_factor")).scalar_one()
    if existing and os.environ.get("SCHOOL_ERP_APPROVE_MFA_DATA_RETIREMENT") != "1":
        raise RuntimeError(
            f"Refusing to drop mfa_factor: it holds {existing} row(s). Removing enrolled "
            "authenticator factors needs recorded data-retirement approval from the Product "
            "Owner. Take a backup, then re-run with SCHOOL_ERP_APPROVE_MFA_DATA_RETIREMENT=1."
        )
    op.drop_table("mfa_factor")
    op.drop_column("auth_session", "mfa_method")
    op.drop_column("auth_session", "mfa_verified_at")


def downgrade() -> None:
    op.add_column("auth_session", sa.Column("mfa_verified_at", mysql.DATETIME(fsp=6), nullable=True))
    op.add_column("auth_session", sa.Column("mfa_method", sa.String(length=32), nullable=True))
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
