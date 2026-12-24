"""AUTH-032: VEENAKSHARA transactional email wording, plain text and HTML.

No template generates or carries a password. Every link points at the one configured
application address.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

PRODUCT = "VEENAKSHARA"

_CODE_PURPOSES = {
    "REGISTRATION": ("Your registration code", "complete your registration"),
    "LOGIN": ("Your sign-in code", "sign in"),
    "CONTACT_LINK": ("Your email verification code", "verify this email address"),
    "REAUTH": ("Your confirmation code", "confirm it is you before a sensitive action"),
    "PASSWORD_CHANGE": ("Your password change code", "change your password"),
    "PASSWORD_RESET": ("Your password reset code", "reset your password"),
}
_NOTICES = {
    "INVITATION": (
        "You have been invited",
        "An institution has invited you. Open the application to sign in, or to activate your "
        "account if you do not have one yet, using this email address.",
    ),
    "SECURITY_ALERT": (
        "Security alert to review",
        "A security threshold was crossed. Sign in to the platform security screen to review it.",
    ),
}


@dataclass(frozen=True, slots=True)
class Message:
    subject: str
    text: str
    html: str


def _minutes(seconds: int) -> str:
    if seconds >= 3600:
        return f"{seconds // 3600} hours"
    return f"{max(seconds // 60, 1)} minutes"


def _build(subject: str, lines: list[str], *, code: str | None = None, link: str | None = None) -> Message:
    title = f"{PRODUCT}: {subject}"
    footer = "If you did not expect this email, you can ignore it. Never share a code or link."
    text = "\n\n".join(filter(None, [PRODUCT, lines[0], code, link, *lines[1:], footer]))
    parts = [f"<p>{escape(lines[0])}</p>"]
    if code:
        parts.append(f'<p style="font-size:28px;letter-spacing:4px"><strong>{escape(code)}</strong></p>')
    if link:
        parts.append(f'<p><a href="{escape(link, quote=True)}">Open {PRODUCT}</a></p>')
    parts += [f"<p>{escape(line)}</p>" for line in [*lines[1:], footer]]
    html = f"<!doctype html><html><body><h2>{PRODUCT}</h2>{''.join(parts)}</body></html>"
    return Message(title, text + "\n", html)


def code_message(purpose: str, code: str, expires_in_seconds: int) -> Message:
    subject, action = _CODE_PURPOSES.get(purpose, ("Your verification code", "continue"))
    return _build(
        subject,
        [f"Use this code to {action}.", f"It is valid for {_minutes(expires_in_seconds)} and works once."],
        code=code,
    )


def reset_link_message(link: str, expires_in_seconds: int) -> Message:
    return _build(
        "Reset your password",
        ["Open this link to choose a new password.",
         f"It is valid for {_minutes(expires_in_seconds)} and works once."],
        link=link,
    )


def activation_message(link: str, code: str, expires_in_seconds: int) -> Message:
    return _build(
        "Activate your account",
        ["Open this link to activate your account and choose your own password, or enter the code.",
         f"Both work once and expire within {_minutes(expires_in_seconds)}."],
        code=code,
        link=link,
    )


def operator_invitation_message(link: str, expires_in_seconds: int) -> Message:
    return _build(
        "Platform Operator invitation",
        ["You have been invited to administer the platform. Sign in with this email address "
         "(activate your account first if you have none), then open this link.",
         f"It is valid for {_minutes(expires_in_seconds)} and works once."],
        link=link,
    )


def notice_message(event: str, application_url: str) -> Message:
    subject, body = _NOTICES.get(
        event,
        (
            "Security notification",
            f"A security setting on your account changed: {event.replace('_', ' ').lower()}. "
            "If this was not you, reset your password and contact your administrator.",
        ),
    )
    return _build(subject, [body], link=application_url)
