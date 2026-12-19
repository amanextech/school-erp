"""STU-IMPL-004: academic enrollment, placement and year history (STU-006). Synthetic data; HTTP-level
plus direct SQL for database guarantees. Acceptance criteria AC-01 .. AC-25 are named in the docstrings."""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.audit.models import AuditEvent
from app.authz.permissions import SUPPORT_GRANTABLE
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_003_remediation import iso
from tests.test_student_register import TODAY, _one
from tests.test_students_foundation import World as _World
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

BASE = ("student.view", "student.manage")
MANAGE = BASE + ("student_enrollment.view", "student_enrollment.manage")
ALL = MANAGE + ("student_enrollment.history", "student_placement.manage")


def _sql(w, statement: str, **values):
    return sup.sql(w.sessions, statement, **values)


class E(_World):
    """A school with a configuration, structures and three consecutive years; a second school with its own."""

    def __init__(self, sessions: Sessions) -> None:
        super().__init__(sessions)
        p = sup.make_principal
        self.people["reg"] = p(sessions, self.t, "ereg", 0, permissions=ALL)
        self.people["manager"] = p(sessions, self.t, "emanager", 0, permissions=MANAGE)
        self.people["viewer"] = p(sessions, self.t, "eviewer", 0, permissions=BASE + ("student_enrollment.view",))
        self.people["hist"] = p(sessions, self.t, "ehist", 0,
                                permissions=BASE + ("student_enrollment.view", "student_enrollment.history"))
        self.people["placer"] = p(sessions, self.t, "eplacer", 0,
                                  permissions=BASE + ("student_enrollment.view", "student_placement.manage"))
        self.people["s1reg"] = p(sessions, self.t, "es1reg", 1, permissions=ALL)
        self.cfg, self.c9, self.c11, self.sections, self.streams = self._structures(self.s0, "A")
        self.y0 = self.year("Y0", -400, -201)
        self.y1 = self.year("Y1", -200, 165)
        self.y2 = self.year("Y2", 166, 530)
        self.cfg1, self.s1_c9, *_ = self._structures(self.s1, "B")
        self.s1_year = self.year("S1Y", -100, 200, school=self.s1, config=self.cfg1)

    def api(self, method: str, path: str, school=None, who: str = "admin", **kw):
        return getattr(self.client(who), method)(self.url(school, path), **kw)

    def ok(self, method: str, path: str, school=None, status: int = 201, **kw) -> dict:
        r = self.api(method, path, school, **kw)
        assert r.status_code == status, f"{method} {path}: {r.status_code} {r.text}"
        return r.json()

    def _structures(self, school: int, tag: str):
        boards = {b["board_code"]: b for b in self.ok("get", "/academic-boards", school, 200)["items"]}
        template = boards["CBSE"]["templates"][0]["latest_version_id"]
        cfg = self.ok("post", "/academic-configs/from-template", school, json={
            "template_version_id": template, "config_code": f"CFG{tag}", "name": f"Config {tag}",
            "effective_from": iso(TODAY - timedelta(days=500))})
        d = f"/academic-configs/{cfg['id']}"
        level = self.ok("post", f"{d}/levels", school, json={"level_code": f"ZL{tag}", "name": "Level"})
        sci = self.ok("post", f"{d}/streams", school, json={"stream_code": f"ZSCI{tag}", "name": "Science"})
        com = self.ok("post", f"{d}/streams", school, json={"stream_code": f"ZCOM{tag}", "name": "Commerce"})
        c9 = self.ok("post", f"{d}/classes", school, json={"class_code": f"ZC9{tag}", "name": "Nine", "level_id": level["id"]})
        c11 = self.ok("post", f"{d}/classes", school, json={
            "class_code": f"ZC11{tag}", "name": "Eleven", "level_id": level["id"], "allows_streams": True})
        sections = {}
        for key, klass, stream in (("9A", c9, None), ("9B", c9, None), ("11S", c11, sci), ("11C", c11, com), ("11G", c11, None)):
            body = {"class_id": klass["id"], "section_code": key, "name": f"Section {key}"}
            if stream is not None:
                body["stream_id"] = stream["id"]
            sections[key] = self.ok("post", f"{d}/sections", school, json=body)["id"]
        return cfg["id"], c9["id"], c11["id"], sections, {"sci": sci["id"], "com": com["id"]}

    def year(self, code: str, start: int, end: int, school: int | None = None, config: int | None = None) -> int:
        school = self.s0 if school is None else school
        body = {"year_code": code, "name": code, "starts_on": iso(TODAY + timedelta(days=start)),
                "ends_on": iso(TODAY + timedelta(days=end)),
                "academic_config_id": config if config is not None else self.cfg}
        return self.ok("post", "/academic-years", school, json=body)["id"]

    def student(self, name: str = "Aarav Patel", back_days: int = 450, school=None) -> int:
        r = self.create("mgr" if school is None else "s1mgr", name=name, dob="2012-05-05", school=school)
        assert r.status_code == 201, r.text
        sid = r.json()["id"]
        # The record starts early enough to have been enrolled in earlier years.
        _sql(self, "UPDATE student_school_record SET started_on = :d WHERE student_id = :s",
             d=TODAY - timedelta(days=back_days), s=sid)
        return sid

    def enroll(self, sid, year=None, who="reg", school=None, **body):
        body = {"academic_year_id": self.y1 if year is None else year, **body}
        return self.client(who).post(self.url(school, f"/students/{sid}/enrollments"), json=body)

    def place(self, sid, eid, who="reg", school=None, **body):
        return self.client(who).post(self.url(school, f"/students/{sid}/enrollments/{eid}/placements"), json=body)

    def end(self, sid, eid, version, who="reg", **body):
        return self.client(who).post(self.url(suffix=f"/students/{sid}/enrollments/{eid}/end"),
                                     json={"expected_row_version": version, "reason": "Year completed", **body})

    def extra_client(self, person, tag):
        c = _client_for(self.sessions)
        c.cookies.set("school_erp_session", _bind_and_issue(self.sessions, person.user_id, tag))
        return c


