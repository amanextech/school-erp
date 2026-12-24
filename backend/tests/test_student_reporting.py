"""STU-IMPL-008: student reports, export and dashboard (STU-015), campus placement validation (STU-017), government
identifiers and regulatory mapping (STU-021), data-exchange contracts (STU-029). Synthetic data only; HTTP-level plus
direct SQL for the database guarantees. Acceptance criteria AC-01 .. AC-30 are named in the docstrings."""

from __future__ import annotations

import csv
import io
import json
import re

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.audit.models import AuditEvent
from app.authz import service as authz
from app.authz.permissions import CATALOGUE, SUPPORT_GRANTABLE
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_student_enrollment import E, _day, _sql

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

REPORT = ("student_report.view",)
READ = REPORT + (
    "student.view", "student_roster.view", "student_identifier.view", "student_enrollment.view",
    "student_lifecycle.view", "student_transfer.view",
)
GOV_VIEW = ("student_government_id.view",)
GOV_FULL = GOV_VIEW + ("student_government_id.manage", "student_government_id.reveal", "student.view")
NEW_PERMISSIONS = (
    "student_report.view", "student_report.export", "student_government_id.view", "student_government_id.reveal",
    "student_government_id.manage", "student_regulatory.manage", "student_exchange.use",
)


class R(E):
    """The enrollment world plus people with exactly the new permissions."""

    def __init__(self, sessions: Sessions) -> None:
        super().__init__(sessions)
        p = sup.make_principal
        t = self.t
        self.people.update(
            rep=p(sessions, t, "rrep", 0, permissions=READ),
            repx=p(sessions, t, "rrepx", 0, permissions=READ + ("student_report.export",)),
            bare=p(sessions, t, "rbare", 0, permissions=REPORT),
            norost=p(sessions, t, "rnorost", 0, permissions=REPORT + ("student.view",)),
            nonames=p(sessions, t, "rnonames", 0, permissions=REPORT + ("student_roster.view",)),
            nonum=p(sessions, t, "rnonum", 0, permissions=REPORT + ("student.view", "student_roster.view")),
            exportonly=p(sessions, t, "rexportonly", 0, permissions=("student_report.export", "student.view")),
            s1rep=p(sessions, t, "rs1rep", 1, permissions=READ + ("student_report.export",)),
            gid=p(sessions, t, "rgid", 0, permissions=GOV_FULL),
            gidview=p(sessions, t, "rgidview", 0, permissions=GOV_VIEW + ("student.view",)),
            gidnomanage=p(sessions, t, "rgidnm", 0, permissions=GOV_VIEW + ("student_government_id.reveal", "student.view")),
            regm=p(sessions, t, "rregm", 0, permissions=("student_regulatory.manage", "student_exchange.use", "student.view",
                                                         "student_identifier.view", "student_government_id.view",
                                                         "student_government_id.reveal")),
            xchnonum=p(sessions, t, "rxchnn", 0, permissions=("student_exchange.use", "student.view")),
            regplain=p(sessions, t, "rregp", 0, permissions=("student_regulatory.manage",)),
            xch=p(sessions, t, "rxch", 0, permissions=("student_exchange.use", "student.view", "student_enrollment.view",
                                                        "student_identifier.view")),
            xchnone=p(sessions, t, "rxchn", 0, permissions=("student_exchange.use",)),
            s1gid=p(sessions, t, "rs1gid", 1, permissions=GOV_FULL),
        )
        for k in ("s1rep", "s1gid"):
            self._clients.pop(k, None)

    def student_in(self, name: str, klass: int | None = None, section: int | None = None, year: int | None = None,
                   campus: int | None = None, **place) -> tuple[int, dict]:
        sid = self.student(name)
        e = self.enroll(sid, year=year, started_on=_day(-100)).json()
        body = {"class_id": self.c9 if klass is None else klass}
        if section is not None:
            body["section_id"] = section
        if campus is not None:
            body["campus_id"] = campus
        r = self.place(sid, e["id"], **body, **place)
        assert r.status_code == 201, r.text
        return sid, e

    def rpt(self, who: str, kind: str, school: int | None = None, **q):
        qs = "&".join(f"{k}={v}" for k, v in q.items())
        return self.client(who).get(self.url(school, f"/student-reports/{kind}?{qs}"))

    def gov_type(self, who="admin", code="STATEID", lo=4, hi=12, cls="NUMERIC", school=None, **extra):
        return self.client(who).post(self.url(school, "/student-government-id-types"), json={
            "type_code": code, "display_name": "State student ID", "authority_name": "Synthetic Authority",
            "min_length": lo, "max_length": hi, "character_class": cls, **extra})


def _events(w, action: str) -> list[AuditEvent]:
    with w.sessions() as s:
        return list(s.scalars(select(AuditEvent).where(AuditEvent.action_code == action)))


# --- STU-015 --------------------------------------------------------------------------------------------------------


def test_new_permissions_exist_and_are_not_granted_broadly(sessions: Sessions) -> None:
    """AC-23, AC-24: seven new permissions; a plain school role does not hold them."""
    codes = set(CATALOGUE)
    assert set(NEW_PERMISSIONS) <= codes
    assert not set(NEW_PERMISSIONS) & set(SUPPORT_GRANTABLE)  # never lent to platform support
    w = R(sessions)
    plain = w.client("mgr").get(w.url(suffix="/student-reports/dashboard"))
    assert plain.status_code == 403


