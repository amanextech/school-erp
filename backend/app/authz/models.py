"""Identity, membership, roles and role assignments.

``user_account`` is global and confers nothing. Everything that grants access to a
tenant carries ``organization_id`` and links through composite keys.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import INTEGER, TINYINT, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Created, Tracked


def _creator() -> Mapped[int | None]:
    # NULL for records made by migration or provisioning rather than a tenant user.
    return mapped_column(ID, ForeignKey("user_account.id"))


class UserAccount(Tracked, Base):
    """A person's identity anchor. Credentials and verification are Milestone 1B."""

    __tablename__ = "user_account"
    __table_args__ = (
        # Only a verified address is unique, so nobody can squat on someone's email.
        UniqueConstraint("verified_email", name="uq_user_account_verified_email"),
        UniqueConstraint("verified_mobile", name="uq_user_account_verified_mobile"),
        UniqueConstraint("username", name="uq_user_account_username"),
        CheckConstraint("account_status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint(
            "username IS NULL OR (CHAR_LENGTH(username) BETWEEN 3 AND 32 AND username = LOWER(username))",
            name="username_format",
        ),
        CheckConstraint(
            "first_name IS NULL OR CHAR_LENGTH(TRIM(first_name)) > 0",
            name="first_name_not_blank",
        ),
        CheckConstraint(
            "last_name IS NULL OR CHAR_LENGTH(TRIM(last_name)) > 0",
            name="last_name_not_blank",
        ),
        CheckConstraint(
            "mobile_number IS NULL OR (CHAR_LENGTH(mobile_number) BETWEEN 8 AND 16 AND LEFT(mobile_number, 1) = '+')",
            name="mobile_e164",
        ),
        CheckConstraint(
            "mobile_verified_at IS NULL OR mobile_number IS NOT NULL",
            name="mobile_verified_requires_number",
        ),
        TABLE_OPTIONS,
    )

    login_email: Mapped[str | None] = mapped_column(String(254))
    username: Mapped[str | None] = mapped_column(String(32))
    first_name: Mapped[str | None] = mapped_column(String(100))
    last_name: Mapped[str | None] = mapped_column(String(100))
    mobile_number: Mapped[str | None] = mapped_column(String(20))
    email_verified_at: Mapped[datetime | None] = mapped_column(INSTANT)
    mobile_verified_at: Mapped[datetime | None] = mapped_column(INSTANT)
    account_status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    verified_email: Mapped[str | None] = mapped_column(
        String(254),
        Computed("IF(email_verified_at IS NULL, NULL, login_email)", persisted=True),
    )
    verified_mobile: Mapped[str | None] = mapped_column(
        String(20),
        Computed("IF(mobile_verified_at IS NULL, NULL, mobile_number)", persisted=True),
    )


class OrganizationMembership(Tracked, Base):
    """ACTIVE or SUSPENDED, or REVOKED for good; rejoining makes a new row."""

    __tablename__ = "organization_membership"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint(
            "organization_id", "user_id", "live_marker", name="uq_organization_membership_live"
        ),
        CheckConstraint(
            "membership_status IN ('ACTIVE', 'SUSPENDED', 'REVOKED')", name="status"
        ),
        CheckConstraint(
            "(membership_status = 'REVOKED') = (revoked_at IS NOT NULL)", name="revoked"
        ),
        Index("ix_organization_membership_user", "user_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    membership_status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    joined_at: Mapped[datetime | None] = mapped_column(INSTANT)
    revoked_at: Mapped[datetime | None] = mapped_column(INSTANT)
    created_by_user_id: Mapped[int | None] = _creator()
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT,
        Computed("IF(membership_status = 'REVOKED', NULL, 1)", persisted=True),
    )
    # Professional contact a School may show (RBAC-014-R2-S6); never a sign-in identifier.
    work_email: Mapped[str | None] = mapped_column(String(254))
    work_phone: Mapped[str | None] = mapped_column(String(32))


class Permission(Created, Base):
    __tablename__ = "permission"
    __table_args__ = (UniqueConstraint("code"), TABLE_OPTIONS)

    code: Mapped[str] = mapped_column(String(120))
    resource: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(String(240))


