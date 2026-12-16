"""Enforce WorkspaceContext user-session consistency and add expiry cleanup index (F-11).

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-15
"""

from __future__ import annotations

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint("uq_auth_session_user_id", "auth_session", ["user_id", "id"])
    op.create_foreign_key(
        "fk_workspace_context_user_session",
        "workspace_context",
        "auth_session",
        ["user_id", "session_id"],
        ["user_id", "id"],
    )
    op.create_index(
        "ix_workspace_context_status_expires",
        "workspace_context",
        ["status", "expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_workspace_context_status_expires", table_name="workspace_context")
    op.drop_constraint(
        "fk_workspace_context_user_session",
        "workspace_context",
        type_="foreignkey",
    )
    op.drop_constraint("uq_auth_session_user_id", "auth_session", type_="unique")
