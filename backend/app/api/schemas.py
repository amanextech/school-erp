"""Pydantic response and error schemas for the v1 REST API."""

from __future__ import annotations

from datetime import date, datetime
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
    # Standalone schools are created only through POST /organizations/standalone-school.
    organization_type: Literal["TRUST"] = "TRUST"


class StandaloneSchoolCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    school_code: str = Field(min_length=1, max_length=40)
    legal_name: str = Field(min_length=1, max_length=200)
    display_name: str = Field(min_length=1, max_length=160)
    timezone: str = Field(min_length=1, max_length=64)
    contact_email: str | None = Field(default=None, max_length=254)
    contact_phone: str | None = Field(default=None, max_length=32)
    contact_address: str | None = Field(default=None, max_length=500)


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
    organization_type: str = "TRUST"
    onboarding_status: str = "COMPLETE"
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


class SchoolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_code: str
    legal_name: str
    display_name: str
    timezone: str | None = None
    effective_timezone: str | None = None
    timezone_inherited: bool | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    contact_address: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class SchoolCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    school_code: str = Field(min_length=1, max_length=40)
    legal_name: str = Field(min_length=1, max_length=200)
    display_name: str = Field(min_length=1, max_length=200)


class SchoolListOut(BaseModel):
    items: list[SchoolOut]
    total: int
    limit: int
    offset: int


class SchoolUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    legal_name: str | None = Field(default=None, min_length=1, max_length=200)
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    timezone: str | None = Field(default=None, max_length=64)
    contact_email: str | None = Field(default=None, max_length=254)
    contact_phone: str | None = Field(default=None, max_length=32)
    contact_address: str | None = Field(default=None, max_length=500)
    school_code: str | None = Field(default=None, min_length=1, max_length=40)
    status: Literal["ACTIVE", "INACTIVE"] | None = None


class SchoolLifecycleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_status: Literal["ACTIVE", "INACTIVE"]
    reason: str = Field(min_length=1, max_length=500)
    expected_row_version: int = Field(ge=1)


class CampusOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    campus_code: str | None = None
    name: str
    address_json: dict[str, Any] | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class CampusListOut(BaseModel):
    items: list[CampusOut]
    total: int
    limit: int
    offset: int


class CampusAdministratorGrantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    membership_id: int = Field(ge=1)


class CampusAdministratorRevokeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class CampusAdministratorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    campus_id: int
    membership_id: int
    status: str
    revoked_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    row_version: int


class CampusAdministratorListOut(BaseModel):
    items: list[CampusAdministratorOut]
    total: int


class CampusCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=180)
    campus_code: str | None = Field(default=None, max_length=40)
    address: dict[str, Any] | None = None


class CampusUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    campus_code: str | None = Field(default=None, max_length=40)
    name: str | None = Field(default=None, min_length=1, max_length=180)
    address: dict[str, Any] | None = None
    status: Literal["ACTIVE", "INACTIVE"] | None = None


class SchoolCampusCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=180)
    campus_code: str | None = Field(default=None, max_length=40)
    address: dict[str, Any] | None = None
    starts_on: date | None = None
    ends_on: date | None = None


class SchoolCampusAssignmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int
    campus_id: int
    starts_on: date
    ends_on: date | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int


class SchoolCampusAssignmentListOut(BaseModel):
    items: list[SchoolCampusAssignmentOut]
    total: int
    limit: int
    offset: int


class SchoolCampusAssignmentCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campus_id: int = Field(ge=1)
    starts_on: date
    ends_on: date | None = None


class SchoolCampusAssignmentEndIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ends_on: date
    expected_row_version: int = Field(ge=1)


class SchoolCampusAssignmentCancelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class WorkspaceOut(BaseModel):
    organization_id: int
    organization_name: str
    organization_type: str
    workspace_type: Literal["TRUST", "SCHOOL"]
    school_id: int | None = None
    school_name: str | None = None
    school_code: str | None = None
    permissions: list[str]