class Role(Tracked, Base):
    __tablename__ = "role"
    __table_args__ = (
        UniqueConstraint("organization_id", "role_code"),
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_role_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "source_role_id"],
            ["role.organization_id", "role.id"],
            name="fk_role_source_role",
        ),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="status"),
        CheckConstraint("is_system_role = 0 OR status = 'ACTIVE'", name="system_active"),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL)"
            " OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(role_code)) > 0 AND CHAR_LENGTH(TRIM(display_name)) > 0",
            name="not_blank",
        ),
        Index("ix_role_school", "organization_id", "school_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    role_code: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(String(500))
    is_system_role: Mapped[bool] = mapped_column(Boolean(create_constraint=False), default=False)
    scope_type: Mapped[str] = mapped_column(
        STATUS, default="TENANT", server_default=text("'TENANT'")
    )
    school_id: Mapped[int | None] = mapped_column(ID)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    template_code: Mapped[str | None] = mapped_column(String(64))
    source_template_version: Mapped[int | None] = mapped_column(INTEGER(unsigned=True))
    source_role_id: Mapped[int | None] = mapped_column(ID)
    created_by_user_id: Mapped[int | None] = _creator()


class RoleTemplate(Tracked, Base):
    """Product-provided, read-only role template that institutions copy into custom roles."""

    __tablename__ = "role_template"
    __table_args__ = (
        UniqueConstraint("template_code", name="uq_role_template_code"),
        CheckConstraint("scope_type IN ('TENANT', 'SCHOOL')", name="scope"),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint("version >= 1", name="version"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(template_code)) > 0 AND CHAR_LENGTH(TRIM(display_name)) > 0"
            " AND CHAR_LENGTH(TRIM(description)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    template_code: Mapped[str] = mapped_column(
        String(64, collation="utf8mb4_nopad_bin")
    )
    display_name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(500))
    scope_type: Mapped[str] = mapped_column(STATUS)
    version: Mapped[int] = mapped_column(INTEGER(unsigned=True), default=1)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    is_product_template: Mapped[bool] = mapped_column(
        Boolean(create_constraint=False), default=True, server_default=text("1")
    )


class RoleTemplatePermission(Created, Base):
    """Permission mapping belonging to a product-provided role template."""

    __tablename__ = "role_template_permission"
    __table_args__ = (
        UniqueConstraint("template_id", "permission_id", name="uq_role_template_perm"),
        TABLE_OPTIONS,
    )

    template_id: Mapped[int] = mapped_column(ID, ForeignKey("role_template.id"))
    permission_id: Mapped[int] = mapped_column(ID, ForeignKey("permission.id"))


