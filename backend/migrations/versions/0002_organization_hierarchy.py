"""Organization, school, campus and school-campus assignment.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import mysql

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE_OPTIONS = {
    "mariadb_engine": "InnoDB",
    "mariadb_charset": "utf8mb4",
    "mariadb_collate": "utf8mb4_unicode_ci",
}


def _id(name: str = "id", **kwargs) -> sa.Column:
    return sa.Column(name, mysql.BIGINT(unsigned=True), nullable=False, **kwargs)


def _record_columns() -> list[sa.Column]:
    now = sa.text("CURRENT_TIMESTAMP(6)")
    return [
        sa.Column(
            "status",
            mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin"),
            nullable=False,
        ),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False, server_default=now),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False, server_default=now),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "organization",
        _id(autoincrement=True),
        sa.Column("legal_name", sa.String(240), nullable=False),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        *_record_columns(),
        sa.PrimaryKeyConstraint("id", name="pk_organization"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE')", name=op.f("ck_organization_status")
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(legal_name)) > 0 AND CHAR_LENGTH(TRIM(display_name)) > 0",
            name=op.f("ck_organization_not_blank"),
        ),
        **TABLE_OPTIONS,
    )

    op.create_table(
        "school",
        _id(autoincrement=True),
        _id("organization_id"),
        sa.Column("school_code", sa.String(40), nullable=False),
        sa.Column("legal_name", sa.String(200), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        *_record_columns(),
        sa.PrimaryKeyConstraint("id", name="pk_school"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organization.id"],
            name="fk_school_organization_id_organization",
        ),
        sa.UniqueConstraint(
            "organization_id", "school_code", name="uq_school_organization_id_school_code"
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_school_organization_id_id"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f("ck_school_status")),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(school_code)) > 0 AND CHAR_LENGTH(TRIM(legal_name)) > 0"
            " AND CHAR_LENGTH(TRIM(display_name)) > 0",
            name=op.f("ck_school_not_blank"),
        ),
        **TABLE_OPTIONS,
    )

    op.create_table(
        "campus",
        _id(autoincrement=True),
        _id("organization_id"),
        sa.Column("campus_code", sa.String(40), nullable=True),
        sa.Column("name", sa.String(180), nullable=False),
        sa.Column("address_json", sa.JSON(), nullable=True),
        *_record_columns(),
        sa.PrimaryKeyConstraint("id", name="pk_campus"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organization.id"],
            name="fk_campus_organization_id_organization",
        ),
        sa.UniqueConstraint(
            "organization_id", "campus_code", name="uq_campus_organization_id_campus_code"
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_campus_organization_id_id"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name=op.f("ck_campus_status")),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(name)) > 0"
            " AND (campus_code IS NULL OR CHAR_LENGTH(TRIM(campus_code)) > 0)",
            name=op.f("ck_campus_not_blank"),
        ),
        **TABLE_OPTIONS,
    )

    op.create_table(
        "school_campus_assignment",
        _id(autoincrement=True),
        _id("organization_id"),
        _id("school_id"),
        _id("campus_id"),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=True),
        *_record_columns(),
        sa.Column(
            "open_marker",
            mysql.TINYINT(),
            sa.Computed("IF(status = 'ACTIVE' AND ends_on IS NULL, 1, NULL)", persisted=True),
            nullable=True,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_school_campus_assignment"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_school_campus_assignment_organization_id_school_id_school",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_school_campus_assignment_organization_id_campus_id_campus",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "school_id",
            "id",
            name="uq_school_campus_assignment_organization_id_school_id_id",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "school_id",
            "campus_id",
            "open_marker",
            name="uq_school_campus_assignment_open",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'CANCELLED')",
            name=op.f("ck_school_campus_assignment_status"),
        ),
        sa.CheckConstraint(
            "ends_on IS NULL OR ends_on > starts_on",
            name=op.f("ck_school_campus_assignment_dates"),
        ),
        sa.Index(
            "ix_school_campus_assignment_period",
            "organization_id",
            "school_id",
            "campus_id",
            "starts_on",
        ),
        sa.Index("ix_school_campus_assignment_campus", "organization_id", "campus_id"),
        **TABLE_OPTIONS,
    )


def downgrade() -> None:
    """For disposable databases. Refuses to destroy recorded history."""
    tables = ("school_campus_assignment", "campus", "school", "organization")
    if not context.is_offline_mode():
        for table in tables:
            if op.get_bind().scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
                raise RuntimeError(f"Refusing to drop {table}: it contains rows.")
    for table in tables:
        op.drop_table(table)