def _day(offset: int) -> str:
    return iso(TODAY + timedelta(days=offset))


# --- FR-01, FR-02 / AC-01, AC-02, AC-03, AC-14, AC-19, AC-20, AC-21 -------------------------------------


def test_enrollment_checks_the_year_and_never_touches_identity_or_numbers(sessions: Sessions) -> None:
    """AC-01, AC-02, AC-03, AC-14, AC-19, AC-20, AC-21."""
    w = E(sessions)
    sid = w.student()
    numbers_before = (_one(sessions, "SELECT COUNT(*) FROM student_identifier"),
                      _one(sessions, "SELECT COUNT(*) FROM numbering_allocation"))
    r = w.enroll(sid, started_on=_day(-100), enrollment_reference="ENR-2026-001")
    assert r.status_code == 201, r.text
    body = r.json()
    rec = _sql(w, "SELECT id, school_id FROM student_school_record WHERE student_id = :s", s=sid)[0]
    assert (body["student_id"], body["student_school_record_id"], body["academic_year_id"]) == (sid, rec[0], w.y1)
    assert body["status"] == "ACTIVE" and body["ended_on"] is None and body["current_placement"] is None
    row = _sql(w, "SELECT school_id, config_id, created_by_user_id FROM student_enrollment")[0]
    assert tuple(row) == (w.s0, w.cfg, w.people["reg"].user_id)

    # AC-20 / AC-21: identity and numbering untouched.
    assert _one(sessions, "SELECT COUNT(*) FROM student") == 1
    assert _one(sessions, "SELECT id FROM student") == sid
    assert (_one(sessions, "SELECT COUNT(*) FROM student_identifier"),
            _one(sessions, "SELECT COUNT(*) FROM numbering_allocation")) == numbers_before

    # AC-19: a retry never makes a second active enrollment; the same reference is not reused.
    again = w.enroll(sid, started_on=_day(-100), enrollment_reference="ENR-2026-001")
    assert again.status_code == 409 and again.json()["code"] == "ENROLLMENT_EXISTS"
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment") == 1
    other = w.student("Bhavya Shah")
    clash = w.enroll(other, started_on=_day(-100), enrollment_reference="ENR-2026-001")
    assert clash.status_code == 409 and clash.json()["code"] == "ENROLLMENT_REFERENCE_TAKEN"

    # AC-02 / AC-03: an unknown year and another school's year are refused identically.
    ghost = w.enroll(other, year=987654)
    foreign = w.enroll(other, year=w.s1_year)
    assert ghost.status_code == foreign.status_code == 404
    strip = lambda r: {k: v for k, v in r.json().items() if k != "correlation_id"}  # noqa: E731
    assert strip(ghost) == strip(foreign)
    # AC-14: a closed year and a year with no configuration are not available.
    _sql(w, "UPDATE academic_year SET status = 'CLOSED' WHERE id = :y", y=w.y0)
    closed = w.enroll(other, year=w.y0, started_on=_day(-300))
    assert closed.status_code == 409 and closed.json()["code"] == "YEAR_NOT_OPEN"
    bare = w.ok("post", "/academic-years", json={"year_code": "BARE", "name": "Bare", "starts_on": _day(600),
                                                  "ends_on": _day(900)})["id"]
    unconfigured = w.enroll(other, year=bare, started_on=_day(601))
    assert unconfigured.status_code == 409 and unconfigured.json()["code"] == "YEAR_NOT_CONFIGURED"
    # Dates: inside the year and not before the student's record.
    assert w.enroll(other, started_on=_day(-300)).status_code == 422
    assert w.enroll(other, started_on=_day(200)).status_code == 422
    _sql(w, "UPDATE student_school_record SET started_on = :d WHERE student_id = :s", d=TODAY - timedelta(days=50), s=other)
    assert w.enroll(other, started_on=_day(-100)).status_code == 422
    assert w.enroll(other, started_on=_day(-40)).status_code == 201
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment") == 2


