"""Invitations may be issued by a platform operator (FOUNDATION-FIX-002, RISK-003).

The first administrator of an organization used to be appointed by creating a placeholder
``user_account`` carrying the membership and the administrator role. A person who later
registered with the same email got a *different* account with no access. An appointment is
now a ``user_invitation`` that the person accepts with a verified email, which links the
membership to their one global account.

A platform operator has no membership, so ``invited_by_membership_id`` becomes optional and
``invited_by_user_id`` records who issued the invitation. At least one of the two must be set.

Additive and forward-safe: one column and one constraint are added; no row is changed or
removed. The downgrade refuses while any invitation has no inviting membership.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_invitation",
        sa.Column("invited_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_user_invitation_invited_by_user_id_user_account"),
        "user_invitation",
        "user_account",
        ["invited_by_user_id"],
        ["id"],
    )
    # The composite foreign key to the inviting membership ignores rows where this is NULL.
    op.alter_column(
        "user_invitation",
        "invited_by_membership_id",
        existing_type=mysql.BIGINT(unsigned=True),
        nullable=True,
    )
    op.create_check_constraint(
        op.f("ck_user_invitation_inviter"),
        "user_invitation",
        "invited_by_membership_id IS NOT NULL OR invited_by_user_id IS NOT NULL",
    )


def downgrade() -> None:
    bind = op.get_bind()
    orphan = bind.execute(
        sa.text("SELECT id FROM user_invitation WHERE invited_by_membership_id IS NULL LIMIT 1")
    ).first()
    if orphan is not None:
        raise RuntimeError(
            "An invitation was issued by a platform operator; it cannot be downgraded "
            "without deleting or rewriting it. Resolve it first (Product Owner decision)."
        )
    op.drop_constraint(op.f("ck_user_invitation_inviter"), "user_invitation", type_="check")
    op.alter_column(
        "user_invitation",
        "invited_by_membership_id",
        existing_type=mysql.BIGINT(unsigned=True),
        nullable=False,
    )
    op.drop_constraint(
        op.f("fk_user_invitation_invited_by_user_id_user_account"),
        "user_invitation",
        type_="foreignkey",
    )
    op.drop_column("user_invitation", "invited_by_user_id")