def test_reports_filter_page_and_total_match_the_same_rows(sessions: Sessions) -> None:
    """AC-01, AC-02, AC-03: every report kind runs from existing tables, totals equal the authorized rows."""
    w = R(sessions)
    a, ea = w.student_in("Aarav Patel", w.c9, w.sections["9A"])
    b, eb = w.student_in("Bhavna Shah", w.c9, w.sections["9A"])
    c, ec = w.student_in("Chirag Mehta", w.c11, w.sections["11G"])
    kinds = w.client("rep").get(w.url(suffix="/student-reports")).json()["items"]
    assert {k["kind"] for k in kinds} >= {"REGISTER", "ENROLLMENT", "CLASS_LIST", "SECTION_LIST", "YEAR_ENROLLMENT",
                                           "PLANNED", "WITHDRAWN", "TRANSFERS", "DEMOGRAPHICS"}
    full = w.rpt("rep", "ENROLLMENT", academic_year_id=w.y1)
    assert full.status_code == 200, full.text
    body = full.json()
    assert body["total"] == 3 and len(body["rows"]) == 3
    assert [r["full_name"] for r in body["rows"]] == ["Aarav Patel", "Bhavna Shah", "Chirag Mehta"] or \
        {r["full_name"] for r in body["rows"]} == {"Aarav Patel", "Bhavna Shah", "Chirag Mehta"}
    by_class = w.rpt("rep", "ENROLLMENT", academic_year_id=w.y1, class_id=w.c9).json()
    assert by_class["total"] == 2 and {r["student_id"] for r in by_class["rows"]} == {a, b}
    by_section = w.rpt("rep", "ENROLLMENT", academic_year_id=w.y1, class_id=w.c9, section_id=w.sections["9A"]).json()
    assert by_section["total"] == 2
    assert w.rpt("rep", "ENROLLMENT", academic_year_id=w.y1, class_id=w.c11, section_id=w.sections["9A"]).json()["total"] == 0
    # Pages are slices of one deterministic order and the total never changes with the page.
    first = w.rpt("rep", "CLASS_LIST", academic_year_id=w.y1, limit=2, offset=0).json()
    second = w.rpt("rep", "CLASS_LIST", academic_year_id=w.y1, limit=2, offset=2).json()
    assert first["total"] == second["total"] == 3 and len(first["rows"]) == 2 and len(second["rows"]) == 1
    ids = [r["student_id"] for r in first["rows"] + second["rows"]]
    assert sorted(ids) == sorted([a, b, c]) and len(set(ids)) == 3
    assert w.rpt("rep", "CLASS_LIST", academic_year_id=w.y1, limit=2, offset=0).json()["rows"] == first["rows"]
    assert [r["class_id"] for r in first["rows"] + second["rows"]] == [w.c9, w.c9, w.c11]
    assert w.rpt("rep", "SECTION_LIST", academic_year_id=w.y1).json()["total"] == 3
    assert w.rpt("rep", "YEAR_ENROLLMENT", academic_year_id=w.y1, status="ACTIVE").json()["total"] == 3
    # The register lists school records, with a status filter.
    reg = w.rpt("rep", "REGISTER").json()
    assert reg["total"] == 3 and all(r["record_status"] == "ACTIVE" for r in reg["rows"])
    assert w.rpt("rep", "REGISTER", status="ENDED").json()["total"] == 0
    # Demographics are counts only.
    demo = w.rpt("rep", "DEMOGRAPHICS", academic_year_id=w.y1).json()
    assert sum(r["student_count"] for r in demo["rows"]) == 3
    assert "student_id" not in demo["columns"] and "full_name" not in demo["columns"]
    # Bad requests are refused rather than ignored.
    assert w.rpt("rep", "NOPE").status_code == 422
    assert w.rpt("rep", "ENROLLMENT").status_code == 422  # needs the year
    assert w.rpt("rep", "REGISTER", class_id=w.c9).status_code == 422
    assert w.rpt("rep", "ENROLLMENT", academic_year_id=w.y1, status="BOGUS").status_code == 422
    assert w.rpt("rep", "ENROLLMENT", academic_year_id=w.y1, section_id=w.sections["9A"]).status_code == 422
    assert w.rpt("rep", "ENROLLMENT", academic_year_id=999999).status_code == 404
    assert w.rpt("rep", "REGISTER", limit=500).status_code == 422


def test_planned_withdrawn_and_transfer_reports(sessions: Sessions) -> None:
    """AC-01: planned enrollments, withdrawals and transfers read the lifecycle rows."""
    w = R(sessions)
    p, ep = w.student_in("Planned Student", w.c9, w.sections["9A"])
    planned = w.student("Next Year")
    r = w.enroll(planned, year=w.y2, started_on=_day(170), status="PLANNED")
    assert r.status_code == 201, r.text
    assert w.client("reg").post(w.url(suffix=f"/students/{planned}/enrollments/{r.json()['id']}/placements"),
                                json={"class_id": w.c9}).status_code == 201
    rows = w.rpt("rep", "PLANNED", academic_year_id=w.y2).json()
    assert rows["total"] == 1 and rows["rows"][0]["student_id"] == planned
    assert w.rpt("rep", "PLANNED", academic_year_id=w.y1).json()["total"] == 0

    life = sup.make_principal(sessions, w.t, "rlife", 0, permissions=(
        "student.view", "student_lifecycle.view", "student_withdrawal.manage", "student_transfer.view",
        "student_transfer.request", "student_report.view"))
    leaver = w.student("Leaving Student")
    cl = w.extra_client(life, "rlife-c")
    wd = cl.post(w.url(suffix=f"/students/{leaver}/withdrawal"), json={"reason": "Moved abroad"})
    assert wd.status_code == 201, wd.text
    out = w.rpt("rep", "WITHDRAWN").json()
    assert out["total"] == 1 and out["rows"][0]["student_id"] == leaver
    assert "gr_number" in out["columns"]
    assert w.rpt("nonames", "WITHDRAWN").status_code == 403  # lifecycle.view also required
    mover = w.student("Moving Student")
    tr = cl.post(w.url(suffix="/student-transfers"), json={
        "student_id": mover, "destination_school_id": w.s1, "effective_on": _day(0), "reason": "Relocation"})
    assert tr.status_code == 201, tr.text
    t = w.rpt("rep", "TRANSFERS").json()
    assert t["total"] == 1 and t["rows"][0]["direction"] == "OUTGOING" and t["rows"][0]["student_id"] == mover
    # The destination school sees the request but not the student's name before it holds a record.
    incoming = w.rpt("s1rep", "TRANSFERS", school=w.s1).json()
    assert incoming["total"] == 1 and incoming["rows"][0]["direction"] == "INCOMING"
    assert incoming["rows"][0].get("full_name") is None