# --- FR-04, FR-05 / AC-04, AC-11, AC-12, AC-13, AC-17 --------------------------------------------------


def test_history_across_years_ending_and_the_school_record(sessions: Sessions) -> None:
    """AC-04, AC-11, AC-12, AC-13, AC-17, AC-20."""
    w = E(sessions)
    sid = w.student()
    first = w.enroll(sid, year=w.y0, started_on=_day(-390), placement={"class_id": w.c9, "section_id": w.sections["9A"]})
    assert first.status_code == 201, first.text
    f = first.json()
    assert f["current_placement"]["class_id"] == w.c9 and f["current_placement"]["effective_from"] == _day(-390)
    # Ending needs a reason; the date stays inside the year; the placement closes with it.
    assert w.client("reg").post(w.url(suffix=f"/students/{sid}/enrollments/{f['id']}/end"),
                                json={"expected_row_version": f["row_version"], "reason": " "}).status_code == 422
    assert w.end(sid, f["id"], f["row_version"], ended_on=_day(-100)).status_code == 422  # after the year's end
    assert w.end(sid, f["id"], f["row_version"], ended_on=_day(-500)).status_code == 422  # before it began
    ended = w.end(sid, f["id"], f["row_version"], ended_on=_day(-205))
    assert ended.status_code == 200, ended.text
    assert ended.json()["status"] == "ENDED" and ended.json()["ended_on"] == _day(-205)
    rows = _sql(w, "SELECT status, effective_to FROM student_enrollment_placement WHERE enrollment_id = :e", e=f["id"])
    assert [tuple(r) for r in rows] == [("HISTORICAL", TODAY - timedelta(days=205))]
    # An ended enrollment is final.
    assert w.end(sid, f["id"], ended.json()["row_version"]).json()["code"] == "ENROLLMENT_ENDED"
    patch = w.client("reg").patch(w.url(suffix=f"/students/{sid}/enrollments/{f['id']}"),
                                  json={"expected_row_version": ended.json()["row_version"], "remarks": "late"})
    assert patch.status_code == 409 and patch.json()["code"] == "ENROLLMENT_ENDED"
    assert w.place(sid, f["id"], class_id=w.c9).status_code == 409

    # AC-17: the next enrollment may not overlap the earlier one.
    assert w.enroll(sid, year=w.y1, started_on=_day(-205)).status_code in (409, 422)
    second = w.enroll(sid, year=w.y1, started_on=_day(-190), placement={"class_id": w.c11, "section_id": w.sections["11S"]})
    assert second.status_code == 201, second.text
    # AC-04, AC-12: both years are on record, with their own placements.
    assert w.api("get", f"/students/{sid}/enrollments", who="reg").json()["items"][0]["id"] == second.json()["id"]
    history = w.api("get", f"/students/{sid}/enrollments?include_history=true", who="reg").json()["items"]
    assert [(h["academic_year_id"], h["status"]) for h in history] == [(w.y0, "ENDED"), (w.y1, "ACTIVE")]
    placements = w.api("get", f"/students/{sid}/enrollments/{f['id']}/placements", who="reg").json()["items"]
    assert [(p["class_id"], p["section_id"], p["status"]) for p in placements] == [(w.c9, w.sections["9A"], "HISTORICAL")]
    current = w.api("get", f"/students/{sid}/enrollments/current", who="reg").json()
    assert current["id"] == second.json()["id"] and current["current_placement"]["section_id"] == w.sections["11S"]
    assert w.api("get", f"/students/{sid}/enrollments?academic_year_id={w.y0}&include_history=true", who="reg").json()["items"][0]["id"] == f["id"]
    assert _one(sessions, "SELECT COUNT(*) FROM student") == 1 and _one(sessions, "SELECT id FROM student") == sid  # AC-20

    # AC-13: the school record cannot end under an active enrollment; once it has, history is readable
    # and nothing new can be enrolled.
    from app.db.transaction import service_transaction
    from app.errors import Conflict
    from app.students import service as svc

    ctx = sup.school_context(w.org, w.people["mgr"].user_id, w.s0)

    def end_record():
        with sessions() as s, service_transaction(s):
            return svc.end_school_record(s, ctx, w.org, w.s0, sid)

    with pytest.raises(Conflict):
        end_record()
    e2 = second.json()
    done = w.end(sid, e2["id"], e2["row_version"], ended_on=_day(-100))
    assert done.status_code == 200, done.text
    end_record()
    assert w.api("get", f"/students/{sid}/enrollments?include_history=true", who="reg").status_code == 200
    assert w.enroll(sid, year=w.y1, started_on=_day(-90)).status_code == 404  # no live record
    assert w.place(sid, e2["id"], class_id=w.c9).status_code == 404


