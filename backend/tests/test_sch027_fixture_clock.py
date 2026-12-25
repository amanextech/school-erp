"""The tests' "today" is the institution's date (``Asia/Kolkata``), whatever the host's zone."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests import test_sch027_historical_calendar as historical
from tests import test_sch027_history_integrity as integrity
from tests.business_date import business_today


@pytest.mark.parametrize(("utc", "expected"), [
    (datetime(2026, 12, 31, 18, 29, tzinfo=UTC), "2026-12-31"),  # 23:59 IST
    (datetime(2026, 12, 31, 18, 30, tzinfo=UTC), "2027-01-01"),  # 00:00 IST, still the 31st in UTC
    (datetime(2026, 12, 31, 23, 59, tzinfo=UTC), "2027-01-01"),  # 05:29 IST
    (datetime(2027, 1, 1, 0, 0, tzinfo=UTC), "2027-01-01"),  # both calendars agree again
])
def test_today_turns_over_at_midnight_in_india(utc: datetime, expected: str) -> None:
    assert business_today(utc).isoformat() == expected


@pytest.mark.parametrize("module", [historical, integrity], ids=["historical_calendar", "history_integrity"])
def test_fixture_modules_use_the_shared_business_date(module) -> None:
    assert module.TODAY == business_today()


# Platform audit filters compare UTC instants, with ranges that hold in any zone; the
# historical calendar test compares a School's zone with UTC on purpose.
HOST_CLOCK_ALLOWED = {
    "test_platform_batch4_004.py", "test_platform_completion_001_be.py",
    "test_platform_operations_001.py", "test_sch027_historical_calendar.py",
}


def test_no_test_takes_a_business_date_from_the_host_clock() -> None:
    host_date = re.compile(r"date\.today\(\)|now\((?:UTC|timezone\.utc)\)\.date\(\)")
    found = [
        path.name
        for path in sorted(Path(__file__).parent.glob("*.py"))
        if path != Path(__file__) and path.name not in HOST_CLOCK_ALLOWED
        and host_date.search(path.read_text(encoding="utf-8"))
    ]
    assert not found, f"use tests.business_date.business_today() in: {found}"
