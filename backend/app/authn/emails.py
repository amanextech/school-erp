"""Email validation, canonical normalization, and redaction (AUTH-008)."""

from __future__ import annotations

from email_validator import EmailNotValidError, validate_email

from app.errors import InvalidInput

MAX_EMAIL_LENGTH = 254


def normalize_email_address(value: object) -> str:
    """Validate and normalize an email address without unsafe dot/plus stripping.

    Lowercases the local part and canonicalizes internationalized domains (IDNA
    Punycode) to lowercase ASCII while preserving Gmail dots and ``+`` tags.
    """
    if not isinstance(value, str):
        raise InvalidInput("email must be a string.")
    raw = value.strip()
    if not raw or len(raw) > MAX_EMAIL_LENGTH:
        raise InvalidInput("email must be between 1 and 254 characters.")
    if any(ch.isspace() or ord(ch) < 32 for ch in raw):
        raise InvalidInput("email contains invalid characters.")

    try:
        info = validate_email(raw, check_deliverability=False)
    except EmailNotValidError as exc:
        raise InvalidInput("email is not a valid email address.") from exc

    normalized = f"{info.local_part.lower()}@{info.ascii_domain.lower()}"
    if len(normalized) > MAX_EMAIL_LENGTH:
        raise InvalidInput("email is longer than 254 characters.")
    return normalized


def mask_email_address(email: str) -> str:
    """Return a redacted representation preserving only edge characters and domain."""
    local, sep, domain = email.partition("@")
    if not sep or not domain:
        return "***"
    if len(local) <= 1:
        return f"*@{domain}"
    if len(local) == 2:
        return f"{local[0]}*@{domain}"
    return f"{local[0]}***{local[-1]}@{domain}"