# --- FR-03, FR-06 / AC-05, AC-06, AC-07, AC-08, AC-14, AC-17 -------------------------------------------


def test_placements_follow_the_school_structure(sessions: Sessions) -> None:
    """AC-05, AC-06, AC-14: only the year's own, active, coherent structures are accepted."""
    w = E(sessions)
    sid = w.student()
    e = w.enroll(sid, started_on=_day(-100)).json()
    ok = w.place(sid, e["id"], class_id=w.c11, section_id=w.sections["11S"])
    assert ok.status_code == 201, ok.text
    # The section fixes its stream.
    assert (ok.json()["stream_id"], ok.json()["effective_from"]) == (w.streams["sci"], _day(-100))
    cur = ok.json()

    def change(version, **body):
        return w.place(sid, e["id"], expected_placement_version=version, reason="correction", effective_from=_day(-50), **body)

    refusals = {
        "section of another class": dict(class_id=w.c9, section_id=w.sections["11S"]),
        "stream on a class without streams": dict(class_id=w.c9, stream_id=w.streams["sci"]),
        "section with a different stream": dict(class_id=w.c11, section_id=w.sections["11S"], stream_id=w.streams["com"]),
        "unknown class": dict(class_id=987654),
        "class of another school": dict(class_id=w.s1_c9),
        "unknown section": dict(class_id=w.c9, section_id=987654),
    }
    messages = set()
    for label, body in refusals.items():
        r = change(cur["row_version"], **body)
        assert r.status_code == 422, (label, r.status_code, r.text)
        messages.add(r.json()["message"].split(" is not available")[0])
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment_placement") == 1  # nothing was written
    # A section without a stream may carry an explicit stream of a class that allows streams.
    assert change(cur["row_version"], class_id=w.c11, section_id=w.sections["11G"], stream_id=w.streams["com"]).status_code == 201
    # Inactive structures are not available.
    _sql(w, "UPDATE academic_section SET status = 'INACTIVE' WHERE id = :i", i=w.sections["9B"])
    latest = w.api("get", f"/students/{sid}/enrollments/current", who="reg").json()["current_placement"]
    assert w.place(sid, e["id"], class_id=w.c9, section_id=w.sections["9B"], expected_placement_version=latest["row_version"],
                   reason="move", effective_from=_day(-20)).status_code == 422
    _sql(w, "UPDATE academic_class SET status = 'INACTIVE' WHERE id = :i", i=w.c9)
    assert w.place(sid, e["id"], class_id=w.c9, expected_placement_version=latest["row_version"],
                   reason="move", effective_from=_day(-20)).status_code == 422
    # A closed year no longer accepts placement changes.
    _sql(w, "UPDATE academic_year SET status = 'CLOSED' WHERE id = :y", y=w.y1)
    closed = w.place(sid, e["id"], class_id=w.c11, expected_placement_version=latest["row_version"],
                     reason="move", effective_from=_day(-20))
    assert closed.status_code == 409 and closed.json()["code"] == "YEAR_NOT_OPEN"


