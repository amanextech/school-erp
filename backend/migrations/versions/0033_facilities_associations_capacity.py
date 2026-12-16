"""Campus facilities, academic associations, and capacity planning (SCH-025, SCH-035, SCH-026).

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-15
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0033"
down_revision = "0032"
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
        "campus_building",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("campus_id", ID, nullable=False),
        sa.Column("building_code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        *_std_tail(),
        sa.ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_campus_building_campus",
        ),
        sa.UniqueConstraint("organization_id", "campus_id", "building_code", name="uq_campus_building_code"),
        sa.UniqueConstraint("organization_id", "campus_id", "id", name="uq_campus_building_campus_id"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE', 'RETIRED')", name="ck_campus_building_status"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(building_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="ck_campus_building_not_blank",
        ),
        **TABLE_KWARGS,
    )
    op.create_index("ix_campus_building_campus_status", "campus_building", ["organization_id", "campus_id", "status"])

    op.create_table(
        "campus_floor",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("campus_id", ID, nullable=False),
        sa.Column("building_id", ID, nullable=False),
        sa.Column("floor_code", sa.String(40), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        *_std_tail(),
        sa.ForeignKeyConstraint(
            ["organization_id", "campus_id", "building_id"],
            ["campus_building.organization_id", "campus_building.campus_id", "campus_building.id"],
            name="fk_campus_floor_building",
        ),
        sa.UniqueConstraint("organization_id", "campus_id", "building_id", "floor_code", name="uq_campus_floor_code"),
        sa.UniqueConstraint("organization_id", "campus_id", "building_id", "id", name="uq_campus_floor_building_id"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE', 'RETIRED')", name="ck_campus_floor_status"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(floor_code)) > 0 AND CHAR_LENGTH(TRIM(label)) > 0",
            name="ck_campus_floor_not_blank",
        ),
        **TABLE_KWARGS,
    )
    op.create_index(
        "ix_campus_floor_building_order",
        "campus_floor",
        ["organization_id", "campus_id", "building_id", "display_order"],
    )

    op.create_table(
        "campus_facility",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("campus_id", ID, nullable=False),
        sa.Column("building_id", ID, nullable=True),
        sa.Column("floor_id", ID, nullable=True),
        sa.Column("facility_code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("facility_type", sa.String(40), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("physical_capacity", sa.Integer(), nullable=True),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        *_std_tail(),
        sa.ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_campus_facility_campus",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "campus_id", "building_id"],
            ["campus_building.organization_id", "campus_building.campus_id", "campus_building.id"],
            name="fk_campus_facility_building",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "campus_id", "building_id", "floor_id"],
            ["campus_floor.organization_id", "campus_floor.campus_id", "campus_floor.building_id", "campus_floor.id"],
            name="fk_campus_facility_floor",
        ),
        sa.UniqueConstraint("organization_id", "campus_id", "facility_code", name="uq_campus_facility_code"),
        sa.UniqueConstraint("organization_id", "campus_id", "id", name="uq_campus_facility_campus_id"),
        sa.CheckConstraint("floor_id IS NULL OR building_id IS NOT NULL", name="ck_campus_facility_floor_requires_building"),
        sa.CheckConstraint("physical_capacity IS NULL OR physical_capacity > 0", name="ck_campus_facility_positive_capacity"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE', 'RETIRED')", name="ck_campus_facility_status"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(facility_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0 AND CHAR_LENGTH(TRIM(facility_type)) > 0",
            name="ck_campus_facility_not_blank",
        ),
        **TABLE_KWARGS,
    )
    op.create_index(
        "ix_campus_facility_campus_type",
        "campus_facility",
        ["organization_id", "campus_id", "facility_type", "status"],
    )

    op.create_table(
        "academic_campus_association",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("config_id", ID, nullable=False),
        sa.Column("target_kind", sa.String(24), nullable=False),
        sa.Column("level_id", ID, nullable=True),
        sa.Column("class_id", ID, nullable=True),
        sa.Column("stream_id", ID, nullable=True),
        sa.Column("section_id", ID, nullable=True),
        sa.Column(
            "target_ref_id",
            ID,
            sa.Computed("COALESCE(section_id, stream_id, class_id, level_id, 0)", persisted=True),
            nullable=True,
        ),
        sa.Column("campus_id", ID, nullable=False),
        sa.Column("campus_code_snapshot", sa.String(40), nullable=True),
        sa.Column("campus_name_snapshot", sa.String(180), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        *_std_tail(),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_acad_campus_assoc_config",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "level_id"],
            ["academic_level.organization_id", "academic_level.school_id", "academic_level.config_id", "academic_level.id"],
            name="fk_acad_campus_assoc_level",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            ["academic_class.organization_id", "academic_class.school_id", "academic_class.config_id", "academic_class.id"],
            name="fk_acad_campus_assoc_class",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            ["academic_stream.organization_id", "academic_stream.school_id", "academic_stream.config_id", "academic_stream.id"],
            name="fk_acad_campus_assoc_stream",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "section_id"],
            ["academic_section.organization_id", "academic_section.school_id", "academic_section.config_id", "academic_section.id"],
            name="fk_acad_campus_assoc_section",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_acad_campus_assoc_campus",
        ),
        sa.CheckConstraint("target_kind IN ('CONFIG', 'LEVEL', 'CLASS', 'STREAM', 'SECTION')", name="ck_acad_campus_assoc_target_kind"),
        sa.CheckConstraint(
            "(target_kind = 'CONFIG' AND level_id IS NULL AND class_id IS NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (target_kind = 'LEVEL' AND level_id IS NOT NULL AND class_id IS NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (target_kind = 'CLASS' AND level_id IS NULL AND class_id IS NOT NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (target_kind = 'STREAM' AND level_id IS NULL AND class_id IS NULL AND stream_id IS NOT NULL AND section_id IS NULL)"
            " OR (target_kind = 'SECTION' AND level_id IS NULL AND class_id IS NULL AND stream_id IS NULL AND section_id IS NOT NULL)",
            name="ck_acad_campus_assoc_target_shape",
        ),
        sa.CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="ck_acad_campus_assoc_dates"),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="ck_acad_campus_assoc_status"),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(campus_name_snapshot)) > 0", name="ck_acad_campus_assoc_snapshot_not_blank"),
        **TABLE_KWARGS,
    )
    op.create_index(
        "ix_acad_campus_assoc_lookup",
        "academic_campus_association",
        ["organization_id", "school_id", "config_id", "target_kind", "target_ref_id", "status"],
    )
    op.create_index("ix_acad_campus_assoc_campus", "academic_campus_association", ["organization_id", "campus_id", "status"])

    op.create_table(
        "academic_facility_association",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("config_id", ID, nullable=False),
        sa.Column("target_kind", sa.String(24), nullable=False),
        sa.Column("level_id", ID, nullable=True),
        sa.Column("class_id", ID, nullable=True),
        sa.Column("stream_id", ID, nullable=True),
        sa.Column("section_id", ID, nullable=True),
        sa.Column(
            "target_ref_id",
            ID,
            sa.Computed("COALESCE(section_id, stream_id, class_id, level_id, 0)", persisted=True),
            nullable=True,
        ),
        sa.Column("campus_id", ID, nullable=False),
        sa.Column("facility_id", ID, nullable=False),
        sa.Column("facility_code_snapshot", sa.String(40), nullable=False),
        sa.Column("facility_name_snapshot", sa.String(160), nullable=False),
        sa.Column("facility_type_snapshot", sa.String(40), nullable=False),
        sa.Column("facility_capacity_snapshot", sa.Integer(), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'ACTIVE'")),
        *_std_tail(),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_acad_fac_assoc_config",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "level_id"],
            ["academic_level.organization_id", "academic_level.school_id", "academic_level.config_id", "academic_level.id"],
            name="fk_acad_fac_assoc_level",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            ["academic_class.organization_id", "academic_class.school_id", "academic_class.config_id", "academic_class.id"],
            name="fk_acad_fac_assoc_class",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            ["academic_stream.organization_id", "academic_stream.school_id", "academic_stream.config_id", "academic_stream.id"],
            name="fk_acad_fac_assoc_stream",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "section_id"],
            ["academic_section.organization_id", "academic_section.school_id", "academic_section.config_id", "academic_section.id"],
            name="fk_acad_fac_assoc_section",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "campus_id", "facility_id"],
            ["campus_facility.organization_id", "campus_facility.campus_id", "campus_facility.id"],
            name="fk_acad_fac_assoc_facility",
        ),
        sa.CheckConstraint("target_kind IN ('CONFIG', 'LEVEL', 'CLASS', 'STREAM', 'SECTION')", name="ck_acad_fac_assoc_target_kind"),
        sa.CheckConstraint(
            "(target_kind = 'CONFIG' AND level_id IS NULL AND class_id IS NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (target_kind = 'LEVEL' AND level_id IS NOT NULL AND class_id IS NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (target_kind = 'CLASS' AND level_id IS NULL AND class_id IS NOT NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (target_kind = 'STREAM' AND level_id IS NULL AND class_id IS NULL AND stream_id IS NOT NULL AND section_id IS NULL)"
            " OR (target_kind = 'SECTION' AND level_id IS NULL AND class_id IS NULL AND stream_id IS NULL AND section_id IS NOT NULL)",
            name="ck_acad_fac_assoc_target_shape",
        ),
        sa.CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="ck_acad_fac_assoc_dates"),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="ck_acad_fac_assoc_status"),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(facility_code_snapshot)) > 0"
            " AND CHAR_LENGTH(TRIM(facility_name_snapshot)) > 0"
            " AND CHAR_LENGTH(TRIM(facility_type_snapshot)) > 0",
            name="ck_acad_fac_assoc_snapshot_not_blank",
        ),
        **TABLE_KWARGS,
    )
    op.create_index(
        "ix_acad_fac_assoc_lookup",
        "academic_facility_association",
        ["organization_id", "school_id", "config_id", "target_kind", "target_ref_id", "status"],
    )
    op.create_index(
        "ix_acad_fac_assoc_facility",
        "academic_facility_association",
        ["organization_id", "campus_id", "facility_id", "status"],
    )

    op.create_table(
        "academic_capacity_plan",
        sa.Column("id", ID, primary_key=True, autoincrement=True),
        sa.Column("organization_id", ID, nullable=False),
        sa.Column("school_id", ID, nullable=False),
        sa.Column("academic_year_id", ID, nullable=False),
        sa.Column("config_id", ID, nullable=False),
        sa.Column("scope_level", sa.String(24), nullable=False),
        sa.Column("class_id", ID, nullable=True),
        sa.Column("stream_id", ID, nullable=True),
        sa.Column("section_id", ID, nullable=True),
        sa.Column("campus_id", ID, nullable=True),
        sa.Column(
            "scope_ref_id",
            ID,
            sa.Computed("COALESCE(section_id, stream_id, class_id, 0)", persisted=True),
            nullable=True,
        ),
        sa.Column("campus_ref_id", ID, sa.Computed("COALESCE(campus_id, 0)", persisted=True), nullable=True),
        sa.Column(
            "approved_slot_marker",
            mysql.INTEGER(unsigned=True),
            # F-19: one APPROVED period per start date; consecutive non-overlapping APPROVED periods
            # (current plan plus an approved future-effective replacement) may coexist.
            sa.Computed("IF(status = 'APPROVED', TO_DAYS(effective_from), NULL)", persisted=True),
            nullable=True,
        ),
        sa.Column(
            "pending_slot_marker",
            mysql.TINYINT(),
            sa.Computed("IF(status IN ('DRAFT', 'PENDING_APPROVAL'), 1, NULL)", persisted=True),
            nullable=True,
        ),
        sa.Column("revision_number", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("supersedes_plan_id", ID, nullable=True),
        sa.Column("planned_capacity", sa.Integer(), nullable=False),
        sa.Column("approved_capacity", sa.Integer(), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("remarks", sa.String(500), nullable=True),
        sa.Column("status", STATUS, nullable=False, server_default=sa.text("'DRAFT'")),
        sa.Column("approval_request_id", ID, nullable=True),
        sa.Column("created_by_user_id", ID, sa.ForeignKey("user_account.id"), nullable=False),
        sa.Column("approved_by_user_id", ID, sa.ForeignKey("user_account.id"), nullable=True),
        sa.Column("approved_at", INSTANT, nullable=True),
        *_std_tail(),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id"],
            ["academic_year.organization_id", "academic_year.school_id", "academic_year.id"],
            name="fk_acad_cap_plan_year",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id"],
            ["school_academic_config.organization_id", "school_academic_config.school_id", "school_academic_config.id"],
            name="fk_acad_cap_plan_config",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "class_id"],
            ["academic_class.organization_id", "academic_class.school_id", "academic_class.config_id", "academic_class.id"],
            name="fk_acad_cap_plan_class",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "stream_id"],
            ["academic_stream.organization_id", "academic_stream.school_id", "academic_stream.config_id", "academic_stream.id"],
            name="fk_acad_cap_plan_stream",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "config_id", "section_id"],
            ["academic_section.organization_id", "academic_section.school_id", "academic_section.config_id", "academic_section.id"],
            name="fk_acad_cap_plan_section",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "campus_id"],
            ["campus.organization_id", "campus.id"],
            name="fk_acad_cap_plan_campus",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "school_id",
            "academic_year_id",
            "config_id",
            "id",
            name="uq_acad_cap_plan_scope_id",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id", "academic_year_id", "config_id", "supersedes_plan_id"],
            [
                "academic_capacity_plan.organization_id",
                "academic_capacity_plan.school_id",
                "academic_capacity_plan.academic_year_id",
                "academic_capacity_plan.config_id",
                "academic_capacity_plan.id",
            ],
            name="fk_acad_cap_plan_supersedes",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "approval_request_id"],
            ["approval_request.organization_id", "approval_request.id"],
            name="fk_acad_cap_plan_approval",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "school_id",
            "academic_year_id",
            "config_id",
            "scope_level",
            "scope_ref_id",
            "campus_ref_id",
            "approved_slot_marker",
            name="uq_academic_capacity_plan_approved",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "school_id",
            "academic_year_id",
            "config_id",
            "scope_level",
            "scope_ref_id",
            "campus_ref_id",
            "pending_slot_marker",
            name="uq_academic_capacity_plan_pending",
        ),
        sa.CheckConstraint("scope_level IN ('SCHOOL', 'CLASS', 'STREAM', 'SECTION')", name="ck_acad_cap_plan_scope_level"),
        sa.CheckConstraint(
            "(scope_level = 'SCHOOL' AND class_id IS NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (scope_level = 'CLASS' AND class_id IS NOT NULL AND stream_id IS NULL AND section_id IS NULL)"
            " OR (scope_level = 'STREAM' AND class_id IS NULL AND stream_id IS NOT NULL AND section_id IS NULL)"
            " OR (scope_level = 'SECTION' AND class_id IS NULL AND stream_id IS NULL AND section_id IS NOT NULL)",
            name="ck_acad_cap_plan_scope_shape",
        ),
        sa.CheckConstraint("planned_capacity >= 0", name="ck_acad_cap_plan_planned_nonneg"),
        sa.CheckConstraint("approved_capacity IS NULL OR approved_capacity >= 0", name="ck_acad_cap_plan_approved_nonneg"),
        sa.CheckConstraint("revision_number >= 1", name="ck_acad_cap_plan_revision_pos"),
        # Capacity plan end dates are INCLUSIVE (bounded by academic_year.ends_on); a one-day period is valid.
        sa.CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="ck_acad_cap_plan_dates"),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'REJECTED', 'SUPERSEDED', 'RETIRED')",
            name="ck_acad_cap_plan_status",
        ),
        sa.CheckConstraint(
            "(status IN ('DRAFT', 'PENDING_APPROVAL', 'REJECTED') AND approved_capacity IS NULL)"
            " OR (status = 'APPROVED' AND approved_capacity IS NOT NULL)"
            " OR (status IN ('SUPERSEDED', 'RETIRED'))",
            name="ck_acad_cap_plan_approved_value_state",
        ),
        **TABLE_KWARGS,
    )
    op.create_index(
        "ix_acad_cap_plan_lookup",
        "academic_capacity_plan",
        ["organization_id", "school_id", "academic_year_id", "scope_level", "status"],
    )

    op.execute(
        sa.text(
            "INSERT INTO permission (code, resource, action, description) "
            "VALUES ('academic_capacity.approve', 'academic_capacity', 'approve', 'Approve or retire approved academic capacity plans')"
        )
    )
    conn = op.get_bind()
    perm_id = conn.execute(
        sa.text("SELECT id FROM permission WHERE code = 'academic_capacity.approve'")
    ).scalar_one()
    super_admin_roles = conn.execute(
        sa.text(
            "SELECT id, organization_id FROM role "
            "WHERE is_system_role = 1 AND role_code = 'TENANT_SUPER_ADMIN' AND scope_type = 'TENANT'"
        )
    ).all()
    for role_id, org_id in super_admin_roles:
        has_grant = conn.execute(
            sa.text(
                "SELECT id FROM role_permission "
                "WHERE organization_id = :org AND role_id = :role AND permission_id = :perm"
            ),
            {"org": org_id, "role": role_id, "perm": perm_id},
        ).scalar()
        if has_grant is None:
            conn.execute(
                sa.text(
                    "INSERT INTO role_permission "
                    "(organization_id, role_id, permission_id, grant_status, row_version) "
                    "VALUES (:org, :role, :perm, 'ACTIVE', 1)"
                ),
                {"org": org_id, "role": role_id, "perm": perm_id},
            )


def downgrade() -> None:
    conn = op.get_bind()
    for tbl in (
        "academic_capacity_plan",
        "academic_facility_association",
        "academic_campus_association",
        "campus_facility",
        "campus_floor",
        "campus_building",
    ):
        cnt = conn.execute(sa.text(f"SELECT COUNT(*) FROM `{tbl}`")).scalar_one()
        if cnt:
            raise RuntimeError(f"Cannot downgrade 0033 while {tbl} records exist.")

    custom_refs = conn.execute(
        sa.text(
            "SELECT COUNT(*) FROM role_permission rp "
            "JOIN permission p ON p.id = rp.permission_id "
            "JOIN role r ON r.id = rp.role_id "
            "WHERE p.code = 'academic_capacity.approve' "
            "  AND NOT (r.is_system_role = 1 AND r.role_code = 'TENANT_SUPER_ADMIN' AND r.scope_type = 'TENANT')"
        )
    ).scalar_one()
    if custom_refs:
        raise RuntimeError("Cannot downgrade 0033 while custom role_permission grants reference academic_capacity.approve.")

    perm_id = conn.execute(
        sa.text("SELECT id FROM permission WHERE code = 'academic_capacity.approve'")
    ).scalar()
    if perm_id is not None:
        conn.execute(sa.text("DELETE FROM role_permission WHERE permission_id = :perm"), {"perm": perm_id})
        conn.execute(sa.text("DELETE FROM permission WHERE id = :perm"), {"perm": perm_id})
    op.drop_table("academic_capacity_plan")
    op.drop_table("academic_facility_association")
    op.drop_table("academic_campus_association")
    op.drop_table("campus_facility")
    op.drop_table("campus_floor")
    op.drop_table("campus_building")
