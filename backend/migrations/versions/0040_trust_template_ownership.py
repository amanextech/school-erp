"""TRUST-018: Trust-owned academic templates alongside the product-seeded catalogue.

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-17

Extends ``academic_template`` and ``academic_template_version`` (SCH-010) with Trust ownership, a DRAFT
lifecycle state, provenance and publication metadata. Product-seeded rows keep ``organization_id`` NULL and
become immutable; a published Trust version is immutable too (database triggers). Adds the Trust-level
permissions ``trust_template.view`` and ``trust_template.manage``.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None

_ID = lambda: mysql.BIGINT(unsigned=True)

NEW_PERMISSIONS = (
    ("trust_template.view", "trust_template", "view", "View Trust-owned academic templates and their adoption history"),
    ("trust_template.manage", "trust_template", "manage",
     "Create, edit, publish and retire Trust-owned academic templates"),
)

_ORIGINS = "'PRODUCT_SEED', 'BLANK', 'PRODUCT_COPY', 'VERSION_COPY', 'SCHOOL_SNAPSHOT'"

VERSION_GUARD = """
CREATE TRIGGER academic_template_version_guard BEFORE UPDATE ON academic_template_version FOR EACH ROW
IF (OLD.status <> 'DRAFT' AND (
        NEW.template_id <> OLD.template_id OR NEW.version_number <> OLD.version_number
        OR NEW.version_label <> OLD.version_label OR NEW.structure_json <> OLD.structure_json
        OR NEW.disclaimer <> OLD.disclaimer OR NEW.origin_kind <> OLD.origin_kind
        OR NOT (NEW.origin_version_id <=> OLD.origin_version_id) OR NOT (NEW.change_note <=> OLD.change_note)
        OR NOT (NEW.published_at <=> OLD.published_at) OR NOT (NEW.published_by_user_id <=> OLD.published_by_user_id)))
   OR (OLD.status <> 'DRAFT' AND NEW.status = 'DRAFT')
   OR (OLD.status = 'INACTIVE' AND NEW.status <> 'INACTIVE') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'a published academic template version is immutable';
END IF
"""
TEMPLATE_GUARD = """
CREATE TRIGGER academic_template_guard BEFORE UPDATE ON academic_template FOR EACH ROW
IF NOT (NEW.organization_id <=> OLD.organization_id) OR NEW.template_code <> OLD.template_code
   OR (OLD.organization_id IS NULL AND (
        NEW.name <> OLD.name OR NOT (NEW.description <=> OLD.description)
        OR NEW.status <> OLD.status OR NOT (NEW.board_id <=> OLD.board_id)))
   OR (OLD.status = 'INACTIVE' AND NEW.status <> 'INACTIVE') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'a product academic template is read-only and a retired template stays retired';
