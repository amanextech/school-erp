"""Authoritative inventory of authentication endpoints (AUTH-025 AC-01).

Every operation under ``/api/v1/auth`` and ``/api/v1/invitations`` is classified here;
``test_auth_endpoint_inventory`` compares this with the live application, and
``docs/AUTHENTICATION-API-SECURITY.md`` lists the same operations for readers.

Columns: access, CSRF control, Turnstile, rate limit, input, sensitive operation.
"""

from __future__ import annotations

from typing import NamedTuple


class Endpoint(NamedTuple):
    access: str  # PUBLIC | SESSION
    csrf: str  # NONE | PRE_AUTH | SESSION | SESSION_IF_COOKIE | PROVIDER
    turnstile: str  # NONE | LOGIN | REGISTER | PASSWORD_RECOVERY
    rate_limit: str
    input: str  # request body schema, or "-"
    sensitive: str  # NONE | what is protected; STEP_UP marks the 15-minute requirement


def _public(csrf="PRE_AUTH", turnstile="NONE", rate="-", body="-", sensitive="NONE"):
    return Endpoint("PUBLIC", csrf, turnstile, rate, body, sensitive)


def _session(csrf="SESSION", rate="-", body="-", sensitive="NONE"):
    return Endpoint("SESSION", csrf, "NONE", rate, body, sensitive)


def _read(rate="-"):
    return _session(csrf="NONE", rate=rate)