class RolePermission(Tracked, Base):
    __tablename__ = "role_permission"
    __table_args__ = (
        ForeignKeyConstraint(["organization_id", "role_id"], ["role.organization_id", "role.id"]),
        UniqueConstraint("organization_id", "role_id", "permission_id"),
        CheckConstraint("grant_status IN ('ACTIVE', 'REVOKED')", name="status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    role_id: Mapped[int] = mapped_column(ID)
    permission_id: Mapped[int] = mapped_column(ID, ForeignKey("permission.id"))
    grant_status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    created_by_user_id: Mapped[int | None] = _creator()


class RoleAssignment(Tracked, Base):
    """A role held by a member, organization-wide or at one school (004-F-01)."""

    __tablename__ = "role_assignment"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_role_assignment_membership",
        ),
        ForeignKeyConstraint(["organization_id", "role_id"], ["role.organization_id", "role.id"]),
        ForeignKeyConstraint(
            ["organization_id", "school_id"], ["school.organization_id", "school.id"]
        ),
        UniqueConstraint(
            "organization_id",
            "membership_id",
            "role_id",
            "live_key",
            name="uq_role_assignment_live",
        ),
        UniqueConstraint("organization_id", "id"),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL)"
            " OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
        CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="period"),
        CheckConstraint(
            "is_governing_principal = 0 OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="governing_school",
        ),
        Index("ix_role_assignment_role", "organization_id", "role_id"),
        Index("ix_role_assignment_school", "organization_id", "school_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    membership_id: Mapped[int] = mapped_column(ID)
    role_id: Mapped[int] = mapped_column(ID)
    scope_type: Mapped[str] = mapped_column(STATUS)
    school_id: Mapped[int | None] = mapped_column(ID)
    is_governing_principal: Mapped[bool] = mapped_column(
        Boolean(create_constraint=False), default=False, server_default=text("0")
    )
    starts_at: Mapped[datetime] = mapped_column(INSTANT)
    ends_at: Mapped[datetime | None] = mapped_column(INSTANT)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    created_by_user_id: Mapped[int | None] = _creator()
    # 0 for organization-wide, else the school; NULL (ignored) once revoked.
    live_key: Mapped[int | None] = mapped_column(
        ID, Computed("IF(status = 'ACTIVE', IFNULL(school_id, 0), NULL)", persisted=True)
    )


class DelegationSource(Created, Base):
    """Which role assignments a piece of delegated authority was derived from.

    The dependent is a role assignment made by someone relying on time-limited
    authority, or a support grant. It works only while every source still does.
    """

    __tablename__ = "delegation_source"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "source_assignment_id"],
            ["role_assignment.organization_id", "role_assignment.id"],
            name="fk_delegation_source_source",
        ),
        ForeignKeyConstraint(
            ["organization_id", "dependent_assignment_id"],
            ["role_assignment.organization_id", "role_assignment.id"],
            name="fk_delegation_source_assignment",
        ),
        ForeignKeyConstraint(
            ["organization_id", "dependent_grant_id"],
            ["support_access_grant.organization_id", "support_access_grant.id"],
            name="fk_delegation_source_grant",
        ),
        UniqueConstraint(
            "organization_id",
            "dependent_assignment_id",
            "source_assignment_id",
            name="uq_delegation_source_assignment",
        ),
        UniqueConstraint(
            "organization_id",
            "dependent_grant_id",
            "source_assignment_id",
            name="uq_delegation_source_grant",
        ),
        CheckConstraint(
            "(dependent_assignment_id IS NULL) <> (dependent_grant_id IS NULL)",
            name="one_dependent",
        ),
        Index("ix_delegation_source_source", "organization_id", "source_assignment_id"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    source_assignment_id: Mapped[int] = mapped_column(ID)
    dependent_assignment_id: Mapped[int | None] = mapped_column(ID)
    dependent_grant_id: Mapped[int | None] = mapped_column(ID)


class WorkspaceContext(Tracked, Base):
    """Server-issued institutional workspace context bound to an AuthSession."""

    __tablename__ = "workspace_context"
    __table_args__ = (
        UniqueConstraint("context_token_hash", name="uq_workspace_context_token_hash"),
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_workspace_context_school",
        ),
        ForeignKeyConstraint(
            ["user_id", "session_id"],
            ["auth_session.user_id", "auth_session.id"],
            name="fk_workspace_context_user_session",
        ),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL)"
            " OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name="scope",
        ),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
        Index("ix_workspace_context_session", "session_id", "status"),
        Index("ix_workspace_context_user", "user_id", "organization_id"),
        Index("ix_workspace_context_status_expires", "status", "expires_at"),
        TABLE_OPTIONS,
    )

    context_token_hash: Mapped[str] = mapped_column(String(64))
    session_id: Mapped[int] = mapped_column(ID, ForeignKey("auth_session.id"))
    user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    scope_type: Mapped[str] = mapped_column(STATUS)
    school_id: Mapped[int | None] = mapped_column(ID)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    expires_at: Mapped[datetime] = mapped_column(INSTANT)
    revoked_at: Mapped[datetime | None] = mapped_column(INSTANT)


class AuthorizationClockRow(Base):
    """The single row of high-water marks that assignment periods are judged against.

    Read and written only by ``app.authz.clock``; triggers refuse to lower or delete it.
    """

    __tablename__ = "authorization_clock"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint("started_through <= ended_through", name="order"),
        TABLE_OPTIONS,
    )

    id: Mapped[int] = mapped_column(TINYINT(unsigned=True), primary_key=True, autoincrement=False)
    started_through: Mapped[datetime] = mapped_column(INSTANT)
    ended_through: Mapped[datetime] = mapped_column(INSTANT)


