"""SCH-FE-027-R2: a Campus shift belongs to the School-Campus assignment it was set up under, like a Campus
working pattern (``test_sch027_campus_reassignment``). Nothing stored is moved, ended or deleted.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest

from app.academics import extended_service as ext_svc
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_sch027_campus_reassignment import end_at, start
from tests.test_sch027_historical_calendar import Hist, day, iso

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def codes(h: Hist, offset: int, campus: int, client=None, headers=None, url: str | None = None) -> set[str]:
    if client is None:
        return {w["shift_code"] for w in h.resolve(day(offset), campus_id=campus)["operating_windows"]}
    r = client.get(f"{url}/working-day-resolution", headers=headers,
                   params={"target_date": iso(day(offset)), "campus_id": campus})
    assert r.status_code == 200, r.text
    return {w["shift_code"] for w in r.json()["operating_windows"]}


def working(offset: int, step: int = 1) -> int:
    """The first Monday-to-Friday offset from ``offset``: a day without a pattern follows the School default."""
    while day(offset).weekday() > 4:
        offset += step
    return offset


def shift_row(h: Hist, code: str) -> dict:
    return next(s for s in h.env.get("/shifts")["items"] if s["shift_code"] == code)


def readiness(h: Hist) -> str:
    return next(r for r in h.env.get("/readiness")["rules"] if r["rule_id"] == "RDY-08")["status"]


@pytest.mark.parametrize("gap", [20, 0], ids=["after_a_gap", "back_to_back"])
def test_reassignment_does_not_bring_back_the_earlier_shift(sessions: Sessions, gap: int) -> None:
    h, campus, _ = start(sessions, f"SH{gap}")
    h.shift("WIDE", day(0))
    h.shift("WEST", day(0), campus_id=campus)
    assert codes(h, 10, campus) == {"WIDE", "WEST"}

    end_at(sessions, h, 20)
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(20 + gap)))

    assert codes(h, 19, campus) == {"WIDE", "WEST"}  # the last day of the original period keeps it
    assert codes(h, 20 + gap, campus) == {"WIDE"}  # the School-wide shift is untouched
    assert codes(h, 60, campus) == {"WIDE"}
    row = shift_row(h, "WEST")
    assert (row["status"], row["effective_to"]) == ("ACTIVE", None)  # history is not rewritten
    assert (row["assignment_state"], row["assignment_ends_on"]) == ("CURRENT", iso(day(20)))
    assert row["superseded_by_reassignment"] is True
    assert shift_row(h, "WIDE")["assignment_state"] is None


def test_the_new_assignment_takes_its_own_explicit_shift(sessions: Sessions) -> None:
    h, campus, _ = start(sessions, "SHX")
    old = h.shift("WEST", day(0), campus_id=campus)
    end_at(sessions, h, 20)
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(40)))
    h.env.post(f"/shifts/{old['id']}/retire", {"effective_to": iso(day(100)), "expected_row_version": old["row_version"]}, 200)

    # Same code and hours again: the earlier revision covers those dates on paper, but in another period.
    new = h.shift("WEST", day(45), campus_id=campus)
    assert new["revision_number"] == 2
    assert [w["shift_id"] for w in h.resolve(day(60), campus_id=campus)["operating_windows"]] == [new["id"]]
    assert [w["shift_id"] for w in h.resolve(day(10), campus_id=campus)["operating_windows"]] == [old["id"]]


def test_without_a_school_wide_shift_the_default_hours_apply(sessions: Sessions) -> None:
    h, campus, _ = start(sessions, "SHD")
    h.shift("WEST", day(0), campus_id=campus)
    end_at(sessions, h, 20)
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(20)))
    assert codes(h, 30, campus) == {"SCHOOL_DEFAULT"}


def test_a_cancelled_and_re_recorded_assignment_does_not_revive_its_shifts(sessions: Sessions) -> None:
    h = Hist(sessions, "SHC")
    record = sup.assign(sessions, h.env.tenant, 0, 0, iso(day(10)))
    campus = h.env.tenant.campuses[0].id
    h.pattern("ALL", day(0))
    h.shift("WEST", day(10), campus_id=campus)
    draft = h.shift("LATE", day(100), campus_id=campus, activate=False)
    h.env.post(f"{h.env.org_url}/schools/{h.env.s1.id}/campus-assignments/{record.id}/cancel",
               {"expected_row_version": record.row_version}, 200, client=h.env.admin, headers=h.env.ha)
    assert shift_row(h, "WEST")["assignment_state"] == "NONE"
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(10)))

    assert codes(h, 15, campus) == {"SCHOOL_DEFAULT"}
    assert shift_row(h, "WEST")["superseded_by_reassignment"] is True
    refused = h.env.post(f"/shifts/{draft['id']}/activate", {"expected_row_version": draft["row_version"]}, 409)
    assert "earlier" in refused.json()["message"].lower(), refused.text
    h.env.cm.patch(f"{h.env.base}/shifts/{draft['id']}", headers=h.env.hm,
                   json={"name": "Renamed", "expected_row_version": draft["row_version"]})
    assert shift_row(h, "LATE")["name"] == "LATE"  # editing a stale draft is refused too


def test_the_list_names_the_assignment_each_campus_record_belongs_to(sessions: Sessions) -> None:
    h = Hist(sessions, "SHI")
    first = sup.assign(sessions, h.env.tenant, 0, 0, iso(day(-30)))
    campus = h.env.tenant.campuses[0].id
    h.shift("WEST", day(0), campus_id=campus)
    h.pattern("WPAT", day(0), campus_id=campus)
    end_at(sessions, h, 20)
    second = sup.assign(sessions, h.env.tenant, 0, 0, iso(day(20)))
    h.shift("EAST", day(25), campus_id=campus)

    assert shift_row(h, "WEST")["assignment_id"] == first.id
    assert shift_row(h, "EAST")["assignment_id"] == second.id
    pattern = next(p for p in h.env.get("/working-patterns")["items"] if p["pattern_code"] == "WPAT")
    assert pattern["assignment_id"] == first.id


def test_past_days_keep_the_shift_of_the_assignment_that_has_ended(sessions: Sessions) -> None:
    h, campus, _ = start(sessions, "SHH", assigned_from=-90)
    mine = h.shift("WEST", day(0), campus_id=campus)
    h.started_ago("school_shift", mine, 60)
    end_at(sessions, h, -20)
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(-5)))

    assert codes(h, working(-21, -1), campus) == {"WEST"}
    assert codes(h, 0, campus) == {"SCHOOL_DEFAULT"}
    assert shift_row(h, "WEST")["assignment_state"] == "ENDED"


@pytest.mark.parametrize(("utc", "expected"), [
    (datetime(2026, 12, 31, 18, 29, tzinfo=timezone.utc), "CURRENT"),  # 23:59 IST on the last day
    (datetime(2026, 12, 31, 18, 30, tzinfo=timezone.utc), "ENDED"),  # 00:00 IST on the end date
])
def test_the_assignment_ends_at_midnight_in_india(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch, utc: datetime, expected: str
) -> None:
    h, campus, _ = start(sessions, f"SHZ{expected}")
    h.shift("WEST", day(0), campus_id=campus)
    sup.sql(sessions, "UPDATE school_shift SET effective_from = '2026-12-01' WHERE school_id = :s", s=h.env.s1.id)
    sup.sql(sessions, "UPDATE school_campus_assignment SET starts_on = '2026-11-01', ends_on = '2027-01-01'"
                      " WHERE school_id = :s", s=h.env.s1.id)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return utc.astimezone(tz)

    monkeypatch.setattr(ext_svc, "datetime", Clock)
    assert shift_row(h, "WEST")["assignment_state"] == expected


def test_schools_sharing_a_campus_keep_their_own_shifts(sessions: Sessions) -> None:
    h, campus, _ = start(sessions, "SHS")
    sup.assign(sessions, h.env.tenant, 1, 0, iso(day(-30)))
    h.shift("WEST", day(0), campus_id=campus)
    other_url = f"{h.env.org_url}/schools/{h.env.s2.id}"
    theirs = h.env.post(f"{other_url}/shifts",
                        {"shift_code": "THEIRS", "name": "T", "start_time_local": "09:00", "end_time_local": "11:00",
                         "campus_id": campus, "effective_from": iso(day(0))}, 201, client=h.other, headers=h.ho).json()
    h.env.post(f"{other_url}/shifts/{theirs['id']}/activate",
               {"expected_row_version": theirs["row_version"]}, 200, client=h.other, headers=h.ho)
    end_at(sessions, h, 20)  # School 1 only
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(20)))

    assert codes(h, 30, campus) == {"SCHOOL_DEFAULT"}
    assert codes(h, working(30), campus, h.other, h.ho, other_url) == {"THEIRS"}
    assert h.other.get(f"{h.env.base}/shifts", headers=h.ho).status_code in (403, 404)


@pytest.mark.parametrize("change", ["end", "cancel"])
def test_concurrent_assignment_change_and_activation_leave_no_shift_outside_it(
    sessions: Sessions, change: str
) -> None:
    h = Hist(sessions, f"SHT{change}")
    record = sup.assign(sessions, h.env.tenant, 0, 0, iso(day(10)))
    campus = h.env.tenant.campuses[0].id
    h.pattern("ALL", day(0))
    draft = h.shift("WEST", day(10), campus_id=campus, activate=False)
    url = f"{h.env.org_url}/schools/{h.env.s1.id}/campus-assignments/{record.id}/{change}"
    body = {"expected_row_version": record.row_version, **({"ends_on": iso(day(20))} if change == "end" else {})}
    with ThreadPoolExecutor(2) as pool:
        activation = pool.submit(h.env.post, f"/shifts/{draft['id']}/activate",
                                 {"expected_row_version": draft["row_version"]})
        changed = pool.submit(h.env.post, url, body, None, h.env.admin, h.env.ha)
        assert changed.result().status_code == 200, changed.result().text
        assert activation.result().status_code in (200, 404, 409), activation.result().text
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(30)))
    assert codes(h, 40, campus) == {"SCHOOL_DEFAULT"}


def test_readiness_ignores_a_shift_left_from_an_earlier_assignment(sessions: Sessions) -> None:
    h = Hist(sessions, "SHR")
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(-90)))
    campus = h.env.tenant.campuses[0].id
    mine = h.shift("WEST", day(0), campus_id=campus)
    h.started_ago("school_shift", mine, 60)
    assert readiness(h) == "COMPLETE"

    end_at(sessions, h, -20)
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(-20)))
    assert readiness(h) == "NOT_STARTED"


def test_rollover_carries_nothing_over_from_an_earlier_assignment(sessions: Sessions) -> None:
    h = Hist(sessions, "SHY")
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(-200)))
    campus = h.env.tenant.campuses[0].id
    cfg = h.env.config("SHYCFG", day(-200))
    source = h.year("SRC", day(-100), day(200), cfg["id"])
    h.env.lifecycle(source["id"], "ACTIVATE")
    mine = h.pattern("WPAT", day(0), campus_id=campus, academic_year_id=source["id"])
    h.shift("WEST", day(0), campus_id=campus)

    def preview() -> dict:
        return h.env.post("/academic-rollovers/preview", {
            "source_academic_year_id": source["id"], "destination_year_code": "DST", "destination_year_name": "Next",
            "destination_starts_on": iso(day(201)), "destination_ends_on": iso(day(500)),
            "destination_config_code": "DSTCFG", "destination_config_name": "Next",
            "selected_categories": ["CONFIG_HIERARCHY", "WORKING_PATTERNS"],
        }, 200).json()

    before = preview()
    assert before["eligible_counts"]["working_patterns_year_specific"] == 1
    assert before["eligible_counts"]["reusable_active_shifts"] == 1

    h.started_ago("school_working_pattern", mine, 60)
    end_at(sessions, h, -20)
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(-20)))

    after = preview()
    assert after["eligible_counts"]["working_patterns_year_specific"] == 0
    assert after["eligible_counts"]["reusable_active_shifts"] == 0
    assert [s["reason"] for s in after["skipped_associations"] if s["source_id"] == mine["id"]] == [
        "EARLIER_CAMPUS_ASSIGNMENT"
    ]