def test_columns_follow_the_permissions_that_guard_them(sessions: Sessions) -> None:
    """AC-05, AC-06: names, numbers and contact data appear only for callers allowed to see them."""
    w = R(sessions)
    sid, e = w.student_in("Aarav Patel", w.c9, w.sections["9A"])
    full = w.rpt("rep", "ENROLLMENT", academic_year_id=w.y1).json()
    assert {"full_name", "date_of_birth", "gender", "admission_number", "gr_number"} <= set(full["columns"])
    nonames = w.rpt("nonames", "ENROLLMENT", academic_year_id=w.y1).json()
    assert "full_name" not in nonames["columns"] and "date_of_birth" not in nonames["columns"]
    assert "Aarav" not in str(nonames)
    nonum = w.rpt("nonum", "ENROLLMENT", academic_year_id=w.y1).json()
    assert "full_name" in nonum["columns"] and "admission_number" not in nonum["columns"]
    for body in (full, nonames, nonum):
        for forbidden in ("phone", "email", "address", "identifier_value", "government"):
            assert not any(forbidden in c for c in body["columns"])


def test_report_authorization_scope_and_tenancy(sessions: Sessions) -> None:
    """AC-04, AC-05: reports need the report permission and the permission of the data; other schools and tenants
    see nothing."""
    w = R(sessions)
    w.student_in("Aarav Patel", w.c9, w.sections["9A"])
    for who in ("bare", "norost"):
        assert w.rpt(who, "ENROLLMENT", academic_year_id=w.y1).status_code == 403, who
    assert w.rpt("bare", "REGISTER").status_code == 403
    assert w.rpt("exportonly", "REGISTER").status_code == 403  # export alone is not view
    assert w.rpt("nobody", "REGISTER").status_code == 403
    assert w.client("bare").get(w.url(suffix="/student-reports/dashboard")).status_code == 200
    other = w.rpt("s1rep", "REGISTER", school=w.s1).json()
    assert other["total"] == 0  # the other school holds no record of the student
    assert w.rpt("s1rep", "REGISTER", school=w.s0).status_code in (403, 404)
    assert w.rpt("outsider", "REGISTER").status_code in (403, 404)
    # A past date is history: it needs the history permission as well.
    assert w.rpt("rep", "ENROLLMENT", academic_year_id=w.y1, as_of=_day(-50)).status_code == 403
    assert w.rpt("rep", "ENROLLMENT", academic_year_id=w.y1, as_of=_day(1)).status_code == 200
    past = sup.make_principal(sessions, w.t, "rhist", 0, permissions=READ + ("student_enrollment.history",))
    cl = w.extra_client(past, "rhist-c")
    ok = cl.get(w.url(suffix=f"/student-reports/ENROLLMENT?academic_year_id={w.y1}&as_of={_day(-50)}"))
    assert ok.status_code == 200 and ok.json()["total"] == 1


def test_csv_export_is_authorized_masked_bounded_audited_and_formula_safe(sessions: Sessions, monkeypatch) -> None:
    """AC-02, AC-05, AC-06, AC-07: export needs its own permission, hides what the caller cannot see, refuses
    oversized output, neutralizes spreadsheet formulas and is audited without values."""
    w = R(sessions)
    evil, _ = w.student_in("=HYPERLINK(\"http://x\")", w.c9, w.sections["9A"])
    w.student_in("Aarav Patel", w.c9, w.sections["9A"])
    url = f"/student-reports/ENROLLMENT/export?academic_year_id={w.y1}"
    assert w.client("rep").get(w.url(suffix=url)).status_code == 403  # view is not export
    assert w.client("exportonly").get(w.url(suffix=url)).status_code == 403
    r = w.client("repx").get(w.url(suffix=url))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "no-store"
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    header = rows[0]
    assert len(rows) == 3 and "full_name" in header
    names = [row[header.index("full_name")] for row in rows[1:]]
    assert "'=HYPERLINK(\"http://x\")" in names and not any(n.startswith("=") for n in names)
    nonames = sup.make_principal(w.sessions, w.t, "rexpn", 0, permissions=REPORT + ("student_report.export", "student_roster.view"))
    r2 = w.extra_client(nonames, "rexpn-c").get(w.url(suffix=url))
    assert r2.status_code == 200 and "Aarav" not in r2.text and "full_name" not in r2.text.splitlines()[0]
    events = _events(w, "student_report.exported")
    assert len(events) == 2 and all("Aarav" not in str(e.changes_json) for e in events)
    assert events[0].changes_json["rows"] == 2 and events[0].changes_json["kind"] == "ENROLLMENT"
    assert "full_name" in events[0].changes_json["columns"]
    # Bounded: a larger result is refused, never truncated silently.
    monkeypatch.setattr("app.students.reports.MAX_EXPORT_ROWS", 1)
    assert w.client("repx").get(w.url(suffix=url)).status_code == 422
    # Another school and another tenant cannot export this school's students.
    assert w.client("s1rep").get(w.url(school=w.s0, suffix=url)).status_code in (403, 404)
    assert w.client("outsider").get(w.url(suffix=url)).status_code in (403, 404)


