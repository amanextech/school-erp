"""SCH-FE-027-R1 (L-6): a Campus working pattern belongs to the School-Campus assignment it was set up under.

Ending, cancelling or re-recording the assignment never carries the pattern into another period. Past days keep
what governed them; nothing is deleted or rewritten.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_sch027_historical_calendar import Hist, day, iso

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def start(sessions: Sessions, label: str, *, assigned_from: int = -30) -> tuple[Hist, int, dict]:
    """A School holding one Campus, with a School-wide pattern that works every day."""
    h = Hist(sessions, label)
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(assigned_from)))
    return h, h.env.tenant.campuses[0].id, h.pattern("ALL", day(0))


def end_at(sessions: Sessions, h: Hist, when: int) -> None:
    sup.sql(sessions, "UPDATE school_campus_assignment SET ends_on = :d WHERE school_id = :s AND ends_on IS NULL",
            d=day(when), s=h.env.s1.id)


def governs(h: Hist, offset: int, campus: int) -> int:
    return h.resolve(day(offset), campus_id=campus)["working_pattern_id"]


def listed(h: Hist, code: str) -> dict:
    return next(p for p in h.env.get("/working-patterns")["items"] if p["pattern_code"] == code)


@pytest.mark.parametrize("gap", [20, 0], ids=["after_a_gap", "back_to_back"])
def test_reassignment_does_not_bring_back_the_earlier_pattern(sessions: Sessions, gap: int) -> None:
    h, campus, school_wide = start(sessions, f"RA{gap}")
    mine = h.pattern("WEST", day(0), campus_id=campus, weekdays=["MON"])
    assert governs(h, 10, campus) == mine["id"]

    end_at(sessions, h, 20)
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(20 + gap)))

    assert governs(h, 10, campus) == mine["id"]  # the original period keeps it
    if gap:
        h.env.get("/working-day-resolution", expect=409, target_date=iso(day(30)), campus_id=campus)
        assert h.resolve(day(30))["working_pattern_id"] == school_wide["id"]
    assert governs(h, 45, campus) == school_wide["id"]
    row = listed(h, "WEST")
    assert (row["status"], row["effective_to"]) == ("ACTIVE", None)  # history is not rewritten
    assert (row["assignment_state"], row["assignment_ends_on"]) == ("CURRENT", iso(day(20)))
    assert row["superseded_by_reassignment"] is True
    assert listed(h, "ALL")["assignment_state"] is None


def test_the_new_assignment_takes_its_own_explicit_pattern(sessions: Sessions) -> None:
    h, campus, _ = start(sessions, "RAX")
    old = h.pattern("WEST", day(0), campus_id=campus, weekdays=["MON"])
    end_at(sessions, h, 20)
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(40)))

    # The earlier record is still ACTIVE and open-ended; it must not block the new configuration.
    new = h.pattern("WEST2", day(45), campus_id=campus, weekdays=["TUE"])
    assert governs(h, 60, campus) == new["id"]
    assert governs(h, 10, campus) == old["id"]
    assert listed(h, "WEST2")["superseded_by_reassignment"] is False
    assert listed(h, "WEST2")["assignment_state"] == "UPCOMING"
    # Overlap within one assignment period is still refused.
    dup = h.pattern("WEST3", day(50), campus_id=campus, activate=False)
    h.env.post(f"/working-patterns/{dup['id']}/activate", {"expected_row_version": dup["row_version"]}, 409)


def test_a_cancelled_and_re_recorded_assignment_does_not_revive_its_patterns(sessions: Sessions) -> None:
    h = Hist(sessions, "RAC")
    record = sup.assign(sessions, h.env.tenant, 0, 0, iso(day(10)))
    campus = h.env.tenant.campuses[0].id
    school_wide = h.pattern("ALL", day(0))
    h.pattern("WEST", day(10), campus_id=campus, weekdays=["MON"])
    draft = h.pattern("LATER", day(100), campus_id=campus, activate=False)
    h.env.post(f"{h.env.org_url}/schools/{h.env.s1.id}/campus-assignments/{record.id}/cancel",
               {"expected_row_version": record.row_version}, 200, client=h.env.admin, headers=h.env.ha)
    assert listed(h, "WEST")["assignment_state"] == "NONE"
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(10)))

    assert governs(h, 15, campus) == school_wide["id"]
    assert listed(h, "WEST")["superseded_by_reassignment"] is True
    refused = h.env.post(f"/working-patterns/{draft['id']}/activate",
                         {"expected_row_version": draft["row_version"]}, 409)
    assert "earlier" in refused.json()["message"].lower(), refused.text
    fresh = h.pattern("WEST2", day(10), campus_id=campus, weekdays=["TUE"])
    assert governs(h, 15, campus) == fresh["id"]


def test_past_days_keep_the_pattern_of_the_assignment_that_has_ended(sessions: Sessions) -> None:
    h, campus, _ = start(sessions, "RAH", assigned_from=-90)
    mine = h.pattern("WEST", day(0), campus_id=campus, weekdays=["MON"])
    # It has been running for sixty days; the assignment ended twenty days ago and the Campus is back.
    sup.sql(sessions, "UPDATE school_working_pattern SET effective_from = :d WHERE id = :i", d=day(-60), i=mine["id"])
    end_at(sessions, h, -20)
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(-5)))

    assert governs(h, -40, campus) == mine["id"]
    assert governs(h, 0, campus) != mine["id"]
    assert listed(h, "WEST")["assignment_state"] == "ENDED"
    assert h.resolve(day(0), campus_id=campus)["resolution_source"] == "WORKING_PATTERN"


def test_without_any_school_pattern_the_setting_default_applies(sessions: Sessions) -> None:
    h = Hist(sessions, "RAD")
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(-30)))
    campus = h.env.tenant.campuses[0].id
    h.pattern("WEST", day(0), campus_id=campus, weekdays=["MON"])
    end_at(sessions, h, 20)
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(20)))
    assert h.resolve(day(30), campus_id=campus)["resolution_source"] == "SCHOOL_SETTING_DEFAULT"


def test_schools_sharing_a_campus_are_resolved_independently(sessions: Sessions) -> None:
    h, campus, school_wide = start(sessions, "RAS")
    sup.assign(sessions, h.env.tenant, 1, 0, iso(day(-30)))
    h.pattern("WEST", day(0), campus_id=campus, weekdays=["MON"])
    other_url = f"{h.env.org_url}/schools/{h.env.s2.id}"
    theirs = h.env.post(f"{other_url}/working-patterns",
                        {"pattern_code": "THEIRS", "name": "T", "pattern_type": "WEEKLY", "weekdays": ["FRI"],
                         "campus_id": campus, "effective_from": iso(day(0))}, 201, client=h.other, headers=h.ho).json()
    h.env.post(f"{other_url}/working-patterns/{theirs['id']}/activate",
               {"expected_row_version": theirs["row_version"]}, 200, client=h.other, headers=h.ho)
    end_at(sessions, h, 20)  # School 1 only
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(20)))

    assert governs(h, 30, campus) == school_wide["id"]
    r = h.other.get(f"{other_url}/working-day-resolution", headers=h.ho,
                    params={"target_date": iso(day(30)), "campus_id": campus})
    assert r.status_code == 200 and r.json()["working_pattern_id"] == theirs["id"], r.text
    # Neither School's administrator reads the other's records.
    assert h.other.get(f"{h.env.base}/working-patterns", headers=h.ho).status_code in (403, 404)


@pytest.mark.parametrize("change", ["end", "cancel"])
def test_concurrent_assignment_change_and_activation_leave_nothing_applying_outside_it(
    sessions: Sessions, change: str
) -> None:
    h = Hist(sessions, f"RAT{change}")
    record = sup.assign(sessions, h.env.tenant, 0, 0, iso(day(10)))
    campus = h.env.tenant.campuses[0].id
    school_wide = h.pattern("ALL", day(0))
    draft = h.pattern("WEST", day(10), campus_id=campus, activate=False)
    url = f"{h.env.org_url}/schools/{h.env.s1.id}/campus-assignments/{record.id}/{change}"
    body = {"expected_row_version": record.row_version, **({"ends_on": iso(day(20))} if change == "end" else {})}
    with ThreadPoolExecutor(2) as pool:
        activation = pool.submit(h.env.post, f"/working-patterns/{draft['id']}/activate",
                                 {"expected_row_version": draft["row_version"]})
        changed = pool.submit(h.env.post, url, body, None, h.env.admin, h.env.ha)
        assert changed.result().status_code == 200, changed.result().text
        assert activation.result().status_code in (200, 404, 409), activation.result().text
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(30)))
    assert governs(h, 40, campus) == school_wide["id"]


def test_distinct_shifts_may_overlap_and_overnight_is_still_refused(sessions: Sessions) -> None:
    h, _, _ = start(sessions, "RAO")
    h.shift("ONE", day(0))
    h.shift("TWO", day(0))
    r = h.env.post("/shifts", {"shift_code": "NIGHT", "name": "N", "start_time_local": "22:00",
                               "end_time_local": "06:00", "effective_from": iso(day(0))})
    assert r.status_code in (400, 409, 422), r.text
