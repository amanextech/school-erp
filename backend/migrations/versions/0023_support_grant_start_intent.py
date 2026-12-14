"""Record whether a support access grant's starts_at was explicitly supplied
(PLATFORM-BACKEND-002-R2, F-06).

Adds nullable ``starts_at_explicit`` to ``support_access_grant`` without a
database default and without backfilling historical records:

- ``TRUE``: original request explicitly supplied ``starts_at``.
- ``FALSE``: original request omitted ``starts_at`` (server-defaulted).
- ``NULL``: historical record predating this migration (intent unknown).

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-13
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "support_access_grant",
        sa.Column("starts_at_explicit", sa.Boolean(), nullable=True),
    )


def downgrade() -> None:
    db = op.get_bind()
    has_recorded_intent = db.execute(
        sa.text("SELECT 1 FROM support_access_grant WHERE starts_at_explicit IS NOT NULL LIMIT 1")
    ).scalar()
    if has_recorded_intent is not None:
        raise RuntimeError(
            "Refusing to downgrade 0023 while support_access_grant records hold recorded starts_at_explicit intent."
        )
    op.drop_column("support_access_grant", "starts_at_explicit")