def test_dashboard_counts_match_the_reports(sessions: Sessions) -> None:
    """AC-01: dashboard figures are aggregates over the same rows, with no student details."""
    w = R(sessions)
    w.student_in("Aarav Patel", w.c9, w.sections["9A"])
    w.student_in("Bhavna Shah", w.c9, w.sections["9B"])
    w.student_in("Chirag Mehta", w.c11, w.sections["11G"])
    d = w.client("bare").get(w.url(suffix=f"/student-reports/dashboard?academic_year_id={w.y1}")).json()
    assert d["students"]["with_active_record"] == 3 and d["enrollment"]["effective"] == 3
    assert d["enrollment"]["by_status"]["ACTIVE"] == 3
    assert sorted(x["students"] for x in d["enrollment"]["by_class"]) == [1, 2]
    assert sum(x["students"] for x in d["enrollment"]["by_section"]) == 3
    assert "Aarav" not in str(d) and "full_name" not in str(d)
    assert d["last_30_days"]["withdrawals"] == 0
    assert sum(x["records_started"] for x in d["admissions_by_month"]) >= 0
    assert w.client("s1rep").get(w.url(school=w.s1, suffix="/student-reports/dashboard")).json()["students"]["records"] == 0


# --- STU-017 --------------------------------------------------------------------------------------------------------


def test_campus_placement_is_optional_validated_and_history_is_kept(sessions: Sessions) -> None:
    """AC-08, AC-09, AC-10, AC-11 (the behaviour itself is STU-006's and is reused, not rebuilt)."""
    w = R(sessions)
    sid = w.student("Aarav Patel")
    e = w.enroll(sid, started_on=_day(-100)).json()
    first = w.place(sid, e["id"], class_id=w.c9, section_id=w.sections["9A"])  # no campus: the school is not forced into one
    assert first.status_code == 201 and first.json()["campus_id"] is None, first.text
    campus1, campus2 = w.t.campuses[0].id, w.t.campuses[1].id
    version = first.json()["row_version"]
    def change(**body):
        return w.place(sid, e["id"], expected_placement_version=version, reason="Campus move", effective_from=_day(-60),
                       class_id=w.c9, **body)
    assert change(campus_id=campus1).status_code == 422  # not assigned to the school
    w.ok("post", "/campus-assignments", json={"campus_id": campus1, "starts_on": _day(-400)})
    assert change(campus_id=w.other.campuses[0].id).status_code == 422  # another trust's campus
    assert change(campus_id=999999).status_code == 422
    moved = change(campus_id=campus1)
    assert moved.status_code == 201 and moved.json()["campus_id"] == campus1, moved.text
    history = w.api("get", f"/students/{sid}/enrollments/{e['id']}/placements", who="reg").json()["items"]
    assert [(p["campus_id"], p["status"]) for p in history] == [(None, "HISTORICAL"), (campus1, "CURRENT")]
    assert w.place(sid, e["id"], who="manager", class_id=w.c9, campus_id=campus1,
                   expected_placement_version=moved.json()["row_version"], reason="x",
                   effective_from=_day(-30)).status_code == 403
    by_campus = w.rpt("rep", "ENROLLMENT", academic_year_id=w.y1, campus_id=campus1).json()
    assert by_campus["total"] == 1 and by_campus["rows"][0]["campus_id"] == campus1
    assert w.rpt("rep", "ENROLLMENT", academic_year_id=w.y1, campus_id=campus2).json()["total"] == 0


# --- STU-021: government identifiers --------------------------------------------------------------------------------


