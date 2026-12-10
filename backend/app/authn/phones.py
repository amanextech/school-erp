"""International E.164 phone number validation, normalization, and redaction (AUTH-006)."""

from __future__ import annotations

import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberFormat, PhoneNumberType

from app.errors import InvalidInput

DEFAULT_PHONE_REGION = "IN"
MAX_RAW_PHONE_LENGTH = 32

_ALLOWED_MOBILE_TYPES = frozenset(
    {
        PhoneNumberType.MOBILE,
        PhoneNumberType.FIXED_LINE_OR_MOBILE,
    }
)


def normalize_mobile_number(
    value: object,
    *,
    default_region: str = DEFAULT_PHONE_REGION,
) -> str:
    """Validate and normalize a mobile number to strict E.164 format (e.g. ``+919876543210``).

    Defaults to India (``IN``) when no international ``+`` prefix is provided, while
    accepting valid international mobile numbers with an explicit country calling code.
    """
    if not isinstance(value, str):
        raise InvalidInput("mobile_number must be a string.")
    raw = value.strip()
    if not raw or len(raw) > MAX_RAW_PHONE_LENGTH:
        raise InvalidInput("mobile_number must be between 1 and 32 characters.")

    try:
        parsed = phonenumbers.parse(raw, default_region)
    except NumberParseException as exc:
        raise InvalidInput("mobile_number is not a valid phone number.") from exc

    if not phonenumbers.is_possible_number(parsed) or not phonenumbers.is_valid_number(parsed):
        raise InvalidInput("mobile_number is not a valid phone number.")

    if phonenumbers.number_type(parsed) not in _ALLOWED_MOBILE_TYPES:
        raise InvalidInput("mobile_number must be a mobile phone number.")

    return phonenumbers.format_number(parsed, PhoneNumberFormat.E164)


def mask_mobile_number(e164_number: str) -> str:
    """Return a redacted representation preserving only country prefix and last 4 digits."""
    if not e164_number or len(e164_number) <= 6:
        return "****"
    return f"{e164_number[:3]}{'*' * (len(e164_number) - 7)}{e164_number[-4:]}"