class WorkspaceListOut(BaseModel):
    workspaces: list[WorkspaceOut]
    recommended_entry: Literal["EMPTY", "DIRECT_SCHOOL", "SCHOOL_PICKER", "TRUST", "CHOICE", "PLATFORM"]


class WorkspaceSelectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: int = Field(ge=1)
    scope_type: Literal["TENANT", "SCHOOL"]
    school_id: int | None = Field(default=None, ge=1)


class WorkspaceSelectOut(BaseModel):
    context_token: str
    organization_id: int
    scope_type: Literal["TENANT", "SCHOOL"]
    school_id: int | None = None
    expires_at: datetime
    permissions: list[str]


class StandaloneSchoolOut(BaseModel):
    organization: OrganizationOut
    school: SchoolOut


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
    invited_email: str | None = None
    invited_mobile: str | None = None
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
    first_name: str | None = None
    last_name: str | None = None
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

    # Exactly one. A mobile number is accepted only for a school staff role.
    invited_email: str | None = None
    invited_mobile: str | None = Field(default=None, max_length=20)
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
    module_code: str
    scope_applicability: Literal["SCHOOL_APPLICABLE", "TRUST_ONLY"]
    protected_governance: bool
    access_administration: bool
    sensitive_data: bool
    governed_approval: bool
    general_delegation: Literal["ELIGIBLE", "REQUIRES_ACCESS_ADMIN_MANAGE", "PROHIBITED"]
    acting_authority_eligible: bool
    approval_delegation: Literal["UNDER_APPROVAL_POLICY", "NOT_APPLICABLE"]
    #: Record scopes (Campus, department, academic year) the server enforces for this permission.
    resource_scopes: list[str] = []


class PermissionListOut(BaseModel):
    items: list[PermissionOut]
    total: int


class RoleCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_code: str
    display_name: str
    description: str | None = None
    permissions: list[str]
    scope_type: Literal["TENANT", "SCHOOL"] = "TENANT"
    school_id: int | None = Field(default=None, ge=1)


class RoleUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    display_name: str | None = None
    description: str | None = None
    status: str | None = None
    permissions: list[str] | None = None


class RoleOut(BaseModel):
    id: int
    organization_id: int
    role_code: str
    display_name: str
    description: str | None = None
    is_system_role: bool
    scope_type: str = "TENANT"
    school_id: int | None = None
    status: str
    template_code: str | None = None
    source_template_version: int | None = None
    source_role_id: int | None = None
    active_assignment_count: int | None = None
    permissions: list[str]
    created_at: datetime
    updated_at: datetime
    row_version: int


class RoleListOut(BaseModel):
    items: list[RoleOut]
    total: int
    limit: int
    offset: int


class RoleTemplateOut(BaseModel):
    template_code: str
    display_name: str
    description: str
    scope_type: str
    version: int
    status: str
    is_product_template: bool
    permissions: list[str]


class RoleTemplateListOut(BaseModel):
    items: list[RoleTemplateOut]
    total: int


class RoleTemplateCopyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_code: str
    display_name: str
    description: str | None = None
    scope_type: Literal["TENANT", "SCHOOL"] = "SCHOOL"
    school_id: int | None = Field(default=None, ge=1)
    permissions: list[str] | None = None


class RoleCopyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_code: str
    display_name: str
    description: str | None = None
    scope_type: Literal["TENANT", "SCHOOL"] = "SCHOOL"
    school_id: int | None = Field(default=None, ge=1)


class RoleCustomCopyIn(RoleCopyIn):
    #: Omitted: the source role's permissions unchanged.
    permissions: list[str] | None = None


class RoleImpactPreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permissions: list[str] | None = None
    status: str | None = None
    school_id: int | None = Field(default=None, ge=1)


