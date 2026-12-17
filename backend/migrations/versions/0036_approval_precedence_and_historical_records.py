"""Approval-rule precedence evidence and historical working-pattern/shift records.

Candidate revision; not activated on any persistent database. Revisions 0001-0035 are unchanged.

SCH-014 (decision 004-D-04):
  * ``approval_policy_rule.is_mandatory``: a Trust (TENANT) rule may be designated mandatory. A
    mandatory rule takes precedence over every School rule for the same request type. Existing
    rules are non-mandatory, so their behaviour is unchanged. The column is written at insert only
    (the application account has no UPDATE on it), so a designation cannot be edited away later.
  * ``approval_request.policy_rule_id``: the rule that governed a new request, as evidence.
    Existing requests stay NULL ("not recorded"); nothing is guessed for them.

SCH-027:
  * ``school_working_pattern`` / ``school_shift`` gain ``is_historical`` and ``historical_reason``:
    a record of past institutional configuration made at onboarding, distinguishable from a
    prospective operational change. A historical record always ends in the past and is never ACTIVE.

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None

HISTORICAL_CHECK = (
    "is_historical = 0 OR (effective_to IS NOT NULL AND historical_reason IS NOT NULL"
    " AND CHAR_LENGTH(TRIM(historical_reason)) > 0 AND status <> 'ACTIVE')"
)


def _historical_columns(table: str) -> None:
    op.add_column(table, sa.Column("is_historical", sa.Boolean(), server_default=sa.text("0"), nullable=False))
    op.add_column(table, sa.Column("historical_reason", sa.String(length=500), nullable=True))
    op.create_check_constraint("historical", table, HISTORICAL_CHECK)


def upgrade() -> None:
    # SCH-014
    op.add_column(
        "approval_policy_rule",
        sa.Column("is_mandatory", sa.Boolean(), server_default=sa.text("0"), nullable=False),
    )
    op.create_check_constraint(
        "mandatory_scope", "approval_policy_rule", "is_mandatory = 0 OR scope_type = 'TENANT'"
    )
    op.create_unique_constraint("uq_approval_policy_rule_org_id", "approval_policy_rule", ["organization_id", "id"])
    op.add_column(
        "approval_request",
        sa.Column("policy_rule_id", mysql.BIGINT(unsigned=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_approval_request_policy_rule",
        "approval_request",
        "approval_policy_rule",
        ["organization_id", "policy_rule_id"],
        ["organization_id", "id"],
    )

    # SCH-027
    _historical_columns("school_working_pattern")
    _historical_columns("school_shift")


def downgrade() -> None:
    bind = op.get_bind()
    held = (
        ("approval_policy_rule", "is_mandatory = 1"),
        ("approval_request", "policy_rule_id IS NOT NULL"),
        ("school_working_pattern", "is_historical = 1"),
        ("school_shift", "is_historical = 1"),
    )
    for table, condition in held:
        if bind.execute(sa.text(f"SELECT id FROM {table} WHERE {condition} LIMIT 1")).scalar() is not None:
            # Dropping the column would erase a precedence designation, approval evidence or the
            # distinction between recorded history and prospective change. Restore a backup instead.
            raise RuntimeError(f"Refusing to downgrade 0036: {table} holds data that exists only in 0036 ({condition}).")

    for table in ("school_shift", "school_working_pattern"):
        op.drop_constraint("historical", table, type_="check")  # the naming convention adds ck_<table>_
        op.drop_column(table, "historical_reason")
        op.drop_column(table, "is_historical")
    op.drop_constraint("fk_approval_request_policy_rule", "approval_request", type_="foreignkey")
    op.drop_column("approval_request", "policy_rule_id")
    op.drop_constraint("uq_approval_policy_rule_org_id", "approval_policy_rule", type_="unique")
    op.drop_constraint("mandatory_scope", "approval_policy_rule", type_="check")
    op.drop_column("approval_policy_rule", "is_mandatory")
