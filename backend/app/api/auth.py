"""Authentication, session, CSRF, current-user, and invitation HTTP endpoints (TRUST-009)."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.audit.denials import RateLimiter, record_refusal
from app.api.dependencies import (
    SESSION_COOKIE_NAME,
    cookie_secure_enabled,
    require_authenticated_session,
    require_csrf,
)
from app.api.schemas import (
    AuthCallbackIn,
    AuthMeMembershipOut,
    AuthMeOut,
    AuthSessionOut,
    AuthUserOut,
    CsrfTokenOut,
    ErrorResponse,
    InvitationAcceptOut,
    InvitationCheckOut,
    InvitationTokenIn,
    LogoutOut,
    UsernameAvailabilityIn,
    UsernameAvailabilityOut,
    UsernameLoginIn,
    UsernameRegisterIn,
    UsernameRegisterOut,
)
from app.authn import accounts as authn_accounts
from app.authn import service as authn_service
from app.authn.csrf import (
    CSRF_HEADER_NAME,
    LOGIN_CSRF_COOKIE_NAME,
    LOGIN_CSRF_TTL_SECONDS,
    issue_csrf_token,
    issue_login_csrf_token,
    verify_login_csrf_token,
)
from app.authn.models import AuthSession, UserInvitation
from app.authn.policy import SessionPolicy
from app.authn.tokens import hash_token
from app.authz.access import resolve
from app.authz.context import AuthContext, ScopeType
from app.authz.models import OrganizationMembership, Role, UserAccount
from app.db.columns import UTC_NOW
from app.db.session import get_authority_session, get_authority_session_factory, get_session
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations.models import ACTIVE, Organization
from app.platform.models import PlatformOperator, PlatformRoleAssignment

auth_router = APIRouter(prefix="/auth", tags=["auth"])
invitations_router = APIRouter(prefix="/invitations", tags=["invitations"])
USERNAME_AVAILABILITY_LIMITER = RateLimiter(window=60, per_key=15, per_actor=20, total=600)
USERNAME_REGISTER_LIMITER = RateLimiter(window=300, per_key=5, per_actor=5, total=200)
LOGIN_FAILURE_LIMITER = RateLimiter(window=300, per_key=5, per_actor=20, total=500)
LOGIN_TARGET_LIMITER = RateLimiter(window=300, per_key=15, per_actor=15, total=1000)


def _safe_next_path(next_path: str | None) -> str:
    if next_path is None:
        return "/"
    cleaned = next_path.strip()
    if not cleaned.startswith("/") or cleaned.startswith("//") or "\\" in cleaned:
        raise InvalidInput("next must be a relative application path starting with '/'.")
    return cleaned


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    if len(local) <= 1:
        return f"*@{domain}"
    return f"{local[0]}***@{domain}"


def _session_out(auth_session: AuthSession, *, redirect_to: str | None = None) -> AuthSessionOut:
    policy = SessionPolicy()
    idle_exp = (
        auth_session.last_activity_at + policy.idle_timeout
        if policy.idle_timeout is not None
        else None
    )
    return AuthSessionOut(
        id=auth_session.id,
        status=auth_session.status,
        issued_at=auth_session.issued_at,
        last_activity_at=auth_session.last_activity_at,
        expires_at=auth_session.expires_at,
        idle_expires_at=idle_exp,
        mfa_verified=auth_session.mfa_verified_at is not None,
        redirect_to=redirect_to,
    )


def _require_idp(request: Request):
    provider = getattr(request.app.state, "identity_provider", None)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "IDP_NOT_CONFIGURED",
                "message": "External identity provider is not configured.",
            },
        )
    return provider


@auth_router.get(
    "/login",
    responses={
        302: {"description": "Redirect to configured external identity provider"},
        503: {"model": ErrorResponse, "description": "No external identity provider configured"},
    },
)
def start_login(
    request: Request,
    next: str | None = Query(default=None),
):
    """Initiate external identity-provider sign-in when an approved provider is configured."""
    safe_next = _safe_next_path(next)
    provider = _require_idp(request)
    build_url = getattr(provider, "build_authorization_url", None)
    if build_url is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "IDP_NOT_CONFIGURED",
                "message": "Identity provider authorization redirect is not configured.",
            },
        )
    target = build_url(next_path=safe_next)
    if "?" not in target and safe_next != "/":
        target = f"{target}?{urlencode({'next': safe_next})}"
    return RedirectResponse(url=target, status_code=status.HTTP_302_FOUND)


@auth_router.post(
    "/callback",
    response_model=AuthSessionOut,
    responses={
        403: {"model": ErrorResponse},
        503: {"model": ErrorResponse, "description": "No external identity provider configured"},
    },
)
def complete_login(
    response: Response,
    payload: AuthCallbackIn,
    provider=Depends(_require_idp),
    authority_session: Session = Depends(get_authority_session),
) -> AuthSessionOut:
    """Verify external provider credential and issue an HttpOnly same-origin session cookie."""
    safe_next = _safe_next_path(payload.next)
    identity = provider.verify_credential(payload.credential)
    policy = SessionPolicy()
    auth_session, plaintext = authn_service.issue_session_for_verified_identity(
        authority_session,
        identity,
        policy=policy,
    )
    max_age = int(policy.absolute_timeout.total_seconds())
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=plaintext,
        max_age=max_age,
        path="/",
        domain=None,
        secure=cookie_secure_enabled(),
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return _session_out(auth_session, redirect_to=safe_next)


@auth_router.get(
    "/login/csrf",
    response_model=CsrfTokenOut,
)
def get_login_csrf_token(response: Response) -> CsrfTokenOut:
    """Issue a pre-authentication CSRF cookie + matching signed token for native login."""
    nonce, token, expires_at = issue_login_csrf_token()
    response.set_cookie(
        key=LOGIN_CSRF_COOKIE_NAME,
        value=nonce,
        max_age=LOGIN_CSRF_TTL_SECONDS,
        path="/",
        domain=None,
        secure=cookie_secure_enabled(),
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return CsrfTokenOut(
        csrf_token=token,
        header_name=CSRF_HEADER_NAME,
        expires_at=expires_at,
    )


@auth_router.post(
    "/login/username",
    response_model=AuthSessionOut,
    responses={
        401: {"model": ErrorResponse, "description": "Invalid username or password"},
        403: {"model": ErrorResponse, "description": "Invalid or missing CSRF token"},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
    },
)
def login_with_username(
    request: Request,
    response: Response,
    payload: UsernameLoginIn,
    login_csrf_cookie: str | None = Cookie(default=None, alias=LOGIN_CSRF_COOKIE_NAME),
    school_erp_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    x_csrf_token: str | None = Header(default=None, alias=CSRF_HEADER_NAME),
    authority_session: Session = Depends(get_authority_session),
) -> AuthSessionOut:
    """Authenticate a user by username + Argon2id password and issue an HttpOnly session."""
    if not verify_login_csrf_token(x_csrf_token, login_csrf_cookie):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            headers={"Cache-Control": "no-store"},
            detail={"code": "CSRF_INVALID", "message": "Invalid or missing CSRF token."},
        )

    safe_next = _safe_next_path(payload.next)
    client_key = request.client.host if request.client and request.client.host else "unknown"
    try:
        target_key = authn_accounts.normalize_username(payload.username)
    except InvalidInput:
        target_key = "__invalid__"

    failure_limiter = getattr(request.app.state, "login_failure_limiter", LOGIN_FAILURE_LIMITER)
    target_limiter = getattr(request.app.state, "login_target_limiter", LOGIN_TARGET_LIMITER)
    if failure_limiter.is_limited(client_key, target_key) or target_limiter.is_limited(
        target_key, "login_failure"
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={
                "Retry-After": str(int(failure_limiter.window)),
                "Cache-Control": "no-store",
            },
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many login attempts. Please try again later.",
            },
        )

    try:
        identity = authn_accounts.authenticate_username_password(
            authority_session,
            username=payload.username,
            password=payload.password,
        )
    except AccessDenied:
        failure_limiter.admit(client_key, target_key)
        target_limiter.admit(target_key, "login_failure")
        record_refusal(authority_session, None, "auth.login.username", "INVALID_CREDENTIALS")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"Cache-Control": "no-store"},
            detail={"code": "INVALID_CREDENTIALS", "message": "Invalid username or password."},
        ) from None

    if school_erp_session:
        try:
            authn_service.revoke_session(
                authority_session,
                token=school_erp_session,
                reason="REAUTHENTICATED",
            )
        except (NotFound, Conflict, InvalidInput):
            pass

    policy = SessionPolicy()
    auth_session, plaintext = authn_service.issue_session_for_password_identity(
        authority_session,
        identity,
        policy=policy,
    )
    max_age = int(policy.absolute_timeout.total_seconds())
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=plaintext,
        max_age=max_age,
        path="/",
        domain=None,
        secure=cookie_secure_enabled(),
        httponly=True,
        samesite="lax",
    )
    response.delete_cookie(
        key=LOGIN_CSRF_COOKIE_NAME,
        path="/",
        domain=None,
        secure=cookie_secure_enabled(),
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return _session_out(auth_session, redirect_to=safe_next)


@auth_router.get(
    "/session",
    response_model=AuthSessionOut,
    responses={401: {"model": ErrorResponse}},
)
def get_current_session(
    response: Response,
    auth_session: AuthSession = Depends(require_authenticated_session),
) -> AuthSessionOut:
    """Return the active authentication session status and expiration metadata."""
    response.headers["Cache-Control"] = "no-store"
    return _session_out(auth_session)


@auth_router.get(
    "/csrf",
    response_model=CsrfTokenOut,
    responses={401: {"model": ErrorResponse}},
)
def get_csrf_token(
    response: Response,
    auth_session: AuthSession = Depends(require_authenticated_session),
) -> CsrfTokenOut:
    """Issue a fresh session-bound CSRF token for cookie-authenticated mutations."""
    token, expires_at = issue_csrf_token(auth_session.id)
    response.headers["Cache-Control"] = "no-store"
    return CsrfTokenOut(
        csrf_token=token,
        header_name=CSRF_HEADER_NAME,
        expires_at=expires_at,
    )


@auth_router.get(
    "/me",
    response_model=AuthMeOut,
    responses={401: {"model": ErrorResponse}},
)
def get_current_user(
    response: Response,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AuthMeOut:
    """Return authenticated user profile, platform roles, and DB-calculated permissions."""
    response.headers["Cache-Control"] = "no-store"
    user = session.get(UserAccount, auth_session.user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHENTICATED", "message": "Authentication is required."},
        )

    op = session.scalar(
        select(PlatformOperator).where(
            PlatformOperator.user_id == user.id,
            PlatformOperator.status == ACTIVE,
        )
    )
    platform_roles: list[str] = []
    memberships_out: list[AuthMeMembershipOut] = []

    if op is not None:
        platform_roles = sorted(
            session.scalars(
                select(PlatformRoleAssignment.role_code).where(
                    PlatformRoleAssignment.operator_id == op.id,
                    PlatformRoleAssignment.status == ACTIVE,
                )
            )
        )
    else:
        rows = session.execute(
            select(OrganizationMembership, Organization)
            .join(Organization, Organization.id == OrganizationMembership.organization_id)
            .where(
                OrganizationMembership.user_id == user.id,
                OrganizationMembership.membership_status == ACTIVE,
                Organization.status == ACTIVE,
            )
            .order_by(Organization.id)
        ).all()
        for membership, org in rows:
            ctx = AuthContext(
                actor_user_id=user.id,
                organization_id=org.id,
                scope=ScopeType.TENANT,
            )
            access = resolve(session, ctx)
            memberships_out.append(
                AuthMeMembershipOut(
                    organization_id=org.id,
                    legal_name=org.legal_name,
                    display_name=org.display_name,
                    organization_status=org.status,
                    membership_id=membership.id,
                    membership_status=membership.membership_status,
                    tenant_permissions=sorted(access.tenant),
                    school_permissions={
                        str(school_id): sorted(codes)
                        for school_id, codes in sorted(access.schools.items())
                    },
                )
            )

    return AuthMeOut(
        user=AuthUserOut(
            id=user.id,
            username=user.username,
            first_name=user.first_name,
            last_name=user.last_name,
            login_email=user.login_email,
            email_verified=user.email_verified_at is not None,
            account_status=user.account_status,
        ),
        session=_session_out(auth_session),
        is_platform_operator=op is not None,
        platform_roles=platform_roles,
        memberships=memberships_out,
    )


@auth_router.post(
    "/logout",
    response_model=LogoutOut,
    dependencies=[Depends(require_csrf)],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
def logout(
    response: Response,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> LogoutOut:
    """Revoke the active server-side session and clear the session cookie."""
    authn_service.revoke_session(authority_session, session_id=auth_session.id, reason="LOGOUT")
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        domain=None,
        secure=cookie_secure_enabled(),
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return LogoutOut(status="signed_out")


def _validate_username_availability_request(
    request: Request,
    payload: UsernameAvailabilityIn,
) -> str:
    client_key = request.client.host if request.client and request.client.host else "unknown"
    limiter = getattr(
        request.app.state, "username_availability_limiter", USERNAME_AVAILABILITY_LIMITER
    )
    if limiter.admit(client_key, "username_availability") is None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(int(limiter.window))},
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many username availability checks. Please try again later.",
            },
        )
    return authn_accounts.normalize_username(payload.username)


@auth_router.post(
    "/username-availability",
    response_model=UsernameAvailabilityOut,
    responses={
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
    },
)
def check_username_availability_endpoint(
    request: Request,
    response: Response,
    normalized_username: str = Depends(_validate_username_availability_request),
    school_erp_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> UsernameAvailabilityOut:
    """Check whether a normalized user-chosen username is currently available."""
    if school_erp_session:
        auth_dep = request.app.dependency_overrides.get(
            get_authority_session, get_authority_session
        )
        auth_gen = auth_dep()
        authority_session = next(auth_gen)
        try:
            auth_sess = require_authenticated_session(school_erp_session, authority_session)
            require_csrf(
                request,
                school_erp_session=school_erp_session,
                x_csrf_token=request.headers.get(CSRF_HEADER_NAME),
                auth_session=auth_sess,
            )
        finally:
            auth_gen.close()

    session_dep = request.app.dependency_overrides.get(get_session, get_session)
    sess_gen = session_dep()
    session = next(sess_gen)
    try:
        response.headers["Cache-Control"] = "no-store"
        result = authn_accounts.check_username_availability(session, normalized_username)
        return UsernameAvailabilityOut(**result)
    finally:
        sess_gen.close()


def _validate_username_register_request(
    request: Request,
    payload: UsernameRegisterIn,
) -> UsernameRegisterIn:
    client_key = request.client.host if request.client and request.client.host else "unknown"
    limiter = getattr(request.app.state, "username_register_limiter", USERNAME_REGISTER_LIMITER)
    if limiter.admit(client_key, "username_register") is None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(int(limiter.window))},
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many registration attempts. Please try again later.",
            },
        )
    if payload.password != payload.password_confirmation:
        raise InvalidInput("Password and password confirmation do not match.")
    clean_first = payload.first_name.strip()
    clean_last = payload.last_name.strip()
    if not clean_first or not clean_last:
        raise InvalidInput("first_name and last_name are required.")
    normalized_username = authn_accounts.normalize_username(payload.username)
    from app.authn.passwords import validate_password

    validate_password(
        payload.password,
        username=normalized_username,
        first_name=clean_first,
        last_name=clean_last,
    )
    return payload


@auth_router.post(
    "/register/username",
    response_model=UsernameRegisterOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
    },
)
def register_username_endpoint(
    request: Request,
    response: Response,
    payload: UsernameRegisterIn = Depends(_validate_username_register_request),
    school_erp_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> UsernameRegisterOut:
    """Register a new account with user-chosen username and Argon2id password."""
    auth_dep = request.app.dependency_overrides.get(
        get_authority_session, get_authority_session
    )
    auth_gen = auth_dep()
    authority_session = next(auth_gen)
    try:
        if school_erp_session:
            auth_sess = require_authenticated_session(school_erp_session, authority_session)
            require_csrf(
                request,
                school_erp_session=school_erp_session,
                x_csrf_token=request.headers.get(CSRF_HEADER_NAME),
                auth_session=auth_sess,
            )
        response.headers["Cache-Control"] = "no-store"
        account = authn_accounts.register_username_password_account(
            authority_session,
            first_name=payload.first_name,
            last_name=payload.last_name,
            username=payload.username,
            password=payload.password,
        )
        return UsernameRegisterOut(
            user_id=account.id,
            username=account.username,
            first_name=account.first_name,
            last_name=account.last_name,
            account_status=account.account_status,
        )
    finally:
        auth_gen.close()


@invitations_router.post(
    "/check",
    response_model=InvitationCheckOut,
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def check_invitation(
    request: Request,
    response: Response,
    payload: InvitationTokenIn,
    school_erp_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    session: Session = Depends(get_session),
    authority_session: Session = Depends(get_authority_session),
) -> InvitationCheckOut:
    """Validate an invitation token and return safe metadata without exposing secrets."""
    if school_erp_session:
        # Enforce CSRF if a cookie-authenticated browser calls this POST endpoint.
        auth_sess = require_authenticated_session(school_erp_session, authority_session)
        require_csrf(
            request,
            school_erp_session=school_erp_session,
            x_csrf_token=request.headers.get(CSRF_HEADER_NAME),
            auth_session=auth_sess,
        )
    response.headers["Cache-Control"] = "no-store"
    digest = hash_token(payload.token)
    row = session.execute(
        select(UserInvitation, Organization, Role)
        .join(Organization, Organization.id == UserInvitation.organization_id)
        .join(
            Role,
            and_(
                Role.organization_id == UserInvitation.organization_id,
                Role.id == UserInvitation.role_id,
            ),
        )
        .where(UserInvitation.token_hash == digest)
    ).one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Invitation not found."},
        )
    invitation, org, role = row
    now = session.scalar(select(UTC_NOW))
    if invitation.status == "REVOKED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "INVITATION_REVOKED", "message": "Invitation has been revoked."},
        )
    if invitation.status == "ACCEPTED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "INVITATION_ACCEPTED", "message": "Invitation was already accepted."},
        )
    if invitation.expires_at <= now:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "INVITATION_EXPIRED", "message": "Invitation has expired."},
        )
    if org.status != ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "ORGANIZATION_INACTIVE", "message": "Organization is not active."},
        )
    return InvitationCheckOut(
        valid=True,
        organization_id=org.id,
        organization_name=org.display_name,
        role_code=role.role_code,
        role_name=role.display_name,
        is_super_admin=role.is_system_role,
        scope_type=invitation.scope_type,
        school_id=invitation.school_id,
        expires_at=invitation.expires_at,
        masked_email=_mask_email(invitation.invited_email),
    )


@invitations_router.post(
    "/accept",
    response_model=InvitationAcceptOut,
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def accept_invitation_endpoint(
    payload: InvitationTokenIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> InvitationAcceptOut:
    """Accept a valid invitation for the authenticated, email-verified user."""
    invitation, membership, assignment = authn_service.accept_invitation(
        authority_session,
        token=payload.token,
        accepting_user_id=auth_session.user_id,
    )
    return InvitationAcceptOut(
        organization_id=invitation.organization_id,
        membership_id=membership.id,
        role_assignment_id=assignment.id,
        scope_type=invitation.scope_type,
        school_id=invitation.school_id,
        redirect_to=f"/trusts/{invitation.organization_id}",
    )
