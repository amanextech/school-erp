"""Onboarding state for standalone schools and a database-enforced single school (FOUNDATION-FIX-001).

* ``organization.onboarding_status`` / ``onboarding_key``: a standalone school is created
  in two committed steps by two database identities, so it is born INACTIVE with onboarding
  PENDING and becomes ACTIVE/COMPLETE only once its school exists. Every existing
  organization is COMPLETE. ``onboarding_key`` (derived from the caller's Idempotency-Key)
  is unique, which makes concurrent retries single-flight.
* ``school.organization_type`` repeats the organization's type, enforced by a composite
  foreign key, and ``standalone_slot`` is 1 for a standalone school's school. The unique
  key ``(organization_id, standalone_slot)`` makes a second school of a standalone-school
  organization impossible for any writer; Trusts (slot NULL) are unaffected.

DATA GUARD. If a standalone-school organization already has more than one school the unique
key cannot be built, and no school is removed automatically: the upgrade refuses and the
Product Owner decides how to resolve it.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    crowded = bind.execute(
        sa.text(
            "SELECT o.id FROM organization o JOIN school s ON s.organization_id = o.id"
            " WHERE o.organization_type = 'STANDALONE_SCHOOL'"
            " GROUP BY o.id HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if crowded is not None:
        raise RuntimeError(
            "A standalone-school organization already owns more than one school; resolve it "
            "(Product Owner decision) before applying this migration."
        )

    op.add_column(
        "organization",
        sa.Column("onboarding_status", sa.String(length=16), nullable=False, server_default="COMPLETE"),
    )
    op.add_column("organization", sa.Column("onboarding_key", sa.String(length=36), nullable=True))
    op.create_check_constraint(
        op.f("ck_organization_onboarding_status"),
        "organization",
        "onboarding_status IN ('PENDING', 'COMPLETE')",
    )
    op.create_check_constraint(
        op.f("ck_organization_onboarding_inactive"),
        "organization",
        "onboarding_status = 'COMPLETE'"
        " OR (status = 'INACTIVE' AND organization_type = 'STANDALONE_SCHOOL')",
    )
    op.create_unique_constraint("uq_organization_id_type", "organization", ["id", "organization_type"])
    op.create_unique_constraint("uq_organization_onboarding_key", "organization", ["onboarding_key"])

    op.add_column(
        "school",
        sa.Column("organization_type", sa.String(length=32), nullable=False, server_default="TRUST"),
    )
    op.execute(
        "UPDATE school s JOIN organization o ON o.id = s.organization_id"
        " SET s.organization_type = o.organization_type"
    )
    op.create_foreign_key(
        "fk_school_organization_type",
        "school",
        "organization",
        ["organization_id", "organization_type"],
        ["id", "organization_type"],
    )
    op.add_column(
        "school",
        sa.Column(
            "standalone_slot",
            mysql.TINYINT(),
            sa.Computed("IF(organization_type = 'STANDALONE_SCHOOL', 1, NULL)", persisted=True),
            nullable=True,
        ),
    )
    op.create_unique_constraint(
        "uq_school_standalone_single", "school", ["organization_id", "standalone_slot"]
    )


def downgrade() -> None:
    bind = op.get_bind()
    pending = bind.execute(
        sa.text("SELECT id FROM organization WHERE onboarding_status = 'PENDING' LIMIT 1")
    ).first()
    if pending is not None:
        raise RuntimeError(
            "An organization is still being onboarded; complete or retire it before downgrading, "
            "because the onboarding state would be lost."
        )
    op.drop_constraint("uq_school_standalone_single", "school", type_="unique")
    op.drop_column("school", "standalone_slot")
    op.drop_constraint("fk_school_organization_type", "school", type_="foreignkey")
    op.drop_column("school", "organization_type")
    op.drop_constraint("uq_organization_onboarding_key", "organization", type_="unique")
    op.drop_constraint("uq_organization_id_type", "organization", type_="unique")
    op.drop_constraint(op.f("ck_organization_onboarding_inactive"), "organization", type_="check")
    op.drop_constraint(op.f("ck_organization_onboarding_status"), "organization", type_="check")
    op.drop_column("organization", "onboarding_key")
    op.drop_column("organization", "onboarding_status")