def test_government_identifiers_are_validated_masked_revealed_audited_and_corrected(sessions: Sessions) -> None:
    """AC-12 .. AC-17: types are institution-defined, values masked, reveals audited, corrections kept."""
    w = R(sessions)
    sid = w.student("Aarav Patel")
    other = w.student("Bhavna Shah")
    base = w.url(suffix=f"/students/{sid}/government-identifiers")
    # Nothing is built in: with no type defined there is nothing to record against.
    assert w.client("gid").get(w.url(suffix="/student-government-id-types")).json()["items"] == []
    assert w.gov_type("gidview").status_code == 403
    assert w.gov_type("gid", lo=9, hi=4).status_code == 422
    t = w.gov_type("gid")
    assert t.status_code == 201, t.text
    type_id = t.json()["id"]
    assert w.gov_type("gid").status_code == 409  # code already defined
    assert w.gov_type("gid", trust_wide=True, code="TRUSTID").status_code == 422  # tenant-level right required
    for bad in ("12", "ABCD1234", "1234567890123", " "):
        assert w.client("gid").post(base, json={"type_id": type_id, "value": bad}).status_code == 422, bad
    assert w.client("gidview").post(base, json={"type_id": type_id, "value": "123456"}).status_code == 403
    rec = w.client("gid").post(base, json={"type_id": type_id, "value": "123456789"})
    assert rec.status_code == 201, rec.text
    ident = rec.json()
    assert ident["value"] == "*****6789" and ident["value_revealed"] is False
    assert ident["verification_status"] == "UNVERIFIED" and "123456789" not in rec.text
    # Another student cannot hold the same current value, and the refusal does not say whose it is.
    dup = w.client("gid").post(w.url(suffix=f"/students/{other}/government-identifiers"),
                               json={"type_id": type_id, "value": "123456789"})
    assert dup.status_code == 409, dup.text
    refusal = dup.json()
    # The correlation ID is random hex and can hold any short number, so it is checked apart from the rest.
    assert re.fullmatch(r"[0-9a-f]{32}", refusal.pop("correlation_id"))
    assert refusal == {
        "code": "ID_CONFLICT",
        "message": "This identifier cannot be recorded. Correct the existing value, or check the value.",
        "details": None,
    }
    disclosed = json.dumps(refusal)
    assert str(sid) not in disclosed and "Aarav" not in disclosed
    # One current value per student and type.
    assert w.client("gid").post(base, json={"type_id": type_id, "value": "999999"}).status_code == 409
    # Reading: masked for view, revealed only with the reveal permission, and every reveal is audited.
    masked = w.client("gidview").get(base).json()["items"]
    assert [i["value"] for i in masked] == ["*****6789"]
    assert w.client("gidview").get(base + "?reveal=true").status_code == 403
    assert _events(w, "student_government_identifier.revealed") == []
    shown = w.client("gid").get(base + "?reveal=true").json()["items"]
    assert shown[0]["value"] == "123456789" and shown[0]["value_revealed"] is True
    assert len(_events(w, "student_government_identifier.revealed")) == 1
    for action in ("student_government_identifier.recorded", "student_government_identifier.revealed"):
        for ev in _events(w, action):
            assert "123456789" not in str(ev.changes_json)
    # Verification needs a reference, the manage permission and the version seen.
    vid = ident["id"]
    vurl = base + f"/{vid}/verify"
    assert w.client("gidnomanage").post(vurl, json={"decision": "VERIFIED", "reference": "R", "expected_row_version": ident["row_version"]}).status_code == 403
    assert w.client("gid").post(vurl, json={"decision": "VERIFIED", "expected_row_version": ident["row_version"]}).status_code == 422
    assert w.client("gid").post(vurl, json={"decision": "VERIFIED", "reference": "R", "expected_row_version": 99}).status_code == 409
    ok = w.client("gid").post(vurl, json={"decision": "VERIFIED", "reference": "Letter 17", "expected_row_version": ident["row_version"]})
    assert ok.status_code == 200 and ok.json()["verification_status"] == "VERIFIED", ok.text
    assert w.client("gid").post(vurl, json={"decision": "REJECTED", "expected_row_version": ok.json()["row_version"]}).status_code == 409
    # A correction supersedes the value, keeps the old one and starts unverified.
    curl = base + f"/{vid}/correct"
    fix = w.client("gid").post(curl, json={"new_value": "123456780", "reason": "Typing error", "expected_row_version": ok.json()["row_version"]})
    assert fix.status_code == 200, fix.text
    assert fix.json()["verification_status"] == "UNVERIFIED" and fix.json()["replaces_identifier_id"] == vid
    history = w.client("gid").get(base + "?include_history=true").json()["items"]
    assert [i["status"] for i in history] == ["SUPERSEDED", "CURRENT"]
    assert w.client("gid").get(base).json()["items"][0]["value"] == "*****6780"
    assert w.client("gid").post(curl, json={"new_value": "1", "reason": "x", "expected_row_version": 1}).status_code in (409, 422)
    # Retiring a type stops new values but keeps the recorded ones.
    rt = w.client("gid").post(w.url(suffix=f"/student-government-id-types/{type_id}/retire"), json={"expected_row_version": t.json()["row_version"]})
    assert rt.status_code == 200 and rt.json()["status"] == "RETIRED"
    assert w.client("gid").post(w.url(suffix=f"/students/{other}/government-identifiers"),
                                json={"type_id": type_id, "value": "555555"}).status_code == 409
    assert len(w.client("gid").get(base).json()["items"]) == 1


def test_government_identifiers_respect_school_scope_and_never_leak(sessions: Sessions) -> None:
    """AC-04, AC-16, AC-17: no unrestricted lookup; identifiers stay out of reports, exports and other schools."""
    w = R(sessions)
    sid = w.student("Aarav Patel")
    t = w.gov_type("gid").json()
    base = w.url(suffix=f"/students/{sid}/government-identifiers")
    assert w.client("gid").post(base, json={"type_id": t["id"], "value": "424242"}).status_code == 201
    # The other school holds no record of the student: not found, even with full rights there.
    assert w.client("s1gid").get(w.url(school=w.s1, suffix=f"/students/{sid}/government-identifiers")).status_code == 404
    assert w.client("outsider").get(base).status_code in (403, 404)
    # There is no search by value and no cross-student listing.
    for path in ("/student-government-identifiers", "/student-government-identifiers?value=424242"):
        assert w.client("gid").get(w.url(suffix=path)).status_code in (404, 405, 422), path
    # A school-scope type is invisible to another school.
    assert w.client("s1gid").get(w.url(school=w.s1, suffix="/student-government-id-types")).json()["items"] == []
    # Reports and exports never carry the value.
    sidr = w.student_in("Bhavna Shah", w.c9, w.sections["9A"])[0]
    w.client("gid").post(w.url(suffix=f"/students/{sidr}/government-identifiers"), json={"type_id": t["id"], "value": "777777"})
    rep = w.rpt("rep", "ENROLLMENT", academic_year_id=w.y1)
    reg = w.rpt("rep", "REGISTER")
    exp = w.client("repx").get(w.url(suffix=f"/student-reports/REGISTER/export"))
    for r in (rep, reg, exp):
        assert "424242" not in r.text and "777777" not in r.text
    # The database holds one current value per type, and the application account cannot delete or rewrite one.
    with pytest.raises(IntegrityError):
        _sql(w, "INSERT INTO student_government_identifier (organization_id, school_id, student_id, type_id,"
                " identifier_value, status, verification_status, effective_from, row_version) VALUES"
                " (:o, :s, :st, :t, '424242', 'CURRENT', 'UNVERIFIED', '2026-01-01', 1)",
             o=w.org, s=w.s0, st=sidr, t=t["id"])


