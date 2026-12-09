"""Add optional contact details to organization (TRUST-003).

Adds ``contact_email``, ``contact_phone``, and ``contact_address`` matching
the established ``school`` contact columns. Existing organization rows are
preserved with NULL contact fields.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("organization", sa.Column("contact_email", sa.String(length=254), nullable=True))
    op.add_column("organization", sa.Column("contact_phone", sa.String(length=32), nullable=True))
    op.add_column("organization", sa.Column("contact_address", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("organization", "contact_address")
    op.drop_column("organization", "contact_phone")
    op.drop_column("organization", "contact_email")
