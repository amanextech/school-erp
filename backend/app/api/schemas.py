"""Pydantic response and error schemas for the v1 REST API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: Any | None = None
    correlation_id: str | None = None


class OrganizationCreateIn(BaseModel):
    legal_name: str
    display_name: str
    timezone: str


class OrganizationUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    legal_name: str | None = None
    display_name: str | None = None
    timezone: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    contact_address: str | None = None


class OrganizationLifecycleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    legal_name: str
    display_name: str
    timezone: str
    contact_email: str | None = None
    contact_phone: str | None = None
    contact_address: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class OrganizationListOut(BaseModel):
    items: list[OrganizationOut]
    total: int
    limit: int
    offset: int


class FirstSuperAdminIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    login_email: str


class SuperAdminOut(BaseModel):
    assignment_id: int
    organization_id: int
    membership_id: int
    user_id: int
    login_email: str | None = None
    assignment_status: str
    membership_status: str
    account_status: str
    starts_at: datetime
    ends_at: datetime | None = None
    created_at: datetime
    row_version: int


class SuperAdminListOut(BaseModel):
    items: list[SuperAdminOut]
    total: int


class SuperAdminInviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invited_email: str
    expires_at: datetime


class SuperAdminInvitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    invited_email: str
    role_id: int
    scope_type: str
    status: str
    expires_at: datetime
    accepted_at: datetime | None = None
    revoked_at: datetime | None = None
    created_at: datetime


class SuperAdminInvitationListOut(BaseModel):
    items: list[SuperAdminInvitationOut]
    total: int


class SuperAdminRevokeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class MemberOut(BaseModel):
    membership_id: int
    organization_id: int
    user_id: int
    login_email: str | None = None
    membership_status: str
    account_status: str
    joined_at: datetime | None = None
    revoked_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    row_version: int


class MemberListOut(BaseModel):
    items: list[MemberOut]
    total: int
    limit: int
    offset: int


class MemberInviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invited_email: str
    role_id: int = Field(ge=1)
    scope_type: Literal["TENANT", "SCHOOL"] = "TENANT"
    school_id: int | None = None
    expires_at: datetime


class MemberRevokeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class PermissionOut(BaseModel):
    id: int
    code: str
    resource: str
    action: str
    description: str
    school_applicable: bool


class PermissionListOut(BaseModel):
    items: list[PermissionOut]
    total: int


class RoleCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_code: str
    display_name: str
    permissions: list[str]


class RoleUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    display_name: str | None = None
    status: str | None = None
    permissions: list[str] | None = None


class RoleOut(BaseModel):
    id: int
    organization_id: int
    role_code: str
    display_name: str
    is_system_role: bool
    status: str
    template_code: str | None = None
    permissions: list[str]
    created_at: datetime
    updated_at: datetime
    row_version: int


class RoleListOut(BaseModel):
    items: list[RoleOut]
    total: int
    limit: int
    offset: int


class RoleAssignmentCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    membership_id: int = Field(ge=1)
    role_id: int = Field(ge=1)
    scope_type: Literal["TENANT", "SCHOOL"] = "TENANT"
    school_id: int | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None


class RoleAssignmentRevokeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class RoleAssignmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    membership_id: int
    role_id: int
    scope_type: str
    school_id: int | None = None
    starts_at: datetime
    ends_at: datetime | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class RoleAssignmentListOut(BaseModel):
    items: list[RoleAssignmentOut]
    total: int
    limit: int
    offset: int


class AuthCallbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    credential: str = Field(min_length=1)
    next: str | None = None


class UsernameLoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    next: str | None = None


class AuthSessionOut(BaseModel):
    id: int
    status: str
    issued_at: datetime
    last_activity_at: datetime
    expires_at: datetime
    idle_expires_at: datetime | None = None
    mfa_verified: bool
    redirect_to: str | None = None


class AuthUserOut(BaseModel):
    id: int
    username: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    login_email: str | None = None
    email_verified: bool
    account_status: str


class AuthMeMembershipOut(BaseModel):
    organization_id: int
    legal_name: str
    display_name: str
    organization_status: str
    membership_id: int
    membership_status: str
    tenant_permissions: list[str]
    school_permissions: dict[str, list[str]]


class AuthMeOut(BaseModel):
    user: AuthUserOut
    session: AuthSessionOut
    is_platform_operator: bool
    platform_roles: list[str]
    memberships: list[AuthMeMembershipOut]


class CsrfTokenOut(BaseModel):
    csrf_token: str
    header_name: str
    expires_at: datetime


class LogoutOut(BaseModel):
    status: str


class InvitationTokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1)


class InvitationCheckOut(BaseModel):
    valid: bool
    organization_id: int
    organization_name: str
    role_code: str
    role_name: str
    is_super_admin: bool
    scope_type: str
    school_id: int | None = None
    expires_at: datetime
    masked_email: str


class InvitationAcceptOut(BaseModel):
    organization_id: int
    membership_id: int
    role_assignment_id: int
    scope_type: str
    school_id: int | None = None
    redirect_to: str


class UsernameAvailabilityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)


class UsernameAvailabilityOut(BaseModel):
    username: str
    available: bool
    reason: Literal["UNAVAILABLE"] | None = None


class UsernameRegisterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    password_confirmation: str = Field(min_length=1, max_length=128)


class UsernameRegisterOut(BaseModel):
    user_id: int
    username: str
    first_name: str
    last_name: str
    account_status: str
    registration_status: Literal["REGISTERED"] = "REGISTERED"
