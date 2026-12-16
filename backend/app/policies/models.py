"""SQLAlchemy models for typed policies, legally scoped precedence, and School settings."""

from __future__ import annotations

from datetime import date, datetime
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
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Tracked

ACTIVE = "ACTIVE"
INACTIVE = "INACTIVE"
DRAFT = "DRAFT"
RETIRED = "RETIRED"
SUPERSEDED = "SUPERSEDED"

POLICY_STATUSES = frozenset({DRAFT, ACTIVE, RETIRED, SUPERSEDED})
SETTING_STATUSES = frozenset({ACTIVE, RETIRED})
LEGAL_VERIFICATION_STATUSES = frozenset({"UNVERIFIED", "VERIFIED", "ADVISORY"})


class PolicyDefinition(Tracked, Base):
    """System-seeded typed policy definition (read-only to app/authority)."""

    __tablename__ = "policy_definition"
    __table_args__ = (
        UniqueConstraint("policy_code", name="uq_policy_definition_code"),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint(
            "value_type IN ('BOOLEAN', 'INTEGER', 'ENUM', 'STRING', 'JSON_SCHEMA')",
            name="value_type",
        ),
        CheckConstraint(
            "allowed_scopes IN ('SYSTEM_ONLY', 'TRUST_ONLY', 'TRUST_AND_SCHOOL', 'SCHOOL_ONLY')",
            name="allowed_scopes",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(policy_code)) > 0 AND CHAR_LENGTH(TRIM(name)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    policy_code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(String(40))
    value_type: Mapped[str] = mapped_column(STATUS)
    allowed_scopes: Mapped[str] = mapped_column(String(32))
    default_overridable: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    is_system_mandatory: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    default_value_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    validation_spec_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    description: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)


class PolicyVersion(Tracked, Base):
    """Versioned, effective-dated Trust or School policy rule."""

    __tablename__ = "policy_version"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_policy_version_school",
        ),
        UniqueConstraint(
            "organization_id",
            "scope_key",
            "policy_definition_id",
            "version_number",
            name="uq_policy_version_scope_ver",
        ),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint("status IN ('DRAFT', 'ACTIVE', 'RETIRED', 'SUPERSEDED', 'CANCELLED')", name="status"),
        CheckConstraint("version_number >= 1", name="version_positive"),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        CheckConstraint(
            "legal_verification_status IS NULL OR legal_verification_status IN ('UNVERIFIED', 'VERIFIED', 'ADVISORY')",
            name="legal_status",
        ),
        CheckConstraint("CHAR_LENGTH(TRIM(change_reason)) > 0", name="not_blank"),
        Index(
            "ix_policy_version_lookup",
            "organization_id",
            "policy_definition_id",
            "scope_type",
            "school_id",
            "status",
            "effective_from",
        ),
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
    policy_definition_id: Mapped[int] = mapped_column(ID, ForeignKey("policy_definition.id"))
    version_number: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    value_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    allow_school_override: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("1")
    )
    legal_jurisdiction: Mapped[str | None] = mapped_column(String(80))
    legal_applicability: Mapped[str | None] = mapped_column(String(160))
    legal_source_ref: Mapped[str | None] = mapped_column(String(240))
    legal_verification_status: Mapped[str | None] = mapped_column(STATUS)
    change_reason: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(STATUS, default=DRAFT)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    activated_at: Mapped[datetime | None] = mapped_column(INSTANT)
    retired_at: Mapped[datetime | None] = mapped_column(INSTANT)
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))


class SchoolSetting(Tracked, Base):
    """Typed, effective-dated Trust default or School operational setting."""

    __tablename__ = "school_setting"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_school_setting_school",
        ),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED', 'CANCELLED')", name="status"),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(setting_key)) > 0 AND CHAR_LENGTH(TRIM(change_reason)) > 0",
            name="not_blank",
        ),
        Index(
            "ix_school_setting_lookup",
            "organization_id",
            "setting_key",
            "scope_type",
            "school_id",
            "status",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    scope_type: Mapped[str] = mapped_column(STATUS)
    school_id: Mapped[int | None] = mapped_column(ID)
    setting_key: Mapped[str] = mapped_column(String(64))
    value_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    allow_school_override: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("1")
    )
    replaces_setting_id: Mapped[int | None] = mapped_column(ID)
    replaced_effective_to: Mapped[date | None] = mapped_column(Date)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(STATUS, default=ACTIVE)
    change_reason: Mapped[str] = mapped_column(String(500))
    created_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
