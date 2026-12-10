"""Persist session reauthentication evidence and login method (AUTH-SEC-002).

Adds ``auth_session.last_reauthenticated_at`` (authoritative live-credential proof
timestamp used by the 15-minute freshness rule) and ``auth_session.auth_method``
(how the session was established: PASSWORD, MOBILE_OTP, EMAIL_OTP or EXTERNAL_IDP).
Existing rows keep NULL for both; legacy sessions with an external identity are
reported as EXTERNAL_IDP by the API.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0016"
down_revision: str | Sequence[str] | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "auth_session",
        sa.Column("last_reauthenticated_at", mysql.DATETIME(fsp=6), nullable=True),
    )
    op.add_column(
        "auth_session",
        sa.Column("auth_method", sa.String(length=24), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_auth_session_auth_method"),
        "auth_session",
        "auth_method IS NULL OR auth_method IN"
        " ('PASSWORD', 'MOBILE_OTP', 'EMAIL_OTP', 'EXTERNAL_IDP')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_auth_session_auth_method"), "auth_session", type_="check")
    op.drop_column("auth_session", "auth_method")
    op.drop_column("auth_session", "last_reauthenticated_at")
