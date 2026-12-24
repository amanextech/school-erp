"""SCH-014: School Principals administer their own School's approval rules.

Data only. Adds ``approval_policy.manage`` (existing since 0029) to the ``SCHOOL_PRINCIPAL``
template (version 2) and to roles already copied from that template:

- roles owned by one School, and
- Trust-owned copies that have never been assigned Trust-wide (so no Trust authority is created).

A role that already has a row for the permission (including a revoked one) is left as it is, and
roles not copied from the template are not touched.

Candidate migration ONLY: do NOT activate on persistent school_erp_dev without explicit
Product Owner approval.

Revision ID: 0051
Revises: 0050
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None

_PERMISSION = "approval_policy.manage"
_TEMPLATE = "SCHOOL_PRINCIPAL"


def upgrade() -> None:
    conn = op.get_bind()
    params = {"code": _PERMISSION, "template": _TEMPLATE}
    # 0044 seeds templates from the live module, so a new database already has this mapping.
    conn.execute(
        text(
            "INSERT INTO role_template_permission (template_id, permission_id) "
            "SELECT t.id, p.id FROM role_template t JOIN permission p ON p.code = :code "
            "WHERE t.template_code = :template AND NOT EXISTS ("
            "SELECT 1 FROM role_template_permission x "
            "WHERE x.template_id = t.id AND x.permission_id = p.id)"
        ),
        params,
    )
    conn.execute(
        text(
            "UPDATE role_template SET version = 2, row_version = row_version + 1, "
            "description = :description WHERE template_code = :template AND version < 2"
        ),
        {
            "template": _TEMPLATE,
            "description": (
                "Comprehensive ordinary School and Student operational authority plus School-local "
                "role and staff administration, including the School's own approval rules. Excludes "
                "Trust-only governance, unmasked government ID reveal, and consequential privacy "
                "approvals."
            ),
        },
    )
    conn.execute(
        text(
            "INSERT INTO role_permission "
            "(organization_id, role_id, permission_id, grant_status, row_version) "
            "SELECT r.organization_id, r.id, p.id, 'ACTIVE', 1 FROM role r "
            "JOIN permission p ON p.code = :code "
            "WHERE r.template_code = :template AND r.is_system_role = 0 "
            "AND (r.scope_type = 'SCHOOL' OR NOT EXISTS ("
            "SELECT 1 FROM role_assignment a WHERE a.organization_id = r.organization_id "
            "AND a.role_id = r.id AND a.scope_type = 'TENANT')) "
            "AND NOT EXISTS (SELECT 1 FROM role_permission x "
            "WHERE x.organization_id = r.organization_id AND x.role_id = r.id "
            "AND x.permission_id = p.id)"
        ),
        params,
    )


def downgrade() -> None:
    conn = op.get_bind()
    params = {"code": _PERMISSION, "template": _TEMPLATE}
    held = conn.execute(
        text(
            "SELECT COUNT(*) FROM role_permission rp "
            "JOIN permission p ON p.id = rp.permission_id "
            "JOIN role r ON r.organization_id = rp.organization_id AND r.id = rp.role_id "
            "WHERE p.code = :code AND r.template_code = :template"
        ),
        params,
    ).scalar_one()
    if held:
        raise RuntimeError(
            "Cannot downgrade 0051: roles copied from the Principal template hold "
            "approval_policy.manage."
        )
    conn.execute(
        text(
            "DELETE x FROM role_template_permission x "
            "JOIN role_template t ON t.id = x.template_id "
            "JOIN permission p ON p.id = x.permission_id "
            "WHERE t.template_code = :template AND p.code = :code"
        ),
        params,
    )
    conn.execute(
        text("UPDATE role_template SET version = 1 WHERE template_code = :template"),
        {"template": _TEMPLATE},
    )
