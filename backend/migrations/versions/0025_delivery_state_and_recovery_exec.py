"""Add operator invitation delivery state (A02-01) and sole-admin recovery execution (A02-11).

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-14
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- A02-01: Platform Operator invitation delivery tracking ---
    op.add_column(
        "platform_operator_invitation",
        sa.Column("delivery_status", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "platform_operator_invitation",
        sa.Column("delivery_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "platform_operator_invitation",
        sa.Column("last_delivery_attempt_at", mysql.DATETIME(fsp=6), nullable=True),
    )
    op.add_column(
        "platform_operator_invitation",
        sa.Column("last_delivery_error", sa.String(length=240), nullable=True),
    )
    op.create_check_constraint(
        "delivery_status",
        "platform_operator_invitation",
        "delivery_status IS NULL OR delivery_status IN ('DISPATCHING', 'DISPATCHED', 'FAILED')",
    )
    op.create_check_constraint(
        "delivery_attempts",
        "platform_operator_invitation",
        "delivery_attempts >= 0",
    )

    # --- A02-11: Sole-administrator recovery execution ---
    op.drop_constraint(op.f("ck_recovery_case_outcome"), "recovery_case", type_="check")
    op.drop_constraint(op.f("ck_recovery_case_status"), "recovery_case", type_="check")
    op.drop_constraint(op.f("ck_recovery_case_identity_unverified"), "recovery_case", type_="check")

    op.add_column(
        "recovery_case",
        sa.Column("executed_by_operator_id", mysql.BIGINT(unsigned=True), nullable=True),
    )
    op.add_column(
        "recovery_case",
        sa.Column("executed_at", mysql.DATETIME(fsp=6), nullable=True),
    )
    op.add_column(
        "recovery_case",
        sa.Column("execution_expires_at", mysql.DATETIME(fsp=6), nullable=True),
    )
    op.add_column(
        "recovery_case",
        sa.Column("replacement_invitation_id", mysql.BIGINT(unsigned=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_recovery_case_executed_by_operator_id_platform_operator",
        "recovery_case",
        "platform_operator",
        ["executed_by_operator_id"],
        ["id"],
    )
    op.create_check_constraint(
        "outcome",
        "recovery_case",
        "outcome IN ('RESTORE_ADMINISTRATOR', 'REPLACE_ADMINISTRATOR')",
    )
    op.create_check_constraint(
        "status",
        "recovery_case",
        "status IN ('REQUESTED', 'APPROVED', 'REJECTED', 'EXECUTED')",
    )
    op.create_check_constraint(
        "identity_unverified",
        "recovery_case",
        "identity_status IN ('NOT_VERIFIED', 'VERIFIED')"
        " AND (identity_status = 'VERIFIED') = (identity_evidence_reference IS NOT NULL)",
    )
    op.create_check_constraint(
        "executed",
        "recovery_case",
        "(status = 'EXECUTED') = (executed_by_operator_id IS NOT NULL AND executed_at IS NOT NULL)",
    )
    op.create_check_constraint(
        "executor_independent",
        "recovery_case",
        "executed_by_operator_id IS NULL OR ("
        "executed_by_operator_id <> suspended_by_operator_id"
        " AND executed_by_operator_id <> requested_by_operator_id)",
    )

    op.drop_constraint(op.f("ck_notification_obligation_event_type"), "notification_obligation", type_="check")
    op.create_check_constraint(
        "event_type",
        "notification_obligation",
        "event_type IN ('EMERGENCY_SUSPENSION', 'EMERGENCY_RELEASE',"
        " 'RECOVERY_REQUESTED', 'RECOVERY_APPROVED', 'RECOVERY_REJECTED', 'RECOVERY_EXECUTED')",
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(
        sa.text(
            "SELECT 1 FROM platform_operator_invitation WHERE delivery_status IS NOT NULL LIMIT 1"
        )
    ).first():
        raise RuntimeError(
            "Refusing to downgrade 0025 while platform_operator_invitation has recorded delivery_status."
        )
    if bind.execute(
        sa.text(
            "SELECT 1 FROM recovery_case WHERE status = 'EXECUTED'"
            " OR identity_status = 'VERIFIED' OR outcome = 'REPLACE_ADMINISTRATOR' LIMIT 1"
        )
    ).first():
        raise RuntimeError(
            "Refusing to downgrade 0025 while recovery_case has executed or verified records."
        )

    op.drop_constraint(op.f("ck_notification_obligation_event_type"), "notification_obligation", type_="check")
    op.create_check_constraint(
        "event_type",
        "notification_obligation",
        "event_type IN ('EMERGENCY_SUSPENSION', 'EMERGENCY_RELEASE',"
        " 'RECOVERY_REQUESTED', 'RECOVERY_APPROVED', 'RECOVERY_REJECTED')",
    )

    op.drop_constraint(op.f("ck_recovery_case_executor_independent"), "recovery_case", type_="check")
    op.drop_constraint(op.f("ck_recovery_case_executed"), "recovery_case", type_="check")
    op.drop_constraint(op.f("ck_recovery_case_identity_unverified"), "recovery_case", type_="check")
    op.drop_constraint(op.f("ck_recovery_case_status"), "recovery_case", type_="check")
    op.drop_constraint(op.f("ck_recovery_case_outcome"), "recovery_case", type_="check")
    op.drop_constraint(
        "fk_recovery_case_executed_by_operator_id_platform_operator",
        "recovery_case",
        type_="foreignkey",
    )
    op.drop_column("recovery_case", "replacement_invitation_id")
    op.drop_column("recovery_case", "execution_expires_at")
    op.drop_column("recovery_case", "executed_at")
    op.drop_column("recovery_case", "executed_by_operator_id")
    op.create_check_constraint(
        "outcome",
        "recovery_case",
        "outcome IN ('RESTORE_ADMINISTRATOR')",
    )
    op.create_check_constraint(
        "status",
        "recovery_case",
        "status IN ('REQUESTED', 'APPROVED', 'REJECTED')",
    )
    op.create_check_constraint(
        "identity_unverified",
        "recovery_case",
        "identity_status = 'NOT_VERIFIED' AND identity_evidence_reference IS NULL",
    )

    op.drop_constraint(
        op.f("ck_platform_operator_invitation_delivery_attempts"),
        "platform_operator_invitation",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_platform_operator_invitation_delivery_status"),
        "platform_operator_invitation",
        type_="check",
    )
    op.drop_column("platform_operator_invitation", "last_delivery_error")
    op.drop_column("platform_operator_invitation", "last_delivery_attempt_at")
    op.drop_column("platform_operator_invitation", "delivery_attempts")
    op.drop_column("platform_operator_invitation", "delivery_status")
