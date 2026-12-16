"""School foundation completion: policies, settings, approval rules, progression rules.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-15
"""

from __future__ import annotations

import json

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import mysql

from app.policies.definitions import STARTER_POLICY_DEFINITIONS

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

_STATUS_COL = lambda: mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin")

NEW_PERMISSIONS = (
    (
        "academic_progression.manage",
        "academic_progression",
        "manage",
        "Configure academic class progression and promotion rules",
    ),
    ("policy.view", "policy", "view", "View institutional policies, settings and approval policies"),
    ("policy.manage", "policy", "manage", "Create, edit, activate and retire institutional policies and settings"),
    (
        "approval_policy.manage",
        "approval_policy",
        "manage",
        "Configure and activate school or trust approval policies",
    ),
)


def _tracked_cols() -> list[sa.Column]:
    return [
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
    ]


def upgrade() -> None:
    # 1. System-seeded typed policy definitions
    op.create_table(
        "policy_definition",
        *_tracked_cols(),
        sa.Column("policy_code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("value_type", _STATUS_COL(), nullable=False),
        sa.Column("allowed_scopes", sa.String(length=32), nullable=False),
        sa.Column("default_overridable", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("is_system_mandatory", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("default_value_json", sa.JSON(), nullable=False),
        sa.Column("validation_spec_json", sa.JSON(), nullable=True),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_policy_definition"),
        sa.UniqueConstraint("policy_code", name="uq_policy_definition_code"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        sa.CheckConstraint(
            "value_type IN ('BOOLEAN', 'INTEGER', 'ENUM', 'STRING', 'JSON_SCHEMA')",
            name="value_type",
        ),
        sa.CheckConstraint(
            "allowed_scopes IN ('SYSTEM_ONLY', 'TRUST_ONLY', 'TRUST_AND_SCHOOL', 'SCHOOL_ONLY')",
            name="allowed_scopes",
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(policy_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )

    # 2. Versioned, effective-dated Trust and School policies
    op.create_table(
        "policy_version",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("scope_type", _STATUS_COL(), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column(
            "scope_key",
            mysql.BIGINT(unsigned=True),
            sa.Computed("IF(scope_type = 'TENANT', 0, school_id)", persisted=True),
            nullable=True,
        ),
        sa.Column("policy_definition_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("version_number", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("value_json", sa.JSON(), nullable=False),
        sa.Column("is_mandatory", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("allow_school_override", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("legal_jurisdiction", sa.String(length=80), nullable=True),
        sa.Column("legal_applicability", sa.String(length=160), nullable=True),
        sa.Column("legal_source_ref", sa.String(length=240), nullable=True),
        sa.Column("legal_verification_status", _STATUS_COL(), nullable=True),
        sa.Column("change_reason", sa.String(length=500), nullable=False),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("activated_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("retired_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_policy_version"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_policy_version_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_policy_version_school",
        ),
        sa.ForeignKeyConstraint(
            ["policy_definition_id"],
            ["policy_definition.id"],
            name="fk_policy_version_policy_definition",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_policy_version_creator"),
        sa.UniqueConstraint(
            "organization_id",
            "scope_key",
            "policy_definition_id",
            "version_number",
            name="uq_policy_version_scope_ver",
        ),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'ACTIVE', 'RETIRED', 'SUPERSEDED', 'CANCELLED')",
            name="status",
        ),
        sa.CheckConstraint("version_number >= 1", name="version_positive"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        sa.CheckConstraint(
            "legal_verification_status IS NULL OR legal_verification_status IN ('UNVERIFIED', 'VERIFIED', 'ADVISORY')",
            name="legal_status",
        ),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(change_reason)) > 0", name="not_blank"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_policy_version_lookup",
        "policy_version",
        ["organization_id", "policy_definition_id", "scope_type", "school_id", "status", "effective_from"],
    )

    # 3. Typed School operational settings
    op.create_table(
        "school_setting",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("scope_type", _STATUS_COL(), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("setting_key", sa.String(length=64), nullable=False),
        sa.Column("value_json", sa.JSON(), nullable=False),
        sa.Column("allow_school_override", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        # What a replacement succeeded, so withdrawing it before it applies leaves no gap.
        sa.Column("replaces_setting_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("replaced_effective_to", sa.Date(), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("change_reason", sa.String(length=500), nullable=False),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_school_setting"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_school_setting_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_school_setting_school",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_school_setting_creator"),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        # CANCELLED: withdrawn before ever taking effect, so never historical authority (NR-09).
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED', 'CANCELLED')", name="status"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(setting_key)) > 0 AND CHAR_LENGTH(TRIM(change_reason)) > 0",
            name="not_blank",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_school_setting_lookup",
        "school_setting",
        ["organization_id", "setting_key", "scope_type", "school_id", "status"],
    )

    # 4. Configurable approval policy rules (zero seeded by default)
    op.create_table(
        "approval_policy_rule",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("scope_type", _STATUS_COL(), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("rule_code", sa.String(length=64), nullable=False),
        # NR-03: case-sensitive security discriminators, canonical upper case only.
        sa.Column("target_kind", mysql.VARCHAR(length=64, charset="utf8mb4", collation="utf8mb4_nopad_bin"), nullable=False),
        sa.Column("action_code", mysql.VARCHAR(length=64, charset="utf8mb4", collation="utf8mb4_nopad_bin"), nullable=False),
        sa.Column("create_permission", sa.String(length=64), nullable=False),
        sa.Column("approve_permission", sa.String(length=64), nullable=False),
        sa.Column("required_steps", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("allow_delegation", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("threshold_json", sa.JSON(), nullable=True),
        sa.Column("validity_hours", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("change_reason", sa.String(length=500), nullable=False),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_approval_policy_rule"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_approval_policy_rule_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_approval_policy_rule_school",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_approval_policy_rule_creator"),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        sa.CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint("required_steps >= 1 AND required_steps <= 3", name="steps"),
        sa.CheckConstraint("validity_hours >= 1 AND validity_hours <= 720", name="validity"),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to > effective_from",
            name="dates",
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(rule_code)) > 0 AND CHAR_LENGTH(TRIM(target_kind)) > 0 AND CHAR_LENGTH(TRIM(action_code)) > 0",
            name="not_blank",
        ),
        sa.CheckConstraint(
            "target_kind = UPPER(target_kind) AND action_code = UPPER(action_code)",
            name="canonical_case",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_approval_policy_lookup",
        "approval_policy_rule",
        ["organization_id", "scope_type", "school_id", "target_kind", "action_code", "status"],
    )

    # 5. School-scoped academic progression rules
    op.create_table(
        "academic_progression_rule",
        *_tracked_cols(),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("config_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("rule_name", sa.String(length=160), nullable=False),
        sa.Column("source_class_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("source_stream_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("outcome_type", sa.String(length=32), nullable=False),
        sa.Column("target_class_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("target_stream_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("requires_approval", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("criteria_json", sa.JSON(), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", _STATUS_COL(), nullable=False),
        sa.Column("created_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_academic_progression_rule"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            [
                "school_academic_config.organization_id",
                "school_academic_config.school_id",
                "school_academic_config.id",
            ],
            name="fk_progression_config",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "source_class_id"],
            [
                "academic_class.organization_id",
                "academic_class.school_id",
                "academic_class.config_id",
                "academic_class.id",
            ],
            name="fk_progression_source_class",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "target_class_id"],
            [
                "academic_class.organization_id",
                "academic_class.school_id",
                "academic_class.config_id",
                "academic_class.id",
            ],
            name="fk_progression_target_class",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "source_stream_id"],
            [
                "academic_stream.organization_id",
                "academic_stream.school_id",
                "academic_stream.config_id",
                "academic_stream.id",
            ],
            name="fk_progression_source_stream",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "target_stream_id"],
            [
                "academic_stream.organization_id",
                "academic_stream.school_id",
                "academic_stream.config_id",
                "academic_stream.id",
            ],
            name="fk_progression_target_stream",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["user_account.id"],
            name="fk_academic_progression_rule_creator",
        ),
        sa.CheckConstraint(
            "outcome_type IN ('PROMOTE', 'GRADUATE', 'RETAIN', 'ALTERNATIVE_PATHWAY')",
            name="outcome",
        ),
        sa.CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED', 'CANCELLED')", name="status"),
        sa.CheckConstraint(
            "(outcome_type = 'GRADUATE' AND target_class_id IS NULL) OR (outcome_type <> 'GRADUATE' AND target_class_id IS NOT NULL)",
            name="target",
        ),
        sa.CheckConstraint(
            "outcome_type <> 'PROMOTE' OR target_class_id <> source_class_id",
            name="promote_diff_class",
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to > effective_from",
            name="dates",
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(rule_name)) > 0",
            name="not_blank",
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "ix_progression_lookup",
        "academic_progression_rule",
        ["organization_id", "school_id", "config_id", "source_class_id", "status"],
    )

    # 6. Seed starter policy definitions
    bind = op.get_bind()
    for defn in STARTER_POLICY_DEFINITIONS:
        bind.execute(
            text(
                "INSERT INTO policy_definition "
                "(policy_code, name, category, value_type, allowed_scopes, default_overridable, "
                "is_system_mandatory, default_value_json, validation_spec_json, description, status, row_version) "
                "VALUES (:code, :name, :cat, :vtype, :scopes, :ovr, :sys_m, :def_val, :spec, :descr, 'ACTIVE', 1)"
            ),
            {
                "code": defn["policy_code"],
                "name": defn["name"],
                "cat": defn["category"],
                "vtype": defn["value_type"],
                "scopes": defn["allowed_scopes"],
                "ovr": 1 if defn["default_overridable"] else 0,
                "sys_m": 1 if defn["is_system_mandatory"] else 0,
                "def_val": json.dumps(defn["default_value_json"]),
                "spec": json.dumps(defn["validation_spec_json"]) if defn["validation_spec_json"] is not None else None,
                "descr": defn["description"],
            },
        )

    # 7. Seed 4 new permissions and grant ONLY to TENANT_SUPER_ADMIN
    for code, resource, action, description in NEW_PERMISSIONS:
        existing_id = bind.execute(
            text("SELECT id FROM permission WHERE code = :code"), {"code": code}
        ).scalar()
        if existing_id is None:
            bind.execute(
                text(
                    "INSERT INTO permission (code, resource, action, description) "
                    "VALUES (:code, :res, :act, :descr)"
                ),
                {"code": code, "res": resource, "act": action, "descr": description},
            )
            perm_id = bind.execute(
                text("SELECT id FROM permission WHERE code = :code"), {"code": code}
            ).scalar()
        else:
            perm_id = existing_id

        super_admin_roles = bind.execute(
            text(
                "SELECT id, organization_id FROM role "
                "WHERE is_system_role = 1 AND role_code = 'TENANT_SUPER_ADMIN' AND scope_type = 'TENANT'"
            )
        ).all()
        for role_id, org_id in super_admin_roles:
            has_grant = bind.execute(
                text(
                    "SELECT id FROM role_permission "
                    "WHERE organization_id = :org AND role_id = :role AND permission_id = :perm"
                ),
                {"org": org_id, "role": role_id, "perm": perm_id},
            ).scalar()
            if has_grant is None:
                bind.execute(
                    text(
                        "INSERT INTO role_permission "
                        "(organization_id, role_id, permission_id, grant_status, row_version) "
                        "VALUES (:org, :role, :perm, 'ACTIVE', 1)"
                    ),
                    {"org": org_id, "role": role_id, "perm": perm_id},
                )


def downgrade() -> None:
    bind = op.get_bind()
    for tbl in (
        "academic_progression_rule",
        "approval_policy_rule",
        "school_setting",
        "policy_version",
    ):
        if bind.execute(text(f"SELECT id FROM {tbl} LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade 0029 while {tbl} records exist.")

    for code, _, _, _ in NEW_PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :code"), {"code": code}).scalar()
        if perm_id is not None:
            custom_grant = bind.execute(
                text(
                    "SELECT rp.id FROM role_permission rp "
                    "JOIN role r ON r.id = rp.role_id "
                    "WHERE rp.permission_id = :perm AND r.is_system_role = 0 LIMIT 1"
                ),
                {"perm": perm_id},
            ).scalar()
            if custom_grant is not None:
                raise RuntimeError(f"Cannot downgrade 0029 while custom roles hold {code}.")
            bind.execute(text("DELETE FROM role_permission WHERE permission_id = :perm"), {"perm": perm_id})
            bind.execute(text("DELETE FROM permission WHERE id = :perm"), {"perm": perm_id})

    op.drop_table("academic_progression_rule")
    op.drop_table("approval_policy_rule")
    op.drop_table("school_setting")
    op.drop_table("policy_version")
    op.drop_table("policy_definition")