def test_campus_placement_follows_assignment_and_configuration(sessions: Sessions) -> None:
    """AC-05, AC-06: a campus must serve the school on that date and, where configured, the node."""
    w = E(sessions)
    sid = w.student()
    e = w.enroll(sid, started_on=_day(-100)).json()
    campus1, campus2 = w.t.campuses[0].id, w.t.campuses[1].id
    assert w.place(sid, e["id"], class_id=w.c9, campus_id=campus1).status_code == 422  # not assigned to the school
    w.ok("post", "/campus-assignments", json={"campus_id": campus1, "starts_on": _day(-400)})
    w.ok("post", "/campus-assignments", json={"campus_id": campus2, "starts_on": _day(-400)})
    w.ok("post", f"/academic-configs/{w.cfg}/campus-associations",
         json={"target_kind": "CLASS", "class_id": w.c9, "campus_id": campus1, "effective_from": _day(-400)})
    assert w.place(sid, e["id"], class_id=w.c9, campus_id=campus2).status_code == 422  # class is tied to campus 1
    placed = w.place(sid, e["id"], class_id=w.c9, campus_id=campus1)
    assert placed.status_code == 201 and placed.json()["campus_id"] == campus1, placed.text
    # A class with no configured campus accepts any campus assigned to the school.
    version = placed.json()["row_version"]
    moved = w.place(sid, e["id"], class_id=w.c11, campus_id=campus2, expected_placement_version=version,
                    reason="Moved to the senior campus", effective_from=_day(-60))
    assert moved.status_code == 201, moved.text


def test_placement_change_keeps_history_and_needs_authority(sessions: Sessions, app_engine) -> None:
    """AC-07, AC-08, AC-17: closed rows stay, the change is dated and justified, and authority is checked."""
    w = E(sessions)
    sid = w.student()
    e = w.enroll(sid, started_on=_day(-100)).json()
    first = w.place(sid, e["id"], class_id=w.c9, section_id=w.sections["9A"])
    assert first.status_code == 201, first.text
    f = first.json()
    attempt = dict(class_id=w.c9, section_id=w.sections["9B"], reason="Timetable balance", effective_from=_day(-40))
    # AC-08: only holders of the placement permission may change it.
    for who in ("viewer", "hist", "manager"):
        assert w.place(sid, e["id"], who=who, expected_placement_version=f["row_version"], **attempt).status_code == 403, who
    assert w.place(sid, e["id"], who="s1reg", school=w.s1, expected_placement_version=f["row_version"], **attempt).status_code == 404
    # The change needs the version seen, a reason, and a date after the current placement began.
    assert w.place(sid, e["id"], **attempt).status_code == 409  # no version
    stale = w.place(sid, e["id"], expected_placement_version=f["row_version"] + 5, **attempt)
    assert stale.status_code == 409
    assert w.place(sid, e["id"], expected_placement_version=f["row_version"], **{**attempt, "reason": None}).status_code == 422
    for bad in (_day(-100), _day(-101), _day(-150), _day(200)):
        r = w.place(sid, e["id"], expected_placement_version=f["row_version"], **{**attempt, "effective_from": bad})
        assert r.status_code in (409, 422), (bad, r.status_code)
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment_placement") == 1
    changed = w.place(sid, e["id"], expected_placement_version=f["row_version"], **attempt)
    assert changed.status_code == 201, changed.text
    again = w.place(sid, e["id"], expected_placement_version=f["row_version"], **attempt)  # same stale request replayed
    assert again.status_code == 409
    history = w.api("get", f"/students/{sid}/enrollments/{e['id']}/placements", who="reg").json()["items"]
    assert [(p["section_id"], p["status"], p["effective_from"], p["effective_to"]) for p in history] == [
        (w.sections["9A"], "HISTORICAL", _day(-100), _day(-41)),
        (w.sections["9B"], "CURRENT", _day(-40), None),
    ]
    assert history[0]["reason"] is None and history[1]["reason"] == "Timetable balance"
    # Closed rows cannot be edited by the application account.
    for statement in (
        "UPDATE student_enrollment_placement SET section_id = 1 WHERE status = 'HISTORICAL'",
        "DELETE FROM student_enrollment_placement",
        "DELETE FROM student_enrollment",
    ):
        with pytest.raises(OperationalError):
            with app_engine.begin() as connection:
                connection.execute(text(statement))


# --- FR-07 / AC-09, AC-10, AC-16 ----------------------------------------------------------------------


