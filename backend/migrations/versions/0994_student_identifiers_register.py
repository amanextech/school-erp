"""Student institutional identifiers, General Register and readmission decision gate
(STU-004, STU-005, STU-018, STU-019).

Revision ID: 0994
Revises: 0995
Create Date: 2026-12-19

ASUS (Student Foundation) line. Candidate migration; not activated on any persistent database.
Adds no counter of its own: numbers are issued by the SCH-031 engine (``numbering_*``).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

ID = mysql.BIGINT(unsigned=True)
INSTANT = mysql.DATETIME(fsp=6)
STATUS = mysql.VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
TABLE_KWARGS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}

TABLES = ("register_readmission_decision", "general_register_entry", "student_identifier", "school_register_policy")

PERMISSIONS = (
    ("student_identifier.view", "student_identifier", "view",
     "View student admission and GR numbers and register entries"),
    ("student_identifier.allocate", "student_identifier", "allocate",
     "Issue admission and GR numbers from the school's numbering schemes"),
    ("student_identifier.correct", "student_identifier", "correct",
     "Correct or manually issue a student's admission or GR number with a recorded reason"),
    ("student_register.manage", "student_register", "manage",
     "Establish, finalize and record exit references on General Register entries"),
    ("student_register.decide", "student_register", "decide",
     "Set the school's GR rule for returning students and decide individual cases"),
)


def _std() -> list[sa.Column]:
    return [
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("created_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)")),
    ]


def _tail() -> list[sa.Column]:
    return [
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False, server_default=sa.text("1")),
        sa.Column("updated_at", INSTANT, nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(6)"),
                  onupdate=sa.text("CURRENT_TIMESTAMP(6)")),
    ]


def _seed(bind) -> None:
    roles = bind.execute(text(
        "SELECT id, organization_id FROM role "
        "WHERE is_system_role = 1 AND role_code = 'TENANT_SUPER_ADMIN' AND scope_type = 'TENANT'")).all()
    for code, resource, action, description in PERMISSIONS:
        if bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar() is None:
            bind.execute(text("INSERT INTO permission (code, resource, action, description) VALUES (:c, :r, :a, :d)"),
                         {"c": code, "r": resource, "a": action, "d": description})
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        for role_id, org_id in roles:
            bind.execute(text(
                "INSERT INTO role_permission (organization_id, role_id, permission_id, grant_status, row_version) "
                "VALUES (:org, :role, :perm, 'ACTIVE', 1)"), {"org": org_id, "role": role_id, "perm": perm_id})


def _unseed(bind) -> None:
    for code, _, _, _ in PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        if perm_id is None:
            continue
        custom = bind.execute(text(
            "SELECT rp.id FROM role_permission rp JOIN role r ON r.id = rp.role_id "
            "WHERE rp.permission_id = :p AND r.is_system_role = 0 LIMIT 1"), {"p": perm_id}).scalar()
        if custom is not None:
            raise RuntimeError(f"Cannot downgrade 0994 while custom roles hold {code}.")
        bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
        bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})


revision = "0994"
down_revision = "0995"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The record already names its school and student; this lets dependants prove they match it.
    op.create_unique_constraint(
        "uq_student_record_scope", "student_school_record", ["organization_id", "id", "school_id", "student_id"]
    )

    op.create_table(
        "school_register_policy", *_std(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("readmission_gr_rule", STATUS, nullable=False),
        sa.Column("basis_reference", sa.String(240), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("retired_on", sa.Date(), nullable=True),
        sa.Column("decided_by_user_id", ID, nullable=True),
        sa.Column("live_marker", mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True), nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_reg_policy_organization"),
        sa.ForeignKeyConstraint(["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_reg_policy_school"),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["user_account.id"], name="fk_reg_policy_decided_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_reg_policy_org_id"),
        sa.UniqueConstraint("organization_id", "school_id", "live_marker", name="uq_reg_policy_live"),
        sa.CheckConstraint("readmission_gr_rule IN ('REUSE_PREVIOUS', 'ALLOCATE_NEW', 'CASE_BY_CASE')", name="rule"),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint("(status = 'RETIRED') = (retired_on IS NOT NULL)", name="retired"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(basis_reference)) > 0", name="basis_not_blank"),
        **TABLE_KWARGS,
    )

    op.create_table(
        "student_identifier", *_std(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("student_school_record_id", ID, nullable=False),
        sa.Column("registry_type", STATUS, nullable=False),
        sa.Column("identifier_value", sa.String(120), nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'CURRENT'")),
        sa.Column("source", STATUS, nullable=False),
        sa.Column("allocation_id", ID, nullable=True),
        sa.Column("effective_on", sa.Date(), nullable=False),
        sa.Column("superseded_on", sa.Date(), nullable=True),
        sa.Column("replaces_identifier_id", ID, nullable=True),
        sa.Column("reason", sa.String(240), nullable=True),
        sa.Column("issued_by_user_id", ID, nullable=True),
        sa.Column("current_marker", mysql.TINYINT(), sa.Computed("IF(status = 'CURRENT', 1, NULL)", persisted=True), nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_identifier_organization"),
        sa.ForeignKeyConstraint(["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_identifier_school"),
        sa.ForeignKeyConstraint(
            ["organization_id", "student_school_record_id", "school_id", "student_id"],
            ["student_school_record.organization_id", "student_school_record.id",
             "student_school_record.school_id", "student_school_record.student_id"],
            name="fk_identifier_record"),
        sa.ForeignKeyConstraint(["allocation_id"], ["numbering_allocation.id"], name="fk_identifier_allocation"),
        sa.ForeignKeyConstraint(["issued_by_user_id"], ["user_account.id"], name="fk_identifier_issued_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_identifier_org_id"),
        sa.UniqueConstraint("organization_id", "school_id", "registry_type", "identifier_value", name="uq_identifier_value"),
        sa.UniqueConstraint("organization_id", "student_school_record_id", "registry_type", "current_marker", name="uq_identifier_current"),
        sa.UniqueConstraint("allocation_id", name="uq_identifier_allocation"),
        sa.CheckConstraint("registry_type IN ('ADMISSION_NO', 'GR_NO')", name="registry"),
        sa.CheckConstraint("status IN ('CURRENT', 'SUPERSEDED')", name="status"),
        sa.CheckConstraint("source IN ('ALLOCATED', 'MANUAL', 'CORRECTION')", name="source"),
        sa.CheckConstraint("(status = 'SUPERSEDED') = (superseded_on IS NOT NULL)", name="superseded"),
        sa.CheckConstraint("superseded_on IS NULL OR superseded_on >= effective_on", name="dates"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(identifier_value)) > 0", name="value_not_blank"),
        sa.CheckConstraint(
            "(source = 'ALLOCATED' AND allocation_id IS NOT NULL AND replaces_identifier_id IS NULL AND reason IS NULL)"
            " OR (source = 'MANUAL' AND allocation_id IS NULL AND replaces_identifier_id IS NULL AND reason IS NOT NULL)"
            " OR (source = 'CORRECTION' AND allocation_id IS NULL AND replaces_identifier_id IS NOT NULL"
            " AND reason IS NOT NULL)",
            name="provenance"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_identifier_student", "student_identifier", ["organization_id", "school_id", "student_id"])
    # Added after the table exists: the self-reference needs the (organization_id, id) key.
    op.create_foreign_key(
        "fk_identifier_replaces", "student_identifier", "student_identifier",
        ["organization_id", "replaces_identifier_id"], ["organization_id", "id"],
    )

    op.create_table(
        "general_register_entry", *_std(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("student_school_record_id", ID, nullable=False),
        sa.Column("registered_on", sa.Date(), nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("exit_on", sa.Date(), nullable=True),
        sa.Column("exit_reference", sa.String(80), nullable=True),
        sa.Column("admission_identifier_id", ID, nullable=True),
        sa.Column("gr_identifier_id", ID, nullable=True),
        sa.Column("previous_entry_id", ID, nullable=True),
        sa.Column("readmission_rule", STATUS, nullable=True),
        sa.Column("readmission_basis", STATUS, nullable=True),
        sa.Column("readmission_policy_id", ID, nullable=True),
        sa.Column("finalized_at", INSTANT, nullable=True),
        sa.Column("finalized_by_user_id", ID, nullable=True),
        sa.Column("created_by_user_id", ID, nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_register_organization"),
        sa.ForeignKeyConstraint(["organization_id", "school_id"], ["school.organization_id", "school.id"], name="fk_register_school"),
        sa.ForeignKeyConstraint(
            ["organization_id", "student_school_record_id", "school_id", "student_id"],
            ["student_school_record.organization_id", "student_school_record.id",
             "student_school_record.school_id", "student_school_record.student_id"],
            name="fk_register_record"),
        sa.ForeignKeyConstraint(["organization_id", "admission_identifier_id"],
                                ["student_identifier.organization_id", "student_identifier.id"], name="fk_register_admission"),
        sa.ForeignKeyConstraint(["organization_id", "gr_identifier_id"],
                                ["student_identifier.organization_id", "student_identifier.id"], name="fk_register_gr"),
        sa.ForeignKeyConstraint(["organization_id", "readmission_policy_id"],
                                ["school_register_policy.organization_id", "school_register_policy.id"], name="fk_register_policy"),
        sa.ForeignKeyConstraint(["finalized_by_user_id"], ["user_account.id"], name="fk_register_finalized_by"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_register_created_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_register_org_id"),
        sa.UniqueConstraint("organization_id", "id", "school_id", "student_id", name="uq_register_scope"),
        sa.UniqueConstraint("organization_id", "student_school_record_id", name="uq_register_record"),
        sa.CheckConstraint("status IN ('ACTIVE', 'WITHDRAWN', 'TRANSFERRED')", name="status"),
        sa.CheckConstraint("(status = 'ACTIVE') = (exit_on IS NULL)", name="exit"),
        sa.CheckConstraint("exit_reference IS NULL OR exit_on IS NOT NULL", name="exit_reference"),
        sa.CheckConstraint("exit_on IS NULL OR exit_on >= registered_on", name="dates"),
        sa.CheckConstraint(
            "readmission_rule IS NULL OR readmission_rule IN ('REUSE_PREVIOUS', 'ALLOCATE_NEW', 'NOT_APPLICABLE')",
            name="rule"),
        sa.CheckConstraint(
            "readmission_basis IS NULL OR readmission_basis IN ('POLICY', 'DECISION', 'NOT_APPLICABLE')",
            name="basis"),
        sa.CheckConstraint(
            "(previous_entry_id IS NULL) = (readmission_rule IS NULL)"
            " AND (previous_entry_id IS NULL) = (readmission_basis IS NULL)"
            " AND ((readmission_rule = 'NOT_APPLICABLE') = (readmission_basis = 'NOT_APPLICABLE')"
            " OR readmission_rule IS NULL)"
            " AND ((readmission_basis = 'POLICY') = (readmission_policy_id IS NOT NULL)"
            " OR readmission_basis IS NULL)",
            name="readmission"),
        sa.CheckConstraint("(finalized_at IS NULL) = (finalized_by_user_id IS NULL)", name="finalized"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_register_student", "general_register_entry", ["organization_id", "school_id", "student_id"])
    op.create_foreign_key(
        "fk_register_previous", "general_register_entry", "general_register_entry",
        ["organization_id", "previous_entry_id"], ["organization_id", "id"],
    )

    op.create_table(
        "register_readmission_decision", *_std(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("previous_entry_id", ID, nullable=False),
        sa.Column("decision", STATUS, nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("basis_reference", sa.String(240), nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("consumed_by_entry_id", ID, nullable=True),
        sa.Column("decided_by_user_id", ID, nullable=True),
        sa.Column("live_marker", mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True), nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_readm_decision_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "previous_entry_id", "school_id", "student_id"],
            ["general_register_entry.organization_id", "general_register_entry.id",
             "general_register_entry.school_id", "general_register_entry.student_id"],
            name="fk_readm_decision_previous"),
        sa.ForeignKeyConstraint(["organization_id", "consumed_by_entry_id"],
                                ["general_register_entry.organization_id", "general_register_entry.id"],
                                name="fk_readm_decision_consumed"),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["user_account.id"], name="fk_readm_decision_decided_by"),
        sa.UniqueConstraint("organization_id", "previous_entry_id", "live_marker", name="uq_readm_decision_live"),
        sa.UniqueConstraint("organization_id", "consumed_by_entry_id", name="uq_readm_decision_consumed"),
        sa.CheckConstraint("decision IN ('REUSE_PREVIOUS', 'ALLOCATE_NEW')", name="decision"),
        sa.CheckConstraint("status IN ('ACTIVE', 'SUPERSEDED')", name="status"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0 AND CHAR_LENGTH(TRIM(basis_reference)) > 0", name="justified"),
        sa.CheckConstraint("consumed_by_entry_id IS NULL OR status = 'ACTIVE'", name="consumed_active"),
        **TABLE_KWARGS,
    )

    _seed(op.get_bind())


def downgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(text(f"SELECT id FROM `{table}` LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade 0994 while {table} records exist.")
    _unseed(bind)
    op.drop_table("register_readmission_decision")
    op.drop_table("general_register_entry")
    op.drop_table("student_identifier")
    op.drop_table("school_register_policy")
    op.drop_constraint("uq_student_record_scope", "student_school_record", type_="unique")