ENDPOINTS: dict[str, Endpoint] = {
    "GET /api/v1/auth/login": _public("NONE"),
    "POST /api/v1/auth/callback": _public("PROVIDER", body="AuthCallbackIn", sensitive="SIGN_IN"),
    "GET /api/v1/auth/login/csrf": _public("NONE"),
    "POST /api/v1/auth/login/password": _public(
        turnstile="LOGIN", rate="login_failure, login_target", body="PasswordLoginIn", sensitive="SIGN_IN"
    ),
    "POST /api/v1/auth/login/username": _public(
        turnstile="LOGIN", rate="login_failure, login_target", body="UsernameLoginIn", sensitive="SIGN_IN"
    ),
    "POST /api/v1/auth/login/mobile/otp": _public(
        turnstile="LOGIN", rate="mobile_otp_issue", body="MobileLoginOtpIn", sensitive="CODE_DELIVERY"
    ),
    "POST /api/v1/auth/login/mobile/verify": _public(
        rate="mobile_otp_verify, login_failure, login_target", body="MobileLoginVerifyIn", sensitive="SIGN_IN"
    ),
    "POST /api/v1/auth/login/email/otp": _public(
        turnstile="LOGIN", rate="email_otp_issue", body="EmailLoginOtpIn", sensitive="CODE_DELIVERY"
    ),
    "POST /api/v1/auth/login/email/verify": _public(
        rate="email_otp_verify, login_failure, login_target", body="EmailLoginVerifyIn", sensitive="SIGN_IN"
    ),
    "POST /api/v1/auth/username-availability": _public(
        "NONE", rate="username_availability", body="UsernameAvailabilityIn"
    ),
    "POST /api/v1/auth/register/username": _public(
        turnstile="REGISTER", rate="username_register", body="UsernameRegisterIn", sensitive="ACCOUNT_CREATION"
    ),
    "POST /api/v1/auth/register/mobile": _public(rate="mobile_register", body="MobileRegisterIn"),
    "POST /api/v1/auth/register/mobile/otp": _public(
        turnstile="REGISTER", rate="mobile_otp_issue", body="MobileRegisterOtpIn", sensitive="CODE_DELIVERY"
    ),
    "POST /api/v1/auth/register/mobile/verify": _public(
        rate="mobile_otp_verify", body="MobileRegisterVerifyIn", sensitive="ACCOUNT_CREATION"
    ),
    "POST /api/v1/auth/register/email": _public(rate="email_register", body="EmailRegisterIn"),
    "POST /api/v1/auth/register/email/otp": _public(
        turnstile="REGISTER", rate="email_otp_issue", body="EmailRegisterOtpIn", sensitive="CODE_DELIVERY"
    ),
    "POST /api/v1/auth/register/email/verify": _public(
        rate="email_otp_verify", body="EmailRegisterVerifyIn", sensitive="ACCOUNT_CREATION"
    ),
    "POST /api/v1/auth/password/forgot": _public(
        turnstile="PASSWORD_RECOVERY", rate="password_forgot", body="PasswordForgotIn", sensitive="RECOVERY"
    ),
    "POST /api/v1/auth/password/reset": _public(
        rate="password_reset", body="PasswordResetIn", sensitive="RECOVERY"
    ),
    "POST /api/v1/auth/activation/start": _public(
        turnstile="REGISTER", rate="password_forgot", body="ActivationStartIn", sensitive="CODE_DELIVERY"
    ),
    "POST /api/v1/auth/activation/complete": _public(
        rate="password_reset", body="ActivationCompleteIn", sensitive="ACCOUNT_CREATION"
    ),
    "POST /api/v1/auth/password/recovery/verify": _public(
        rate="password_reset", body="RecoveryCodeVerifyIn", sensitive="RECOVERY"
    ),
    "POST /api/v1/auth/recovery/assisted/request": _public(
        turnstile="PASSWORD_RECOVERY", rate="password_forgot", body="AssistedRecoveryRequestIn", sensitive="RECOVERY"
    ),
    "POST /api/v1/auth/recovery/assisted/complete": _public(
        rate="password_reset", body="AssistedRecoveryCompleteIn", sensitive="RECOVERY"
    ),
    "POST /api/v1/auth/recovery/assisted/discard": _public(
        rate="password_reset", sensitive="RECOVERY"
    ),
    "GET /api/v1/auth/recovery/assisted/current": _public(csrf="NONE"),
    "GET /api/v1/auth/capabilities": _public(csrf="NONE"),
    "GET /api/v1/auth/session": _read(),
    "GET /api/v1/auth/csrf": _read(),
    "GET /api/v1/auth/me": _read(),
    "GET /api/v1/auth/workspaces": _read(),
    "POST /api/v1/auth/workspaces/select": _session(body="SelectWorkspaceIn"),
    "POST /api/v1/auth/logout": _session(sensitive="SESSION_END"),
    "GET /api/v1/auth/contacts": _read(),
    "POST /api/v1/auth/contacts/email/link": _session(
        rate="contact_link", body="ContactLinkEmailIn", sensitive="STEP_UP contact add/replace"
    ),
    "POST /api/v1/auth/contacts/email/verify": _session(
        body="ContactLinkEmailVerifyIn", sensitive="STEP_UP contact add/replace"
    ),
    "POST /api/v1/auth/contacts/mobile/link": _session(
        rate="contact_link", body="ContactLinkMobileIn", sensitive="STEP_UP contact add/replace"
    ),
    "POST /api/v1/auth/contacts/mobile/verify": _session(
        body="ContactLinkMobileVerifyIn", sensitive="STEP_UP contact add/replace"
    ),
    "POST /api/v1/auth/contacts/email/remove": _session(
        rate="contact_link", sensitive="STEP_UP contact removal"
    ),
    "POST /api/v1/auth/contacts/mobile/remove": _session(
        rate="contact_link", sensitive="STEP_UP contact removal"
    ),
    "POST /api/v1/auth/reauthenticate/otp": _session(
        rate="contact_link", body="ReauthOtpIn", sensitive="CODE_DELIVERY"
    ),
    "POST /api/v1/auth/reauthenticate": _session(
        rate="credential_ip, credential_account", body="ReauthenticateIn", sensitive="STEP_UP proof"
    ),
    "POST /api/v1/auth/password/change/otp": _session(
        rate="contact_link", body="ReauthOtpIn", sensitive="CODE_DELIVERY"
    ),
    "POST /api/v1/auth/password/change": _session(
        rate="credential_ip, credential_account",
        body="PasswordChangeIn",
        sensitive="Password change (current password or dedicated code)",
    ),
    "GET /api/v1/auth/sessions": _read(),
    "POST /api/v1/auth/sessions/{session_id}/revoke": _session(sensitive="STEP_UP for another session"),
    "PATCH /api/v1/auth/me/profile": _session(body="ProfileNameIn"),
    "POST /api/v1/invitations/check": _public(
        "SESSION_IF_COOKIE", rate="invitation_check", body="InvitationTokenIn"
    ),
    "GET /api/v1/invitations/mine": _read(),
    "POST /api/v1/invitations/{invitation_id}/mobile-code": _session(
        rate="contact_link", body="InvitationAcceptMineIn", sensitive="MEMBERSHIP"
    ),
    "POST /api/v1/invitations/{invitation_id}/accept": _session(sensitive="MEMBERSHIP"),
    "POST /api/v1/invitations/accept": _session(body="InvitationTokenIn", sensitive="MEMBERSHIP"),
}

PREFIXES = ("/api/v1/auth/", "/api/v1/invitations/")
