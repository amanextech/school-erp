"""AUTH-023: one-time codes bound to their verification purpose and session.

Adds the ``REAUTH`` and ``PASSWORD_CHANGE`` purposes to the email and mobile OTP challenge
tables and a nullable ``session_id``. A code of those purposes belongs to one account and one
session; sign-in and registration codes are unchanged. Additive: existing rows keep
``session_id = NULL`` and already satisfy the widened constraints. No new table, so the
declared write grants do not change.

Candidate migration ONLY: do NOT activate on persistent school_erp_dev without explicit
Product Owner approval.

Revision ID: 0052
Revises: 0051
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import Column, text
from sqlalchemy.dialects.mysql import BIGINT

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None

_TABLES = ("email_otp_challenge", "mobile_otp_challenge")

_PURPOSES = "purpose IN ('REGISTRATION', 'LOGIN', 'REAUTH', 'PASSWORD_CHANGE')"
_BINDING = (
    "(purpose = 'REGISTRATION' AND registration_intent_id IS NOT NULL AND user_id IS NULL"
    " AND session_id IS NULL)"
    " OR (purpose = 'LOGIN' AND registration_intent_id IS NULL AND session_id IS NULL)"
    " OR (purpose IN ('REAUTH', 'PASSWORD_CHANGE') AND registration_intent_id IS NULL"
    " AND user_id IS NOT NULL AND session_id IS NOT NULL)"
)
_OLD_PURPOSES = "purpose IN ('REGISTRATION', 'LOGIN')"
_OLD_BINDING = (
    "(purpose = 'REGISTRATION' AND registration_intent_id IS NOT NULL AND user_id IS NULL)"
    " OR (purpose = 'LOGIN' AND registration_intent_id IS NULL)"
)


def _replace_checks(table: str, purposes: str, binding: str) -> None:
    for name, condition in (("purpose", purposes), ("purpose_binding", binding)):
        constraint = op.f(f"ck_{table}_{name}")
        op.drop_constraint(constraint, table, type_="check")
        op.create_check_constraint(constraint, table, condition)


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(table, Column("session_id", BIGINT(unsigned=True), nullable=True))
        op.create_foreign_key(
            op.f(f"fk_{table}_session_id_auth_session"), table, "auth_session", ["session_id"], ["id"]
        )
        _replace_checks(table, _PURPOSES, _BINDING)


def downgrade() -> None:
    conn = op.get_bind()
    for table in _TABLES:
        bound = conn.execute(
            text(f"SELECT COUNT(*) FROM {table} WHERE purpose IN ('REAUTH', 'PASSWORD_CHANGE')")
        ).scalar_one()
        if bound:
            raise RuntimeError(
                f"0052 downgrade refused: {table} holds {bound} session-bound code(s) that the "
                "0051 schema cannot represent."
            )
    for table in _TABLES:
        _replace_checks(table, _OLD_PURPOSES, _OLD_BINDING)
        op.drop_constraint(op.f(f"fk_{table}_session_id_auth_session"), table, type_="foreignkey")
        op.drop_column(table, "session_id")
