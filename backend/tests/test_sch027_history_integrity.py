"""SCH-027: working-pattern and shift history stays true through later configuration.

Covers effective dates, academic years that did or did not take effect, and the
ordinary corrections a School makes (replace, retire, abandon a draft).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_003_remediation import Env, iso

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]



def institutional_today(now: datetime | None = None) -> date:
    """The institution's date (``Asia/Kolkata``), whatever the host's zone."""
    return (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("Asia/Kolkata")).date()


TODAY = institutional_today()
SOON = TODAY + timedelta(days=10)
LATER = TODAY + timedelta(days=40)
WEEK = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


class School:
    def __init__(self, sessions: Sessions) -> None:
        self.env = Env(sessions, "H27")
        self.sessions = sessions
        self.cfg = self.env.config("H27CFG", TODAY - timedelta(days=200))

    def year(self, code: str, start: date, end: date, *, activate: bool = False) -> dict:
        year = self.env.year(code, start, end, self.cfg["id"])
        if activate:
            self.env.lifecycle(year["id"], "ACTIVATE")
        return year

    def entry(self, year: dict, day: date, *, working: bool, status: int = 201):
        body = {"title": "Entry", "entry_type": "HOLIDAY" if not working else "ACADEMIC_EVENT",
                "starts_on": iso(day), "ends_on": iso(day), "is_working_day": working}
        return self.env.post(f"/academic-years/{year['id']}/calendar-entries", body, status)

    def resolve(self, day: date, **params) -> dict:
        return self.env.get("/working-day-resolution", target_date=iso(day), **params)

    def version(self, table: str, ident: int) -> int:
        return sup.sql(self.sessions, f"SELECT row_version FROM {table} WHERE id = :i", i=ident)[0][0]

    def pattern(self, code: str, start: date, *, activate: bool = True, **extra) -> dict:
        body = {"pattern_code": code, "name": code, "pattern_type": "WEEKLY", "weekdays": WEEK,
                "effective_from": iso(start), **extra}
        row = self.env.post("/working-patterns", body, 201).json()
        if activate:
            self.env.post(f"/working-patterns/{row['id']}/activate",
                          {"expected_row_version": row["row_version"]}, 200)
        return row

    def shift(self, code: str, start: date, *, activate: int | None = 200, **extra) -> dict:
        body = {"shift_code": code, "name": code, "start_time_local": "08:00", "end_time_local": "12:00",
                "effective_from": iso(start), **extra}
        row = self.env.post("/shifts", body, 201).json()
        if activate:
            self.env.post(f"/shifts/{row['id']}/activate", {"expected_row_version": row["row_version"]}, activate)
        return row

    def retire_shift(self, shift: dict, effective_to: date | None = None) -> None:
        body = {"expected_row_version": self.version("school_shift", shift["id"])}
        if effective_to:
            body["effective_to"] = iso(effective_to)
        self.env.post(f"/shifts/{shift['id']}/retire", body, 200)

    def running_since(self, table: str, row: dict, days_ago: int) -> None:
        """A record activated some days ago; the API never accepts a past start itself."""
        sup.sql(self.sessions, f"UPDATE {table} SET effective_from = :d WHERE id = :i",
                d=TODAY - timedelta(days=days_ago), i=row["id"])

    def windows(self, day: date) -> list[str]:
        return [w["shift_code"] for w in self.resolve(day)["operating_windows"]]


# -- academic years that never took effect ----------------------------------------


def test_an_abandoned_year_does_not_decide_any_day(sessions: Sessions) -> None:
    s = School(sessions)
    s.pattern("ALL", TODAY)
    year = s.year("PLAN", TODAY - timedelta(days=60), TODAY + timedelta(days=200))
    s.entry(year, SOON, working=False)
    assert s.resolve(SOON)["is_working_day"] is True  # a draft year has not taken effect: its entries decide nothing
    assert s.resolve(SOON, academic_year_id=year["id"])["is_working_day"] is False  # but it can be previewed
    s.env.lifecycle(year["id"], "ARCHIVE")
    day = s.resolve(SOON)
    assert (day["is_working_day"], day["resolution_source"]) == (True, "WORKING_PATTERN"), day


def test_an_abandoned_year_does_not_block_a_later_entry(sessions: Sessions) -> None:
    s = School(sessions)
    abandoned = s.year("OLD", TODAY - timedelta(days=60), TODAY + timedelta(days=200))
    s.entry(abandoned, SOON, working=False)
    s.env.lifecycle(abandoned["id"], "ARCHIVE")
    live = s.year("LIVE", TODAY - timedelta(days=60), TODAY + timedelta(days=200), activate=True)
    s.entry(live, SOON, working=True)
    assert s.resolve(SOON)["is_working_day"] is True


def test_a_year_that_took_effect_keeps_its_days_after_closing_and_archiving(sessions: Sessions) -> None:
    s = School(sessions)
    year = s.year("RUN", TODAY - timedelta(days=60), TODAY + timedelta(days=200), activate=True)
    s.entry(year, TODAY - timedelta(days=5), working=False)
    for action in ("CLOSE", "ARCHIVE"):
        s.env.lifecycle(year["id"], action)
        assert s.resolve(TODAY - timedelta(days=5))["is_working_day"] is False
    s.entry(year, TODAY - timedelta(days=4), working=False, status=409)


# -- year boundaries and year-specific patterns -------------------------------------


@pytest.mark.parametrize("status", ["DRAFT", "ACTIVE", "RETIRED"])
def test_year_dates_cannot_move_out_from_under_its_working_pattern(sessions: Sessions, status: str) -> None:
    s = School(sessions)
    year = s.year("Y", TODAY - timedelta(days=60), TODAY + timedelta(days=200), activate=True)
    row = s.pattern("YP", SOON, activate=status != "DRAFT", academic_year_id=year["id"])
    if status == "RETIRED":
        s.running_since("school_working_pattern", row, 5)
        s.env.post(f"/working-patterns/{row['id']}/retire",
                   {"expected_row_version": s.version("school_working_pattern", row["id"]),
                    "effective_to": iso(LATER)}, 200)
    url = f"{s.env.base}/academic-years/{year['id']}"

    def move(**dates):
        body = {"expected_row_version": s.version("academic_year", year["id"]),
                **{k: iso(v) for k, v in dates.items()}}
        return s.env.cm.patch(url, headers=s.env.hm, json=body)

    late_start = move(starts_on=SOON + timedelta(days=1))  # after the pattern's first day
    assert late_start.status_code == 409, late_start.text
    if status != "RETIRED":
        short = move(ends_on=SOON - timedelta(days=1))
        assert short.status_code == 409, short.text
    still_fits = move(starts_on=TODAY - timedelta(days=90), ends_on=TODAY + timedelta(days=300))
    assert still_fits.status_code == 200, still_fits.text


# -- shift revisions ------------------------------------------------------------


def test_two_revisions_of_a_shift_never_apply_on_the_same_day(sessions: Sessions) -> None:
    s = School(sessions)
    s.pattern("ALL", TODAY)
    first = s.shift("AM", TODAY)
    s.running_since("school_shift", first, 5)
    s.retire_shift(first, LATER)
    early = s.shift("AM", SOON, activate=409)
    assert s.windows(SOON + timedelta(days=1)) == ["AM"]
    assert sup.sql(sessions, "SELECT status FROM school_shift WHERE id = :i", i=early["id"])[0][0] == "DRAFT"
    # The correction: a successor that starts when the earlier revision stops.
    s.retire_shift(early)
    s.shift("AM", LATER)
    assert s.windows(LATER - timedelta(days=1)) == ["AM"]
    assert s.windows(LATER) == ["AM"]


def test_a_shift_can_be_replaced_the_same_day_without_touching_the_past(sessions: Sessions) -> None:
    s = School(sessions)
    s.pattern("ALL", TODAY)
    first = s.shift("AM", TODAY)
    s.retire_shift(first)
    s.shift("AM", TODAY, start_time_local="09:00")
    assert [w["start_time_local"] for w in s.resolve(TODAY)["operating_windows"]] == ["09:00"]
    s.shift("PM", TODAY, start_time_local="13:00", end_time_local="17:00")
    assert sorted(s.windows(TODAY)) == ["AM", "PM"]  # different shifts run side by side
    s.shift("OLD", TODAY - timedelta(days=1), activate=409)  # never into the past


def test_retiring_on_the_first_day_honours_a_later_end_date(sessions: Sessions) -> None:
    s = School(sessions)
    s.pattern("ALL", TODAY)
    s.retire_shift(s.shift("AM", TODAY), LATER)
    assert s.windows(TODAY) == ["AM"]
    assert s.windows(LATER - timedelta(days=1)) == ["AM"]
    assert s.windows(LATER) == ["SCHOOL_DEFAULT"]