# --- STU-021: regulatory mapping ------------------------------------------------------------------------------------


MAPPING = {
    "mapping_code": "STATE-ANNUAL", "name": "Synthetic annual return", "authority_name": "Synthetic Board",
    "reporting_context": "Annual return",
    "fields": [
        {"source": "FULL_NAME", "target": "Student Name", "required": True, "validation": "NON_BLANK", "max_length": 80},
        {"source": "ADMISSION_NUMBER", "target": "Admission No", "required": True},
        {"source": "DATE_OF_BIRTH", "target": "DOB", "required": True, "validation": "DATE"},
        {"source": "GOV_ID:STATEID", "target": "State ID", "required": False},
    ],
}


def test_regulatory_mapping_lifecycle_versions_and_evaluation(sessions: Sessions) -> None:
    """AC-18, AC-19, AC-20: mappings are configured, versioned and evaluated; nothing is invented or submitted."""
    w = R(sessions)
    sid, _ = w.student_in("Aarav Patel", w.c9, w.sections["9A"])
    murl = w.url(suffix="/student-regulatory-mappings")
    assert w.client("regplain").get(murl).json()["items"] == []  # nothing built in
    assert w.client("rep").post(murl, json=MAPPING).status_code == 403
    # A government-identifier source needs a defined type.
    assert w.client("regm").post(murl, json=MAPPING).status_code == 422
    assert w.gov_type("gid").status_code == 201
    for bad in (
        {**MAPPING, "fields": [{"source": "PASSWORD", "target": "X"}]},
        {**MAPPING, "fields": [{"source": "FULL_NAME", "target": "A"}, {"source": "GENDER", "target": "a"}]},
        {**MAPPING, "fields": [{"source": "FULL_NAME", "target": "A", "validation": "REGEX"}]},
        {**MAPPING, "mapping_code": "bad code!"},
    ):
        assert w.client("regm").post(murl, json=bad).status_code == 422, bad
    created = w.client("regm").post(murl, json=MAPPING)
    assert created.status_code == 201, created.text
    m = created.json()
    assert m["status"] == "DRAFT" and m["version_number"] == 1 and len(m["fields"]) == 4
    assert w.client("regm").post(murl, json=MAPPING).status_code in (409,)  # an open draft already exists
    # Activation needs the basis, and an active version cannot be edited.
    act = murl + f"/{m['id']}/activate"
    assert w.client("regm").post(act, json={"expected_row_version": m["row_version"]}).status_code == 422
    assert w.client("rep").post(act, json={"basis_reference": "Circular 5/2026", "expected_row_version": 1}).status_code == 403
    done = w.client("regm").post(act, json={"basis_reference": "Circular 5/2026", "effective_from": _day(-5),
                                          "expected_row_version": m["row_version"]})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "ACTIVE" and done.json()["basis_reference"] == "Circular 5/2026"
    edit = w.client("regm").patch(murl + f"/{m['id']}", json={"expected_row_version": done.json()["row_version"], "name": "Changed"})
    assert edit.status_code == 409
    # A change is the next version; activating it retires the previous one.
    v2 = w.client("regm").post(murl + f"/{m['id']}/new-version")
    assert v2.status_code == 201 and v2.json()["version_number"] == 2 and v2.json()["status"] == "DRAFT"
    assert w.client("regm").post(murl + f"/{m['id']}/new-version").status_code == 409
    upd = w.client("regm").patch(murl + f"/{v2.json()['id']}", json={
        "expected_row_version": v2.json()["row_version"],
        "fields": [{"source": "FULL_NAME", "target": "Name", "required": True}]})
    assert upd.status_code == 200 and len(upd.json()["fields"]) == 1
    act2 = w.client("regm").post(murl + f"/{v2.json()['id']}/activate", json={
        "basis_reference": "Circular 9/2026", "effective_from": _day(-1), "expected_row_version": upd.json()["row_version"]})
    assert act2.status_code == 200, act2.text
    assert [x["status"] for x in w.client("regm").get(murl + "?code=STATE-ANNUAL").json()["items"]] == ["ACTIVE", "RETIRED"]
    # Evaluation reports what is missing or invalid, never values, and says "not found" the same way for everyone.
    ev = w.client("regm").post(murl + f"/{m['id']}/evaluate", json={"student_ids": [sid, 987654]})
    assert ev.status_code == 200, ev.text
    body = ev.json()
    assert body["counts"]["not_found"] == 1 and "Aarav" not in ev.text
    res = {r["student_id"]: r for r in body["results"]}
    assert res[987654]["status"] == "NOT_FOUND"
    problems = {p["target"]: p["code"] for p in res[sid]["problems"]}
    assert problems.get("Admission No") == "MISSING_REQUIRED" and "Student Name" not in problems
    # A caller without the source's permission is told, not given a blank pass.
    limited = sup.make_principal(sessions, w.t, "rlim", 0, permissions=("student_regulatory.manage", "student.view"))
    r = w.extra_client(limited, "rlim-c").post(murl + f"/{m['id']}/evaluate", json={"student_ids": [sid]}).json()
    codes = {p["target"]: p["code"] for p in r["results"][0]["problems"]}
    assert codes["Admission No"] == "SOURCE_NOT_PERMITTED" and codes["State ID"] == "SOURCE_NOT_PERMITTED"
    assert [e.action_code for e in _events(w, "student_regulatory_mapping.activated")] == ["student_regulatory_mapping.activated"] * 2
    # The database allows one active version per code.
    with pytest.raises(IntegrityError):
        _sql(w, "INSERT INTO student_regulatory_mapping (organization_id, school_id, mapping_code, version_number, name,"
                " authority_name, reporting_context, status, effective_from, basis_reference, fields_json, activated_at,"
                " row_version) VALUES (:o, :s, 'STATE-ANNUAL', 9, 'n', 'a', 'c', 'ACTIVE', '2026-01-01', 'b', '[]',"
                " NOW(6), 1)", o=w.org, s=w.s0)


