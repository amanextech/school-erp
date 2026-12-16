"""Academic Year Rollover and Bulk Master Data Import history (SCH-032, SCH-034).

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-15
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

ID = mysql.BIGINT(unsigned=True)
INSTANT = mysql.DATETIME(fsp=6)
STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
TABLE_KWARGS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}


def _std_tail() -> list[sa.Column]:
    return [
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
        sa.Column(
            "updated_at",
            INSTANT,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            onupdate=sa.text("CURRENT_TIMESTAMP(6)"),
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "academic_rollover_run",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("source_academic_year_id", ID, nullable=False),
        sa.Column("source_config_id", ID, nullable=False),
        sa.Column("destination_academic_year_id", ID, nullable=False),
        sa.Column("destination_config_id", ID, nullable=False),
        sa.Column("selected_categories_json", sa.JSON(), nullable=False),
        sa.Column("diagnostics_json", sa.JSON(), nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'COMPLETED'")),
        sa.Column("executed_by_user_id", ID, sa.ForeignKey("user_account.id"), nullable=False),
        sa.Column("executed_at", INSTANT, nullable=False),
        *_std_tail(),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "source_academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_rollover_src_year",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "source_config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_rollover_src_cfg",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "destination_academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_rollover_dst_year",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "destination_config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_rollover_dst_cfg",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "idempotency_key", name="uq_acad_rollover_idemp"),
        sa.CheckConstraint("status IN ('COMPLETED', 'FAILED')", name="ck_acad_rollover_status"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(idempotency_key)) > 0", name="ck_acad_rollover_idemp_not_blank"),
        **TABLE_KWARGS,
    )
    op.create_index(
        "ix_acad_rollover_school_year",
        "academic_rollover_run",
        ["organization_id", "school_id", "source_academic_year_id"],
    )

    op.create_table(
        "bulk_import_batch",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("template_version", sa.String(16), nullable=False),
        sa.Column("duplicate_mode", sa.String(24), nullable=False),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("total_rows", sa.Integer(), nullable=False),
        sa.Column("created_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("updated_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("skipped_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("result_summary_json", sa.JSON(), nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'COMPLETED'")),
        sa.Column("executed_by_user_id", ID, sa.ForeignKey("user_account.id"), nullable=False),
        sa.Column("executed_at", INSTANT, nullable=False),
        *_std_tail(),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_bulk_import_school",
        ),
        sa.UniqueConstraint("organization_id", "school_id", "idempotency_key", name="uq_bulk_import_idemp"),
        sa.CheckConstraint("duplicate_mode IN ('FAIL_ON_DUPLICATE', 'SKIP_EXISTING')", name="ck_bulk_import_dup_mode"),
        sa.CheckConstraint("status IN ('COMPLETED', 'FAILED')", name="ck_bulk_import_status"),
        sa.CheckConstraint(
            "total_rows >= 0 AND created_count >= 0 AND updated_count >= 0 AND skipped_count >= 0 AND failed_count >= 0",
            name="ck_bulk_import_counts_nonneg",
        ),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(idempotency_key)) > 0", name="ck_bulk_import_idemp_not_blank"),
        **TABLE_KWARGS,
    )
    op.create_index(
        "ix_bulk_import_school_entity",
        "bulk_import_batch",
        ["organization_id", "school_id", "entity_type"],
    )


def downgrade() -> None:
    conn = op.get_bind()
    for tbl in ("bulk_import_batch", "academic_rollover_run"):
        cnt = conn.execute(sa.text(f"SELECT COUNT(*) FROM `{tbl}`")).scalar_one()
        if cnt:
            raise RuntimeError(f"Cannot downgrade 0034 while {tbl} records exist.")

    op.drop_table("bulk_import_batch")
    op.drop_table("academic_rollover_run")
