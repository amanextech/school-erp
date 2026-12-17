"""TRUST-019: Trust branding and official institutional identity on the shared SCH-030 tables.

The branding table already models Trust (TENANT) scope. This revision adds the presentation columns the
Trust story needs (secondary display name, tagline, accent colour; shared with Schools), lets a Trust
logo be a Trust document of category BRAND_LOGO, and seeds two Trust-level permissions.

Revision ID: 0041
Revises: 0040
Create Date: 2026-12-18
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None

NEW_PERMISSIONS = (
    ("trust_branding.view", "trust_branding", "view",
     "View Trust branding, official institutional identity and the Trust logo"),
    ("trust_branding.manage", "trust_branding", "manage",
     "Manage, activate and retire Trust branding and upload the Trust logo"),
)
_SCHOOL_CATEGORIES = (
    "AFFILIATION_EVIDENCE", "RECOGNITION_CERTIFICATE", "BUILDING_SAFETY", "FIRE_SAFETY", "SANITATION",
    "DRINKING_WATER", "APPOINTMENT_LETTER", "BRAND_LOGO", "COMPLIANCE_OTHER", "CUSTOM",
)
_OLD_TRUST = (
    "LEGAL_REGISTRATION", "TRUST_DEED", "TAX_STATUTORY", "GOVERNANCE_EVIDENCE", "REGULATORY_CERTIFICATE",
    "FINANCIAL_COMPLIANCE", "INSURANCE", "GENERAL_INSTITUTIONAL", "CUSTOM",
)
_NEW_TRUST = _OLD_TRUST[:-1] + ("BRAND_LOGO", "CUSTOM")


def _in(column: str, values) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _scope_category(trust) -> str:
    return (
        f"(scope_type = 'SCHOOL' AND {_in('category', _SCHOOL_CATEGORIES)}) "
        f"OR (scope_type = 'TENANT' AND {_in('category', trust)})"
    )


def upgrade() -> None:
    op.add_column("institutional_branding_profile", sa.Column("secondary_display_name", sa.String(length=160), nullable=True))
    op.add_column("institutional_branding_profile", sa.Column("tagline", sa.String(length=200), nullable=True))
    op.add_column("institutional_branding_profile", sa.Column("accent_color_hex", sa.String(length=7), nullable=True))
    op.drop_constraint("scope_category", "institutional_document", type_="check")
    op.create_check_constraint("scope_category", "institutional_document", _scope_category(_NEW_TRUST))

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
        ("Trust-scope branding profiles", "SELECT id FROM institutional_branding_profile WHERE scope_type = 'TENANT' LIMIT 1"),
        (
            "data in the added branding columns",
            "SELECT id FROM institutional_branding_profile WHERE secondary_display_name IS NOT NULL "
            "OR tagline IS NOT NULL OR accent_color_hex IS NOT NULL LIMIT 1",
        ),
        (
            "Trust logo documents",
            "SELECT id FROM institutional_document WHERE scope_type = 'TENANT' AND category = 'BRAND_LOGO' LIMIT 1",
        ),
    )
    for label, query in refusals:
        if bind.execute(text(query)).scalar() is not None:
            raise RuntimeError(f"Refusing to downgrade 0041: {label} exist.")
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
            raise RuntimeError(f"Refusing to downgrade 0041: a custom role holds {code}.")
    for code, _, _, _ in NEW_PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        if perm_id is not None:
            bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
            bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})
    op.drop_constraint("scope_category", "institutional_document", type_="check")
    op.create_check_constraint("scope_category", "institutional_document", _scope_category(_OLD_TRUST))
    op.drop_column("institutional_branding_profile", "accent_color_hex")
    op.drop_column("institutional_branding_profile", "tagline")
    op.drop_column("institutional_branding_profile", "secondary_display_name")
