"""The institution's calendar date, for tests.

The application judges effective dates in the organization's or school's timezone, and the
synthetic tenants use ``Asia/Kolkata``. A test that says "today" about such a date must say
it the same way: the runner's own date is a day behind between 18:30 and 24:00 UTC.

Timestamps, session expiry and OTP expiry are instants, not business dates, and stay in UTC.
"""

from __future__ import annotations

from datetime import date, datetime

from app.organizations.timezones import local_date_for_timezone

TEST_TIMEZONE = "Asia/Kolkata"


def business_today(now: datetime | None = None) -> date:
    """Today at the test institution, whatever the host's timezone. ``now`` is a UTC instant."""
    return local_date_for_timezone(TEST_TIMEZONE, at=now)