def test_parallel_requests_leave_one_active_enrollment_and_one_current_placement(sessions: Sessions) -> None:
    """AC-09, AC-10, AC-19: real parallel requests from separate sessions."""
    w = E(sessions)
    sid = w.student()
    clients = [w.extra_client(w.people["reg"], f"p{n}") for n in range(6)]

    def storm(make):
        barrier, out = threading.Barrier(len(clients)), []

        def go(client, n):
            barrier.wait(15)
            r = make(client, n)
            out.append((r.status_code, r.json().get("code") or r.json().get("message", "")[:40]))

        threads = [threading.Thread(target=go, args=(c, n)) for n, c in enumerate(clients)]
        [t.start() for t in threads]
        [t.join(60) for t in threads]
        return out

    created = storm(lambda c, n: c.post(w.url(suffix=f"/students/{sid}/enrollments"),
                                        json={"academic_year_id": w.y1, "started_on": _day(-100)}))
    assert sorted(code for code, _ in created).count(201) == 1 and {c for c, _ in created} <= {201, 409}, created
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE status = 'ACTIVE'") == 1
    eid = _one(sessions, "SELECT id FROM student_enrollment")
    first = w.place(sid, eid, class_id=w.c9, section_id=w.sections["9A"]).json()

    # Six simultaneous moves of the same placement, each from the version everybody saw: one wins.
    targets = [w.sections["9B"], w.sections["9A"]]
    moves = storm(lambda c, n: c.post(
        w.url(suffix=f"/students/{sid}/enrollments/{eid}/placements"),
        json={"class_id": w.c9, "section_id": targets[n % 2], "expected_placement_version": first["row_version"],
              "reason": "parallel", "effective_from": _day(-50 + n)}))
    assert sorted(code for code, _ in moves).count(201) == 1 and {c for c, _ in moves} <= {201, 409}, moves
    states = _sql(w, "SELECT status, COUNT(*) FROM student_enrollment_placement GROUP BY status ORDER BY 1")
    assert [tuple(s) for s in states] == [("CURRENT", 1), ("HISTORICAL", 1)]


def test_the_database_holds_ownership_uniqueness_and_dates(sessions: Sessions) -> None:
    """AC-09, AC-16, AC-17: guarantees that do not depend on the service."""
    w = E(sessions)
    a, b = w.student("Aarav Patel"), w.student("Bhavya Shah")
    ea = w.enroll(a, started_on=_day(-100)).json()
    w.place(a, ea["id"], class_id=w.c9, section_id=w.sections["9A"])
    rec_a, rec_b = (_one(sessions, "SELECT id FROM student_school_record WHERE student_id = :s", s=s) for s in (a, b))
    other_org = w.other.organization.id
    ins = ("INSERT INTO student_enrollment (organization_id, school_id, student_id, student_school_record_id,"
           " academic_year_id, config_id, status, started_on, activated_at)"
           " VALUES (:o, :s, :st, :r, :y, :c, 'ACTIVE', :d, UTC_TIMESTAMP())")
    good = dict(o=w.org, s=w.s0, st=b, r=rec_b, y=w.y1, c=w.cfg, d=TODAY - timedelta(days=90))
    with pytest.raises(IntegrityError):  # another trust cannot enrol this trust's student
        sup.sql(sessions, ins, **{**good, "o": other_org})
    with pytest.raises(IntegrityError):  # record, school and student must agree
        sup.sql(sessions, ins, **{**good, "s": w.s1})
    with pytest.raises(IntegrityError):
        sup.sql(sessions, ins, **{**good, "st": a})
    with pytest.raises(IntegrityError):  # the year belongs to another school
        sup.sql(sessions, ins, **{**good, "y": w.s1_year, "c": w.cfg1})
    with pytest.raises(IntegrityError):  # the configuration must be the year's
        sup.sql(sessions, ins, **{**good, "c": w.cfg1})
    with pytest.raises(IntegrityError):  # a second active enrollment for one record
        sup.sql(sessions, ins, **{**good, "st": a, "r": rec_a, "y": w.y2, "d": TODAY + timedelta(days=170)})
    with pytest.raises((IntegrityError, OperationalError)):  # ended without a date or reason
        sup.sql(sessions, "UPDATE student_enrollment SET status = 'ENDED' WHERE id = :e", e=ea["id"])
    with pytest.raises((IntegrityError, OperationalError)):  # ends before it began
        sup.sql(sessions, "UPDATE student_enrollment SET status = 'ENDED', ended_on = :d, end_reason = 'x' WHERE id = :e",
                d=TODAY - timedelta(days=200), e=ea["id"])
    pins = ("INSERT INTO student_enrollment_placement (organization_id, school_id, student_id, enrollment_id, config_id,"
            " class_id, section_id, effective_from, status) VALUES (:o, :s, :st, :e, :c, :k, :sec, :d, 'CURRENT')")
    base = dict(o=w.org, s=w.s0, st=a, e=ea["id"], c=w.cfg, k=w.c9, sec=None, d=TODAY - timedelta(days=30))
    with pytest.raises(IntegrityError):  # a second current placement
        sup.sql(sessions, pins, **base)
    sup.sql(sessions, "UPDATE student_enrollment_placement SET status = 'HISTORICAL', effective_to = effective_from", )
    with pytest.raises(IntegrityError):  # a section of another class
        sup.sql(sessions, pins, **{**base, "sec": w.sections["11S"]})
    with pytest.raises(IntegrityError):  # a class of another school's configuration
        sup.sql(sessions, pins, **{**base, "k": w.s1_c9})
    with pytest.raises(IntegrityError):  # another trust
        sup.sql(sessions, pins, **{**base, "o": other_org})
    with pytest.raises((IntegrityError, OperationalError)):  # current but closed, or historical but open
        sup.sql(sessions, "UPDATE student_enrollment_placement SET status = 'CURRENT' WHERE enrollment_id = :e", e=ea["id"])


