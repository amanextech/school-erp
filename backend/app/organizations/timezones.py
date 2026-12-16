"""IANA time zone validation and local calendar-date conversion."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, available_timezones

from app.validation import text_value


def validate_iana_timezone(value: object) -> str:
    """Validate and return an IANA time zone identifier (never a fixed offset)."""
    name = text_value(value, "timezone", 64)
    if name not in available_timezones():
        from app.errors import InvalidInput

        raise InvalidInput("timezone is not a known IANA time zone.")
    return name


def local_date_for_timezone(timezone_name: str, *, at: datetime | None = None) -> date:
    """Resolve the local calendar date in ``timezone_name`` for a UTC instant."""
    instant = datetime.now(UTC) if at is None else at
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=UTC)
    return instant.astimezone(ZoneInfo(timezone_name)).date()
