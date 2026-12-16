"""Authorization clock: high-water marks for role-assignment start and end.

Candidate revision; not activated on any persistent database.

The marks are seeded with the latest moment known to have passed (the newest role
assignment's creation), so no trusted time is needed here and nothing can start early.
The first verified application instance raises them.

Provisioning must first grant the migration account TRIGGER on this table only.

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-16
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None

INSTANT = mysql.DATETIME(fsp=6)

NO_REWIND = """
CREATE TRIGGER authorization_clock_no_rewind BEFORE UPDATE ON authorization_clock FOR EACH ROW
IF NEW.id <> OLD.id OR NEW.started_through < OLD.started_through
   OR NEW.ended_through < OLD.ended_through THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'authorization_clock marks cannot be lowered';
END IF
"""
NO_DELETE = """
CREATE TRIGGER authorization_clock_no_delete BEFORE DELETE ON authorization_clock FOR EACH ROW
SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'authorization_clock row cannot be deleted'
"""


def upgrade() -> None:
    connection = op.get_bind()
    if connection.scalar(
        sa.text("SELECT COUNT(*) FROM role_assignment WHERE created_at > UTC_TIMESTAMP(6)")
    ):
        raise RuntimeError("The database clock is behind existing records; correct it first.")

    op.create_table(
        "authorization_clock",
        sa.Column("id", mysql.TINYINT(unsigned=True), primary_key=True, autoincrement=False),
        sa.Column("started_through", INSTANT, nullable=False),
        sa.Column("ended_through", INSTANT, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_authorization_clock_single_row"),
        sa.CheckConstraint("started_through <= ended_through", name="ck_authorization_clock_order"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    op.execute(
        "INSERT INTO authorization_clock (id, started_through, ended_through) "
        "SELECT 1, COALESCE(MAX(created_at), '1970-01-01'), COALESCE(MAX(created_at), '1970-01-01') "
        "FROM role_assignment"
    )
    try:
        op.execute(NO_REWIND)
        op.execute(NO_DELETE)
    except Exception:
        # DDL is not transactional: leave nothing half-protected behind.
        op.drop_table("authorization_clock")
        raise


def downgrade() -> None:
    untouched = op.get_bind().scalar(
        sa.text(
            "SELECT COUNT(*) FROM authorization_clock"
            " WHERE id = 1 AND ended_through = '1970-01-01'"
        )
    )
    if untouched != 1:
        # Dropping the marks would let ended assignments come back. Restore a backup instead.
        raise RuntimeError(
            "Refusing to downgrade 0035: the authorization clock holds accumulated state."
        )
    op.drop_table("authorization_clock")  # its triggers go with it