# --- FR-10 / AC-15, AC-25 ------------------------------------------------------------------------------


def test_year_listing_filters_and_paginates(sessions: Sessions) -> None:
    """AC-15: only this school's matching enrollments; history needs history authority."""
    w = E(sessions)
    names = ["Aarav Patel", "Bhavya Shah", "Chitra Rao", "Dev Nair", "Esha Iyer"]
    plan = [("9A", w.c9), ("9A", w.c9), ("9B", w.c9), ("11S", w.c11), ("11C", w.c11)]
    ids = []
    for name, (section, klass) in zip(names, plan):
        sid = w.student(name)
        e = w.enroll(sid, started_on=_day(-100), placement={"class_id": klass, "section_id": w.sections[section]})
        assert e.status_code == 201, e.text
        ids.append((sid, e.json()["id"]))
    w.enroll(w.student("Farhan Qureshi"), started_on=_day(-100))  # enrolled, not yet placed
    path = f"/academic-years/{w.y1}/student-enrollments"
    listing = w.api("get", path, who="viewer").json()
    assert listing["total"] == 6 and len(listing["items"]) == 6
    by = lambda q: w.api("get", f"{path}?{q}", who="viewer").json()  # noqa: E731
    assert by(f"class_id={w.c9}")["total"] == 3 and by(f"class_id={w.c11}")["total"] == 2
    assert by(f"section_id={w.sections['9A']}")["total"] == 2
    assert by(f"stream_id={w.streams['sci']}")["total"] == 1
    page = by("limit=2&offset=4")
    assert page["total"] == 6 and len(page["items"]) == 2 and page["limit"] == 2 and page["offset"] == 4
    assert w.api("get", f"{path}?limit=500", who="viewer").status_code == 422
    # Ended enrollments are history: filtering to them needs the history permission.
    sid, eid = ids[0]
    row = w.api("get", f"/students/{sid}/enrollments/current", who="reg").json()
    assert w.end(sid, eid, row["row_version"], ended_on=_day(-90)).status_code == 200
    assert by("")["total"] == 5
    assert w.api("get", f"{path}?status=ENDED", who="viewer").status_code == 403
    assert w.api("get", f"{path}?status=ENDED", who="hist").json()["total"] == 1
    assert w.api("get", f"{path}?status=ALL", who="hist").json()["total"] == 6
    assert w.api("get", f"{path}?status=BOGUS", who="hist").status_code == 422
    # Another school gets nothing of this school's year, and a student list never leaks names.
    assert w.api("get", path, who="s1reg", school=w.s1).status_code == 404
    assert "full_name" not in str(listing)