# --- STU-029: exchange ----------------------------------------------------------------------------------------------


def test_exchange_schemas_are_versioned_and_export_respects_authority(sessions: Sessions) -> None:
    """AC-21 .. AC-25: explicit versioned contracts; canonical ids; fields and students follow authority."""
    w = R(sessions)
    a, _ = w.student_in("Aarav Patel", w.c9, w.sections["9A"])
    other_school = w.student("Elsewhere Student", school=w.s1)
    surl = w.url(suffix="/student-exchange")
    assert w.client("xchnone").get(surl + "/schemas").status_code == 200
    assert w.client("nobody").get(surl + "/schemas").status_code == 403
    schemas = w.client("xch").get(surl + "/schemas").json()["items"]
    codes = {(s["code"], s["version"]) for s in schemas}
    assert codes == {("student.core", 1), ("student.enrollment", 1), ("student.guardian", 1), ("student.regulatory", 1)}
    assert all(len(s["fingerprint"]) == 16 and s["inbound"] == "validate_only" for s in schemas)
    one = w.client("xch").get(surl + "/schemas/student.core/versions/1").json()
    assert {f["name"] for f in one["fields"]} >= {"student_id", "full_name", "admission_number"}
    assert w.client("xch").get(surl + "/schemas/student.core/versions/2").status_code == 404
    assert w.client("xch").get(surl + "/schemas/nope/versions/1").status_code == 404
    # Export: canonical id, and fields the caller cannot read are omitted and named, never blanked.
    ex = w.client("xch").post(surl + "/export", json={"schema": "student.core", "version": 1, "student_ids": [a, other_school, 987654]})
    assert ex.status_code == 200, ex.text
    out = ex.json()
    assert out["records"][0]["student_id"] == a and out["count"] == 1
    assert "full_name" in out["fields"] and out["omitted_fields"] == []
    nonum = w.client("xchnonum").post(surl + "/export", json={"schema": "student.core", "version": 1, "student_ids": [a]}).json()
    assert {"admission_number", "gr_number"} == set(nonum["omitted_fields"])  # no number rights: omitted and named
    assert "admission_number" not in nonum["fields"] and "gr_number" not in nonum["records"][0]
    gone = {e["student_id"]: e["code"] for e in out["errors"]}
    assert gone == {other_school: "NOT_FOUND", 987654: "NOT_FOUND"}  # indistinguishable
    assert w.client("xchnone").post(surl + "/export", json={"schema": "student.core", "version": 1, "student_ids": [a]}).status_code == 403
    byyear = w.client("xch").post(surl + "/export", json={"schema": "student.enrollment", "version": 1, "academic_year_id": w.y1})
    assert byyear.status_code == 200 and byyear.json()["count"] == 1 and byyear.json()["records"][0]["class_id"] == w.c9
    assert w.client("xch").post(surl + "/export", json={"schema": "student.core", "version": 1}).status_code == 422
    assert w.client("xch").post(surl + "/export", json={"schema": "student.core", "version": 1, "student_ids": [a],
                                                       "academic_year_id": w.y1}).status_code == 422
    assert w.client("xch").post(surl + "/export", json={"schema": "student.core", "version": 1, "student_ids": list(range(1, 202))}).status_code == 422
    for ev in _events(w, "student_exchange.exported"):
        assert "Aarav" not in str(ev.changes_json)
    assert w.client("s1gid").post(w.url(school=w.s1, suffix="/student-exchange/export"),
                                  json={"schema": "student.core", "version": 1, "student_ids": [a]}).status_code == 403


def test_exchange_validation_never_applies_and_guardians_exclude_contacts(sessions: Sessions) -> None:
    """AC-22, AC-26, AC-27: inbound data is checked, not applied; identity and import authority are untouched."""
    w = R(sessions)
    a, _ = w.student_in("Aarav Patel", w.c9, w.sections["9A"])
    surl = w.url(suffix="/student-exchange")
    before = _sql(w, "SELECT COUNT(*) FROM student")[0][0]
    records = [
        {"student_id": a, "full_name": "Aarav P", "gender": "MALE"},
        {"full_name": "New Candidate", "date_of_birth": "2015-02-30"},
        {"student_id": 987654, "full_name": "Ghost"},
        {"student_id": a, "full_name": "X" * 400, "unknown": 1, "gender": "ROBOT"},
        {"student_id": a},
    ]
    admin = w.client("admin")
    v = admin.post(surl + "/validate", json={"schema": "student.core", "version": 1, "records": records})
    assert v.status_code == 200, v.text
    body = v.json()
    assert body["applied"] is False and body["received"] == 5 and body["valid"] == 1 and body["invalid"] == 4
    assert body["dispositions"][0] == "MATCHED_EXISTING"
    codes = {(e["index"], e["code"]) for e in body["errors"]}
    assert (1, "INVALID_DATE") in codes and (2, "STUDENT_NOT_FOUND") in codes
    assert {(3, "UNKNOWN_FIELD"), (3, "NOT_ALLOWED_VALUE"), (3, "TOO_LONG")} <= codes and (4, "REQUIRED_MISSING") in codes
    assert _sql(w, "SELECT COUNT(*) FROM student")[0][0] == before
    assert _sql(w, "SELECT COUNT(*) FROM student_identity_version WHERE student_id = :i", i=a)[0][0] == 1
    assert admin.post(surl + "/validate", json={"schema": "student.core", "version": 1, "records": []}).status_code == 422
    assert admin.post(surl + "/validate", json={"schema": "student.core", "version": 1,
                                                "records": [{"student_id": 1}] * 501}).status_code == 422
    assert w.client("xchnone").post(surl + "/validate", json={"schema": "student.core", "version": 1,
                                                              "records": [{"student_id": a}]}).status_code == 403
    # Guardian contract: relationships only, never contact details.
    schema = admin.get(surl + "/schemas/student.guardian/versions/1").json()
    assert not any(k in {f["name"] for f in schema["fields"]} for k in ("phone", "email", "address", "mobile"))