END IF
"""


def upgrade() -> None:
    # Template ownership
    op.add_column("academic_template", sa.Column("organization_id", _ID(), nullable=True))
    op.add_column("academic_template", sa.Column("created_by_user_id", _ID(), nullable=True))
    op.add_column("academic_template", sa.Column("retired_at", mysql.DATETIME(fsp=6), nullable=True))
    op.create_foreign_key(
        "fk_academic_template_organization_id_organization", "academic_template", "organization",
        ["organization_id"], ["id"],
    )
    op.create_foreign_key(
        "fk_academic_template_created_by_user_id_user_account", "academic_template", "user_account",
        ["created_by_user_id"], ["id"],
    )
    op.alter_column("academic_template", "board_id", existing_type=_ID(), nullable=True)
    op.add_column(
        "academic_template",
        sa.Column("scope_key", _ID(), sa.Computed("COALESCE(organization_id, 0)", persisted=True), nullable=True),
    )
    op.drop_constraint("uq_academic_template_code", "academic_template", type_="unique")
    op.create_unique_constraint("uq_academic_template_scope_code", "academic_template", ["scope_key", "template_code"])
    op.create_check_constraint("product_board", "academic_template", "organization_id IS NOT NULL OR board_id IS NOT NULL")

    # Version lifecycle, provenance and publication
    op.add_column(
        "academic_template_version",
        sa.Column("origin_kind", sa.String(length=24), server_default="PRODUCT_SEED", nullable=False),
    )
    op.add_column("academic_template_version", sa.Column("origin_version_id", _ID(), nullable=True))
    op.add_column("academic_template_version", sa.Column("change_note", sa.String(length=500), nullable=True))
    op.add_column("academic_template_version", sa.Column("created_by_user_id", _ID(), nullable=True))
    op.add_column("academic_template_version", sa.Column("published_at", mysql.DATETIME(fsp=6), nullable=True))
    op.add_column("academic_template_version", sa.Column("published_by_user_id", _ID(), nullable=True))
    op.add_column(
        "academic_template_version",
        sa.Column(
            "draft_slot", mysql.INTEGER(unsigned=True),
            sa.Computed("CASE WHEN status = 'DRAFT' THEN 1 END", persisted=True), nullable=True,
        ),
    )
    op.create_foreign_key(
        "fk_acad_tmpl_version_origin", "academic_template_version", "academic_template_version",
        ["origin_version_id"], ["id"],
    )
    op.create_foreign_key(
        "fk_academic_template_version_created_by_user_id_user_account", "academic_template_version",
        "user_account", ["created_by_user_id"], ["id"],
    )
    op.create_foreign_key(
        "fk_academic_template_version_published_by_user_id_user_account", "academic_template_version",
        "user_account", ["published_by_user_id"], ["id"],
    )
    op.drop_constraint("status", "academic_template_version", type_="check")
    op.create_check_constraint("status", "academic_template_version", "status IN ('DRAFT', 'ACTIVE', 'INACTIVE')")
    op.create_check_constraint("origin_kind", "academic_template_version", f"origin_kind IN ({_ORIGINS})")
    op.create_check_constraint("draft_unpublished", "academic_template_version", "status <> 'DRAFT' OR published_at IS NULL")
    op.create_unique_constraint("uq_academic_template_version_draft", "academic_template_version", ["template_id", "draft_slot"])

    op.execute(VERSION_GUARD)
    op.execute(TEMPLATE_GUARD)

    bind = op.get_bind()
    for code, resource, action, description in NEW_PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        if perm_id is None:
            bind.execute(
                text("INSERT INTO permission (code, resource, action, description) VALUES (:c, :r, :a, :d)"),
                {"c": code, "r": resource, "a": action, "d": description},
            )
            perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        roles = bind.execute(
            text(
                "SELECT id, organization_id FROM role "
                "WHERE is_system_role = 1 AND role_code = 'TENANT_SUPER_ADMIN' AND scope_type = 'TENANT'"
            )
        ).all()
        for role_id, org_id in roles:
            held = bind.execute(
                text("SELECT id FROM role_permission WHERE organization_id = :o AND role_id = :r AND permission_id = :p"),
                {"o": org_id, "r": role_id, "p": perm_id},
            ).scalar()
            if held is None:
                bind.execute(
                    text(
                        "INSERT INTO role_permission (organization_id, role_id, permission_id, grant_status, row_version) "
                        "VALUES (:o, :r, :p, 'ACTIVE', 1)"
                    ),
                    {"o": org_id, "r": role_id, "p": perm_id},
                )


def downgrade() -> None:
    bind = op.get_bind()
    refusals = (
        ("Trust-owned academic templates", "SELECT id FROM academic_template WHERE organization_id IS NOT NULL LIMIT 1"),
        (
            "academic template versions that are not product-seeded",
            "SELECT id FROM academic_template_version WHERE origin_kind <> 'PRODUCT_SEED' OR status = 'DRAFT' LIMIT 1",
        ),
    )
    for label, query in refusals:
        if bind.execute(text(query)).scalar() is not None:
            raise RuntimeError(f"Refusing to downgrade 0040: {label} exist.")
    for code, _, _, _ in NEW_PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        if perm_id is None:
            continue
        custom = bind.execute(
            text(
                "SELECT rp.id FROM role_permission rp JOIN role r ON r.id = rp.role_id "
                "WHERE rp.permission_id = :p AND r.is_system_role = 0 LIMIT 1"
            ),
            {"p": perm_id},
        ).scalar()
        if custom is not None:
            raise RuntimeError(f"Refusing to downgrade 0040: a custom role holds {code}.")
    for code, _, _, _ in NEW_PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        if perm_id is not None:
            bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
            bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})

    op.execute("DROP TRIGGER IF EXISTS academic_template_version_guard")
    op.execute("DROP TRIGGER IF EXISTS academic_template_guard")

    op.drop_constraint("uq_academic_template_version_draft", "academic_template_version", type_="unique")
    op.drop_constraint("draft_unpublished", "academic_template_version", type_="check")
    op.drop_constraint("origin_kind", "academic_template_version", type_="check")
    op.drop_constraint("status", "academic_template_version", type_="check")
    op.create_check_constraint("status", "academic_template_version", "status IN ('ACTIVE', 'INACTIVE')")
    for name in (
        "fk_academic_template_version_published_by_user_id_user_account",
        "fk_academic_template_version_created_by_user_id_user_account",
        "fk_acad_tmpl_version_origin",
    ):
        op.drop_constraint(name, "academic_template_version", type_="foreignkey")
    for column in ("draft_slot", "published_by_user_id", "published_at", "created_by_user_id", "change_note",
                   "origin_version_id", "origin_kind"):
        op.drop_column("academic_template_version", column)

    op.drop_constraint("product_board", "academic_template", type_="check")
    op.drop_constraint("uq_academic_template_scope_code", "academic_template", type_="unique")
    op.drop_column("academic_template", "scope_key")
    op.create_unique_constraint("uq_academic_template_code", "academic_template", ["template_code"])
    op.alter_column("academic_template", "board_id", existing_type=_ID(), nullable=False)
    op.drop_constraint("fk_academic_template_created_by_user_id_user_account", "academic_template", type_="foreignkey")
    op.drop_constraint("fk_academic_template_organization_id_organization", "academic_template", type_="foreignkey")
    for column in ("retired_at", "created_by_user_id", "organization_id"):
        op.drop_column("academic_template", column)
