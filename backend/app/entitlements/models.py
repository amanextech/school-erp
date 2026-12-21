"""Persistent models for centralized module catalogue and institutional entitlements (RBAC-025)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked


class ModuleCatalogue(Tracked, Base):
    """Read-only product catalogue of technical modules (seeded by migration 0047)."""

    __tablename__ = "module_catalogue"
    __table_args__ = (
        UniqueConstraint("module_code", name="uq_module_catalogue_code"),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint("is_mandatory IN (0, 1)", name="is_mandatory"),
        TABLE_OPTIONS,
    )

    module_code: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    is_mandatory: Mapped[int] = mapped_column(TINYINT, nullable=False, default=0)
    commercial_package_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(STATUS, nullable=False, default="ACTIVE")


class OrganizationModuleEntitlement(Tracked, Base):
    """Trust-wide or School-specific institutional entitlement to a technical module."""

    __tablename__ = "organization_module_entitlement"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id"],
            ["organization.id"],
            name="fk_org_mod_ent_org",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_org_mod_ent_school",
        ),
        ForeignKeyConstraint(
            ["module_id"],
            ["module_catalogue.id"],
            name="fk_org_mod_ent_module",
        ),
        ForeignKeyConstraint(
            ["granted_by_operator_id"],
            ["platform_operator.id"],
            name="fk_org_mod_ent_grantor",
        ),
        ForeignKeyConstraint(
            ["revoked_by_operator_id"],
            ["platform_operator.id"],
            name="fk_org_mod_ent_revoker",
        ),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) "
            "OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope_school",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'REVOKED', 'RESTRICTED')",
            name="status",
        ),
        CheckConstraint(
            "ends_at IS NULL OR ends_at > starts_at",
            name="period",
        ),
        Index(
            "ix_org_mod_ent_lookup",
            "organization_id",
            "module_id",
            "scope_type",
            "school_id",
            "status",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, nullable=False)
    module_id: Mapped[int] = mapped_column(ID, nullable=False)
    scope_type: Mapped[str] = mapped_column(STATUS, nullable=False)
    school_id: Mapped[int | None] = mapped_column(ID, nullable=True)
    status: Mapped[str] = mapped_column(STATUS, nullable=False, default="ACTIVE")
    starts_at: Mapped[datetime] = mapped_column(INSTANT, nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(INSTANT, nullable=True)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    granted_by_operator_id: Mapped[int] = mapped_column(ID, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(INSTANT, nullable=True)
    revoked_by_operator_id: Mapped[int | None] = mapped_column(ID, nullable=True)
    revocation_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