class RoleImpactPreviewOut(BaseModel):
    role_id: int
    role_code: str
    current_row_version: int
    current_status: str
    proposed_status: str
    current_permissions: list[str]
    added_permissions: list[str]
    removed_permissions: list[str]
    affected_assignment_count: int
    effective_assignment_count: int
    scheduled_assignment_count: int
    inactive_assignment_count: int
    lapsed_assignment_count: int
    affected_school_ids: list[int]
    has_tenant_assignments: bool
    has_governing_principal_assignment: bool
    prohibited_or_protected_issues: list[str]
    can_apply: bool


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
    is_governing_principal: bool = False
    starts_at: datetime
    ends_at: datetime | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    row_version: int
    #: ACTIVE, SCHEDULED, EXPIRED, REVOKED or UNVERIFIED_TIME; set by the list read.
    effective_state: str | None = None


class MembershipRemovalImpactOut(BaseModel):
    membership_id: int
    school_id: int | None
    role_assignments: int
    personal_additions: int
    delegations: int
    teaching_assignments: int
    blockers: list[str]


class RoleAssignmentListOut(BaseModel):
    items: list[RoleAssignmentOut]
    total: int
    limit: int
    offset: int


class GoverningPrincipalAppointIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    membership_id: int = Field(ge=1)
    role_id: int = Field(ge=1)
    starts_at: datetime | None = None
    ends_at: datetime | None = None


class AuthCallbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    credential: str = Field(min_length=1, max_length=16384)
    next: str | None = Field(default=None, max_length=2048)


class UsernameLoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    next: str | None = Field(default=None, max_length=2048)


class PasswordLoginIn(BaseModel):
    """Unified password sign-in (AUTH-CLOSURE-001).

    ``identifier_type`` is required and decides how ``identifier`` is read; the server
    never guesses, so an all-digit value is a username or a mobile number only as stated.
    ``email`` and ``mobile`` match only a *verified* contact.
    """

    model_config = ConfigDict(extra="forbid")

    identifier_type: Literal["username", "email", "mobile"]
    identifier: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=128)
    next: str | None = Field(default=None, max_length=2048)


class AuthSessionOut(BaseModel):
    id: int
    status: str
    issued_at: datetime
    last_activity_at: datetime
    expires_at: datetime
    idle_expires_at: datetime | None = None
    auth_method: Literal["PASSWORD", "MOBILE_OTP", "EMAIL_OTP", "EXTERNAL_IDP"] | None = None
    # Latest credential proof (login or explicit reauthentication); fresh for 15 minutes.
    reauthenticated_at: datetime | None = None
    reauth_expires_at: datetime | None = None
    reauth_fresh: bool = False
    redirect_to: str | None = None


class ProfileNameIn(BaseModel):
    """GROUP-C-PLATFORM-OPERATIONS-001: the account holder's own first and last name."""

    model_config = ConfigDict(extra="forbid")

    first_name: str = Field(max_length=200)
    last_name: str = Field(max_length=200)


class AuthUserOut(BaseModel):
    id: int
    username: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    login_email: str | None = None
    email_verified: bool
    mobile_number: str | None = None
    mobile_verified: bool = False
    account_status: str


class AuthMeMembershipOut(BaseModel):
    organization_id: int
    legal_name: str
    display_name: str
    organization_status: str
    organization_type: str
    membership_id: int
    membership_status: str
    tenant_permissions: list[str]
    school_permissions: dict[str, list[str]]


class AuthMeOut(BaseModel):
    user: AuthUserOut
    session: AuthSessionOut
    is_platform_operator: bool
    # Effective platform roles: empty while ``platform_activation_pending`` is true.
    platform_roles: list[str]
    # OWNER-ACTIVATION-001: the operator can sign in but has not verified the login email,
    # so no platform authority applies yet.
    platform_activation_pending: bool = False
    memberships: list[AuthMeMembershipOut]


class CsrfTokenOut(BaseModel):
    csrf_token: str
    header_name: str
    expires_at: datetime


class LogoutOut(BaseModel):
    status: str


class InvitationTokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=512)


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


