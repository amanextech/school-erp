"""Input normalization shared by services."""

from __future__ import annotations

import unicodedata
from datetime import UTC, date, datetime

from app.errors import InvalidInput


def text_value(value: object, field: str, limit: int) -> str:
    """A required piece of free text, trimmed."""
    if not isinstance(value, str) or not value.strip():
        raise InvalidInput(f"{field} is required.")
    value = value.strip()
    if len(value) > limit:
        raise InvalidInput(f"{field} is longer than {limit} characters.")
    return value


def code_value(value: object, field: str, limit: int) -> str:
    """A business identifier, so that look-alike spellings are one code.

    Compatibility forms are folded (full-width "S1" is "S1"), runs of any
    whitespace become one space, and invisible characters are refused. Case and
    accents are left alone here: the column collation already ignores both when
    comparing.
    """
    if isinstance(value, str):
        value = " ".join(unicodedata.normalize("NFKC", value).split())
        if any(unicodedata.category(char).startswith("C") for char in value):
            raise InvalidInput(f"{field} contains invisible characters.")
    return text_value(value, field, limit)


def date_value(value: object, field: str) -> date:
    # Exactly a date: a datetime would be silently truncated.
    if type(value) is not date:
        raise InvalidInput(f"{field} must be a date.")
    return value


def instant_value(value: object, field: str) -> datetime:
    """A time zone aware instant, returned as naive UTC for storage."""
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise InvalidInput(f"{field} must be a date and time with a time zone.")
    return value.astimezone(UTC).replace(tzinfo=None)


def email_value(value: object) -> str:
    # Verification and the final uniqueness normalization are Milestone 1B (G09).
    value = text_value(value, "login_email", 254)
    local, _, domain = value.partition("@")
    if not local or not domain or "@" in domain or value != "".join(value.split()):
        raise InvalidInput("login_email is not an email address.")
    return value
