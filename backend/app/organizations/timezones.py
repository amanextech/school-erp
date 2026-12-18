"""IANA time zone validation and local calendar-date conversion."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, available_timezones

from app.errors import InvalidInput
from app.validation import text_value


# DEC-IST-001 (approved 18 December 2026): the initial market is Gujarat, so every newly configured
# institution uses Indian Standard Time. The columns and IANA validation stay, so a later, explicitly
# approved international scope only has to change this policy. Stored non-IST values are never rewritten.
INSTITUTION_TIMEZONE = "Asia/Kolkata"
IST_POLICY_MESSAGE = "timezone must be Asia/Kolkata (Indian Standard Time)."


def require_institution_timezone(value: object) -> str:
    """Validate a time zone being newly set on an organization or School."""
    name = validate_iana_timezone(value)
    if name != INSTITUTION_TIMEZONE:
        raise InvalidInput(IST_POLICY_MESSAGE)
    return name


def validate_iana_timezone(value: object) -> str:
    """Validate and return an IANA time zone identifier (never a fixed offset)."""
    name = text_value(value, "timezone", 64)
    if name not in available_timezones():
        raise InvalidInput("timezone is not a known IANA time zone.")
    return name


def local_date_for_timezone(timezone_name: str, *, at: datetime | None = None) -> date:
    """Resolve the local calendar date in ``timezone_name`` for a UTC instant."""
    instant = datetime.now(UTC) if at is None else at
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=UTC)
    return instant.astimezone(ZoneInfo(timezone_name)).date()