class MyInvitationOut(BaseModel):
    """An invitation addressed to the caller's verified email, or to their mobile number.

    A mobile invitation carries only id, expiry and state until a fresh code is given.
    """

    id: int
    organization_id: int | None = None
    organization_name: str | None = None
    role_name: str | None = None
    is_super_admin: bool = False
    scope_type: str | None = None
    school_id: int | None = None
    expires_at: datetime
    state: str  # AVAILABLE | EXPIRED | REVOKED | ACCEPTED | ORGANIZATION_INACTIVE
    # A mobile invitation is accepted with a code sent to the number.
    requires_mobile_code: bool = False


class MyInvitationListOut(BaseModel):
    items: list[MyInvitationOut]
    total: int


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


class LegalAcceptanceIn(BaseModel):
    """One legal document version the person was shown and confirmed (PRIVACY-LEGAL-001-BE).

    ``ACKNOWLEDGED`` for the Privacy Policy and the Personal Data Collection Notice,
    ``ACCEPTED`` for the Terms of Service. Neither is consent to processing.
    """

    model_config = ConfigDict(extra="forbid")

    document_version_id: int = Field(ge=1)
    action: Literal["ACKNOWLEDGED", "ACCEPTED"]


class UsernameRegisterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    password_confirmation: str = Field(min_length=1, max_length=128)
    # Optional until enforcement is enabled; see GET /legal/registration-requirements.
    legal_acceptances: list[LegalAcceptanceIn] | None = Field(default=None, max_length=10)


class UsernameRegisterOut(BaseModel):
    user_id: int
    username: str
    first_name: str
    last_name: str
    account_status: str
    registration_status: Literal["REGISTERED"] = "REGISTERED"


class MobileRegisterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    mobile_number: str = Field(min_length=4, max_length=32)
    # Optional until enforcement is enabled; see GET /legal/registration-requirements.
    legal_acceptances: list[LegalAcceptanceIn] | None = Field(default=None, max_length=10)


class MobileRegisterOut(BaseModel):
    registration_status: Literal["PENDING_OTP"] = "PENDING_OTP"
    next_step: Literal["OTP_VERIFICATION_REQUIRED"] = "OTP_VERIFICATION_REQUIRED"
    otp_available: bool = False
    masked_mobile: str
    expires_at: datetime
    intent_token: str


class MobileRegisterOtpIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent_token: str = Field(min_length=1, max_length=256)


class MobileRegisterVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent_token: str = Field(min_length=1, max_length=256)
    otp_code: str = Field(min_length=4, max_length=12)


class MobileRegisterCompleteOut(BaseModel):
    user_id: int
    first_name: str
    last_name: str
    masked_mobile: str
    mobile_verified: bool = True
    account_status: str
    registration_status: Literal["REGISTERED"] = "REGISTERED"


class MobileLoginOtpIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mobile_number: str = Field(min_length=4, max_length=32)


class MobileLoginVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mobile_number: str = Field(min_length=4, max_length=32)
    otp_code: str = Field(min_length=4, max_length=12)
    next: str | None = Field(default=None, max_length=2048)


class OtpChallengeOut(BaseModel):
    status: Literal["OTP_SENT"] = "OTP_SENT"
    masked_mobile: str | None = None
    expires_at: datetime
    resend_available_at: datetime


class MobileLoginOtpRequestOut(BaseModel):
    """Privacy-neutral acknowledgement; identical for known, unknown and cooling-down numbers.

    ``OTP_REQUESTED`` never asserts delivery: a code is dispatched only for an eligible
    account, after this response, and the real outcome is recorded internally.
    """

    status: Literal["OTP_REQUESTED"] = "OTP_REQUESTED"
    message: str = "If this number can sign in, a verification code will be sent."
    masked_mobile: str | None = None
    expires_at: datetime
    resend_available_at: datetime


class EmailLoginOtpRequestOut(BaseModel):
    status: Literal["OTP_REQUESTED"] = "OTP_REQUESTED"
    message: str = "If this email address can sign in, a verification code will be sent."
    masked_email: str | None = None
    expires_at: datetime
    resend_available_at: datetime


class EmailRegisterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    # Optional until enforcement is enabled; see GET /legal/registration-requirements.
    legal_acceptances: list[LegalAcceptanceIn] | None = Field(default=None, max_length=10)


class EmailRegisterOut(BaseModel):
    registration_status: Literal["PENDING_OTP"] = "PENDING_OTP"
    next_step: Literal["OTP_VERIFICATION_REQUIRED"] = "OTP_VERIFICATION_REQUIRED"
    otp_available: bool = False
    masked_email: str
    expires_at: datetime
    intent_token: str


class EmailRegisterOtpIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent_token: str = Field(min_length=1, max_length=256)


class EmailRegisterVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent_token: str = Field(min_length=1, max_length=256)
    otp_code: str = Field(min_length=4, max_length=12)


class EmailRegisterCompleteOut(BaseModel):
    user_id: int
    first_name: str
    last_name: str
    masked_email: str
    email_verified: bool = True
    account_status: str
    registration_status: Literal["REGISTERED"] = "REGISTERED"


class EmailLoginOtpIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)


class EmailLoginVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    otp_code: str = Field(min_length=4, max_length=12)
    next: str | None = Field(default=None, max_length=2048)


class EmailOtpChallengeOut(BaseModel):
    status: Literal["OTP_SENT"] = "OTP_SENT"
    masked_email: str | None = None
    expires_at: datetime
    resend_available_at: datetime


class PasswordForgotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    identifier: str = Field(min_length=1, max_length=254)
    # Which verified contact should receive the recovery message; default is email first.
    channel: Literal["EMAIL", "SMS"] | None = None
    # CODE sends a one-time code to verify at /auth/password/recovery/verify.
    method: Literal["LINK", "CODE"] = "LINK"


class PasswordForgotOut(BaseModel):
    status: Literal["RECOVERY_REQUESTED"] = "RECOVERY_REQUESTED"
    message: str


class PasswordResetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=1, max_length=128)
    new_password_confirmation: str = Field(min_length=1, max_length=128)


class PasswordResetOut(BaseModel):
    status: Literal["PASSWORD_RESET"] = "PASSWORD_RESET"
    message: str


class ReauthenticateIn(BaseModel):
    """Exactly one proof: ``password``, or ``otp_channel`` with ``otp_code``."""

    model_config = ConfigDict(extra="forbid")

    password: str | None = Field(default=None, min_length=1, max_length=256)
    otp_channel: Literal["EMAIL", "SMS"] | None = None
    otp_code: str | None = Field(default=None, min_length=4, max_length=12)


class ReauthOtpIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: Literal["EMAIL", "SMS"]


class ReauthOtpOut(BaseModel):
    """Acknowledgement that a code is being sent to the account's own verified contact."""

    status: Literal["OTP_REQUESTED"] = "OTP_REQUESTED"
    channel: Literal["EMAIL", "SMS"]
    masked_destination: str | None = None
    expires_at: datetime
    resend_available_at: datetime


class PasswordChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Exactly one proof: ``current_password``, or ``otp_channel`` with ``otp_code``.
    current_password: str | None = Field(default=None, min_length=1, max_length=256)
    otp_channel: Literal["EMAIL", "SMS"] | None = None
    otp_code: str | None = Field(default=None, min_length=4, max_length=12)
    new_password: str = Field(min_length=1, max_length=256)
    new_password_confirmation: str = Field(min_length=1, max_length=256)


class PasswordChangeOut(BaseModel):
    status: Literal["password_changed"] = "password_changed"


class SessionSummaryOut(BaseModel):
    id: int
    status: str
    # How the session was established. NULL only for sessions that predate migration 0016.
    auth_method: Literal["PASSWORD", "MOBILE_OTP", "EMAIL_OTP", "EXTERNAL_IDP"] | None = None
    reauthenticated_at: datetime | None = None
    issued_at: datetime
    last_activity_at: datetime
    expires_at: datetime
    is_current: bool