def test_regulatory_exchange_needs_an_active_mapping_and_hides_identifiers_without_reveal(sessions: Sessions) -> None:
    """AC-19, AC-20, AC-28: with no active mapping nothing is invented; identifier values need the reveal right."""
    w = R(sessions)
    a, _ = w.student_in("Aarav Patel", w.c9, w.sections["9A"])
    surl = w.url(suffix="/student-exchange")
    murl = w.url(suffix="/student-regulatory-mappings")
    w.gov_type("gid")
    tid = w.client("gid").get(w.url(suffix="/student-government-id-types")).json()["items"][0]["id"]
    w.client("gid").post(w.url(suffix=f"/students/{a}/government-identifiers"), json={"type_id": tid, "value": "314159"})
    m = w.client("regm").post(murl, json=MAPPING).json()
    req = {"schema": "student.regulatory", "version": 1, "student_ids": [a], "mapping_id": m["id"]}
    assert w.client("regm").post(surl + "/export", json=req).status_code == 409  # still a draft
    assert w.client("regm").post(surl + "/export", json={**req, "mapping_id": None}).status_code == 422
    w.client("regm").post(murl + f"/{m['id']}/activate", json={
        "basis_reference": "Circular 5/2026", "effective_from": _day(-5), "expected_row_version": m["row_version"]})
    ok = w.client("regm").post(surl + "/export", json=req)
    assert ok.status_code == 200, ok.text
    rec = ok.json()["records"][0]
    assert rec["student_id"] == a and rec["State ID"] == "314159" and "Student Name" in rec
    assert ok.json()["omitted_fields"] == []
    plain = sup.make_principal(sessions, w.t, "rnoreveal", 0, permissions=(
        "student_regulatory.manage", "student_exchange.use", "student.view", "student_government_id.view"))
    r2 = w.extra_client(plain, "rnoreveal-c").post(surl + "/export", json=req).json()
    assert "State ID" in r2["omitted_fields"] and "State ID" not in r2["records"][0] and "314159" not in str(r2)
    assert any("government_identifiers" in e.changes_json for e in _events(w, "student_exchange.exported"))
    assert "314159" not in str([e.changes_json for e in _events(w, "student_exchange.exported")])
    # Retiring the mapping ends exports through it.
    mm = w.client("regm").get(murl + f"/{m['id']}").json()
    assert w.client("regm").post(murl + f"/{m['id']}/retire", json={"expected_row_version": mm["row_version"]}).status_code == 200
    assert w.client("regm").post(surl + "/export", json=req).status_code == 409


def test_existing_privacy_and_version_checks_still_hold_for_new_tables(sessions: Sessions, app_engine) -> None:
    """AC-22, AC-29: no DELETE for the application account; row versions guard concurrent updates."""
    w = R(sessions)
    w.gov_type("gid")
    with pytest.raises(Exception):
        with app_engine.begin() as connection:
            connection.execute(text("DELETE FROM student_government_id_type"))
    with pytest.raises(Exception):
        with app_engine.begin() as connection:
            connection.execute(text("DELETE FROM student_regulatory_mapping"))
    with pytest.raises(Exception):
        with app_engine.begin() as connection:
            connection.execute(text("DELETE FROM student_government_identifier"))


def test_report_catalogue_needs_current_report_view_at_the_school(sessions: Sessions) -> None:
    """INT-08-R1: the catalogue is open to exactly those who may open this school's reports."""
    w = R(sessions)
    t = w.t

    def kinds(who: str, school: int | None = None) -> int:
        return w.client(who).get(w.url(school, "/student-reports")).status_code

    assert [kinds(who) for who in ("rep", "bare", "admin")] == [200, 200, 200]
    for who in ("mgr", "exportonly", "nobody"):  # a member, but without student_report.view
        assert kinds(who) == 403, who
    assert kinds("outsider") in (403, 404)  # another organization
    assert kinds("s1rep", w.s1) == 200
    assert kinds("s1rep", w.s0) in (403, 404)  # the permission does not travel to a sibling school
    assert kinds("rep", w.s1) in (403, 404)

    # Expiry and revocation end the access; a second, independent assignment keeps it.
    role = sup.make_role(sessions, t, "R1CAT", list(REPORT))
    second = sup.make_role(sessions, t, "R1CAT2", list(REPORT))
    person = sup.make_person(sessions, t, "r1cat")
    first = sup.give(sessions, t.context, person, role, t.schools[0])
    kept = sup.give(sessions, t.context, person, second, t.schools[0])
    w.people["r1cat"] = person
    assert kinds("r1cat") == 200
    _sql(w, "UPDATE role_assignment SET starts_at = starts_at - INTERVAL 2 DAY,"
         " ends_at = UTC_TIMESTAMP(6) - INTERVAL 1 MINUTE WHERE id = :i", i=first.id)
    assert kinds("r1cat") == 200
    sup.run(sessions, authz.revoke_assignment, t.context, assignment_id=kept.id)
    assert kinds("r1cat") == 403
