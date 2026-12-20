"""SCH-027: historical onboarding, draft-year preparation, retirement, Campus reassignment and time zones.

Complements ``test_sch027_history_integrity`` (effective dates, abandoned years, shift revisions).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from app.audit.models import AuditEvent
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import _actor
from tests.test_residual_003_remediation import SCHOOL_PERMS, Env, iso
from tests.test_sch027_history_integrity import institutional_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

TODAY = institutional_today()
WEEK = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
ADMINISTER = SCHOOL_PERMS + ("school.administer",)


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


class Hist:
    def __init__(self, sessions: Sessions, label: str) -> None:
        self.sessions = sessions
        self.env = Env(sessions, label, ADMINISTER)  # a School administrator
        _, self.plain, self.hp = _actor(sessions, self.env.tenant, f"{label}_pl".lower(), SCHOOL_PERMS, self.env.s1)
        _, self.other, self.ho = _actor(sessions, self.env.tenant, f"{label}_ot".lower(), ADMINISTER, self.env.s2)

    # records ------------------------------------------------------------------------------------
    def pattern(self, code: str, start: date, end: date | None = None, *, activate: bool = True, status: int = 201,
                client=None, headers=None, **extra) -> dict:
        body = {"pattern_code": code, "name": code, "pattern_type": "WEEKLY", "weekdays": WEEK,
                "effective_from": iso(start), **({"effective_to": iso(end)} if end else {}), **extra}
        r = self.env.post("/working-patterns", body, status, client=client, headers=headers)
        row = r.json()
        if status == 201 and activate:
            row = self.env.post(f"/working-patterns/{row['id']}/activate",
                                {"expected_row_version": row["row_version"]}, 200).json()
        return row

    def history(self, code: str, start: date, end: date | None, *, activate: bool = True, status: int = 201,
                reason: str | None = "Recorded from the paper register", client=None, headers=None, **extra) -> dict:
        extra = {"historical": True, **({"historical_reason": reason} if reason else {}), **extra}
        return self.pattern(code, start, end, activate=activate, status=status, client=client, headers=headers, **extra)

    def shift(self, code: str, start: date, end: date | None = None, *, activate: bool = True, status: int = 201,
              **extra) -> dict:
        body = {"shift_code": code, "name": code, "start_time_local": "08:00", "end_time_local": "12:00",
                "effective_from": iso(start), **({"effective_to": iso(end)} if end else {}), **extra}
        r = self.env.post("/shifts", body, status)
        row = r.json()
        if status == 201 and activate:
            row = self.env.post(f"/shifts/{row['id']}/activate", {"expected_row_version": row["row_version"]}, 200).json()
        return row

    def resolve(self, when: date, **params) -> dict:
        return self.env.get("/working-day-resolution", target_date=iso(when), **params)

    def started_ago(self, table: str, row: dict, days: int) -> None:
        """An operational record that has been in force for some days (no service accepts a past start)."""
        sup.sql(self.sessions, f"UPDATE {table} SET effective_from = :d WHERE id = :i", d=day(-days), i=row["id"])

    def version(self, table: str, ident: int) -> int:
        return sup.sql(self.sessions, f"SELECT row_version FROM {table} WHERE id = :i", i=ident)[0][0]

    def audit(self, action: str, subject_id: int) -> list[dict]:
        with self.sessions() as db:
            return [e.changes_json for e in db.scalars(
                select(AuditEvent).where(AuditEvent.action_code == action, AuditEvent.subject_id == subject_id))]

    def year(self, code: str, start: date, end: date, config_id: int) -> dict:
        return self.env.year(code, start, end, config_id)


# -- historical onboarding ---------------------------------------------------------------------


def test_history_is_recorded_by_an_administrator_with_a_valid_window(sessions: Sessions) -> None:
    h = Hist(sessions, "H1")
    start, end, inside = day(-100), day(-50), day(-70)

    # Recording the past is an administrator's act, not implied by the permission to configure.
    h.history("OLD", start, end, status=403, client=h.plain, headers=h.hp)
    # It needs a reason, an end, and must lie wholly in the past.
    h.history("OLD", start, end, reason=None, status=422)
    h.history("OLD", start, None, status=422)
    h.history("OLD", start, day(+3), status=409)
    h.pattern("NOTHIST", day(5), day(9), status=422, historical_reason="not history")  # reason without the flag

    draft = h.history("OLD", start, end, activate=False)
    assert (draft["is_historical"], draft["status"]) == (True, "DRAFT")
    assert draft["historical_reason"] == "Recorded from the paper register"
    before = h.resolve(inside)
    assert before["resolution_source"] == "SCHOOL_SETTING_DEFAULT" and before["from_historical_record"] is False

    # A drafted historical record cannot be activated by someone who may only configure.
    h.env.post(f"/working-patterns/{draft['id']}/activate", {"expected_row_version": draft["row_version"]}, 403,
               client=h.plain, headers=h.hp)
    done = h.env.post(f"/working-patterns/{draft['id']}/activate", {"expected_row_version": draft["row_version"]}, 200).json()
    assert (done["status"], done["is_historical"]) == ("RETIRED", True)  # it has ended, so never ACTIVE

    after = h.resolve(inside)
    assert (after["resolution_source"], after["working_pattern_id"], after["from_historical_record"]) == (
        "WORKING_PATTERN", draft["id"], True)
    assert h.resolve(end)["resolution_source"] == "SCHOOL_SETTING_DEFAULT"  # exclusive end
    assert h.resolve(day(-101))["resolution_source"] == "SCHOOL_SETTING_DEFAULT"
    # Recorded, and told apart from prospective change, in the audit trail.
    assert h.audit("school_working_pattern.created", draft["id"])[0]["is_historical"] is True
    assert h.audit("school_working_pattern.historical_recorded", draft["id"])

    # The database refuses an "active" historical record whatever any code path does.
    with pytest.raises(DBAPIError):
        sup.sql(sessions, "UPDATE school_working_pattern SET status = 'ACTIVE' WHERE id = :i", i=draft["id"])
    # It is recorded history: it cannot be retired like an operational record.
    h.env.post(f"/working-patterns/{draft['id']}/retire",
               {"expected_row_version": h.version("school_working_pattern", draft["id"])}, 409)


def test_history_can_never_reach_dates_an_operational_record_governed(sessions: Sessions) -> None:
    h = Hist(sessions, "H2")
    live = h.pattern("LIVE", day(0))
    h.started_ago("school_working_pattern", live, 10)
    # Overlapping the period the School has been operating on is refused; ending before it is fine.
    h.history("EARLY", day(-30), day(-5), status=409)
    ok = h.history("EARLY", day(-30), day(-10))
    assert ok["status"] == "RETIRED"
    assert h.resolve(day(-8))["working_pattern_id"] == live["id"]  # the operational record still governs
    # Two histories of one scope cannot both claim the same dates.
    clash = h.history("CLASH", day(-40), day(-20), activate=False)
    h.env.post(f"/working-patterns/{clash['id']}/activate", {"expected_row_version": clash["row_version"]}, 409)
    # A prospective record still cannot take effect in the past.
    late = h.pattern("LATE", day(-3), activate=False)
    h.env.post(f"/working-patterns/{late['id']}/activate", {"expected_row_version": late["row_version"]}, 409)


def test_history_correction_is_authorised_audited_and_isolated(sessions: Sessions) -> None:
    h = Hist(sessions, "H3")
    rec = h.history("FIX", day(-90), day(-60))
    url = f"/working-patterns/{rec['id']}/void-historical"
    body = {"expected_row_version": rec["row_version"], "change_reason": "Wrong weekdays in the register"}

    h.env.post(url, body, 403, client=h.plain, headers=h.hp)  # configure-only permission is not enough
    r = h.other.post(f"{h.env.base}{url}", headers=h.ho, json=body)  # another School's administrator
    assert r.status_code in (403, 404), r.text
    h.env.post(url, body | {"change_reason": "  "}, 422)
    h.env.post(url, body | {"expected_row_version": rec["row_version"] + 5}, 409)
    voided = h.env.post(url, body, 200).json()
    assert voided["status"] == "CANCELLED" and voided["is_historical"] is True
    events = h.audit("school_working_pattern.historical_voided", rec["id"])
    assert events and events[0]["correction_reason"] == "Wrong weekdays in the register"
    assert events[0]["before"]["status"] == "RETIRED"
    h.env.post(url, body | {"expected_row_version": voided["row_version"]}, 409)  # already withdrawn
    assert h.resolve(day(-70))["resolution_source"] == "SCHOOL_SETTING_DEFAULT"

    # The corrected record replaces it under the same code as a new revision.
    fixed = h.history("FIX", day(-90), day(-60), weekdays=["MON"])
    assert fixed["revision_number"] == 2 and fixed["status"] == "RETIRED"
    # Only recorded history is corrected this way: an operational record is retired instead.
    live = h.pattern("OPS", day(1))
    h.env.post(f"/working-patterns/{live['id']}/void-historical",
               {"expected_row_version": live["row_version"], "change_reason": "try"}, 409)


def test_historical_shift_is_recorded_and_corrected(sessions: Sessions) -> None:
    h = Hist(sessions, "H4")
    h.env.post("/shifts", {"shift_code": "MORN", "name": "Morning", "start_time_local": "08:00",
                           "end_time_local": "12:00", "effective_from": iso(day(-50)),
                           "effective_to": iso(day(-20)), "historical": True, "historical_reason": "Register"},
               403, client=h.plain, headers=h.hp)
    h.history("ALLDAYS", day(-60), day(-10))  # so every date in the window is a working day
    rec = h.shift("MORN", day(-50), day(-20), historical=True, historical_reason="Register")
    assert (rec["status"], rec["is_historical"]) == ("RETIRED", True)
    windows = h.resolve(day(-30))["operating_windows"]
    assert [w["shift_code"] for w in windows] == ["MORN"]
    h.shift("NOEND", day(-50), None, status=422, historical=True, historical_reason="Register")
    voided = h.env.post(f"/shifts/{rec['id']}/void-historical",
                        {"expected_row_version": rec["row_version"], "change_reason": "Wrong hours"}, 200).json()
    assert voided["status"] == "CANCELLED"
    assert h.audit("school_shift.historical_voided", rec["id"])
    assert [w["shift_code"] for w in h.resolve(day(-30))["operating_windows"]] == ["SCHOOL_DEFAULT"]


# -- draft academic years -----------------------------------------------------------------------


def test_a_draft_year_can_be_prepared_without_touching_the_current_one(sessions: Sessions) -> None:
    h = Hist(sessions, "H5")
    cfg = h.env.config("H5CFG", day(-200))
    base = h.pattern("ALL", day(0))
    soon = day(8)
    year = h.year("NEXT", day(-60), day(200), cfg["id"])  # DRAFT
    h.env.post(f"/academic-years/{year['id']}/calendar-entries",
               {"title": "Founders day", "entry_type": "HOLIDAY", "starts_on": iso(soon), "ends_on": iso(soon),
                "is_working_day": False}, 201)
    sunday_only = h.pattern("SUNDAYS", day(0), activate=True, weekdays=["SUN"], academic_year_id=year["id"])
    assert sunday_only["status"] == "ACTIVE"

    # Nothing the draft holds changes what the School resolves today ...
    live = h.resolve(soon)
    assert (live["resolution_source"], live["working_pattern_id"]) == ("WORKING_PATTERN", base["id"])
    # ... but it can be previewed by naming the year.
    preview = h.resolve(soon, academic_year_id=year["id"])
    assert (preview["resolution_source"], preview["is_working_day"]) == ("CALENDAR_EXCEPTION", False)
    assert h.resolve(day(1), academic_year_id=year["id"])["working_pattern_id"] == sunday_only["id"]

    # Taking effect follows the year's own lifecycle.
    h.env.lifecycle(year["id"], "ACTIVATE")
    now = h.resolve(soon)
    assert (now["resolution_source"], now["is_working_day"]) == ("CALENDAR_EXCEPTION", False)
    assert h.resolve(day(1))["working_pattern_id"] == sunday_only["id"]


# -- retirement ----------------------------------------------------------------------------------


def test_a_scheduled_retirement_can_be_brought_forward_but_never_pushed_back(sessions: Sessions) -> None:
    h = Hist(sessions, "H6")
    p = h.pattern("TIMED", day(0))
    url = f"/working-patterns/{p['id']}/retire"

    def retire(end: date | None, status: int) -> dict:
        body = {"expected_row_version": h.version("school_working_pattern", p["id"])}
        if end:
            body["effective_to"] = iso(end)
        return h.env.post(url, body, status).json()

    retire(day(-1), 422)  # the past is preserved
    first = retire(day(20), 200)
    assert (first["status"], first["effective_to"]) == ("RETIRED", iso(day(20)))
    assert h.resolve(day(15))["resolution_source"] == "WORKING_PATTERN"
    retire(day(30), 422)  # never later
    retire(day(20), 422)  # nor the same
    sooner = retire(day(10), 200)
    assert sooner["effective_to"] == iso(day(10)) and sooner["status"] == "RETIRED"
    assert h.resolve(day(15))["resolution_source"] == "SCHOOL_SETTING_DEFAULT"
    assert h.resolve(day(5))["resolution_source"] == "WORKING_PATTERN"
    retire(day(-1), 422)
    ended = retire(day(0) + timedelta(days=1), 200)  # may end as early as tomorrow; nothing is rewritten
    assert ended["effective_to"] == iso(day(1))
    retire(None, 422)  # bringing a scheduled end forward needs the new date

    # A record that has not started is withdrawn outright when retired without a date, as before.
    q = h.pattern("OPEN", day(3), weekdays=["MON"])
    done = h.env.post(f"/working-patterns/{q['id']}/retire", {"expected_row_version": q["row_version"]}, 200).json()
    assert done["status"] == "CANCELLED"


def test_a_draft_can_have_its_end_campus_and_year_cleared(sessions: Sessions) -> None:
    h = Hist(sessions, "H7")
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(-30)))
    campus = h.env.tenant.campuses[0].id
    draft = h.pattern("CLR", day(5), day(40), activate=False, campus_id=campus)
    assert draft["effective_to"] is not None and draft["campus_id"] == campus
    cleared = h.env.cm.patch(f"{h.env.base}/working-patterns/{draft['id']}", headers=h.env.hm, json={
        "expected_row_version": draft["row_version"], "clear_effective_to": True, "clear_campus": True})
    assert cleared.status_code == 200, cleared.text
    body = cleared.json()
    assert body["effective_to"] is None and body["campus_id"] is None
    contradictory = h.env.cm.patch(f"{h.env.base}/working-patterns/{draft['id']}", headers=h.env.hm, json={
        "expected_row_version": body["row_version"], "effective_to": iso(day(60)), "clear_effective_to": True})
    assert contradictory.status_code == 422
    # A historical record must keep its end.
    rec = h.history("HK", day(-50), day(-40), activate=False)
    refused = h.env.cm.patch(f"{h.env.base}/working-patterns/{rec['id']}", headers=h.env.hm, json={
        "expected_row_version": rec["row_version"], "clear_effective_to": True})
    assert refused.status_code == 422


# -- Campus applicability and reassignment ---------------------------------------------------------


def test_a_campus_pattern_follows_the_campus_through_reassignment(sessions: Sessions) -> None:
    h = Hist(sessions, "H8")
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(-30)))
    campus = h.env.tenant.campuses[0].id
    base = h.pattern("ALL", day(0))
    mine = h.pattern("WEST", day(0), campus_id=campus, weekdays=["MON"])
    assert h.resolve(day(10), campus_id=campus)["working_pattern_id"] == mine["id"]  # Campus beats School

    # The Campus leaves the School for a while, then returns.
    sup.sql(sessions, "UPDATE school_campus_assignment SET ends_on = :d WHERE school_id = :s", d=day(20), s=h.env.s1.id)
    sup.assign(sessions, h.env.tenant, 0, 0, iso(day(40)))
    assert h.resolve(day(10), campus_id=campus)["working_pattern_id"] == mine["id"]
    gap = h.env.get("/working-day-resolution", expect=409, target_date=iso(day(30)), campus_id=campus)
    assert gap.status_code == 409  # not assigned on that date: nothing is guessed
    # The School-wide pattern is unaffected by the gap.
    assert h.resolve(day(30))["working_pattern_id"] == base["id"]
    # L-6, Product Owner decision (SCH-FE-027-R1): reassignment does not bring the earlier pattern back;
    # the School-wide pattern applies until the new assignment has its own.
    assert h.resolve(day(45), campus_id=campus)["working_pattern_id"] == base["id"]
    # A pattern cannot be written for a Campus the School does not hold on those dates.
    h.pattern("GAP", day(25), day(35), campus_id=campus, status=409)


# -- time zones --------------------------------------------------------------------------------------


def _zone_whose_date_differs_from_utc() -> tuple[str, date]:
    utc_today = datetime.now(timezone.utc).date()
    for zone in ("Pacific/Kiritimati", "Pacific/Pago_Pago"):
        local = datetime.now(ZoneInfo(zone)).date()
        if local != utc_today:
            return zone, local
    raise AssertionError("one of the two extreme zones always differs from UTC")


def test_effective_dates_follow_the_schools_local_date(sessions: Sessions) -> None:
    h = Hist(sessions, "H9")
    zone, local_today = _zone_whose_date_differs_from_utc()
    sup.sql(sessions, "UPDATE school SET timezone = :z WHERE id = :i", z=zone, i=h.env.s1.id)

    # Today (School-local) is in force; yesterday (School-local) is already history.
    ok = h.pattern("TODAYS", local_today)
    assert ok["status"] == "ACTIVE"
    stale = h.pattern("YESTERDAYS", local_today - timedelta(days=1), activate=False)
    h.env.post(f"/working-patterns/{stale['id']}/activate", {"expected_row_version": stale["row_version"]}, 409)
    # History may end today (School-local), not after it.
    sup.sql(sessions, "UPDATE school_working_pattern SET effective_from = :d WHERE id = :i",
            d=local_today - timedelta(days=40), i=ok["id"])
    h.history("PAST", local_today - timedelta(days=80), local_today - timedelta(days=40))
    h.history("TOOLATE", local_today - timedelta(days=80), local_today - timedelta(days=39), status=409)
    assert h.resolve(local_today)["timezone"] == zone


# -- calendar JSON is descriptive only -------------------------------------------------------------


@pytest.mark.parametrize(
    "settings",
    [
        {"working_days": ["MON"]},
        {"Working_Days": ["MON"]},
        {" day-start-time ": "09:00"},
        {"display": {"nested": {"SHIFTS": []}}},
        {"notes": [{"working pattern": "x"}]},
    ],
)
def test_calendar_settings_cannot_smuggle_schedule_authority(sessions: Sessions, settings: dict) -> None:
    h = Hist(sessions, "H10")
    cfg = h.env.config("H10CFG", day(-200))
    body = {"year_code": "J", "name": "J", "starts_on": iso(day(-60)), "ends_on": iso(day(200)),
            "academic_config_id": cfg["id"], "calendar_settings_json": settings}
    assert h.env.post("/academic-years", body, 422).status_code == 422
    body["calendar_settings_json"] = {"display_colour": "blue", "notes": {"term": "two"}}
    assert h.env.post("/academic-years", body, 201).status_code == 201