class SessionListOut(BaseModel):
    items: list[SessionSummaryOut]
    total: int


class SessionRevokeOut(BaseModel):
    id: int
    status: Literal["REVOKED"] = "REVOKED"
    # True when the session was already revoked/ended before this call (idempotent repeat).
    already_revoked: bool = False


class ContactLinkEmailIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    # True to replace the already verified contact of this kind.
    replace: bool = False


class ContactLinkMobileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mobile_number: str = Field(min_length=4, max_length=32)
    # True to replace the already verified contact of this kind.
    replace: bool = False


class ContactLinkEmailVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    otp_code: str = Field(min_length=4, max_length=12)
    # True to replace the already verified contact of this kind.
    replace: bool = False


class ContactLinkMobileVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mobile_number: str = Field(min_length=4, max_length=32)
    otp_code: str = Field(min_length=4, max_length=12)
    # True to replace the already verified contact of this kind.
    replace: bool = False


class ContactLinkOtpOut(BaseModel):
    status: Literal["OTP_SENT"] = "OTP_SENT"
    channel: Literal["EMAIL", "SMS"]
    masked_target: str
    expires_at: datetime


class ContactStatusOut(BaseModel):
    reauthentication_methods: list[Literal["PASSWORD", "EMAIL_OTP", "SMS_OTP"]] = Field(
        default_factory=list
    )
    password_change_methods: list[Literal["CURRENT_PASSWORD", "EMAIL_OTP"]] = Field(
        default_factory=list
    )
    has_password: bool = False
    has_verified_email: bool
    masked_email: str | None = None
    has_verified_mobile: bool
    masked_mobile: str | None = None


class SupportGrantCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operator_user_id: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)
    actions: list[str] = Field(min_length=1)
    scope_type: Literal["TENANT", "SCHOOL"] = "TENANT"
    school_id: int | None = Field(default=None, ge=1)
    starts_at: datetime | None = None
    expires_at: datetime
    renews_grant_id: int | None = Field(default=None, ge=1)


class SupportGrantOut(BaseModel):
    id: int
    organization_id: int
    scope_type: str
    school_id: int | None = None
    operator_id: int
    authorized_by_membership_id: int
    reason: str
    actions: list[str]
    status: str
    starts_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None
    revoked_by_membership_id: int | None = None
    renews_grant_id: int | None = None
    correlation_id: str
    created_at: datetime
    row_version: int


class SupportGrantListOut(BaseModel):
    items: list[SupportGrantOut]
    total: int


class ApprovalRequestCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_type: str = Field(min_length=1, max_length=64)
    target_kind: str = Field(min_length=1, max_length=64)
    target_id: int | None = Field(default=None, ge=1)
    requested_action: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=500)
    scope_type: Literal["TENANT", "SCHOOL"] = "TENANT"
    school_id: int | None = Field(default=None, ge=1)
    payload: dict[str, Any] | None = None
    expires_at: datetime | None = None


class ApprovalTypeOut(BaseModel):
    request_type: str
    description: str
    target_kinds: list[str]
    actions: list[str]
    scopes: list[str]
    create_permission: str
    approve_permission: str
    default_validity_seconds: int
    max_validity_seconds: int


class ApprovalTypeListOut(BaseModel):
    items: list[ApprovalTypeOut]
    total: int


class ApprovalDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    remarks: str | None = Field(default=None, max_length=500)


class ApprovalDecisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_user_id: int
    decision: str
    remarks: str | None = None
    created_at: datetime


class CapacityPlanDecisionOut(BaseModel):
    id: int
    status: str
    row_version: int
    may_approve: bool
    may_reject: bool


class ApprovalRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    scope_type: str
    school_id: int | None = None
    request_type: str
    target_kind: str
    target_id: int | None = None
    requested_action: str
    payload_json: dict[str, Any] | None = None
    reason: str
    required_permission: str
    requested_by_user_id: int
    status: str
    expires_at: datetime | None = None
    decided_at: datetime | None = None
    decided_by_user_id: int | None = None
    decision_remarks: str | None = None
    executed_at: datetime | None = None
    executed_by_user_id: int | None = None
    correlation_id: str
    policy_rule_id: int | None = None
    created_at: datetime
    updated_at: datetime
    row_version: int
    # Server-calculated hints; null where not calculated. The decision is re-checked on submit.
    may_decide: bool | None = None
    capacity_plan: CapacityPlanDecisionOut | None = None


class ApprovalRequestDetailOut(BaseModel):
    request: ApprovalRequestOut
    history: list[ApprovalDecisionOut]


class ApprovalRequestListOut(BaseModel):
    items: list[ApprovalRequestOut]
    total: int
    limit: int
    offset: int


class RecoveryCodeVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    identifier: str = Field(min_length=1, max_length=254)
    otp_code: str = Field(min_length=6, max_length=6)


class RecoveryCodeVerifyOut(BaseModel):
    reset_token: str
    expires_in_seconds: int


class ActivationStartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Exactly one: the invited address or the invited number.
    email: str | None = Field(default=None, min_length=3, max_length=254)
    mobile_number: str | None = Field(default=None, min_length=8, max_length=20)


class ActivationStatusOut(BaseModel):
    status: str
    message: str


class ActivationCompleteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str | None = Field(default=None, min_length=16, max_length=200)
    email: str | None = Field(default=None, min_length=3, max_length=254)
    mobile_number: str | None = Field(default=None, min_length=8, max_length=20)
    otp_code: str | None = Field(default=None, min_length=6, max_length=6)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=128)
    password_confirmation: str = Field(min_length=1, max_length=128)
    legal_acceptances: list[LegalAcceptanceIn] | None = Field(default=None, max_length=10)


class InvitationAcceptMineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mobile_code: str | None = Field(default=None, min_length=6, max_length=6)


class AssistedRecoveryRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    identifier: str = Field(min_length=1, max_length=254)


class AssistedRecoveryRequestOut(BaseModel):
    """The device credential is set as an HttpOnly cookie, never returned to scripts."""

    case_number: str
    expires_at: datetime


class AssistedRecoveryCurrentOut(BaseModel):
    """What this browser is holding, read from its own cookie. Says nothing about accounts."""

    case_number: str | None = None
    expires_at: datetime | None = None


class AuthCapabilitiesOut(BaseModel):
    """Which methods this deployment offers. No provider detail and nothing about accounts."""

    email_codes: bool
    mobile_codes: bool
    sms_recovery: bool
    assisted_recovery: bool


class AssistedRecoveryApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The member whose identity was checked; it must be the holder of the case's account.
    membership_id: int = Field(ge=1)


class AssistedRecoveryVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    membership_id: int = Field(ge=1)

    identity_method: Literal["IN_PERSON_PHOTO_ID", "EMPLOYMENT_RECORD"]
    evidence_reference: str = Field(
        min_length=3, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9/_-]*$"
    )


class AssistedRecoveryCaseOut(BaseModel):
    case_number: str
    status: str
    expires_at: datetime


class AssistedRecoveryCaseViewOut(BaseModel):
    """The minimum an authority needs to check a person against an account."""

    case_number: str
    status: str
    expires_at: datetime
    organization_id: int
    organization_name: str | None = None
    membership_id: int
    first_name: str | None = None
    last_name: str | None = None
    school_ids: list[int]
    platform_approval_required: bool
    identity_method: str | None = None
    evidence_reference: str | None = None


class AssistedRecoveryCaseListOut(BaseModel):
    items: list[AssistedRecoveryCaseViewOut]


class AssistedRecoveryCompleteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Required only when the account has no username and no verified mobile number.
    username: str | None = Field(default=None, min_length=3, max_length=32)
    case_number: str = Field(min_length=8, max_length=12)
    new_password: str = Field(min_length=1, max_length=128)
    new_password_confirmation: str = Field(min_length=1, max_length=128)
