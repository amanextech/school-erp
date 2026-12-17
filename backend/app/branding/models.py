"""SQLAlchemy models for School and future Trust institutional branding profiles."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import BIGINT, INTEGER
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, STATUS, TABLE_OPTIONS, Tracked

BRANDING_STATUSES = frozenset({"DRAFT", "ACTIVE", "RETIRED"})


class InstitutionalBrandingProfile(Tracked, Base):
    """Versioned, effective-dated institutional branding & document presentation profile."""

    __tablename__ = "institutional_branding_profile"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_branding_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "logo_document_id"],
            ["institutional_document.organization_id", "institutional_document.id"],
            name="fk_branding_logo_doc",
        ),
        ForeignKeyConstraint(
            ["organization_id", "logo_document_id", "logo_version_id"],
            [
                "institutional_document_version.organization_id",
                "institutional_document_version.document_id",
                "institutional_document_version.id",
            ],
            name="fk_branding_logo_ver",
        ),
        UniqueConstraint("organization_id", "scope_key", "version_number", name="uq_branding_scope_ver"),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint("version_number >= 1", name="ver_positive"),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(profile_name)) > 0 AND CHAR_LENGTH(TRIM(change_reason)) > 0",
            name="not_blank",
        ),
        Index("ix_branding_lookup", "organization_id", "scope_type", "school_id", "status", "effective_from"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    scope_type: Mapped[str] = mapped_column(STATUS)
    school_id: Mapped[int | None] = mapped_column(ID)
    scope_key: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True),
        Computed("IF(scope_type = 'TENANT', 0, school_id)", persisted=True),
        nullable=True,
    )
    version_number: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    profile_name: Mapped[str] = mapped_column(String(160))
    official_title_override: Mapped[str | None] = mapped_column(String(200))
    secondary_display_name: Mapped[str | None] = mapped_column(String(160))
    tagline: Mapped[str | None] = mapped_column(String(200))
    primary_color_hex: Mapped[str | None] = mapped_column(String(7))
    secondary_color_hex: Mapped[str | None] = mapped_column(String(7))
    accent_color_hex: Mapped[str | None] = mapped_column(String(7))
    logo_document_id: Mapped[int | None] = mapped_column(ID)
    logo_version_id: Mapped[int | None] = mapped_column(ID)
    letterhead_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    header_text: Mapped[str | None] = mapped_column(String(500))
    footer_text: Mapped[str | None] = mapped_column(String(500))
    contact_override_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    signatories_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    allow_school_override: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    replaces_profile_id: Mapped[int | None] = mapped_column(ID)
    replaced_effective_to: Mapped[date | None] = mapped_column(Date)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default="DRAFT")
    change_reason: Mapped[str] = mapped_column(String(500))
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
