"""Focused unit tests for SCHOOL-FOUNDATION-003 (no database required)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from app.api.schemas import (
    CampusCreateIn,
    CampusUpdateIn,
    SchoolCampusAssignmentCancelIn,
    SchoolCampusAssignmentCreateIn,
    SchoolCampusAssignmentEndIn,
)
from app.errors import InvalidInput
from app.organizations.timezones import local_date_for_timezone, validate_iana_timezone


@pytest.mark.parametrize("tz", ["Asia/Kolkata", "Asia/Dubai", "America/New_York"])
def test_validate_iana_timezone_accepts_known_zones(tz: str) -> None:
    assert validate_iana_timezone(f"  {tz}  ") == tz


@pytest.mark.parametrize("bad_tz", ["", "   ", "+05:30", "UTC+4", "Mars/Olympus"])
def test_validate_iana_timezone_rejects_invalid_or_fixed_offsets(bad_tz: str) -> None:
    with pytest.raises(InvalidInput):
        validate_iana_timezone(bad_tz)


def test_local_date_for_timezone_handles_ist_gulf_and_dst_boundaries() -> None:
    # 19:00 UTC -> 00:30 next day in IST (+05:30), 23:00 same day in Dubai (+04:00)
    utc_19 = datetime(2026, 12, 14, 19, 0, tzinfo=UTC)
    assert local_date_for_timezone("Asia/Kolkata", at=utc_19) == date(2026, 12, 15)
    assert local_date_for_timezone("Asia/Dubai", at=utc_19) == date(2026, 12, 14)

    # 20:00 UTC -> 00:00 next day in Dubai (+04:00)
    utc_20 = datetime(2026, 12, 14, 20, 0, tzinfo=UTC)
    assert local_date_for_timezone("Asia/Dubai", at=utc_20) == date(2026, 12, 15)

    # America/New_York winter (EST, UTC-5) vs summer (EDT, UTC-4)
    winter = datetime(2026, 1, 15, 4, 30)  # naive UTC treated as UTC
    assert local_date_for_timezone("America/New_York", at=winter) == date(2026, 1, 14)

    summer_before = datetime(2026, 7, 15, 3, 30, tzinfo=UTC)
    summer_after = datetime(2026, 7, 15, 4, 30, tzinfo=UTC)
    assert local_date_for_timezone("America/New_York", at=summer_before) == date(2026, 7, 14)
    assert local_date_for_timezone("America/New_York", at=summer_after) == date(2026, 7, 15)


def test_campus_and_assignment_schemas_forbid_extra_and_enforce_versions() -> None:
    created = CampusCreateIn(name="North Campus", campus_code="NORTH", address={"city": "Surat"})
    assert created.name == "North Campus"

    with pytest.raises(ValidationError):
        CampusCreateIn(name="North", organization_id=1)  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        CampusUpdateIn(expected_row_version=0, name="X")

    assign = SchoolCampusAssignmentCreateIn(
        campus_id=2, starts_on=date(2026, 4, 1), ends_on=date(2027, 4, 1)
    )
    assert assign.campus_id == 2

    with pytest.raises(ValidationError):
        SchoolCampusAssignmentCreateIn(campus_id=2, starts_on=date(2026, 4, 1), school_id=1)  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        SchoolCampusAssignmentEndIn(ends_on=date(2026, 5, 1), expected_row_version=0)

    with pytest.raises(ValidationError):
        SchoolCampusAssignmentCancelIn(expected_row_version=0)