class UserPermissionOverride(Tracked, Base):
    """Individual per-member permission ALLOW addition or DENY restriction (RBAC-012 / RBAC-013).

    Supports TENANT, SCHOOL, and extensible resource-level scopes (CAMPUS, DEPARTMENT,
    ACADEMIC_YEAR). Explicit DENY always overrides role grants, individual ALLOW additions,
    and future delegations at the same or narrower scope (DEC-RBAC-004).
    """

    __tablename__ = "user_permission_override"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_user_perm_override_membership",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_user_perm_override_school",
        ),
        UniqueConstraint("organization_id", "id", name="uq_user_perm_override_org_id"),
        UniqueConstraint(
            "organization_id",
            "membership_id",
            "permission_id",
            "live_scope_key",
            name="uq_user_perm_override_live",
        ),
        CheckConstraint("effect IN ('ALLOW', 'DENY')", name="effect"),
        CheckConstraint(
            "scope_type IN ('TENANT', 'SCHOOL', 'CAMPUS', 'DEPARTMENT', 'ACADEMIC_YEAR')",
            name="scope_type",
        ),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL AND resource_id IS NULL)"
            " OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL AND resource_id IS NULL)"
            " OR (scope_type IN ('CAMPUS', 'DEPARTMENT', 'ACADEMIC_YEAR')"
            " AND school_id IS NOT NULL AND resource_id IS NOT NULL)",
            name="scope_shape",
        ),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
        CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="period"),
        CheckConstraint("(status = 'REVOKED') = (revoked_at IS NOT NULL)", name="revoked"),
        CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        Index("ix_user_perm_override_member", "organization_id", "membership_id", "status"),
        Index("ix_user_perm_override_school", "organization_id", "school_id", "status"),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    membership_id: Mapped[int] = mapped_column(ID)
    permission_id: Mapped[int] = mapped_column(ID, ForeignKey("permission.id"))
    effect: Mapped[str] = mapped_column(STATUS)
    scope_type: Mapped[str] = mapped_column(STATUS)
    school_id: Mapped[int | None] = mapped_column(ID)
    resource_id: Mapped[int | None] = mapped_column(ID)
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    starts_at: Mapped[datetime] = mapped_column(INSTANT)
    ends_at: Mapped[datetime | None] = mapped_column(INSTANT)
    reason: Mapped[str] = mapped_column(String(500))
    granted_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    granted_by_source_assignment_id: Mapped[int | None] = mapped_column(ID)
    revoked_at: Mapped[datetime | None] = mapped_column(INSTANT)
    revoked_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    revocation_reason: Mapped[str | None] = mapped_column(String(500))
    live_scope_key: Mapped[str | None] = mapped_column(
        String(80),
        Computed(
            "IF(status = 'ACTIVE', CONCAT(scope_type, ':', IFNULL(school_id, 0), ':', "
            "IFNULL(resource_id, 0), ':', effect), NULL)",
            persisted=True,
        ),
    )


class RbacSodRule(Tracked, Base):
    """Configurable separation-of-duties rule evaluated across combined user access (RBAC-024).

    Zero business-specific rules are seeded by default; institutions define approved policies.
    """

    __tablename__ = "rbac_sod_rule"
    __table_args__ = (
        UniqueConstraint("organization_id", "rule_code", name="uq_rbac_sod_rule_org_code"),
        CheckConstraint("severity IN ('ADVISORY', 'MANDATORY')", name="severity"),
        CheckConstraint("status IN ('ACTIVE', 'RETIRED')", name="status"),
        CheckConstraint("permission_a_code <> permission_b_code", name="distinct_perms"),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(rule_code)) > 0 AND CHAR_LENGTH(TRIM(display_name)) > 0"
            " AND CHAR_LENGTH(TRIM(description)) > 0",
            name="not_blank",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID, ForeignKey("organization.id"))
    rule_code: Mapped[str] = mapped_column(String(64, collation="utf8mb4_nopad_bin"))
    display_name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(500))
    permission_a_code: Mapped[str] = mapped_column(String(120))
    permission_b_code: Mapped[str] = mapped_column(String(120))
    severity: Mapped[str] = mapped_column(STATUS, default="ADVISORY")
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    created_by_user_id: Mapped[int | None] = _creator()


