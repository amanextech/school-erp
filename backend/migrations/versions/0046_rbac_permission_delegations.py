"""RBAC-IMPL-003: Unified permission_delegation table (GENERAL_PERMISSION, ACTING_AUTHORITY,
APPROVAL_AUTHORITY) and nullable approval_decision.delegation_id provenance FK.

Chained directly from 0045. Zero app.* imports; zero seeded delegation rows.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None

ID = mysql.BIGINT(unsigned=True)
STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
INSTANT = mysql.DATETIME(fsp=6)
TABLE_OPTIONS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_unicode_ci",
}


def upgrade() -> None:
    op.create_table(
        "permission_delegation",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("delegation_kind", STATUS, nullable=False),
        sa.Column("grantor_membership_id", ID, nullable=False),
        sa.Column("recipient_membership_id", ID, nullable=False),
        sa.Column("permission_id", ID, sa.ForeignKey("permission.id"), nullable=False),
        sa.Column("scope_type", STATUS, nullable=False),
        sa.Column("school_id", ID, nullable=True),
        sa.Column("resource_id", ID, nullable=True),
        sa.Column("acting_for_membership_id", ID, nullable=True),
        sa.Column("approval_policy_rule_id", ID, nullable=True),
        sa.Column(
            "approval_target_kind",
            mysql.VARCHAR(64, charset="utf8mb4", collation="utf8mb4_nopad_bin"),
            nullable=True,
        ),
        sa.Column(
            "approval_action_code",
            mysql.VARCHAR(64, charset="utf8mb4", collation="utf8mb4_nopad_bin"),
            nullable=True,
        ),
        sa.Column("is_continuing", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("source_assignment_id", ID, nullable=True),
        sa.Column("source_permission_changed_at", INSTANT, nullable=True),
        sa.Column("starts_at", INSTANT, nullable=False),
        sa.Column("ends_at", INSTANT, nullable=True),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default="ACTIVE"),
        sa.Column("granted_by_user_id", ID, sa.ForeignKey("user_account.id"), nullable=True),
        sa.Column("revoked_at", INSTANT, nullable=True),
        sa.Column("revoked_by_user_id", ID, sa.ForeignKey("user_account.id"), nullable=True),
        sa.Column("revocation_reason", sa.String(500), nullable=True),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False, server_default="1"),
        sa.Column(
            "created_at",
            INSTANT,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
        ),
        sa.Column(
            "updated_at",
            INSTANT,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "grantor_membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_perm_delegation_grantor",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "recipient_membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_perm_delegation_recipient",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "acting_for_membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_perm_delegation_acting_for",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_perm_delegation_school",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "source_assignment_id"],
            ["role_assignment.organization_id", "role_assignment.id"],
            name="fk_perm_delegation_source_assignment",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "approval_policy_rule_id"],
            ["approval_policy_rule.organization_id", "approval_policy_rule.id"],
            name="fk_perm_delegation_approval_rule",
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_perm_delegation_org_id"),
        sa.CheckConstraint(
            "delegation_kind IN ('GENERAL_PERMISSION', 'ACTING_AUTHORITY', 'APPROVAL_AUTHORITY')",
            name="ck_permission_delegation_kind",
        ),
        sa.CheckConstraint(
            "scope_type IN ('TENANT', 'SCHOOL', 'CAMPUS', 'DEPARTMENT', 'ACADEMIC_YEAR')",
            name="ck_permission_delegation_scope_type",
        ),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL AND resource_id IS NULL)"
            " OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL AND resource_id IS NULL)"
            " OR (scope_type IN ('CAMPUS', 'DEPARTMENT', 'ACADEMIC_YEAR') AND school_id IS NOT NULL AND resource_id IS NOT NULL)",
            name="ck_permission_delegation_scope_shape",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="ck_permission_delegation_status"),
        sa.CheckConstraint("grantor_membership_id <> recipient_membership_id", name="ck_permission_delegation_no_self"),
        sa.CheckConstraint(
            "(is_continuing = 1 AND ends_at IS NULL) OR (is_continuing = 0 AND ends_at IS NOT NULL)",
            name="ck_permission_delegation_duration",
        ),
        sa.CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="ck_permission_delegation_dates"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="ck_permission_delegation_reason_not_blank"),
        sa.CheckConstraint(
            "(status = 'ACTIVE' AND revoked_at IS NULL AND revoked_by_user_id IS NULL)"
            " OR (status = 'REVOKED' AND revoked_at IS NOT NULL AND revoked_by_user_id IS NOT NULL)",
            name="ck_permission_delegation_revoked",
        ),
        sa.CheckConstraint(
            "(delegation_kind <> 'ACTING_AUTHORITY')"
            " OR (scope_type IN ('SCHOOL', 'CAMPUS', 'DEPARTMENT', 'ACADEMIC_YEAR') AND acting_for_membership_id IS NOT NULL AND is_continuing = 0)",
            name="ck_permission_delegation_acting_shape",
        ),
        sa.CheckConstraint(
            "(delegation_kind <> 'APPROVAL_AUTHORITY')"
            " OR (approval_policy_rule_id IS NOT NULL AND approval_target_kind IS NOT NULL AND approval_action_code IS NOT NULL)",
            name="ck_permission_delegation_approval_shape",
        ),
        sa.Index(
            "ix_perm_delegation_recipient_lookup",
            "organization_id",
            "recipient_membership_id",
            "delegation_kind",
            "status",
        ),
        sa.Index(
            "ix_perm_delegation_grantor_lookup",
            "organization_id",
            "grantor_membership_id",
            "status",
        ),
        sa.Index(
            "ix_perm_delegation_approval_lookup",
            "organization_id",
            "approval_policy_rule_id",
            "recipient_membership_id",
            "status",
        ),
        **TABLE_OPTIONS,
    )

    op.add_column("approval_decision", sa.Column("delegation_id", ID, nullable=True))
    op.create_foreign_key(
        "fk_approval_decision_delegation",
        "approval_decision",
        "permission_delegation",
        ["organization_id", "delegation_id"],
        ["organization_id", "id"],
    )


def downgrade() -> None:
    conn = op.get_bind()
    used_decisions = conn.execute(
        sa.text("SELECT COUNT(*) FROM approval_decision WHERE delegation_id IS NOT NULL")
    ).scalar_one()
    if used_decisions:
        raise RuntimeError(
            "Cannot downgrade 0046: approval_decision rows reference permission_delegation."
        )
    used_delegations = conn.execute(
        sa.text("SELECT COUNT(*) FROM permission_delegation")
    ).scalar_one()
    if used_delegations:
        raise RuntimeError(
            "Cannot downgrade 0046: permission_delegation contains historical records."
        )

    op.drop_constraint("fk_approval_decision_delegation", "approval_decision", type_="foreignkey")
    op.drop_column("approval_decision", "delegation_id")
    op.drop_table("permission_delegation")
