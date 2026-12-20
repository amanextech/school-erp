"""SCH-027: the test fixtures' "today" is the institution's date (``Asia/Kolkata``), whatever the host's zone."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from tests import test_sch027_historical_calendar as historical
from tests import test_sch027_history_integrity as integrity


@pytest.mark.parametrize("module", [historical, integrity], ids=["historical_calendar", "history_integrity"])
@pytest.mark.parametrize(("utc", "expected"), [
    (datetime(2026, 12, 31, 18, 29, tzinfo=timezone.utc), "2026-12-31"),  # 23:59 IST
    (datetime(2026, 12, 31, 18, 30, tzinfo=timezone.utc), "2027-01-01"),  # 00:00 IST, still the 31st in UTC
])
def test_today_turns_over_at_midnight_in_india(module, utc: datetime, expected: str) -> None:
    assert module.institutional_today(utc).isoformat() == expected
    assert module.TODAY == module.institutional_today()
