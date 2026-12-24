"""Authentication, session, CSRF, current-user, and invitation HTTP endpoints (TRUST-009)."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.audit.denials import record_auth_security_event, record_refusal
from app.audit.models import DENIED, SUCCESS
from app.authn.account_security import SecurityNotice, dispatch_security_notices, sign_in_is_proof
from app.authn.abuse import (
    InMemorySharedRateLimiterBackend,
    SharedRateLimiter,
    SharedRateLimiterBackend,
)
from app.api.dependencies import (
    SESSION_COOKIE_NAME,
    clear_session_cookie,
    cookie_secure_enabled,
    require_authenticated_session,
    set_session_cookie,
    require_csrf,
)
from app.api.schemas import (
    AuthCallbackIn,
    AuthMeMembershipOut,
    AuthMeOut,
    AuthSessionOut,
    AuthUserOut,
    ProfileNameIn,
    ContactLinkEmailIn,
    ContactLinkEmailVerifyIn,
    ContactLinkMobileIn,
    ContactLinkMobileVerifyIn,
    ContactLinkOtpOut,
    ContactStatusOut,
    CsrfTokenOut,
    EmailLoginOtpIn,
    EmailLoginOtpRequestOut,
    EmailLoginVerifyIn,
    EmailOtpChallengeOut,
    EmailRegisterCompleteOut,
    EmailRegisterIn,
    EmailRegisterOtpIn,
    EmailRegisterOut,
    EmailRegisterVerifyIn,
    ErrorResponse,
    InvitationAcceptMineIn,
    InvitationAcceptOut,
    MyInvitationListOut,
    MyInvitationOut,
    InvitationCheckOut,
    InvitationTokenIn,
    LogoutOut,
    MobileLoginOtpIn,
    MobileLoginOtpRequestOut,
    ReauthOtpIn,
    ReauthOtpOut,
    MobileLoginVerifyIn,
    MobileRegisterCompleteOut,
    MobileRegisterIn,
    MobileRegisterOtpIn,
    MobileRegisterOut,
    MobileRegisterVerifyIn,
    OtpChallengeOut,
    PasswordChangeIn,
    PasswordChangeOut,
    PasswordForgotIn,
    PasswordForgotOut,
    PasswordLoginIn,
    PasswordResetIn,
    PasswordResetOut,
    ReauthenticateIn,
    SessionListOut,
    SessionRevokeOut,
    SessionSummaryOut,
    UsernameAvailabilityIn,
    UsernameAvailabilityOut,
    UsernameLoginIn,
    UsernameRegisterIn,
    UsernameRegisterOut,
    WorkspaceListOut,
    WorkspaceSelectIn,
    WorkspaceSelectOut,
)
from app.authn import accounts as authn_accounts
from app.authn import service as authn_service
from app.authn.config import mobile_otp_enabled
from app.authn.contracts import EmailDeliveryAdapter, SmsDeliveryAdapter
from app.authn.csrf import (
    CSRF_HEADER_NAME,
    LOGIN_CSRF_COOKIE_NAME,
    LOGIN_CSRF_TTL_SECONDS,
    issue_csrf_token,
    issue_login_csrf_token,
    verify_login_csrf_token,
)
from app.authn.models import AuthSession, UserInvitation
from app.authn.emails import mask_email_address, normalize_email_address
from app.authn.otp import EmailDeliveryError, OtpCooldownError, SmsDeliveryError
from app.authn.phones import mask_mobile_number, normalize_mobile_number
from app.authn.policy import SessionPolicy
from app.authn.proxy import resolve_client_ip
from app.authn.tokens import hash_token
from app.authn.turnstile import TurnstileAction, enforce_turnstile, require_turnstile
from app.authz.access import resolve
from app.authz.context import AuthContext, ScopeType
from app.authz.models import OrganizationMembership, Role, UserAccount
from app.db.columns import UTC_NOW
from app.db.session import get_authority_session, get_authority_session_factory, get_session
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations.models import ACTIVE, Organization
from app.platform.models import PlatformOperator, PlatformRoleAssignment
from app.platform.service import operator_identity_pending

logger = logging.getLogger(__name__)

auth_router = APIRouter(prefix="/auth", tags=["auth"])
invitations_router = APIRouter(prefix="/invitations", tags=["invitations"])
_DEFAULT_LIMITER_BACKEND = InMemorySharedRateLimiterBackend()
USERNAME_AVAILABILITY_LIMITER = SharedRateLimiter(
    namespace="username_availability", backend=_DEFAULT_LIMITER_BACKEND, window=60, per_key=15, per_actor=20
)
USERNAME_REGISTER_LIMITER = SharedRateLimiter(
    namespace="username_register", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=5, per_actor=5
)
MOBILE_REGISTER_LIMITER = SharedRateLimiter(
    namespace="mobile_register", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=5, per_actor=5
)
EMAIL_REGISTER_LIMITER = SharedRateLimiter(
    namespace="email_register", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=5, per_actor=5
)
EMAIL_OTP_ISSUE_LIMITER = SharedRateLimiter(
    namespace="email_otp_issue", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=5, per_actor=10
)
EMAIL_OTP_VERIFY_LIMITER = SharedRateLimiter(
    namespace="email_otp_verify", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=5, per_actor=15
)
MOBILE_OTP_ISSUE_LIMITER = SharedRateLimiter(
    namespace="mobile_otp_issue", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=5, per_actor=10
)
MOBILE_OTP_VERIFY_LIMITER = SharedRateLimiter(
    namespace="mobile_otp_verify", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=5, per_actor=15
)
PASSWORD_FORGOT_LIMITER = SharedRateLimiter(
    namespace="password_forgot", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=5, per_actor=10
)
PASSWORD_RESET_LIMITER = SharedRateLimiter(
    namespace="password_reset", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=5, per_actor=10
)
CREDENTIAL_IP_LIMITER = SharedRateLimiter(
    namespace="credential_ip", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=5, per_actor=10
)
CONTACT_LINK_LIMITER = SharedRateLimiter(
    namespace="contact_link", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=5, per_actor=10
)
CREDENTIAL_ACCOUNT_LIMITER = SharedRateLimiter(
    namespace="credential_account", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=5, per_actor=10
)
INVITATION_CHECK_LIMITER = SharedRateLimiter(
    namespace="invitation_check", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=10, per_actor=30
)
LOGIN_FAILURE_LIMITER = SharedRateLimiter(
    namespace="login_failure", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=5, per_actor=20
)
LOGIN_TARGET_LIMITER = SharedRateLimiter(
    namespace="login_target", backend=_DEFAULT_LIMITER_BACKEND, window=300, per_key=30, per_actor=30
)


def configure_auth_rate_limiters(
    app,
    backend: SharedRateLimiterBackend | None,
) -> None:
    """Bind shared-state rate limiters to ``app.state`` for all auth endpoints."""
    app.state.rate_limiter_backend = backend
    app.state.username_availability_limiter = SharedRateLimiter(
        namespace="username_availability", backend=backend, window=60, per_key=15, per_actor=20
    )
    app.state.username_register_limiter = SharedRateLimiter(
        namespace="username_register", backend=backend, window=300, per_key=5, per_actor=5
    )
    app.state.mobile_register_limiter = SharedRateLimiter(
        namespace="mobile_register", backend=backend, window=300, per_key=5, per_actor=5
    )
    app.state.email_register_limiter = SharedRateLimiter(
        namespace="email_register", backend=backend, window=300, per_key=5, per_actor=5
    )
    app.state.email_otp_issue_limiter = SharedRateLimiter(
        namespace="email_otp_issue", backend=backend, window=300, per_key=5, per_actor=10
    )
    app.state.email_otp_verify_limiter = SharedRateLimiter(
        namespace="email_otp_verify", backend=backend, window=300, per_key=5, per_actor=15
    )
    app.state.mobile_otp_issue_limiter = SharedRateLimiter(
        namespace="mobile_otp_issue", backend=backend, window=300, per_key=5, per_actor=10
    )
    app.state.mobile_otp_verify_limiter = SharedRateLimiter(
        namespace="mobile_otp_verify", backend=backend, window=300, per_key=5, per_actor=15
    )
    app.state.password_forgot_limiter = SharedRateLimiter(
        namespace="password_forgot", backend=backend, window=300, per_key=5, per_actor=10
    )
    app.state.password_reset_limiter = SharedRateLimiter(
        namespace="password_reset", backend=backend, window=300, per_key=5, per_actor=10
    )
    app.state.credential_ip_limiter = SharedRateLimiter(
        namespace="credential_ip", backend=backend, window=300, per_key=5, per_actor=10
    )
    app.state.contact_link_limiter = SharedRateLimiter(
        namespace="contact_link", backend=backend, window=300, per_key=5, per_actor=10
    )
    # Per-account (cross-IP) bounds on live-credential guessing by a session holder.
    app.state.credential_account_limiter = SharedRateLimiter(
        namespace="credential_account", backend=backend, window=300, per_key=5, per_actor=10
    )
    app.state.invitation_check_limiter = SharedRateLimiter(
        namespace="invitation_check", backend=backend, window=300, per_key=10, per_actor=30
    )
    app.state.login_failure_limiter = SharedRateLimiter(
        namespace="login_failure", backend=backend, window=300, per_key=5, per_actor=20
    )
    app.state.login_target_limiter = SharedRateLimiter(
        namespace="login_target", backend=backend, window=300, per_key=30, per_actor=30
    )
    # SEC-BOT-001: repeated failed bot checks from one client stop before any provider call.
    app.state.turnstile_failure_limiter = SharedRateLimiter(
        namespace="turnstile_failure", backend=backend, window=300, per_key=10, per_actor=20
    )


@contextmanager
def _background_authority_session(app) -> Iterator[Session]:
    """Open an authority session for work that runs after the response (honors overrides)."""
    provider = app.dependency_overrides.get(get_authority_session, get_authority_session)
    generator = provider()
    session = next(generator)
    try:
        yield session
    finally:
        generator.close()


def _run_login_otp_delivery(app, pending, sms_adapter, email_adapter) -> None:
    try:
        with _background_authority_session(app) as session:
            authn_accounts.dispatch_login_otp_delivery(
                session, pending=pending, sms_adapter=sms_adapter, email_adapter=email_adapter
            )
    except Exception:  # noqa: BLE001 - nothing can be reported to the caller any more
        logger.exception("login OTP delivery job failed")


def _run_recovery_delivery(app, pending, email_adapter, sms_adapter) -> None:
    try:
        with _background_authority_session(app) as session:
            authn_accounts.dispatch_password_recovery_delivery(
                session, pending=pending, email_adapter=email_adapter, sms_adapter=sms_adapter
            )
    except Exception:  # noqa: BLE001
        logger.exception("password recovery delivery job failed")


def _run_security_notices(app, notices, email_adapter, sms_adapter) -> None:
    try:
        with _background_authority_session(app) as session:
            dispatch_security_notices(
                session, notices=notices, email_adapter=email_adapter, sms_adapter=sms_adapter
            )
    except Exception:  # noqa: BLE001 - the change already committed
        logger.exception("security notice delivery job failed")


def _queue_security_notices(
    request: Request, background_tasks: BackgroundTasks, notices: list[SecurityNotice]
) -> None:
    if notices:
        background_tasks.add_task(
            _run_security_notices,
            request.app,
            notices,
            getattr(request.app.state, "email_delivery_adapter", None),
            getattr(request.app.state, "sms_delivery_adapter", None),
        )


def _client_ip(request: Request) -> str:
    return resolve_client_ip(request, getattr(request.app.state, "trusted_proxy_config", None))


def _rate_limited(message: str, window: float) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        headers={"Retry-After": str(int(window)), "Cache-Control": "no-store"},
        detail={"code": "RATE_LIMITED", "message": message},
    )


def _guard_credential_attempts(
    request: Request, auth_session: AuthSession, operation: str, message: str
) -> str:
    """Reject early when either the (IP, account) or the account-wide failure bound is spent.

    The account-wide bucket is keyed on the user alone, so rotating source IPs does not
    reset a live-credential guessing budget (password or OTP reauthentication, password change).
    """
    client_key = _client_ip(request)
    ip_limiter = getattr(request.app.state, "credential_ip_limiter", CREDENTIAL_IP_LIMITER)
    account_limiter = getattr(request.app.state, "credential_account_limiter", CREDENTIAL_ACCOUNT_LIMITER)
    if ip_limiter.is_limited(
        client_key, f"{operation}:{auth_session.user_id}"
    ) or account_limiter.is_limited(f"user:{auth_session.user_id}", operation):
        raise _rate_limited(message, ip_limiter.window)
    return client_key


def _record_credential_failure(
    request: Request, auth_session: AuthSession, operation: str, client_key: str
) -> None:
    ip_limiter = getattr(request.app.state, "credential_ip_limiter", CREDENTIAL_IP_LIMITER)
    account_limiter = getattr(request.app.state, "credential_account_limiter", CREDENTIAL_ACCOUNT_LIMITER)
    ip_limiter.admit(client_key, f"{operation}:{auth_session.user_id}")
    account_limiter.admit(f"user:{auth_session.user_id}", operation)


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


def _session_out(
    auth_session: AuthSession,
    *,
    session: Session | None = None,
    redirect_to: str | None = None,
) -> AuthSessionOut:
    policy = SessionPolicy()
    idle_exp = (
        auth_session.last_activity_at + policy.idle_timeout
        if policy.idle_timeout is not None
        else None
    )
    now = (
        session.scalar(select(UTC_NOW))
        if session is not None
        else datetime.now(timezone.utc).replace(tzinfo=None)
    )
    counts = (
        session is None
        or auth_session.last_reauthenticated_at is not None
        or sign_in_is_proof(session, auth_session)
    )
    return AuthSessionOut(
        id=auth_session.id,
        status=auth_session.status,
        issued_at=auth_session.issued_at,
        last_activity_at=auth_session.last_activity_at,
        expires_at=auth_session.expires_at,
        idle_expires_at=idle_exp,
        auth_method=authn_accounts.session_auth_method(auth_session),
        reauthenticated_at=authn_accounts.reauth_evidence_at(auth_session),
        reauth_expires_at=authn_accounts.reauth_expires_at(auth_session) if counts else None,
        reauth_fresh=counts and authn_accounts._has_fresh_reauth(auth_session, now),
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
    school_erp_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    provider=Depends(_require_idp),
    authority_session: Session = Depends(get_authority_session),
) -> AuthSessionOut:
    """Verify external provider credential and issue an HttpOnly same-origin session cookie."""
    safe_next = _safe_next_path(payload.next)
    identity = provider.verify_credential(payload.credential)
    if school_erp_session:
        try:
            authn_service.revoke_session(
                authority_session, token=school_erp_session, reason="REAUTHENTICATED"
            )
        except (NotFound, Conflict, InvalidInput):
            pass
    policy = SessionPolicy()
    auth_session, plaintext = authn_service.issue_session_for_verified_identity(
        authority_session,
        identity,
        policy=policy,
    )
    max_age = int(policy.absolute_timeout.total_seconds())
    set_session_cookie(response, plaintext, max_age)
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


_PASSWORD_LOGIN_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Invalid credentials"},
    403: {"model": ErrorResponse, "description": "Invalid or missing CSRF token"},
    422: {"model": ErrorResponse},
    429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
    503: {"model": ErrorResponse, "description": "Bot check or rate limiter unavailable"},
}


def _password_login(
    request: Request,
    response: Response,
    *,
    identifier_type: str,
    identifier: str,
    password: str,
    next_path: str | None,
    login_csrf_cookie: str | None,
    school_erp_session: str | None,
    x_csrf_token: str | None,
    authority_session: Session,
    action_code: str,
    failure_message: str = "Invalid sign-in details or password.",
) -> AuthSessionOut:
    """One password sign-in path for username, verified email and verified mobile.

    Shared by ``/auth/login/password`` and the legacy ``/auth/login/username`` so CSRF,
    rate limits, refusal auditing, session fixation defence and cookie handling cannot
    drift between identifiers.
    """
    if not verify_login_csrf_token(x_csrf_token, login_csrf_cookie):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            headers={"Cache-Control": "no-store"},
            detail={"code": "CSRF_INVALID", "message": "Invalid or missing CSRF token."},
        )

    safe_next = _safe_next_path(next_path)
    client_key = _client_ip(request)
    try:
        normalized = authn_accounts.normalize_password_identifier(identifier_type, identifier)
        target_key = authn_accounts.password_login_limiter_keys(identifier_type, normalized)
    except InvalidInput:
        normalized = None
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

    # SEC-BOT-001: the bot check runs after CSRF and the failure-limit check, before any
    # credential work; it never replaces either.
    enforce_turnstile(request, TurnstileAction.LOGIN)

    try:
        identity = authn_accounts.authenticate_password(
            authority_session,
            identifier_type=identifier_type,
            identifier=identifier,
            password=password,
        )
    except AccessDenied:
        failure_limiter.admit(client_key, target_key)
        # Charge the failure to every sign-in identifier of the same account, so that
        # alternating username / email / mobile does not multiply the guessing budget.
        account_keys: tuple[str, ...] = (target_key,)
        if normalized is not None:
            account_keys = authn_accounts.password_login_account_keys(
                authority_session, identifier_type=identifier_type, normalized=normalized
            )
        for key in account_keys:
            target_limiter.admit(key, "login_failure")
        record_refusal(authority_session, None, action_code, "INVALID_CREDENTIALS")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"Cache-Control": "no-store"},
            detail={"code": "INVALID_CREDENTIALS", "message": failure_message},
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
    record_auth_security_event(
        authority_session,
        action_code=action_code,
        outcome=SUCCESS,
        reason_code="PASSWORD_VERIFIED",
        actor_type="USER",
        actor_id=identity.user_id,
    )
    max_age = int(policy.absolute_timeout.total_seconds())
    set_session_cookie(response, plaintext, max_age)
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


@auth_router.post(
    "/login/password",
    response_model=AuthSessionOut,
    responses=_PASSWORD_LOGIN_RESPONSES,
)
def login_with_password(
    request: Request,
    response: Response,
    payload: PasswordLoginIn,
    login_csrf_cookie: str | None = Cookie(default=None, alias=LOGIN_CSRF_COOKIE_NAME),
    school_erp_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    x_csrf_token: str | None = Header(default=None, alias=CSRF_HEADER_NAME),
    authority_session: Session = Depends(get_authority_session),
) -> AuthSessionOut:
    """Authenticate by username, verified email or verified mobile + Argon2id password."""
    return _password_login(
        request,
        response,
        identifier_type=payload.identifier_type,
        identifier=payload.identifier,
        password=payload.password,
        next_path=payload.next,
        login_csrf_cookie=login_csrf_cookie,
        school_erp_session=school_erp_session,
        x_csrf_token=x_csrf_token,
        authority_session=authority_session,
        action_code=f"auth.login.password.{payload.identifier_type}",
    )


@auth_router.post(
    "/login/username",
    response_model=AuthSessionOut,
    responses=_PASSWORD_LOGIN_RESPONSES,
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
    """Authenticate a user by username + Argon2id password (retained for compatibility)."""
    return _password_login(
        request,
        response,
        identifier_type="username",
        identifier=payload.username,
        password=payload.password,
        next_path=payload.next,
        login_csrf_cookie=login_csrf_cookie,
        school_erp_session=school_erp_session,
        x_csrf_token=x_csrf_token,
        authority_session=authority_session,
        action_code="auth.login.username",
        failure_message="Invalid username or password.",
    )


@auth_router.get(
    "/session",
    response_model=AuthSessionOut,
    responses={401: {"model": ErrorResponse}},
)
def get_current_session(
    response: Response,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AuthSessionOut:
    """Return the active authentication session status and expiration metadata."""
    response.headers["Cache-Control"] = "no-store"
    return _session_out(auth_session, session=session)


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
    activation_pending = op is not None and operator_identity_pending(session, user.id)

    if op is not None and not activation_pending:
        platform_roles = sorted(
            session.scalars(
                select(PlatformRoleAssignment.role_code).where(
                    PlatformRoleAssignment.operator_id == op.id,
                    PlatformRoleAssignment.status == ACTIVE,
                )
            )
        )
    elif op is None:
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
                    organization_type=org.organization_type,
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
            mobile_number=user.mobile_number,
            mobile_verified=user.mobile_verified_at is not None,
            account_status=user.account_status,
        ),
        session=_session_out(auth_session, session=session),
        is_platform_operator=op is not None,
        platform_roles=platform_roles,
        platform_activation_pending=activation_pending,
        memberships=memberships_out,
    )


@auth_router.get(
    "/workspaces",
    response_model=WorkspaceListOut,
    responses={401: {"model": ErrorResponse}},
)
def get_workspaces(
    response: Response,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> WorkspaceListOut:
    """Discover authorized Trust and School workspaces for the signed-in account."""
    from app.authz.workspaces import list_user_workspaces

    response.headers["Cache-Control"] = "no-store"
    data = list_user_workspaces(session, auth_session.user_id)
    return WorkspaceListOut(**data)


@auth_router.post(
    "/workspaces/select",
    response_model=WorkspaceSelectOut,
    dependencies=[Depends(require_csrf)],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
def select_workspace(
    response: Response,
    payload: WorkspaceSelectIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> WorkspaceSelectOut:
    """Issue a server-validated, session-bound workspace context token."""
    from app.authz.workspaces import select_workspace_context

    response.headers["Cache-Control"] = "no-store"
    record, raw_token, perms = select_workspace_context(
        authority_session,
        auth_session=auth_session,
        organization_id=payload.organization_id,
        scope_type=ScopeType(payload.scope_type),
        school_id=payload.school_id,
    )
    return WorkspaceSelectOut(
        context_token=raw_token,
        organization_id=record.organization_id,
        scope_type=record.scope_type,  # type: ignore[arg-type]
        school_id=record.school_id,
        expires_at=record.expires_at,
        permissions=perms,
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
    clear_session_cookie(response)
    response.headers["Cache-Control"] = "no-store"
    return LogoutOut(status="signed_out")


def _require_pre_auth_csrf(
    login_csrf_cookie: str | None = Cookie(default=None, alias=LOGIN_CSRF_COOKIE_NAME),
    x_csrf_token: str | None = Header(default=None, alias=CSRF_HEADER_NAME),
) -> None:
    if not verify_login_csrf_token(x_csrf_token, login_csrf_cookie):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            headers={"Cache-Control": "no-store"},
            detail={"code": "CSRF_INVALID", "message": "Invalid or missing CSRF token."},
        )


def _validate_username_availability_request(
    request: Request,
    payload: UsernameAvailabilityIn,
) -> str:
    client_key = _client_ip(request)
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


def _username_availability_session(
    request: Request,
    normalized_username: str = Depends(_validate_username_availability_request),
) -> Iterator[tuple[str, Session]]:
    """Open the database session only once the request has passed validation.

    FastAPI still resolves sibling dependencies when one of them fails validation, so a
    separate ``Depends(get_session)`` would open a session for a request that is then
    rejected with 422 (or 429). Here the session belongs to a dependency that runs only
    after the rate limit and the username have been accepted. ``get_session`` is used
    unchanged, including any ``dependency_overrides`` entry, so commit/rollback and
    cleanup behave exactly as for an ordinary ``Depends(get_session)``.
    """
    provider = request.app.dependency_overrides.get(get_session, get_session)
    with contextmanager(provider)() as session:
        yield normalized_username, session


@auth_router.post(
    "/username-availability",
    response_model=UsernameAvailabilityOut,
    responses={
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
    },
)
def check_username_availability_endpoint(
    response: Response,
    validated: tuple[str, Session] = Depends(_username_availability_session),
) -> UsernameAvailabilityOut:
    """Check whether a user-chosen username is currently available.

    Public, read-only and side-effect free: it needs no CSRF token and ignores any
    session cookie (a stale or valid cookie neither blocks nor authorizes the call).
    Risk is bounded by the per-IP shared rate limit; it intentionally reveals only
    whether a normalized username is free, which registration needs anyway.
    """
    normalized_username, session = validated
    response.headers["Cache-Control"] = "no-store"
    result = authn_accounts.check_username_availability(session, normalized_username)
    return UsernameAvailabilityOut(**result)


def _validate_username_register_request(
    request: Request,
    payload: UsernameRegisterIn,
) -> UsernameRegisterIn:
    client_key = _client_ip(request)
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
    dependencies=[Depends(_require_pre_auth_csrf), Depends(require_turnstile(TurnstileAction.REGISTER))],
    responses={
        403: {"model": ErrorResponse, "description": "Invalid or missing pre-auth CSRF token"},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
    },
)
def register_username_endpoint(
    response: Response,
    payload: UsernameRegisterIn = Depends(_validate_username_register_request),
    authority_session: Session = Depends(get_authority_session),
) -> UsernameRegisterOut:
    """Register a new account with a user-chosen username and Argon2id password.

    A state-changing public endpoint: it requires the same pre-authentication CSRF
    pair as every other registration/login route (``GET /auth/login/csrf`` cookie plus
    ``X-CSRF-Token`` header). Session cookies are ignored entirely, so a stale or valid
    session neither blocks registration nor is used as authority for it.
    """
    response.headers["Cache-Control"] = "no-store"
    account = authn_accounts.register_username_password_account(
        authority_session,
        first_name=payload.first_name,
        last_name=payload.last_name,
        username=payload.username,
        password=payload.password,
        legal_acceptances=payload.legal_acceptances,
    )
    return UsernameRegisterOut(
        user_id=account.id,
        username=account.username,
        first_name=account.first_name,
        last_name=account.last_name,
        account_status=account.account_status,
    )


def _validate_mobile_register_request(
    request: Request,
    payload: MobileRegisterIn,
    login_csrf_cookie: str | None = Cookie(default=None, alias=LOGIN_CSRF_COOKIE_NAME),
    x_csrf_token: str | None = Header(default=None, alias=CSRF_HEADER_NAME),
) -> MobileRegisterIn:
    if not verify_login_csrf_token(x_csrf_token, login_csrf_cookie):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            headers={"Cache-Control": "no-store"},
            detail={"code": "CSRF_INVALID", "message": "Invalid or missing CSRF token."},
        )
    client_key = _client_ip(request)
    limiter = getattr(request.app.state, "mobile_register_limiter", MOBILE_REGISTER_LIMITER)
    if limiter.admit(client_key, "mobile_register") is None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(int(limiter.window)), "Cache-Control": "no-store"},
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many registration attempts. Please try again later.",
            },
        )
    if not payload.first_name.strip() or not payload.last_name.strip():
        raise InvalidInput("first_name and last_name are required.")
    from app.authn.phones import normalize_mobile_number

    normalize_mobile_number(payload.mobile_number)
    return payload


@auth_router.post(
    "/register/mobile",
    response_model=MobileRegisterOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        403: {"model": ErrorResponse, "description": "Invalid or missing CSRF token"},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
    },
)
def register_mobile_endpoint(
    response: Response,
    payload: MobileRegisterIn = Depends(_validate_mobile_register_request),
    authority_session: Session = Depends(get_authority_session),
) -> MobileRegisterOut:
    """Begin mobile registration in PENDING_OTP state (OTP delivery deferred to AUTH-007)."""
    result = authn_accounts.begin_mobile_registration(
        authority_session,
        first_name=payload.first_name,
        last_name=payload.last_name,
        mobile_number=payload.mobile_number,
        legal_acceptances=payload.legal_acceptances,
    )
    response.headers["Cache-Control"] = "no-store"
    return MobileRegisterOut(**result)


def _sms_adapter(request: Request) -> SmsDeliveryAdapter | None:
    """The SMS adapter for codes and recovery links, or none where SMS proof is disabled."""
    if not mobile_otp_enabled():
        return None
    return getattr(request.app.state, "sms_delivery_adapter", None)


def _require_sms_adapter(request: Request) -> SmsDeliveryAdapter:
    adapter = _sms_adapter(request)
    if not isinstance(adapter, SmsDeliveryAdapter):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            headers={"Cache-Control": "no-store"},
            detail={
                "code": "SMS_PROVIDER_NOT_CONFIGURED",
                "message": "SMS delivery provider is not configured.",
            },
        )
    return adapter


@auth_router.post(
    "/register/mobile/otp",
    response_model=OtpChallengeOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(_require_pre_auth_csrf), Depends(require_turnstile(TurnstileAction.REGISTER))],
    responses={
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def request_mobile_registration_otp(
    background_tasks: BackgroundTasks,
    request: Request,
    response: Response,
    payload: MobileRegisterOtpIn,
    authority_session: Session = Depends(get_authority_session),
) -> OtpChallengeOut:
    """Issue or resend a registration OTP for a pending mobile registration intent."""
    adapter = _require_sms_adapter(request)
    client_key = _client_ip(request)
    limiter = getattr(request.app.state, "mobile_otp_issue_limiter", MOBILE_OTP_ISSUE_LIMITER)
    if limiter.admit(client_key, "mobile_register_otp") is None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(int(limiter.window)), "Cache-Control": "no-store"},
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many OTP requests. Please try again later.",
            },
        )
    try:
        result, pending = authn_accounts.issue_mobile_registration_otp(
            authority_session,
            intent_token=payload.intent_token,
            sms_adapter=adapter,
        )
    except OtpCooldownError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(exc.retry_after_seconds), "Cache-Control": "no-store"},
            detail={"code": "OTP_COOLDOWN", "message": str(exc)},
        ) from None
    except SmsDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            headers={"Cache-Control": "no-store"},
            detail={"code": "SMS_DELIVERY_FAILED", "message": str(exc)},
        ) from None
    except AccessDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"Cache-Control": "no-store"},
            detail={"code": "INVALID_REGISTRATION_INTENT", "message": str(exc)},
        ) from None

    if pending is not None:
        background_tasks.add_task(_run_login_otp_delivery, request.app, pending, adapter, None)
    response.headers["Cache-Control"] = "no-store"
    return OtpChallengeOut(**result)


@auth_router.post(
    "/register/mobile/verify",
    response_model=MobileRegisterCompleteOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_pre_auth_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def verify_mobile_registration_otp(
    request: Request,
    response: Response,
    payload: MobileRegisterVerifyIn,
    authority_session: Session = Depends(get_authority_session),
) -> MobileRegisterCompleteOut:
    """Verify a registration OTP and create the verified UserAccount without issuing a session."""
    client_key = _client_ip(request)
    limiter = getattr(request.app.state, "mobile_otp_verify_limiter", MOBILE_OTP_VERIFY_LIMITER)
    if limiter.is_limited(client_key, "mobile_register_verify"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(int(limiter.window)), "Cache-Control": "no-store"},
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many verification attempts. Please try again later.",
            },
        )
    try:
        account = authn_accounts.complete_mobile_registration(
            authority_session,
            intent_token=payload.intent_token,
            otp_code=payload.otp_code,
        )
    except AccessDenied:
        limiter.admit(client_key, "mobile_register_verify")
        record_refusal(authority_session, None, "auth.register.mobile.verify", "INVALID_OTP")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"Cache-Control": "no-store"},
            detail={"code": "INVALID_OTP", "message": "Invalid or expired verification code."},
        ) from None

    response.headers["Cache-Control"] = "no-store"
    return MobileRegisterCompleteOut(
        user_id=account.id,
        first_name=account.first_name or "",
        last_name=account.last_name or "",
        masked_mobile=mask_mobile_number(account.mobile_number or ""),
        mobile_verified=account.mobile_verified_at is not None,
        account_status=account.account_status,
    )


@auth_router.post(
    "/login/mobile/otp",
    response_model=MobileLoginOtpRequestOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(_require_pre_auth_csrf), Depends(require_turnstile(TurnstileAction.LOGIN))],
    responses={
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def request_mobile_login_otp(
    request: Request,
    response: Response,
    payload: MobileLoginOtpIn,
    background_tasks: BackgroundTasks,
    authority_session: Session = Depends(get_authority_session),
) -> MobileLoginOtpRequestOut:
    """Request a login OTP. The response is identical for every number (no existence oracle).

    A code is dispatched after the response, only for an eligible account outside the
    resend cooldown. ``OTP_REQUESTED`` does not assert delivery.
    """
    adapter = _require_sms_adapter(request)
    normalized_mobile = normalize_mobile_number(payload.mobile_number)
    client_key = _client_ip(request)
    limiter = getattr(request.app.state, "mobile_otp_issue_limiter", MOBILE_OTP_ISSUE_LIMITER)
    if limiter.admit(client_key, normalized_mobile) is None:
        raise _rate_limited("Too many OTP requests. Please try again later.", limiter.window)
    result, pending = authn_accounts.issue_mobile_login_otp(
        authority_session, mobile_number=normalized_mobile
    )
    if pending is not None:
        background_tasks.add_task(_run_login_otp_delivery, request.app, pending, adapter, None)
    response.headers["Cache-Control"] = "no-store"
    return MobileLoginOtpRequestOut(**result)


@auth_router.post(
    "/login/mobile/verify",
    response_model=AuthSessionOut,
    dependencies=[Depends(_require_pre_auth_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def verify_mobile_login_otp(
    request: Request,
    response: Response,
    payload: MobileLoginVerifyIn,
    school_erp_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    authority_session: Session = Depends(get_authority_session),
) -> AuthSessionOut:
    """Verify a login OTP and establish an HttpOnly same-origin session."""
    safe_next = _safe_next_path(payload.next)
    client_key = _client_ip(request)
    try:
        target_key = normalize_mobile_number(payload.mobile_number)
    except InvalidInput:
        target_key = "__invalid__"

    failure_limiter = getattr(request.app.state, "login_failure_limiter", LOGIN_FAILURE_LIMITER)
    target_limiter = getattr(request.app.state, "login_target_limiter", LOGIN_TARGET_LIMITER)
    if failure_limiter.is_limited(client_key, target_key) or target_limiter.is_limited(
        target_key, "mobile_login_failure"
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
        identity = authn_accounts.authenticate_mobile_otp(
            authority_session,
            mobile_number=payload.mobile_number,
            otp_code=payload.otp_code,
        )
    except AccessDenied:
        failure_limiter.admit(client_key, target_key)
        target_limiter.admit(target_key, "mobile_login_failure")
        record_refusal(authority_session, None, "auth.login.mobile", "INVALID_CREDENTIALS")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"Cache-Control": "no-store"},
            detail={
                "code": "INVALID_CREDENTIALS",
                "message": "Invalid mobile number or verification code.",
            },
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
    auth_session, plaintext = authn_service.issue_session_for_mobile_identity(
        authority_session,
        identity,
        policy=policy,
    )
    record_auth_security_event(
        authority_session,
        action_code="auth.login.mobile",
        outcome=SUCCESS,
        reason_code="MOBILE_OTP_VERIFIED",
        actor_type="USER",
        actor_id=identity.user_id,
    )
    max_age = int(policy.absolute_timeout.total_seconds())
    set_session_cookie(response, plaintext, max_age)
    response.delete_cookie(
        key=LOGIN_CSRF_COOKIE_NAME,
        path="/",
        domain=None,
        secure=cookie_secure_enabled(),
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return _session_out(auth_session, session=authority_session, redirect_to=safe_next)


def _validate_email_register_request(
    request: Request,
    payload: EmailRegisterIn,
) -> EmailRegisterIn:
    client_key = _client_ip(request)
    limiter = getattr(request.app.state, "email_register_limiter", EMAIL_REGISTER_LIMITER)
    if limiter.admit(client_key, "email_register") is None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(int(limiter.window)), "Cache-Control": "no-store"},
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many registration attempts. Please try again later.",
            },
        )
    if not payload.first_name.strip() or not payload.last_name.strip():
        raise InvalidInput("first_name and last_name are required.")
    normalize_email_address(payload.email)
    return payload


@auth_router.post(
    "/register/email",
    response_model=EmailRegisterOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(_require_pre_auth_csrf)],
    responses={
        403: {"model": ErrorResponse, "description": "Invalid or missing CSRF token"},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
    },
)
def register_email_endpoint(
    response: Response,
    payload: EmailRegisterIn = Depends(_validate_email_register_request),
    authority_session: Session = Depends(get_authority_session),
) -> EmailRegisterOut:
    """Begin email registration in PENDING_OTP state (OTP delivery deferred to AUTH-009)."""
    result = authn_accounts.begin_email_registration(
        authority_session,
        first_name=payload.first_name,
        last_name=payload.last_name,
        email=payload.email,
        legal_acceptances=payload.legal_acceptances,
    )
    response.headers["Cache-Control"] = "no-store"
    return EmailRegisterOut(**result)


def _require_email_adapter(request: Request) -> EmailDeliveryAdapter:
    adapter = getattr(request.app.state, "email_delivery_adapter", None)
    if not isinstance(adapter, EmailDeliveryAdapter):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            headers={"Cache-Control": "no-store"},
            detail={
                "code": "EMAIL_PROVIDER_NOT_CONFIGURED",
                "message": "Email delivery provider is not configured.",
            },
        )
    return adapter


@auth_router.post(
    "/register/email/otp",
    response_model=EmailOtpChallengeOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(_require_pre_auth_csrf), Depends(require_turnstile(TurnstileAction.REGISTER))],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def request_email_registration_otp(
    background_tasks: BackgroundTasks,
    request: Request,
    response: Response,
    payload: EmailRegisterOtpIn,
    authority_session: Session = Depends(get_authority_session),
) -> EmailOtpChallengeOut:
    """Issue or resend a registration OTP for a pending email registration intent."""
    adapter = _require_email_adapter(request)
    client_key = _client_ip(request)
    limiter = getattr(request.app.state, "email_otp_issue_limiter", EMAIL_OTP_ISSUE_LIMITER)
    if limiter.admit(client_key, "email_register_otp") is None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(int(limiter.window)), "Cache-Control": "no-store"},
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many OTP requests. Please try again later.",
            },
        )
    try:
        result, pending = authn_accounts.issue_email_registration_otp(
            authority_session,
            intent_token=payload.intent_token,
            email_adapter=adapter,
        )
    except OtpCooldownError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(exc.retry_after_seconds), "Cache-Control": "no-store"},
            detail={"code": "OTP_COOLDOWN", "message": str(exc)},
        ) from None
    except EmailDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            headers={"Cache-Control": "no-store"},
            detail={"code": "EMAIL_DELIVERY_FAILED", "message": str(exc)},
        ) from None
    except AccessDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"Cache-Control": "no-store"},
            detail={"code": "INVALID_REGISTRATION_INTENT", "message": str(exc)},
        ) from None

    if pending is not None:
        background_tasks.add_task(_run_login_otp_delivery, request.app, pending, None, adapter)
    response.headers["Cache-Control"] = "no-store"
    return EmailOtpChallengeOut(**result)


@auth_router.post(
    "/register/email/verify",
    response_model=EmailRegisterCompleteOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_pre_auth_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def verify_email_registration_otp(
    request: Request,
    response: Response,
    payload: EmailRegisterVerifyIn,
    authority_session: Session = Depends(get_authority_session),
) -> EmailRegisterCompleteOut:
    """Verify an email registration OTP and create the verified UserAccount without a session."""
    client_key = _client_ip(request)
    limiter = getattr(request.app.state, "email_otp_verify_limiter", EMAIL_OTP_VERIFY_LIMITER)
    if limiter.is_limited(client_key, "email_register_verify"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(int(limiter.window)), "Cache-Control": "no-store"},
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many verification attempts. Please try again later.",
            },
        )
    try:
        account = authn_accounts.complete_email_registration(
            authority_session,
            intent_token=payload.intent_token,
            otp_code=payload.otp_code,
        )
    except AccessDenied:
        limiter.admit(client_key, "email_register_verify")
        record_refusal(authority_session, None, "auth.register.email.verify", "INVALID_OTP")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"Cache-Control": "no-store"},
            detail={"code": "INVALID_OTP", "message": "Invalid or expired verification code."},
        ) from None

    response.headers["Cache-Control"] = "no-store"
    return EmailRegisterCompleteOut(
        user_id=account.id,
        first_name=account.first_name or "",
        last_name=account.last_name or "",
        masked_email=mask_email_address(account.login_email or ""),
        email_verified=account.email_verified_at is not None,
        account_status=account.account_status,
    )


@auth_router.post(
    "/login/email/otp",
    response_model=EmailLoginOtpRequestOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(_require_pre_auth_csrf), Depends(require_turnstile(TurnstileAction.LOGIN))],
    responses={
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def request_email_login_otp(
    request: Request,
    response: Response,
    payload: EmailLoginOtpIn,
    background_tasks: BackgroundTasks,
    authority_session: Session = Depends(get_authority_session),
) -> EmailLoginOtpRequestOut:
    """Request an email login OTP with the same privacy-neutral behavior as mobile."""
    adapter = _require_email_adapter(request)
    normalized_email = normalize_email_address(payload.email)
    client_key = _client_ip(request)
    limiter = getattr(request.app.state, "email_otp_issue_limiter", EMAIL_OTP_ISSUE_LIMITER)
    if limiter.admit(client_key, normalized_email) is None:
        raise _rate_limited("Too many OTP requests. Please try again later.", limiter.window)
    result, pending = authn_accounts.issue_email_login_otp(
        authority_session, email=normalized_email
    )
    if pending is not None:
        background_tasks.add_task(_run_login_otp_delivery, request.app, pending, None, adapter)
    response.headers["Cache-Control"] = "no-store"
    return EmailLoginOtpRequestOut(**result)


@auth_router.post(
    "/login/email/verify",
    response_model=AuthSessionOut,
    dependencies=[Depends(_require_pre_auth_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def verify_email_login_otp(
    request: Request,
    response: Response,
    payload: EmailLoginVerifyIn,
    school_erp_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    authority_session: Session = Depends(get_authority_session),
) -> AuthSessionOut:
    """Verify an email login OTP and establish an HttpOnly same-origin session."""
    safe_next = _safe_next_path(payload.next)
    client_key = _client_ip(request)
    try:
        target_key = normalize_email_address(payload.email)
    except InvalidInput:
        target_key = "__invalid__"

    failure_limiter = getattr(request.app.state, "login_failure_limiter", LOGIN_FAILURE_LIMITER)
    target_limiter = getattr(request.app.state, "login_target_limiter", LOGIN_TARGET_LIMITER)
    if failure_limiter.is_limited(client_key, target_key) or target_limiter.is_limited(
        target_key, "email_login_failure"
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
        identity = authn_accounts.authenticate_email_otp(
            authority_session,
            email=payload.email,
            otp_code=payload.otp_code,
        )
    except AccessDenied:
        failure_limiter.admit(client_key, target_key)
        target_limiter.admit(target_key, "email_login_failure")
        record_refusal(authority_session, None, "auth.login.email", "INVALID_CREDENTIALS")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"Cache-Control": "no-store"},
            detail={
                "code": "INVALID_CREDENTIALS",
                "message": "Invalid email address or verification code.",
            },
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
    auth_session, plaintext = authn_service.issue_session_for_email_identity(
        authority_session,
        identity,
        policy=policy,
    )
    record_auth_security_event(
        authority_session,
        action_code="auth.login.email",
        outcome=SUCCESS,
        reason_code="EMAIL_OTP_VERIFIED",
        actor_type="USER",
        actor_id=identity.user_id,
    )
    max_age = int(policy.absolute_timeout.total_seconds())
    set_session_cookie(response, plaintext, max_age)
    response.delete_cookie(
        key=LOGIN_CSRF_COOKIE_NAME,
        path="/",
        domain=None,
        secure=cookie_secure_enabled(),
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return _session_out(auth_session, session=authority_session, redirect_to=safe_next)


@auth_router.post(
    "/password/forgot",
    response_model=PasswordForgotOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(_require_pre_auth_csrf), Depends(require_turnstile(TurnstileAction.PASSWORD_RECOVERY))],
    responses={
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def forgot_password_endpoint(
    request: Request,
    response: Response,
    payload: PasswordForgotIn,
    background_tasks: BackgroundTasks,
    authority_session: Session = Depends(get_authority_session),
) -> PasswordForgotOut:
    """Start password recovery. The response is generic and never reflects eligibility.

    The recovery token is delivered after the response; a provider failure is recorded
    internally and never surfaced. A 503 is returned only when no delivery provider is
    configured at all, which is deployment state and independent of the account.
    """
    client_key = _client_ip(request)
    limiter = getattr(request.app.state, "password_forgot_limiter", PASSWORD_FORGOT_LIMITER)
    target_key = payload.identifier.strip().lower()[:64] or "__empty__"
    if limiter.admit(client_key, target_key) is None:
        raise _rate_limited(
            "Too many password recovery requests. Please try again later.", limiter.window
        )

    email_adapter = getattr(request.app.state, "email_delivery_adapter", None)
    sms_adapter = _sms_adapter(request)
    try:
        result, pending = authn_accounts.request_password_recovery(
            authority_session,
            identifier=payload.identifier,
            channel=payload.channel,
            email_adapter=email_adapter,
            sms_adapter=sms_adapter,
            method=payload.method,
        )
    except (EmailDeliveryError, SmsDeliveryError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            headers={"Cache-Control": "no-store"},
            detail={
                "code": "RECOVERY_PROVIDER_NOT_CONFIGURED",
                "message": "Password recovery delivery is not available.",
            },
        ) from None
    if pending is not None:
        background_tasks.add_task(
            _run_recovery_delivery, request.app, pending, email_adapter, sms_adapter
        )
    response.headers["Cache-Control"] = "no-store"
    return PasswordForgotOut(**result)


@auth_router.post(
    "/password/reset",
    response_model=PasswordResetOut,
    dependencies=[Depends(_require_pre_auth_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def reset_password_endpoint(
    request: Request,
    response: Response,
    payload: PasswordResetIn,
    background_tasks: BackgroundTasks,
    authority_session: Session = Depends(get_authority_session),
) -> PasswordResetOut:
    """Complete password reset using a single-use recovery token and AUTH-010 policy."""
    client_key = _client_ip(request)
    limiter = getattr(request.app.state, "password_reset_limiter", PASSWORD_RESET_LIMITER)
    if limiter.is_limited(client_key, "password_reset"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(int(limiter.window)), "Cache-Control": "no-store"},
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many password reset attempts. Please try again later.",
            },
        )
    if payload.new_password != payload.new_password_confirmation:
        raise InvalidInput("Password and password confirmation do not match.")

    notices: list[SecurityNotice] = []
    try:
        authn_accounts.reset_password_with_token(
            authority_session,
            token=payload.token,
            new_password=payload.new_password,
            notices=notices,
        )
    except AccessDenied:
        limiter.admit(client_key, "password_reset")
        record_refusal(authority_session, None, "auth.password.reset", "INVALID_RECOVERY_TOKEN")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"Cache-Control": "no-store"},
            detail={
                "code": "INVALID_RECOVERY_TOKEN",
                "message": "Invalid or expired password recovery token.",
            },
        ) from None

    _queue_security_notices(request, background_tasks, notices)
    response.headers["Cache-Control"] = "no-store"
    return PasswordResetOut(
        message="Password has been reset. Please sign in with your new password."
    )


# --- AUTH-020: Verified Contact Linking ---


@auth_router.get(
    "/contacts",
    response_model=ContactStatusOut,
    responses={401: {"model": ErrorResponse}},
)
def get_contacts_endpoint(
    response: Response,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ContactStatusOut:
    """Return masked verified email and mobile status for the current account."""
    response.headers["Cache-Control"] = "no-store"
    return ContactStatusOut(**authn_accounts.get_contact_link_status(session, auth_session=auth_session))


@auth_router.post(
    "/contacts/email/link",
    response_model=ContactLinkOtpOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def link_email_initiate_endpoint(
    request: Request,
    response: Response,
    payload: ContactLinkEmailIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> ContactLinkOtpOut:
    """Send an OTP to link a verified email address to the authenticated account."""
    adapter = _require_email_adapter(request)
    client_key = _client_ip(request)
    limiter = getattr(request.app.state, "contact_link_limiter", CONTACT_LINK_LIMITER)
    if limiter.admit(client_key, f"link_email:{auth_session.user_id}") is None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(int(limiter.window)), "Cache-Control": "no-store"},
            detail={"code": "RATE_LIMITED", "message": "Too many contact-linking requests."},
        )
    try:
        res = authn_accounts.initiate_contact_link(
            authority_session,
            auth_session=auth_session,
            channel="EMAIL",
            target=payload.email,
            replace=payload.replace,
            email_adapter=adapter,
        )
    except EmailDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            headers={"Cache-Control": "no-store"},
            detail={"code": "EMAIL_DELIVERY_FAILED", "message": str(exc)},
        ) from None
    except AccessDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            headers={"Cache-Control": "no-store"},
            detail={"code": exc.reason, "message": str(exc)},
        ) from None
    response.headers["Cache-Control"] = "no-store"
    return ContactLinkOtpOut(**res)


@auth_router.post(
    "/contacts/email/verify",
    response_model=ContactStatusOut,
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def link_email_verify_endpoint(
    request: Request,
    response: Response,
    payload: ContactLinkEmailVerifyIn,
    background_tasks: BackgroundTasks,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> ContactStatusOut:
    """Verify OTP and activate the linked verified email on the current account."""
    notices: list[SecurityNotice] = []
    try:
        authn_accounts.verify_contact_link(
            authority_session,
            auth_session=auth_session,
            channel="EMAIL",
            target=payload.email,
            otp_code=payload.otp_code,
            replace=payload.replace,
            notices=notices,
        )
    except AccessDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN
            if exc.reason == "REAUTHENTICATION_REQUIRED"
            else status.HTTP_401_UNAUTHORIZED,
            headers={"Cache-Control": "no-store"},
            detail={"code": exc.reason, "message": str(exc)},
        ) from None
    _queue_security_notices(request, background_tasks, notices)
    response.headers["Cache-Control"] = "no-store"
    return ContactStatusOut(
        **authn_accounts.get_contact_link_status(authority_session, auth_session=auth_session)
    )


@auth_router.post(
    "/contacts/mobile/link",
    response_model=ContactLinkOtpOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def link_mobile_initiate_endpoint(
    request: Request,
    response: Response,
    payload: ContactLinkMobileIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> ContactLinkOtpOut:
    """Send an OTP to link a verified mobile number to the authenticated account."""
    adapter = _require_sms_adapter(request)
    client_key = _client_ip(request)
    limiter = getattr(request.app.state, "contact_link_limiter", CONTACT_LINK_LIMITER)
    if limiter.admit(client_key, f"link_mobile:{auth_session.user_id}") is None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(int(limiter.window)), "Cache-Control": "no-store"},
            detail={"code": "RATE_LIMITED", "message": "Too many contact-linking requests."},
        )
    try:
        res = authn_accounts.initiate_contact_link(
            authority_session,
            auth_session=auth_session,
            channel="SMS",
            target=payload.mobile_number,
            replace=payload.replace,
            sms_adapter=adapter,
        )
    except SmsDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            headers={"Cache-Control": "no-store"},
            detail={"code": "SMS_DELIVERY_FAILED", "message": str(exc)},
        ) from None
    except AccessDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            headers={"Cache-Control": "no-store"},
            detail={"code": exc.reason, "message": str(exc)},
        ) from None
    response.headers["Cache-Control"] = "no-store"
    return ContactLinkOtpOut(**res)


@auth_router.post(
    "/contacts/mobile/verify",
    response_model=ContactStatusOut,
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def link_mobile_verify_endpoint(
    request: Request,
    response: Response,
    payload: ContactLinkMobileVerifyIn,
    background_tasks: BackgroundTasks,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> ContactStatusOut:
    """Verify OTP and activate the linked verified mobile number on the current account."""
    notices: list[SecurityNotice] = []
    try:
        authn_accounts.verify_contact_link(
            authority_session,
            auth_session=auth_session,
            channel="SMS",
            target=payload.mobile_number,
            otp_code=payload.otp_code,
            replace=payload.replace,
            notices=notices,
        )
    except AccessDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN
            if exc.reason == "REAUTHENTICATION_REQUIRED"
            else status.HTTP_401_UNAUTHORIZED,
            headers={"Cache-Control": "no-store"},
            detail={"code": exc.reason, "message": str(exc)},
        ) from None
    _queue_security_notices(request, background_tasks, notices)
    response.headers["Cache-Control"] = "no-store"
    return ContactStatusOut(
        **authn_accounts.get_contact_link_status(authority_session, auth_session=auth_session)
    )


def _remove_contact(
    channel: str,
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    auth_session: AuthSession,
    authority_session: Session,
) -> ContactStatusOut:
    limiter = getattr(request.app.state, "contact_link_limiter", CONTACT_LINK_LIMITER)
    if limiter.admit(_client_ip(request), f"remove_contact:{auth_session.user_id}") is None:
        raise _rate_limited("Too many contact requests. Please try again later.", limiter.window)
    notices: list[SecurityNotice] = []
    authn_accounts.remove_verified_contact(
        authority_session, auth_session=auth_session, channel=channel, notices=notices
    )
    _queue_security_notices(request, background_tasks, notices)
    response.headers["Cache-Control"] = "no-store"
    return ContactStatusOut(
        **authn_accounts.get_contact_link_status(authority_session, auth_session=auth_session)
    )


@auth_router.post(
    "/contacts/email/remove",
    response_model=ContactStatusOut,
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def remove_email_endpoint(
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> ContactStatusOut:
    """Remove the verified email address; needs recent reauthentication."""
    return _remove_contact(
        "EMAIL", request, response, background_tasks, auth_session, authority_session
    )


@auth_router.post(
    "/contacts/mobile/remove",
    response_model=ContactStatusOut,
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def remove_mobile_endpoint(
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> ContactStatusOut:
    """Remove the verified mobile number; needs recent reauthentication."""
    return _remove_contact(
        "SMS", request, response, background_tasks, auth_session, authority_session
    )


@invitations_router.post(
    "/check",
    response_model=InvitationCheckOut,
    responses={
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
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
    limiter = getattr(request.app.state, "invitation_check_limiter", INVITATION_CHECK_LIMITER)
    if limiter.admit(_client_ip(request), digest.hex()[:32]) is None:
        raise _rate_limited("Too many invitation checks. Please try again later.", limiter.window)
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
    # A mobile invitation has no token link: it is accepted from the signed-in account.
    if row is None or row[0].invited_email is None:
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


@invitations_router.get("/mine", response_model=MyInvitationListOut)
def list_my_invitations(
    response: Response,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MyInvitationListOut:
    """Invitations addressed to the signed-in account's own verified email."""
    response.headers["Cache-Control"] = "no-store"
    items = authn_service.list_invitations_for_user(session, auth_session.user_id)
    return MyInvitationListOut(items=[MyInvitationOut(**i) for i in items], total=len(items))


