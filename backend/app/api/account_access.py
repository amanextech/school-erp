"""AUTH-033 / AUTH-034 routes: activation, code recovery and assisted recovery."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api import auth as authn_api
from app.api.dependencies import cookie_secure_enabled
from app.api.schemas import (
    ActivationCompleteIn,
    ActivationStartIn,
    ActivationStatusOut,
    AssistedRecoveryApproveIn,
    AssistedRecoveryCaseListOut,
    AssistedRecoveryCaseOut,
    AssistedRecoveryCaseViewOut,
    AssistedRecoveryCompleteIn,
    AssistedRecoveryCurrentOut,
    AssistedRecoveryRequestIn,
    AssistedRecoveryRequestOut,
    AssistedRecoveryVerifyIn,
    AuthCapabilitiesOut,
    RecoveryCodeVerifyIn,
    RecoveryCodeVerifyOut,
)
from app.authn import accounts, activation, assisted_recovery
from app.authn.account_security import SecurityNotice
from app.authn.contracts import EmailDeliveryAdapter, SmsDeliveryAdapter
from app.authn.models import AuthSession
from app.authn.turnstile import TurnstileAction
from app.errors import AccessDenied

logger = logging.getLogger("school_erp.account_access")
router = APIRouter()

_ACTIVATION_SENT = ActivationStatusOut(
    status="ACTIVATION_REQUESTED",
    message="If an open invitation exists for this contact, activation instructions have been sent.",
)


def _limit(request: Request, name: str, default, key: str) -> None:
    limiter = getattr(request.app.state, name, default)
    if limiter.admit(authn_api._client_ip(request), key[:64] or "__empty__") is None:
        raise authn_api._rate_limited("Too many requests. Please try again later.", limiter.window)


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


# AUTH-034: the device's proof of possession. Scripts cannot read it, it is sent only to the
# assisted-recovery operations, and never on a cross-site request.
RECOVERY_COOKIE_NAME = "school_erp_recovery"
RECOVERY_COOKIE_PATH = "/api/v1/auth/recovery/assisted"


def _hold_recovery(response: Response, case_number: str, expires_at: datetime, secret: str) -> None:
    stamp = int(expires_at.replace(tzinfo=UTC).timestamp())
    response.set_cookie(
        key=RECOVERY_COOKIE_NAME,
        value=f"{case_number}.{stamp}.{secret}",
        max_age=int(assisted_recovery.REQUEST_TTL.total_seconds()),
        path=RECOVERY_COOKIE_PATH,
        secure=cookie_secure_enabled(),
        httponly=True,
        samesite="strict",
    )


def _forget_recovery(response: Response) -> None:
    response.delete_cookie(
        key=RECOVERY_COOKIE_NAME,
        path=RECOVERY_COOKIE_PATH,
        secure=cookie_secure_enabled(),
        httponly=True,
        samesite="strict",
    )


def _held_recovery(request: Request) -> tuple[str, datetime, str] | None:
    """(case number, expiry, secret) from this browser's cookie, if present and unexpired."""
    parts = request.cookies.get(RECOVERY_COOKIE_NAME, "").split(".")
    if len(parts) != 3 or not parts[1].isdigit() or len(parts[1]) > 11 or not parts[2]:
        return None
    expires_at = datetime.fromtimestamp(int(parts[1]), UTC)
    if expires_at <= datetime.now(UTC):
        return None
    return parts[0], expires_at.replace(tzinfo=None), parts[2]


def _refused(exc: AccessDenied, code: int = status.HTTP_401_UNAUTHORIZED) -> HTTPException:
    return HTTPException(
        status_code=code,
        headers={"Cache-Control": "no-store"},
        detail={"code": exc.reason, "message": str(exc)},
    )


def _run_activation_delivery(app, pending, email_adapter, sms_adapter) -> None:
    try:
        with authn_api._background_authority_session(app) as session:
            activation.dispatch_activation(
                session, pending=pending, email_adapter=email_adapter, sms_adapter=sms_adapter
            )
    except Exception:  # noqa: BLE001
        logger.exception("activation delivery job failed")


