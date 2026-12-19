"""Student academic operations: subject enrollment, eligibility rules and exceptions (STU-022/023/028).

Revision ID: 0992
Revises: 0993
Create Date: 2026-12-21

ASUS (Student Foundation) line. Candidate migration; not activated on any persistent database.
Adds three student-side tables and one additive unique key on ``curriculum_offering`` (so a subject
assignment can prove it records the offering's own subject). No academic master, capacity master or
numbering table is added: subjects, offerings and capacity plans stay the School Foundation's.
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

TABLES = ("student_eligibility_exception", "student_subject_enrollment", "student_eligibility_rule")

PERMISSIONS = (
    ("student_academic.search", "student_academic", "search",
     "Search students by academic year, enrollment status, class, section, stream and campus"),
    ("student_subject.view", "student_subject", "view", "View the subjects a student takes in an enrollment"),
    ("student_subject.manage", "student_subject", "manage", "Assign, change and end a student's subjects"),
    ("student_eligibility.evaluate", "student_eligibility", "evaluate",
     "Evaluate whether a student may enter or activate an enrollment"),
    ("student_eligibility.manage", "student_eligibility", "manage",
     "Configure the school's own enrollment eligibility rules"),
    ("student_eligibility.exception", "student_eligibility", "exception",
     "Record or revoke an exception to a school eligibility rule for one enrollment"),
    ("student_capacity.view", "student_capacity", "view",
     "See approved capacity and the seats taken or reserved in an academic year"),
    ("student_roster.view", "student_roster", "view",
     "View academic rosters by year, class, section, stream and campus, now or as of a date"),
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
            raise RuntimeError(f"Cannot downgrade 0992 while custom roles hold {code}.")
        bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
        bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})


revision = "0992"
down_revision = "0993"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_curr_offering_scope_subject", "curriculum_offering",
        ["organization_id", "school_id", "config_id", "id", "subject_id"],
    )

    op.create_table(
        "student_eligibility_rule", *_std(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("rule_code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("rule_type", STATUS, nullable=False),
        sa.Column("academic_year_id", ID, nullable=True),
        sa.Column("applies_class_code", sa.String(40), nullable=True),
        sa.Column("threshold_years", sa.Integer(), nullable=True),
        sa.Column("reference_class_code", sa.String(40), nullable=True),
        sa.Column("document_category", sa.String(40), nullable=True),
        sa.Column("min_verification", STATUS, nullable=True),
        sa.Column("allows_exception", mysql.TINYINT(), nullable=False, server_default=sa.text("0")),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("created_by_user_id", ID, nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_elig_rule_organization"),
        sa.ForeignKeyConstraint(["organization_id", "school_id"], ["school.organization_id", "school.id"],
                                name="fk_elig_rule_school"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_elig_rule_year"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name="fk_elig_rule_created_by"),
        sa.UniqueConstraint("organization_id", "school_id", "id", name="uq_elig_rule_scope"),
        sa.UniqueConstraint("organization_id", "school_id", "rule_code", name="uq_elig_rule_code"),
        sa.CheckConstraint(
            "rule_type IN ('MIN_AGE', 'MAX_AGE', 'PRIOR_CLASS_COMPLETED', 'DOCUMENT_VERIFIED')", name="type"),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        sa.CheckConstraint(
            "(rule_type IN ('MIN_AGE', 'MAX_AGE') AND threshold_years IS NOT NULL AND threshold_years BETWEEN 0 AND 100"
            " AND reference_class_code IS NULL AND document_category IS NULL AND min_verification IS NULL)"
            " OR (rule_type = 'PRIOR_CLASS_COMPLETED' AND reference_class_code IS NOT NULL"
            " AND threshold_years IS NULL AND document_category IS NULL AND min_verification IS NULL)"
            " OR (rule_type = 'DOCUMENT_VERIFIED' AND document_category IS NOT NULL AND min_verification IS NOT NULL"
            " AND threshold_years IS NULL AND reference_class_code IS NULL)",
            name="shape"),
        sa.CheckConstraint(
            "min_verification IS NULL OR min_verification IN"
            " ('INSTITUTION_PROVIDED', 'INTERNALLY_REVIEWED', 'EXTERNALLY_VERIFIED')", name="verification"),
        sa.CheckConstraint("allows_exception IN (0, 1)", name="exception_flag"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(rule_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0", name="not_blank"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_elig_rule_school", "student_eligibility_rule", ["organization_id", "school_id", "status"])

    op.create_table(
        "student_subject_enrollment", *_std(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("enrollment_id", ID, nullable=False),
        sa.Column("config_id", ID, nullable=False),
        sa.Column("offering_id", ID, nullable=False),
        sa.Column("subject_id", ID, nullable=False),
        sa.Column("selection_kind", STATUS, nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("reason", sa.String(240), nullable=True),
        sa.Column("replaces_id", ID, nullable=True),
        sa.Column("assigned_by_user_id", ID, nullable=True),
        sa.Column("ended_by_user_id", ID, nullable=True),
        sa.Column("live_marker", mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True),
                  nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_subj_enr_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "enrollment_id", "school_id", "student_id", "config_id"],
            ["student_enrollment.organization_id", "student_enrollment.id", "student_enrollment.school_id",
             "student_enrollment.student_id", "student_enrollment.config_id"],
            name="fk_subj_enr_enrollment"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "offering_id", "subject_id"],
            ["curriculum_offering.organization_id", "curriculum_offering.school_id", "curriculum_offering.config_id",
             "curriculum_offering.id", "curriculum_offering.subject_id"],
            name="fk_subj_enr_offering"),
        sa.ForeignKeyConstraint(["organization_id", "replaces_id"],
                                ["student_subject_enrollment.organization_id", "student_subject_enrollment.id"],
                                name="fk_subj_enr_replaces"),
        sa.ForeignKeyConstraint(["assigned_by_user_id"], ["user_account.id"], name="fk_subj_enr_assigned_by"),
        sa.ForeignKeyConstraint(["ended_by_user_id"], ["user_account.id"], name="fk_subj_enr_ended_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_subj_enr_org_id"),
        sa.UniqueConstraint("organization_id", "enrollment_id", "subject_id", "live_marker", name="uq_subj_enr_live"),
        sa.CheckConstraint("status IN ('ACTIVE', 'ENDED')", name="status"),
        sa.CheckConstraint("selection_kind IN ('MANDATORY', 'ELECTIVE')", name="kind"),
        sa.CheckConstraint("(status = 'ENDED') = (effective_to IS NOT NULL)", name="ended"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        sa.CheckConstraint("reason IS NULL OR CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_subj_enr_enrollment", "student_subject_enrollment",
                    ["organization_id", "enrollment_id", "status"])
    op.create_index("ix_subj_enr_student", "student_subject_enrollment", ["organization_id", "school_id", "student_id"])

    op.create_table(
        "student_eligibility_exception", *_std(),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("student_id", ID, nullable=False),
        sa.Column("enrollment_id", ID, nullable=False),
        sa.Column("config_id", ID, nullable=False),
        sa.Column("rule_id", ID, nullable=False),
        sa.Column("original_outcome", STATUS, nullable=False, server_default=sa.text("'FAILED'")),
        sa.Column("original_reason_code", sa.String(40), nullable=False),
        sa.Column("reason", sa.String(240), nullable=False),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("granted_by_user_id", ID, nullable=True),
        sa.Column("revoked_by_user_id", ID, nullable=True),
        sa.Column("revoked_at", INSTANT, nullable=True),
        sa.Column("revoke_reason", sa.String(240), nullable=True),
        sa.Column("live_marker", mysql.TINYINT(), sa.Computed("IF(status = 'ACTIVE', 1, NULL)", persisted=True),
                  nullable=True),
        *_tail(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name="fk_elig_exc_organization"),
        sa.ForeignKeyConstraint(
            ["organization_id", "enrollment_id", "school_id", "student_id", "config_id"],
            ["student_enrollment.organization_id", "student_enrollment.id", "student_enrollment.school_id",
             "student_enrollment.student_id", "student_enrollment.config_id"],
            name="fk_elig_exc_enrollment"),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "rule_id"],
            ["student_eligibility_rule.organization_id", "student_eligibility_rule.school_id",
             "student_eligibility_rule.id"],
            name="fk_elig_exc_rule"),
        sa.ForeignKeyConstraint(["granted_by_user_id"], ["user_account.id"], name="fk_elig_exc_granted_by"),
        sa.ForeignKeyConstraint(["revoked_by_user_id"], ["user_account.id"], name="fk_elig_exc_revoked_by"),
        sa.UniqueConstraint("organization_id", "id", name="uq_elig_exc_org_id"),
        sa.UniqueConstraint("organization_id", "enrollment_id", "rule_id", "live_marker", name="uq_elig_exc_live"),
        sa.CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
        sa.CheckConstraint("original_outcome = 'FAILED'", name="original"),
        sa.CheckConstraint(
            "(status = 'REVOKED') = (revoked_at IS NOT NULL AND revoked_by_user_id IS NOT NULL"
            " AND revoke_reason IS NOT NULL)"
            " AND (status = 'REVOKED' OR (revoked_at IS NULL AND revoked_by_user_id IS NULL"
            " AND revoke_reason IS NULL))",
            name="revoked"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        **TABLE_KWARGS,
    )
    op.create_index("ix_elig_exc_enrollment", "student_eligibility_exception",
                    ["organization_id", "enrollment_id", "status"])

    _seed(op.get_bind())


def downgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(text(f"SELECT id FROM `{table}` LIMIT 1")).scalar() is not None:
            raise RuntimeError(f"Cannot downgrade 0992 while {table} records exist.")
    _unseed(bind)
    for table in TABLES:
        op.drop_table(table)
    op.drop_constraint("uq_curr_offering_scope_subject", "curriculum_offering", type_="unique")
