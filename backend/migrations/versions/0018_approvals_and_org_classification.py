"""Add approval_request/approval_decision (TRUST-013) and organization_type (TRUST-014).

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copy of the status column type at this revision (it must not follow later changes
# to application constants). Identical to the definition the upgrade originally produced.
STATUS = mysql.VARCHAR(charset="utf8mb4", collation="utf8mb4_nopad_bin", length=24)


def upgrade() -> None:
    op.add_column(
        "organization",
        sa.Column(
            "organization_type",
            sa.String(length=32),
            nullable=False,
            server_default="TRUST",
        ),
    )
    op.create_check_constraint(
        op.f("ck_organization_organization_type"),
        "organization",
        "organization_type IN ('TRUST', 'STANDALONE_SCHOOL')",
    )

    op.create_table(
        "approval_request",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("scope_type", sa.String(length=16), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("request_type", sa.String(length=64), nullable=False),
        sa.Column("target_kind", sa.String(length=64), nullable=False),
        sa.Column("target_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("requested_action", sa.String(length=64), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("required_permission", sa.String(length=64), nullable=False),
        sa.Column("requested_by_user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("status", STATUS, nullable=False),
        sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("decided_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("decided_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("decision_remarks", sa.String(length=500), nullable=True),
        sa.Column("executed_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("executed_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("correlation_id", sa.String(length=36), nullable=False),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL)"
            " OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name=op.f("ck_approval_request_scope"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED', 'EXPIRED')",
            name=op.f("ck_approval_request_status"),
        ),
        sa.CheckConstraint(
            "decided_by_user_id IS NULL OR decided_by_user_id <> requested_by_user_id",
            name=op.f("ck_approval_request_no_self_decision"),
        ),
        sa.CheckConstraint(
            "executed_at IS NULL OR status = 'APPROVED'",
            name=op.f("ck_approval_request_executed_only_approved"),
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(request_type)) > 0 AND CHAR_LENGTH(TRIM(target_kind)) > 0"
            " AND CHAR_LENGTH(TRIM(requested_action)) > 0 AND CHAR_LENGTH(TRIM(reason)) > 0"
            " AND CHAR_LENGTH(TRIM(required_permission)) > 0",
            name=op.f("ck_approval_request_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organization.id"],
            name=op.f("fk_approval_request_organization_id_organization"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_approval_request_school",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"],
            ["user_account.id"],
            name=op.f("fk_approval_request_requested_by_user_id_user_account"),
        ),
        sa.ForeignKeyConstraint(
            ["decided_by_user_id"],
            ["user_account.id"],
            name=op.f("fk_approval_request_decided_by_user_id_user_account"),
        ),
        sa.ForeignKeyConstraint(
            ["executed_by_user_id"],
            ["user_account.id"],
            name=op.f("fk_approval_request_executed_by_user_id_user_account"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_request")),
        sa.UniqueConstraint("organization_id", "id", name="uq_approval_request_org_id"),
        sa.UniqueConstraint("organization_id", "correlation_id", name="uq_approval_request_corr"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_approval_request_org_status",
        "approval_request",
        ["organization_id", "status"],
        unique=False,
    )

    op.create_table(
        "approval_decision",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("approval_request_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("actor_user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("decision", sa.String(length=24), nullable=False),
        sa.Column("remarks", sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "decision IN ('APPROVED', 'REJECTED', 'CANCELLED', 'EXPIRED', 'EXECUTED')",
            name=op.f("ck_approval_decision_decision"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "approval_request_id"],
            ["approval_request.organization_id", "approval_request.id"],
            name="fk_approval_decision_request",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["user_account.id"],
            name=op.f("fk_approval_decision_actor_user_id_user_account"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_decision")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )


def downgrade() -> None:
    # Approval history and the standalone-school classification are customer records:
    # refuse to destroy them silently. Disposable/empty environments downgrade freely.
    bind = op.get_bind()
    for label, query in (
        ("approval requests", "SELECT id FROM approval_request LIMIT 1"),
        (
            "standalone-school organizations",
            "SELECT id FROM organization WHERE organization_type <> 'TRUST' LIMIT 1",
        ),
    ):
        if bind.execute(sa.text(query)).first() is not None:
            raise RuntimeError(
                f"Refusing to downgrade 0018: {label} exist and would be destroyed. "
                "Retire that data under a recorded Product Owner decision first."
            )
    op.drop_table("approval_decision")
    op.drop_table("approval_request")
    op.drop_constraint(op.f("ck_organization_organization_type"), "organization", type_="check")
    op.drop_column("organization", "organization_type")