@router.post(
    "/auth/activation/start",
    response_model=ActivationStatusOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[
        Depends(authn_api._require_pre_auth_csrf),
        Depends(authn_api.require_turnstile(TurnstileAction.REGISTER)),
    ],
)
def start_activation_endpoint(
    request: Request,
    response: Response,
    payload: ActivationStartIn,
    background_tasks: BackgroundTasks,
    session: Session = Depends(authn_api.get_authority_session),
) -> ActivationStatusOut:
    contact = (payload.email or payload.mobile_number or "").strip().lower()
    _limit(request, "password_forgot_limiter", authn_api.PASSWORD_FORGOT_LIMITER,
           "activation:" + contact)
    # Availability is decided from the request alone, never from whether an invitation exists.
    email_adapter = sms_adapter = None
    if payload.email is not None:
        email_adapter = authn_api._require_email_adapter(request)
    else:
        sms_adapter = authn_api._require_sms_adapter(request)
    try:
        pending = activation.start_activation(
            session, email=payload.email, mobile_number=payload.mobile_number
        )
    except AccessDenied as exc:
        raise _refused(exc) from None
    if pending is not None:
        background_tasks.add_task(
            _run_activation_delivery, request.app, pending, email_adapter, sms_adapter
        )
    _no_store(response)
    return _ACTIVATION_SENT


@router.post(
    "/auth/activation/complete",
    response_model=ActivationStatusOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(authn_api._require_pre_auth_csrf)],
)
def complete_activation_endpoint(
    request: Request,
    response: Response,
    payload: ActivationCompleteIn,
    session: Session = Depends(authn_api.get_authority_session),
) -> ActivationStatusOut:
    _limit(request, "password_reset_limiter", authn_api.PASSWORD_RESET_LIMITER, "activation")
    if payload.password != payload.password_confirmation:
        raise HTTPException(
            status_code=422,
            headers={"Cache-Control": "no-store"},
            detail={"code": "PASSWORD_MISMATCH", "message": "Passwords do not match."},
        )
    try:
        activation.complete_activation(
            session,
            first_name=payload.first_name,
            last_name=payload.last_name,
            password=payload.password,
            token=payload.token,
            email=payload.email,
            mobile_number=payload.mobile_number,
            otp_code=payload.otp_code,
            legal_acceptances=payload.legal_acceptances,
        )
    except AccessDenied as exc:
        raise _refused(exc) from None
    _no_store(response)
    return ActivationStatusOut(
        status="ACTIVATED",
        message="Your account is active. Sign in, then accept your invitation.",
    )


@router.post(
    "/auth/password/recovery/verify",
    response_model=RecoveryCodeVerifyOut,
    dependencies=[Depends(authn_api._require_pre_auth_csrf)],
)
def verify_recovery_code_endpoint(
    request: Request,
    response: Response,
    payload: RecoveryCodeVerifyIn,
    session: Session = Depends(authn_api.get_authority_session),
) -> RecoveryCodeVerifyOut:
    _limit(request, "password_reset_limiter", authn_api.PASSWORD_RESET_LIMITER,
           "recovery_code:" + payload.identifier.strip().lower())
    try:
        token = accounts.verify_recovery_code(
            session, identifier=payload.identifier, otp_code=payload.otp_code
        )
    except AccessDenied as exc:
        raise _refused(exc) from None
    _no_store(response)
    return RecoveryCodeVerifyOut(
        reset_token=token, expires_in_seconds=int(accounts.RECOVERY_CODE_TTL.total_seconds())
    )


@router.post(
    "/auth/recovery/assisted/request",
    response_model=AssistedRecoveryRequestOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(authn_api._require_pre_auth_csrf),
        Depends(authn_api.require_turnstile(TurnstileAction.PASSWORD_RECOVERY)),
    ],
)
def request_assisted_recovery_endpoint(
    request: Request,
    response: Response,
    payload: AssistedRecoveryRequestIn,
    session: Session = Depends(authn_api.get_authority_session),
) -> AssistedRecoveryRequestOut:
    _limit(request, "password_forgot_limiter", authn_api.PASSWORD_FORGOT_LIMITER,
           "assisted:" + payload.identifier.strip().lower())
    result = assisted_recovery.request_case(session, identifier=payload.identifier)
    _no_store(response)
    _hold_recovery(response, result["case_number"], result["expires_at"], result["device_secret"])
    return AssistedRecoveryRequestOut(
        case_number=result["case_number"], expires_at=result["expires_at"]
    )


@router.get("/auth/recovery/assisted/current", response_model=AssistedRecoveryCurrentOut)
def current_assisted_recovery_endpoint(
    request: Request, response: Response
) -> AssistedRecoveryCurrentOut:
    # Read from the cookie alone: a database lookup would reveal whether a case was stored,
    # and so whether the identifier that started it belongs to an eligible account.
    _no_store(response)
    held = _held_recovery(request) if assisted_recovery.enabled() else None
    if held is None:
        return AssistedRecoveryCurrentOut()
    return AssistedRecoveryCurrentOut(case_number=held[0], expires_at=held[1])