class PermissionDelegation(Tracked, Base):
    """Unified permission-level delegation record (RBAC-016..020, SCH-014, DEC-RBAC-006/009).

    Supports three distinct kinds on one authoritative table:
    - ``GENERAL_PERMISSION``: temporary or continuing operational permission delegation.
    - ``ACTING_AUTHORITY``: School-scoped temporary acting authority (explicit operational
      permissions only; never transfers governing Principal, system roles, or access_admin.manage).
    - ``APPROVAL_AUTHORITY``: delegated approval authority governed by an ``ApprovalPolicyRule``
      with ``allow_delegation = 1``. Never enters the ordinary operational permission union.

    Onward re-delegation is prohibited (DEC-RBAC-006 / AC-023-08).
    """

    __tablename__ = "permission_delegation"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "grantor_membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_perm_delegation_grantor",
        ),
        ForeignKeyConstraint(
            ["organization_id", "recipient_membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_perm_delegation_recipient",
        ),
        ForeignKeyConstraint(
            ["organization_id", "acting_for_membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_perm_delegation_acting_for",
        ),
        ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_perm_delegation_school",
        ),
        ForeignKeyConstraint(
            ["organization_id", "source_assignment_id"],
            ["role_assignment.organization_id", "role_assignment.id"],
            name="fk_perm_delegation_source_assignment",
        ),
        ForeignKeyConstraint(
            ["organization_id", "approval_policy_rule_id"],
            ["approval_policy_rule.organization_id", "approval_policy_rule.id"],
            name="fk_perm_delegation_approval_rule",
        ),
        UniqueConstraint("organization_id", "id", name="uq_perm_delegation_org_id"),
        CheckConstraint(
            "delegation_kind IN ('GENERAL_PERMISSION', 'ACTING_AUTHORITY', 'APPROVAL_AUTHORITY')",
            name="kind",
        ),
        CheckConstraint(
            "scope_type IN ('TENANT', 'SCHOOL', 'CAMPUS', 'DEPARTMENT', 'ACADEMIC_YEAR')",
            name="scope_type",
        ),
        CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL AND resource_id IS NULL)"
            " OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL AND resource_id IS NULL)"
            " OR (scope_type IN ('CAMPUS', 'DEPARTMENT', 'ACADEMIC_YEAR') AND school_id IS NOT NULL AND resource_id IS NOT NULL)",
            name="scope_shape",
        ),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name="status"),
        CheckConstraint("grantor_membership_id <> recipient_membership_id", name="no_self"),
        CheckConstraint(
            "(is_continuing = 1 AND ends_at IS NULL) OR (is_continuing = 0 AND ends_at IS NOT NULL)",
            name="duration",
        ),
        CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="dates"),
        CheckConstraint("CHAR_LENGTH(TRIM(reason)) > 0", name="reason_not_blank"),
        CheckConstraint(
            "(status = 'ACTIVE' AND revoked_at IS NULL AND revoked_by_user_id IS NULL)"
            " OR (status = 'REVOKED' AND revoked_at IS NOT NULL AND revoked_by_user_id IS NOT NULL)",
            name="revoked",
        ),
        CheckConstraint(
            "(delegation_kind <> 'ACTING_AUTHORITY')"
            " OR (scope_type IN ('SCHOOL', 'CAMPUS', 'DEPARTMENT', 'ACADEMIC_YEAR') AND acting_for_membership_id IS NOT NULL AND is_continuing = 0)",
            name="acting_shape",
        ),
        CheckConstraint(
            "(delegation_kind <> 'APPROVAL_AUTHORITY')"
            " OR (approval_policy_rule_id IS NOT NULL AND approval_target_kind IS NOT NULL AND approval_action_code IS NOT NULL)",
            name="approval_shape",
        ),
        Index(
            "ix_perm_delegation_recipient_lookup",
            "organization_id",
            "recipient_membership_id",
            "delegation_kind",
            "status",
        ),
        Index(
            "ix_perm_delegation_grantor_lookup",
            "organization_id",
            "grantor_membership_id",
            "status",
        ),
        Index(
            "ix_perm_delegation_approval_lookup",
            "organization_id",
            "approval_policy_rule_id",
            "recipient_membership_id",
            "status",
        ),
        TABLE_OPTIONS,
    )

    organization_id: Mapped[int] = mapped_column(ID)
    delegation_kind: Mapped[str] = mapped_column(STATUS)
    grantor_membership_id: Mapped[int] = mapped_column(ID)
    recipient_membership_id: Mapped[int] = mapped_column(ID)
    permission_id: Mapped[int] = mapped_column(ID, ForeignKey("permission.id"))
    scope_type: Mapped[str] = mapped_column(STATUS)
    school_id: Mapped[int | None] = mapped_column(ID)
    resource_id: Mapped[int | None] = mapped_column(ID)
    acting_for_membership_id: Mapped[int | None] = mapped_column(ID)
    approval_policy_rule_id: Mapped[int | None] = mapped_column(ID)
    approval_target_kind: Mapped[str | None] = mapped_column(
        VARCHAR(64, charset="utf8mb4", collation="utf8mb4_nopad_bin")
    )
    approval_action_code: Mapped[str | None] = mapped_column(
        VARCHAR(64, charset="utf8mb4", collation="utf8mb4_nopad_bin")
    )
    is_continuing: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    source_assignment_id: Mapped[int | None] = mapped_column(ID)
    source_permission_changed_at: Mapped[datetime | None] = mapped_column(INSTANT)
    starts_at: Mapped[datetime] = mapped_column(INSTANT)
    ends_at: Mapped[datetime | None] = mapped_column(INSTANT)
    reason: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")
    granted_by_user_id: Mapped[int | None] = _creator()
    revoked_at: Mapped[datetime | None] = mapped_column(INSTANT)
    revoked_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    revocation_reason: Mapped[str | None] = mapped_column(String(500))
