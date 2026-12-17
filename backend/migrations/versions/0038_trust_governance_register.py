"""TRUST-016: Trust governing-body register on the shared institutional body, person and appointment tables.

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import mysql

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None

_STATUS = lambda: mysql.VARCHAR(length=24, charset="utf8mb4", collation="utf8mb4_nopad_bin")

NEW_PERMISSIONS = (
    ("trust_governance.view", "trust_governance", "view",
     "View the Trust governance register: governing bodies, members and appointments"),
    ("trust_governance.manage", "trust_governance", "manage",
     "Manage the Trust governance register: governing bodies, members and appointments"),
)
_OLD_BODY_TYPES = (
    "SMC", "PTA", "ACADEMIC_COMMITTEE", "DISCIPLINARY_COMMITTEE", "FINANCE_COMMITTEE", "GOVERNING_BODY", "CUSTOM",
)
_NEW_BODY_TYPES = ("BOARD_OF_TRUSTEES", "MANAGING_COMMITTEE", "ADVISORY_BODY")


def _in(column: str, values) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


_CESSATION = (
    "(status = 'ACTIVE' AND cessation_kind IS NULL) "
    "OR (status = 'ENDED' AND (cessation_kind IS NULL OR cessation_kind IN "
    "('RESIGNED', 'REMOVED', 'TENURE_COMPLETED'))) "
    "OR (status = 'CANCELLED' AND cessation_kind = 'CANCELLED')"
)
_REPRESENTATIVE = (
    "(is_authorized_representative = 1 AND representation_purpose IS NOT NULL "
    "AND CHAR_LENGTH(TRIM(representation_purpose)) > 0) "
    "OR (is_authorized_representative = 0 AND representation_purpose IS NULL)"
)


def upgrade() -> None:
    op.add_column("institutional_body", sa.Column("established_on", sa.Date(), nullable=True))
    op.drop_constraint("type", "institutional_body", type_="check")
    op.create_check_constraint(
        "type", "institutional_body", _in("body_type", _OLD_BODY_TYPES[:-1] + _NEW_BODY_TYPES + ("CUSTOM",))
    )

    op.add_column("institutional_person", sa.Column("occupation", sa.String(length=120), nullable=True))
    op.add_column("institutional_person", sa.Column("correspondence_address", sa.String(length=300), nullable=True))

    op.add_column("institutional_appointment", sa.Column("appointment_reference", sa.String(length=120), nullable=True))
    op.add_column("institutional_appointment", sa.Column("notes", sa.String(length=500), nullable=True))
    op.add_column(
        "institutional_appointment",
        sa.Column("is_authorized_representative", sa.Boolean(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("institutional_appointment", sa.Column("representation_purpose", sa.String(length=300), nullable=True))
    op.add_column("institutional_appointment", sa.Column("planned_effective_to", sa.Date(), nullable=True))
    op.add_column("institutional_appointment", sa.Column("cessation_kind", _STATUS(), nullable=True))
    op.create_check_constraint("cessation", "institutional_appointment", _CESSATION)
    op.create_check_constraint("representative", "institutional_appointment", _REPRESENTATIVE)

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
        ("Trust-scope governing bodies", "SELECT id FROM institutional_body WHERE scope_type = 'TENANT' LIMIT 1"),
        ("Trust-scope governance members", "SELECT id FROM institutional_person WHERE scope_type = 'TENANT' LIMIT 1"),
        (
            "governing bodies of the added types",
            "SELECT id FROM institutional_body WHERE body_type IN (" + ", ".join(f"'{t}'" for t in _NEW_BODY_TYPES) + ") LIMIT 1",
        ),
        (
            "data in the added governance columns",
            "SELECT id FROM institutional_appointment WHERE appointment_reference IS NOT NULL OR notes IS NOT NULL "
            "OR is_authorized_representative = 1 OR planned_effective_to IS NOT NULL OR cessation_kind IS NOT NULL LIMIT 1",
        ),
        (
            "data in the added governance columns",
            "SELECT id FROM institutional_person WHERE occupation IS NOT NULL OR correspondence_address IS NOT NULL LIMIT 1",
        ),
        ("data in the added governance columns", "SELECT id FROM institutional_body WHERE established_on IS NOT NULL LIMIT 1"),
    )
    for label, query in refusals:
        if bind.execute(text(query)).scalar() is not None:
            raise RuntimeError(f"Refusing to downgrade 0038: {label} exist.")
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
            raise RuntimeError(f"Refusing to downgrade 0038: a custom role holds {code}.")
    for code, _, _, _ in NEW_PERMISSIONS:
        perm_id = bind.execute(text("SELECT id FROM permission WHERE code = :c"), {"c": code}).scalar()
        if perm_id is not None:
            bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": perm_id})
            bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": perm_id})

    op.drop_constraint("representative", "institutional_appointment", type_="check")
    op.drop_constraint("cessation", "institutional_appointment", type_="check")
    for column in (
        "cessation_kind", "planned_effective_to", "representation_purpose", "is_authorized_representative",
        "notes", "appointment_reference",
    ):
        op.drop_column("institutional_appointment", column)
    op.drop_column("institutional_person", "correspondence_address")
    op.drop_column("institutional_person", "occupation")
    op.drop_constraint("type", "institutional_body", type_="check")
    op.create_check_constraint("type", "institutional_body", _in("body_type", _OLD_BODY_TYPES))
    op.drop_column("institutional_body", "established_on")