@router.post(
    "/auth/recovery/assisted/discard",
    response_model=ActivationStatusOut,
    dependencies=[Depends(authn_api._require_pre_auth_csrf)],
)
def discard_assisted_recovery_endpoint(
    request: Request,
    response: Response,
    session: Session = Depends(authn_api.get_authority_session),
) -> ActivationStatusOut:
    _limit(request, "password_reset_limiter", authn_api.PASSWORD_RESET_LIMITER, "assisted_discard")
    held = _held_recovery(request)
    if held is not None:
        assisted_recovery.discard_case(session, case_number=held[0], device_secret=held[2])
    _forget_recovery(response)
    _no_store(response)
    return ActivationStatusOut(status="DISCARDED", message="The request was discarded.")


@router.get("/auth/capabilities", response_model=AuthCapabilitiesOut)
def auth_capabilities_endpoint(request: Request, response: Response) -> AuthCapabilitiesOut:
    """What to offer. Advisory only: every operation still enforces its own restriction."""
    _no_store(response)
    return AuthCapabilitiesOut(
        email_codes=isinstance(
            getattr(request.app.state, "email_delivery_adapter", None), EmailDeliveryAdapter
        ),
        mobile_codes=isinstance(authn_api._sms_adapter(request), SmsDeliveryAdapter),
        sms_recovery=False,  # AUTH-022 policy: never offered
        assisted_recovery=assisted_recovery.enabled(),
    )


@router.post(
    "/auth/recovery/assisted/complete",
    response_model=ActivationStatusOut,
    dependencies=[Depends(authn_api._require_pre_auth_csrf)],
)
def complete_assisted_recovery_endpoint(
    request: Request,
    response: Response,
    payload: AssistedRecoveryCompleteIn,
    background_tasks: BackgroundTasks,
    session: Session = Depends(authn_api.get_authority_session),
) -> ActivationStatusOut:
    _limit(request, "password_reset_limiter", authn_api.PASSWORD_RESET_LIMITER, "assisted")
    if payload.new_password != payload.new_password_confirmation:
        raise HTTPException(
            status_code=422,
            headers={"Cache-Control": "no-store"},
            detail={"code": "PASSWORD_MISMATCH", "message": "Passwords do not match."},
        )
    held = _held_recovery(request)
    # A missing or different case is refused by the service, exactly like a wrong secret.
    matches = held is not None and held[0] == payload.case_number.strip().upper()
    notices: list[SecurityNotice] = []
    try:
        assisted_recovery.complete_case(
            session,
            case_number=payload.case_number,
            device_secret=held[2] if matches else "none-held",
            new_password=payload.new_password,
            username=payload.username,
            notices=notices,
        )
    except AccessDenied as exc:
        raise _refused(exc) from None
    authn_api._queue_security_notices(request, background_tasks, notices)
    _no_store(response)
    _forget_recovery(response)
    return ActivationStatusOut(status="PASSWORD_SET", message="Sign in with your new password.")


def _staff_action(response: Response, action, **kwargs) -> AssistedRecoveryCaseOut:
    try:
        result = action(**kwargs)
    except AccessDenied as exc:
        raise _refused(exc, status.HTTP_403_FORBIDDEN) from None
    _no_store(response)
    return AssistedRecoveryCaseOut(**result)


@router.post(
    "/organizations/{organization_id}/recovery-cases/{case_number}/verify",
    response_model=AssistedRecoveryCaseOut,
    dependencies=[Depends(authn_api.require_csrf)],
)
def verify_recovery_case_endpoint(
    organization_id: int,
    case_number: str,
    payload: AssistedRecoveryVerifyIn,
    response: Response,
    auth_session: AuthSession = Depends(authn_api.require_authenticated_session),
    session: Session = Depends(authn_api.get_authority_session),
) -> AssistedRecoveryCaseOut:
    return _staff_action(
        response, assisted_recovery.verify_identity, session=session, auth_session=auth_session,
        organization_id=organization_id, case_number=case_number,
        identity_method=payload.identity_method, evidence_reference=payload.evidence_reference,
        membership_id=payload.membership_id,
    )


@router.post(
    "/organizations/{organization_id}/recovery-cases/{case_number}/approve",
    response_model=AssistedRecoveryCaseOut,
    dependencies=[Depends(authn_api.require_csrf)],
)
def approve_recovery_case_endpoint(
    organization_id: int,
    case_number: str,
    payload: AssistedRecoveryApproveIn,
    response: Response,
    auth_session: AuthSession = Depends(authn_api.require_authenticated_session),
    session: Session = Depends(authn_api.get_authority_session),
) -> AssistedRecoveryCaseOut:
    return _staff_action(
        response, assisted_recovery.approve_case, session=session, auth_session=auth_session,
        organization_id=organization_id, case_number=case_number,
        membership_id=payload.membership_id,
    )