@invitations_router.post(
    "/{invitation_id}/accept",
    response_model=InvitationAcceptOut,
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def accept_my_invitation_endpoint(
    request: Request,
    invitation_id: int,
    response: Response,
    payload: InvitationAcceptMineIn | None = None,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> InvitationAcceptOut:
    """Accept an invitation addressed to this account's own verified email or mobile number.

    A mobile invitation also needs the code sent by ``.../mobile-code``.
    """
    response.headers["Cache-Control"] = "no-store"
    code = payload.mobile_code if payload else None
    if code:
        limiter = getattr(request.app.state, "contact_link_limiter", CONTACT_LINK_LIMITER)
        if limiter.admit(_client_ip(request), f"invitation_accept:{auth_session.user_id}") is None:
            raise _rate_limited("Too many attempts. Please try again later.", limiter.window)
    invitation, membership, assignment = authn_service.accept_invitation_by_id(
        authority_session,
        invitation_id=invitation_id,
        accepting_user_id=auth_session.user_id,
        auth_session=auth_session,
        mobile_code=code,
    )
    return InvitationAcceptOut(
        organization_id=invitation.organization_id,
        membership_id=membership.id,
        role_assignment_id=assignment.id,
        scope_type=invitation.scope_type,
        school_id=invitation.school_id,
        redirect_to=f"/trusts/{invitation.organization_id}",
    )


@invitations_router.post(
    "/{invitation_id}/mobile-code",
    response_model=ReauthOtpOut | MyInvitationOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_csrf)],
    responses={
        200: {"model": MyInvitationOut, "description": "A code was given: the invitation"},
        403: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def request_invitation_code_endpoint(
    request: Request,
    invitation_id: int,
    response: Response,
    background_tasks: BackgroundTasks,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
    payload: InvitationAcceptMineIn | None = None,
) -> ReauthOtpOut | MyInvitationOut:
    """Without a body, send the code that proves the invited number.

    With ``mobile_code``, show what the invitation is for before it is accepted.
    """
    response.headers["Cache-Control"] = "no-store"
    if payload is not None and payload.mobile_code:
        limiter = getattr(request.app.state, "contact_link_limiter", CONTACT_LINK_LIMITER)
        if limiter.admit(_client_ip(request), f"invitation_reveal:{auth_session.user_id}") is None:
            raise _rate_limited("Too many attempts. Please try again later.", limiter.window)
        view = authn_service.reveal_mobile_invitation(
            authority_session, invitation_id=invitation_id,
            accepting_user_id=auth_session.user_id, auth_session=auth_session,
            mobile_code=payload.mobile_code,
        )
        response.status_code = status.HTTP_200_OK
        return MyInvitationOut(**view)
    adapter = _require_sms_adapter(request)
    limiter = getattr(request.app.state, "contact_link_limiter", CONTACT_LINK_LIMITER)
    if limiter.admit(_client_ip(request), f"invitation_code:{auth_session.user_id}") is None:
        raise _rate_limited("Too many verification requests. Please try again later.", limiter.window)
    try:
        body, pending = authn_accounts.issue_invitation_code(
            authority_session, auth_session=auth_session, invitation_id=invitation_id
        )
    except AccessDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            headers={"Cache-Control": "no-store"},
            detail={"code": exc.reason, "message": str(exc)},
        ) from None
    background_tasks.add_task(_run_login_otp_delivery, request.app, pending, adapter, None)
    response.headers["Cache-Control"] = "no-store"
    return ReauthOtpOut(**body)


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


@auth_router.post(
    "/reauthenticate/otp",
    response_model=ReauthOtpOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def request_reauth_otp_endpoint(
    request: Request,
    response: Response,
    payload: ReauthOtpIn,
    background_tasks: BackgroundTasks,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> ReauthOtpOut:
    """Send a code to the account's own verified email/mobile so it can reauthenticate.

    For accounts that cannot use a password. The destination is never client-supplied.
    """
    adapter = (
        _require_sms_adapter(request) if payload.channel == "SMS" else _require_email_adapter(request)
    )
    limiter = getattr(request.app.state, "contact_link_limiter", CONTACT_LINK_LIMITER)
    if limiter.admit(_client_ip(request), f"reauth_otp:{auth_session.user_id}") is None:
        raise _rate_limited("Too many verification requests. Please try again later.", limiter.window)
    try:
        body, pending = authn_accounts.issue_reauth_otp(
            authority_session, auth_session=auth_session, channel=payload.channel
        )
    except AccessDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            headers={"Cache-Control": "no-store"},
            detail={"code": exc.reason, "message": str(exc)},
        ) from None
    background_tasks.add_task(
        _run_login_otp_delivery,
        request.app,
        pending,
        adapter if payload.channel == "SMS" else None,
        adapter if payload.channel == "EMAIL" else None,
    )
    response.headers["Cache-Control"] = "no-store"
    return ReauthOtpOut(**body)


@auth_router.post(
    "/reauthenticate",
    response_model=AuthSessionOut,
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def reauthenticate_endpoint(
    request: Request,
    response: Response,
    payload: ReauthenticateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> AuthSessionOut:
    """Verify live password or verified-contact OTP proof to refresh reauthentication."""
    client_key = _guard_credential_attempts(
        request, auth_session, "reauth", "Too many reauthentication attempts."
    )
    try:
        updated = authn_accounts.reauthenticate_session(
            authority_session,
            auth_session=auth_session,
            password=payload.password,
            otp_channel=payload.otp_channel,
            otp_code=payload.otp_code,
        )
    except AccessDenied as exc:
        _record_credential_failure(request, auth_session, "reauth", client_key)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            headers={"Cache-Control": "no-store"},
            detail={"code": exc.reason, "message": str(exc)},
        ) from None
    response.headers["Cache-Control"] = "no-store"
    return _session_out(updated, session=authority_session)


@auth_router.post(
    "/password/change/otp",
    response_model=ReauthOtpOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def request_password_change_otp_endpoint(
    request: Request,
    response: Response,
    payload: ReauthOtpIn,
    background_tasks: BackgroundTasks,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> ReauthOtpOut:
    """Send a code to the account's own verified contact that authorizes one password change."""
    adapter = (
        _require_sms_adapter(request) if payload.channel == "SMS" else _require_email_adapter(request)
    )
    limiter = getattr(request.app.state, "contact_link_limiter", CONTACT_LINK_LIMITER)
    if limiter.admit(_client_ip(request), f"pw_change_otp:{auth_session.user_id}") is None:
        raise _rate_limited("Too many verification requests. Please try again later.", limiter.window)
    try:
        body, pending = authn_accounts.issue_password_change_otp(
            authority_session, auth_session=auth_session, channel=payload.channel
        )
    except AccessDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            headers={"Cache-Control": "no-store"},
            detail={"code": exc.reason, "message": str(exc)},
        ) from None
    background_tasks.add_task(
        _run_login_otp_delivery,
        request.app,
        pending,
        adapter if payload.channel == "SMS" else None,
        adapter if payload.channel == "EMAIL" else None,
    )
    response.headers["Cache-Control"] = "no-store"
    return ReauthOtpOut(**body)


@auth_router.post(
    "/password/change",
    response_model=PasswordChangeOut,
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def change_password_endpoint(
    request: Request,
    response: Response,
    payload: PasswordChangeIn,
    background_tasks: BackgroundTasks,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> PasswordChangeOut:
    """Change the password, proved by the current password or a dedicated verification code."""
    if payload.new_password != payload.new_password_confirmation:
        raise InvalidInput("New password and confirmation do not match.")
    client_key = _guard_credential_attempts(
        request, auth_session, "pw_change", "Too many password change attempts."
    )
    notices: list[SecurityNotice] = []
    try:
        authn_accounts.change_authenticated_password(
            authority_session,
            auth_session=auth_session,
            current_password=payload.current_password,
            new_password=payload.new_password,
            otp_channel=payload.otp_channel,
            otp_code=payload.otp_code,
            notices=notices,
        )
    except AccessDenied as exc:
        _record_credential_failure(request, auth_session, "pw_change", client_key)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            headers={"Cache-Control": "no-store"},
            detail={"code": exc.reason, "message": str(exc)},
        ) from None
    _queue_security_notices(request, background_tasks, notices)
    response.headers["Cache-Control"] = "no-store"
    return PasswordChangeOut(status="password_changed")


@auth_router.get(
    "/sessions",
    response_model=SessionListOut,
    responses={401: {"model": ErrorResponse}},
)
def list_sessions_endpoint(
    response: Response,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SessionListOut:
    """List active sessions belonging strictly to the authenticated account."""
    rows = authn_accounts.list_user_sessions(session, auth_session=auth_session)
    response.headers["Cache-Control"] = "no-store"
    return SessionListOut(
        items=[
            SessionSummaryOut(
                id=s.id,
                status=s.status,
                auth_method=authn_accounts.session_auth_method(s),
                reauthenticated_at=authn_accounts.reauth_evidence_at(s),
                issued_at=s.issued_at,
                last_activity_at=s.last_activity_at,
                expires_at=s.expires_at,
                is_current=(s.id == auth_session.id),
            )
            for s in rows
        ],
        total=len(rows),
    )


@auth_router.post(
    "/sessions/{session_id}/revoke",
    response_model=SessionRevokeOut,
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)
def revoke_session_endpoint(
    session_id: int,
    response: Response,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> SessionRevokeOut:
    """Revoke one active session owned by the authenticated account."""
    revoked, already_revoked = authn_accounts.revoke_user_session(
        authority_session,
        auth_session=auth_session,
        target_session_id=session_id,
    )
    if revoked.id == auth_session.id:
        clear_session_cookie(response)
    response.headers["Cache-Control"] = "no-store"
    return SessionRevokeOut(id=revoked.id, status="REVOKED", already_revoked=already_revoked)


# --- GROUP-C-PLATFORM-OPERATIONS-001: the account holder's own name -------------------


@auth_router.patch(
    "/me/profile",
    response_model=AuthUserOut,
    dependencies=[Depends(require_csrf)],
    responses={400: {"model": ErrorResponse}, 401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def update_own_profile_name(
    response: Response,
    payload: ProfileNameIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> AuthUserOut:
    """Set the signed-in account's own first and last name (nothing else); audited."""
    import uuid as _uuid

    from app.authn import profile as profile_service

    user = profile_service.update_own_name(
        authority_session,
        user_id=auth_session.user_id,
        first_name=payload.first_name,
        last_name=payload.last_name,
        correlation_id=str(_uuid.uuid4()),
    )
    response.headers["Cache-Control"] = "no-store"
    return AuthUserOut(
        id=user.id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        login_email=user.login_email,
        email_verified=user.email_verified_at is not None,
        mobile_number=user.mobile_number,
        mobile_verified=user.mobile_verified_at is not None,
        account_status=user.account_status,
    )
