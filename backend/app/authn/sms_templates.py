"""Provider-independent wording for every SMS the application can ask to be sent.

No provider is selected and nothing here sends. A future adapter renders these, and India's
DLT registration needs one approved template per wording. Each message is plain ASCII, fits
one 160 character segment, carries no link and names no person or institution.
"""

from __future__ import annotations

from app.errors import InvalidInput

PRODUCT = "VEENAKSHARA"
SEGMENT = 160

_CODE_PURPOSES = {
    "REGISTRATION": "complete registration",
    "LOGIN": "sign in",
    "CONTACT_LINK": "verify this number",
    "REAUTH": "confirm a sensitive action",
    "PASSWORD_CHANGE": "change your password",
    "ACTIVATION": "activate your account",
    "INVITATION": "review an invitation",
    "PASSWORD_RESET": "reset your password",
}
_NOTICES = {
    "INVITATION": "You have been invited. Open the application to activate or sign in.",
    "PASSWORD_RESET": "Your password was reset.",
    "PASSWORD_CHANGED": "Your password was changed.",
    "EMAIL_REMOVED": "An email address was removed from your account.",
    "MOBILE_REMOVED": "A mobile number was removed from your account.",
    "EMAIL_ADDED": "An email address was added to your account.",
    "EMAIL_CHANGED": "The email address on your account was changed.",
    "MOBILE_ADDED": "A mobile number was added to your account.",
    "MOBILE_CHANGED": "The mobile number on your account was changed.",
}


def _segment(text: str) -> str:
    message = f"{PRODUCT}: {text}"
    if not message.isascii() or len(message) > SEGMENT:
        raise InvalidInput("The SMS message does not fit one segment.")
    return message


def code_message(purpose: str, code: str, expires_in_seconds: int) -> str:
    action = _CODE_PURPOSES.get(purpose)
    if action is None:
        raise InvalidInput("There is no SMS wording for this purpose.")
    minutes = max(expires_in_seconds // 60, 1)
    return _segment(f"{code} is your code to {action}. Valid {minutes} min. Do not share it.")


def notice_message(event: str) -> str:
    text = _NOTICES.get(event, "A security setting on your account changed.")
    return _segment(f"{text} Not you? Contact your administrator.")