@router.post(
    "/organizations/{organization_id}/recovery-cases/{case_number}/cancel",
    response_model=AssistedRecoveryCaseOut,
    dependencies=[Depends(authn_api.require_csrf)],
)
def cancel_recovery_case_endpoint(
    organization_id: int,
    case_number: str,
    response: Response,
    auth_session: AuthSession = Depends(authn_api.require_authenticated_session),
    session: Session = Depends(authn_api.get_authority_session),
) -> AssistedRecoveryCaseOut:
    return _staff_action(
        response, assisted_recovery.cancel_case, session=session, auth_session=auth_session,
        organization_id=organization_id, case_number=case_number,
    )


@router.post(
    "/platform/recovery-cases/{case_number}/approve",
    response_model=AssistedRecoveryCaseOut,
    dependencies=[Depends(authn_api.require_csrf)],
)
def approve_recovery_case_platform_endpoint(
    case_number: str,
    payload: AssistedRecoveryApproveIn,
    response: Response,
    auth_session: AuthSession = Depends(authn_api.require_authenticated_session),
    session: Session = Depends(authn_api.get_authority_session),
) -> AssistedRecoveryCaseOut:
    return _staff_action(
        response, assisted_recovery.approve_case_platform, session=session,
        auth_session=auth_session, case_number=case_number,
        membership_id=payload.membership_id,
    )


@router.post(
    "/platform/assisted-recovery-cases/{case_number}/cancel",
    response_model=AssistedRecoveryCaseOut,
    dependencies=[Depends(authn_api.require_csrf)],
)
def cancel_recovery_case_platform_endpoint(
    case_number: str,
    response: Response,
    auth_session: AuthSession = Depends(authn_api.require_authenticated_session),
    session: Session = Depends(authn_api.get_authority_session),
) -> AssistedRecoveryCaseOut:
    return _staff_action(
        response, assisted_recovery.cancel_case_platform, session=session,
        auth_session=auth_session, case_number=case_number,
    )


def _staff_view(response: Response, action, **kwargs):
    try:
        result = action(**kwargs)
    except AccessDenied as exc:
        raise _refused(exc, status.HTTP_403_FORBIDDEN) from None
    _no_store(response)
    return result


@router.get(
    "/organizations/{organization_id}/recovery-cases",
    response_model=AssistedRecoveryCaseListOut,
)
def list_recovery_cases_endpoint(
    organization_id: int,
    response: Response,
    auth_session: AuthSession = Depends(authn_api.require_authenticated_session),
    session: Session = Depends(authn_api.get_authority_session),
) -> AssistedRecoveryCaseListOut:
    return AssistedRecoveryCaseListOut(items=_staff_view(
        response, assisted_recovery.list_cases, session=session, auth_session=auth_session,
        organization_id=organization_id,
    ))


@router.get(
    "/organizations/{organization_id}/recovery-cases/{case_number}",
    response_model=AssistedRecoveryCaseViewOut,
)
def get_recovery_case_endpoint(
    organization_id: int,
    case_number: str,
    response: Response,
    auth_session: AuthSession = Depends(authn_api.require_authenticated_session),
    session: Session = Depends(authn_api.get_authority_session),
) -> AssistedRecoveryCaseViewOut:
    return AssistedRecoveryCaseViewOut(**_staff_view(
        response, assisted_recovery.get_case, session=session, auth_session=auth_session,
        organization_id=organization_id, case_number=case_number,
    ))


@router.get("/platform/assisted-recovery-cases", response_model=AssistedRecoveryCaseListOut)
def list_platform_recovery_cases_endpoint(
    response: Response,
    auth_session: AuthSession = Depends(authn_api.require_authenticated_session),
    session: Session = Depends(authn_api.get_authority_session),
) -> AssistedRecoveryCaseListOut:
    return AssistedRecoveryCaseListOut(items=_staff_view(
        response, assisted_recovery.list_cases_platform, session=session,
        auth_session=auth_session,
    ))


@router.get(
    "/platform/assisted-recovery-cases/{case_number}", response_model=AssistedRecoveryCaseViewOut)
def get_platform_recovery_case_endpoint(
    case_number: str,
    response: Response,
    auth_session: AuthSession = Depends(authn_api.require_authenticated_session),
    session: Session = Depends(authn_api.get_authority_session),
) -> AssistedRecoveryCaseViewOut:
    return AssistedRecoveryCaseViewOut(**_staff_view(
        response, assisted_recovery.get_case_platform, session=session,
        auth_session=auth_session, case_number=case_number,
    ))