def test_authorization_tenancy_and_disclosure(sessions: Sessions) -> None:
    """AC-08, AC-16, AC-25: each operation names its permission; refusals reveal nothing."""
    w = E(sessions)
    sid = w.student()
    e = w.enroll(sid, started_on=_day(-100), placement={"class_id": w.c9}).json()
    paths = [f"/students/{sid}/enrollments", f"/students/{sid}/enrollments/current",
             f"/students/{sid}/enrollments/{e['id']}", f"/students/{sid}/enrollments/{e['id']}/placements",
             f"/academic-years/{w.y1}/student-enrollments"]
    for path in paths:  # no enrollment authority at all
        assert w.api("get", path, who="nobody").status_code in (403, 404), path
    for who in ("viewer", "manager"):  # viewing is not history
        assert w.api("get", f"/students/{sid}/enrollments/{e['id']}/placements", who=who).status_code == 403
        assert w.api("get", f"/students/{sid}/enrollments?include_history=true", who=who).status_code == 403
    assert w.api("get", f"/students/{sid}/enrollments", who="viewer").status_code == 200
    # Managing needs the manage permission; placing needs its own.
    assert w.enroll(w.student("Bhavya Shah"), who="viewer", started_on=_day(-100)).status_code == 403
    assert w.enroll(w.student("Chitra Rao"), who="placer", started_on=_day(-100)).status_code == 403
    needs_place = w.enroll(w.student("Dev Nair"), who="manager", started_on=_day(-100), placement={"class_id": w.c9})
    assert needs_place.status_code == 403
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment") == 1  # nothing was created by the refusals
    assert w.client("viewer").patch(w.url(suffix=f"/students/{sid}/enrollments/{e['id']}"),
                                    json={"expected_row_version": e["row_version"], "remarks": "x"}).status_code == 403
    assert w.end(sid, e["id"], e["row_version"], who="viewer").status_code == 403
    # Another school of the same trust, and another trust: the same answer for a real and an unknown student.
    for path, method, body in ((f"/students/{{}}/enrollments", "get", None), (f"/students/{{}}/enrollments/current", "get", None),
                               (f"/students/{{}}/enrollments", "post", {"academic_year_id": w.s1_year})):
        seen = []
        for target in (sid, 987654):
            c = w.client("s1reg")
            url = w.url(w.s1, path.format(target))
            r = c.get(url) if method == "get" else c.post(url, json=body)
            seen.append((r.status_code, {k: v for k, v in r.json().items() if k != "correlation_id"}))
        assert seen[0] == seen[1] and seen[0][0] == 404, (path, seen)
    assert w.client("outsider").get(w.url(suffix=f"/students/{sid}/enrollments")).status_code in (403, 404)
    assert not {p for p in SUPPORT_GRANTABLE if p.startswith(("student_enrollment", "student_placement"))}
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment") == 1


def test_every_change_is_audited_without_personal_data(sessions: Sessions) -> None:
    """AC-18."""
    w = E(sessions)
    sid = w.student("Aarav Patel")
    e = w.enroll(sid, started_on=_day(-100), enrollment_reference="REF-9", placement={"class_id": w.c9, "section_id": w.sections["9A"]}).json()
    first = e["current_placement"]
    w.client("reg").patch(w.url(suffix=f"/students/{sid}/enrollments/{e['id']}"),
                          json={"expected_row_version": e["row_version"], "remarks": "private remark text"})
    moved = w.place(sid, e["id"], class_id=w.c9, section_id=w.sections["9B"], expected_placement_version=first["row_version"],
                    reason="personal reason text", effective_from=_day(-40)).json()
    current = w.api("get", f"/students/{sid}/enrollments/{e['id']}", who="reg").json()
    assert w.end(sid, e["id"], current["row_version"], ended_on=_day(-10)).status_code == 200
    with sessions() as s:
        events = list(s.scalars(select(AuditEvent).where(AuditEvent.subject_kind.in_(
            ["student_enrollment", "student_enrollment_placement"])).order_by(AuditEvent.id)))
    actions = [ev.action_code for ev in events]
    assert actions == ["student_enrollment.created", "student_enrollment_placement.created", "student_enrollment.updated",
                       "student_enrollment_placement.changed", "student_enrollment.ended"], actions
    changed = next(ev for ev in events if ev.action_code == "student_enrollment_placement.changed")
    assert changed.changes_json["previous_placement_id"] == first["id"] and changed.subject_id == moved["id"]
    assert changed.changes_json["section_id"] == w.sections["9B"] and changed.school_id == w.s0
    assert all(ev.actor_id == w.people["reg"].user_id for ev in events)
    blob = " ".join(str(ev.changes_json) for ev in events)
    for secret in ("Aarav", "private remark text", "personal reason text", "REF-9"):
        assert secret not in blob
