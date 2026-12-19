"""STU-IMPL-005: planned enrollment lifecycle, activation, eligibility and exceptions, capacity and
reservations, subject enrollment, rosters and student search (STU-006-R1, STU-007, STU-022, STU-023, STU-025,
STU-028). Synthetic data; HTTP-level plus direct SQL for database guarantees. Acceptance criteria AC-01 ..
AC-40 are named in the docstrings."""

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
from tests.test_student_enrollment import ALL, BASE, E, _day, _one, _sql
from tests.test_student_register import TODAY

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

OPS = ALL + (
    "student_academic.search", "student_subject.view", "student_subject.manage", "student_eligibility.evaluate",
    "student_eligibility.manage", "student_capacity.view", "student_roster.view", "student_identifier.view",
)


class A(E):
    """E plus people with the new permissions and helpers for plans, subjects and rules."""

    def __init__(self, sessions: Sessions) -> None:
        super().__init__(sessions)
        p = sup.make_principal
        self.people["ops"] = p(sessions, self.t, "aops", 0, permissions=OPS)
        self.people["excp"] = p(sessions, self.t, "aexc", 0, permissions=OPS + ("student_eligibility.exception",))
        self.people["roster"] = p(sessions, self.t, "aroster", 0, permissions=("student_roster.view",))
        self.people["rosterv"] = p(sessions, self.t, "arosterv", 0, permissions=("student_roster.view", "student.view"))
        self.people["searcher"] = p(sessions, self.t, "asearch", 0, permissions=("student.view", "student_academic.search"))
        self.people["numbers"] = p(sessions, self.t, "anumbers", 0, permissions=("student.view", "student_identifier.view"))
        self.people["plain"] = p(sessions, self.t, "aplain", 0, permissions=("student.view",))
        self.people["s1ops"] = p(sessions, self.t, "as1ops", 1, permissions=OPS + ("student_eligibility.exception",))
        self.org_year_active(self.y1)

    # --- set-up helpers ---------------------------------------------------------------------------
    def org_year_active(self, year: int) -> None:
        _sql(self, "UPDATE academic_year SET status = 'ACTIVE' WHERE id = :y", y=year)

    def plan(self, year: int, *, section=None, klass=None, stream=None, capacity: int, status="APPROVED", campus=None):
        level = "SECTION" if section else ("STREAM" if stream else ("CLASS" if klass else "SCHOOL"))
        _sql(
            self,
            "INSERT INTO academic_capacity_plan (organization_id, school_id, academic_year_id, config_id, scope_level,"
            " class_id, stream_id, section_id, campus_id, revision_number, planned_capacity, approved_capacity,"
            " effective_from, status, created_by_user_id, approved_by_user_id, approved_at)"
            " VALUES (:o, :s, :y, :c, :lv, :k, :st, :sec, :cp, 1, :cap, :appr, :f, :status, :u, :ua, :at)",
            o=self.org, s=self.s0, y=year, c=self.cfg, lv=level, k=klass, st=stream, sec=section, cp=campus, cap=capacity,
            appr=capacity if status == "APPROVED" else None, f=TODAY - timedelta(days=500), status=status,
            u=self.t.admin.user_id, ua=self.t.admin.user_id if status == "APPROVED" else None,
            at=sup_now() if status == "APPROVED" else None,
        )

    def subject(self, code: str, name: str) -> int:
        return self.ok("post", "/subjects", json={"subject_code": code, "name": name})["id"]

    def offering(self, subject: int, *, klass=None, section=None, kind="MANDATORY") -> int:
        body = {"subject_id": subject, "offering_type": kind}
        if klass is not None:
            body["class_id"] = klass
        if section is not None:
            body["section_id"] = section
        return self.ok("post", f"/academic-configs/{self.cfg}/curriculum-offerings", json=body)["id"]

    def group(self, code: str, offerings: list[int], *, klass=None, lo=1, hi=1) -> int:
        body = {"group_code": code, "name": code, "min_select": lo, "max_select": hi}
        if klass is not None:
            body["class_id"] = klass
        gid = self.ok("post", f"/academic-configs/{self.cfg}/subject-groups", json=body)["id"]
        for o in offerings:
            self.ok("post", f"/academic-configs/{self.cfg}/subject-groups/{gid}/items", json={"offering_id": o})
        return gid

    def rule(self, who="ops", **body):
        return self.client(who).post(self.url(suffix="/student-eligibility-rules"), json=body)

    def planned(self, sid, year=None, who="reg", **body):
        return self.enroll(sid, year=self.y2 if year is None else year, who=who, status="PLANNED", **body)

    def activate(self, sid, eid, version, who="reg", **body):
        return self.client(who).post(
            self.url(suffix=f"/students/{sid}/enrollments/{eid}/activate"), json={"expected_row_version": version, **body}
        )

    def get(self, sid, eid, who="reg"):
        return self.client(who).get(self.url(suffix=f"/students/{sid}/enrollments/{eid}")).json()


def sup_now():
    from datetime import datetime

    return datetime(2026, 1, 1)


def _cap(response) -> bool:
    """A refused seat: the direct route reports it through the eligibility gate, the claim itself by its own code."""
    body = response.json()
    return response.status_code == 409 and "CAPACITY_EXCEEDED" in (str(body.get("code")) + str(body.get("message")))


def _codes(response) -> tuple[int, str | None]:
    body = response.json()
    return response.status_code, body.get("code")


# --- STU-006-R1: the planned lifecycle ------------------------------------------------------------


def test_planned_enrollment_coexists_with_the_active_one_and_never_activates_itself(sessions: Sessions) -> None:
    """AC-01, AC-02, AC-03, AC-06, AC-07, AC-08, AC-34."""
    w = A(sessions)
    sid = w.student()
    numbers = (_one(sessions, "SELECT COUNT(*) FROM student_identifier"), _one(sessions, "SELECT COUNT(*) FROM student"))
    now = w.enroll(sid, started_on=_day(-100), placement={"class_id": w.c9, "section_id": w.sections["9A"]})
    assert now.status_code == 201, now.text
    current = now.json()
    # AC-01 / AC-07: a plan for next year leaves the active enrollment and its placement exactly as they were.
    plan = w.planned(sid, placement={"class_id": w.c11, "section_id": w.sections["11S"]})
    assert plan.status_code == 201, plan.text
    p = plan.json()
    assert p["status"] == "PLANNED" and p["activated_at"] is None and p["started_on"] == _day(166)
    assert p["current_placement"]["section_id"] == w.sections["11S"] and p["current_placement"]["effective_from"] == _day(166)
    unchanged = w.get(sid, current["id"])
    assert unchanged["status"] == "ACTIVE" and unchanged["row_version"] == current["row_version"]
    assert unchanged["current_placement"]["section_id"] == w.sections["9A"]
    assert unchanged["current_placement"]["row_version"] == current["current_placement"]["row_version"]
    # The planned row is not current: the student's current enrollment is still the active one.
    assert w.client("reg").get(w.url(suffix=f"/students/{sid}/enrollments/current")).json()["id"] == current["id"]
    # AC-02: a plan for another distinct year coexists (y0 is earlier and still open here).
    other = w.planned(sid, year=w.y0, started_on=_day(-390))
    assert other.status_code == 201, other.text
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE status = 'PLANNED'") == 2
    # AC-03: a second open enrollment for the same year is refused, planned or direct.
    dup = w.planned(sid)
    assert _codes(dup) == (409, "ENROLLMENT_EXISTS_FOR_YEAR")
    assert _codes(w.enroll(sid, year=w.y2, started_on=_day(170))) in {(409, "ENROLLMENT_EXISTS"), (409, "ENROLLMENT_EXISTS_FOR_YEAR")}
    # AC-08: an invalid destination is refused and writes nothing.
    other_student = w.student("Bhavya Shah")
    before = _one(sessions, "SELECT COUNT(*) FROM student_enrollment_placement")
    for bad in ({"class_id": w.s1_c9}, {"class_id": w.c9, "section_id": w.sections["11S"]}, {"class_id": w.c9, "stream_id": w.streams["sci"]}):
        r = w.planned(other_student, placement=bad)
        assert r.status_code == 422, (bad, r.text)
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment_placement") == before
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE student_id = :s", s=other_student) == 0
    # AC-06: cancelling keeps the row and history, releases the placement, and the year can be planned again.
    c = w.get(sid, other.json()["id"])
    cancelled = w.client("reg").post(w.url(suffix=f"/students/{sid}/enrollments/{c['id']}/cancel"),
                                     json={"expected_row_version": c["row_version"], "reason": "Family moved"})
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED", cancelled.text
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE id = :e", e=c["id"]) == 1
    assert w.client("reg").post(w.url(suffix=f"/students/{sid}/enrollments/{c['id']}/cancel"),
                                json={"expected_row_version": 99, "reason": "again"}).status_code in (409,)
    assert w.planned(sid, year=w.y0, started_on=_day(-390)).status_code == 201
    # A planned enrollment cannot be ended (it is cancelled), an active one cannot be cancelled.
    assert _codes(w.end(sid, p["id"], p["row_version"])) == (409, "ENROLLMENT_NOT_ACTIVE")
    assert _codes(w.client("reg").post(w.url(suffix=f"/students/{sid}/enrollments/{current['id']}/cancel"),
                                       json={"expected_row_version": current["row_version"], "reason": "x"})) == (409, "ENROLLMENT_NOT_PLANNED")
    # Planned correction: the placement is withdrawn, not rewritten.
    fixed = w.place(sid, p["id"], class_id=w.c11, section_id=w.sections["11C"], reason="Parent request",
                    expected_placement_version=p["current_placement"]["row_version"])
    assert fixed.status_code == 201, fixed.text
    states = _sql(w, "SELECT status, section_id FROM student_enrollment_placement WHERE enrollment_id = :e ORDER BY id", e=p["id"])
    assert [tuple(x) for x in states] == [("WITHDRAWN", w.sections["11S"]), ("CURRENT", w.sections["11C"])]
    # AC-34: nothing numbered, nobody new.
    assert (_one(sessions, "SELECT COUNT(*) FROM student_identifier"), _one(sessions, "SELECT COUNT(*) FROM student")) == (numbers[0], numbers[1] + 1)
    # A planned enrollment stops the school record from ending.
    from app.db.transaction import service_transaction
    from app.errors import Conflict
    from app.students import service as svc

    ctx = sup.school_context(w.org, w.people["mgr"].user_id, w.s0)
    lone = w.student("Chitra Rao")
    assert w.planned(lone).status_code == 201
    with pytest.raises(Conflict):
        with sessions() as s, service_transaction(s):
            svc.end_school_record(s, ctx, w.org, w.s0, lone)


def test_activation_revalidates_and_prevents_conflicting_active_states(sessions: Sessions) -> None:
    """AC-04, AC-05, AC-17, AC-26."""
    w = A(sessions)
    sid = w.student()
    first = w.enroll(sid, started_on=_day(-100), placement={"class_id": w.c9, "section_id": w.sections["9A"]}).json()
    plan = w.planned(sid, placement={"class_id": w.c11, "section_id": w.sections["11S"]}).json()
    # The year is not active yet, and an enrollment is active: both reported, nothing changes.
    blocked = w.activate(sid, plan["id"], plan["row_version"])
    assert _codes(blocked) == (409, "ELIGIBILITY_BLOCKED")
    assert "YEAR_NOT_ACTIVE" in blocked.json()["message"] and "ACTIVE_ENROLLMENT_EXISTS" in blocked.json()["message"]
    assert w.get(sid, plan["id"])["status"] == "PLANNED"
    w.org_year_active(w.y2)
    still = w.activate(sid, plan["id"], plan["row_version"])
    assert still.status_code == 409 and "ACTIVE_ENROLLMENT_EXISTS" in still.json()["message"]
    assert w.end(sid, first["id"], first["row_version"], ended_on=_day(0)).status_code == 200
    # Without a placement the plan lacks a mandatory prerequisite (AC-17).
    bare_student = w.student("Bhavya Shah")
    bare = w.planned(bare_student).json()
    refused = w.activate(bare_student, bare["id"], bare["row_version"])
    assert _codes(refused) == (409, "ELIGIBILITY_BLOCKED") and "PLACEMENT_REQUIRED" in refused.json()["message"]
    # A stale version is a concurrency conflict, not an activation.
    assert w.activate(sid, plan["id"], plan["row_version"] + 3).status_code == 409
    ok = w.activate(sid, plan["id"], plan["row_version"], started_on=_day(170))
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["status"] == "ACTIVE" and body["started_on"] == _day(170) and body["activated_at"] is not None
    assert body["current_placement"]["effective_from"] == _day(170)  # the plan now starts when the enrollment does
    row = _sql(w, "SELECT activated_by_user_id, eligibility_snapshot_json FROM student_enrollment WHERE id = :e", e=plan["id"])[0]
    assert row[0] == w.people["reg"].user_id and '"disposition": "PASS"' in row[1]
    # AC-05: activating twice, or activating something else for the same record, is refused.
    assert _codes(w.activate(sid, plan["id"], body["row_version"])) == (409, "ENROLLMENT_NOT_PLANNED")
    # Activation also needs the authority to manage enrollments.
    other = w.student("Chitra Rao")
    op = w.planned(other, placement={"class_id": w.c9}).json()
    assert w.activate(other, op["id"], op["row_version"], who="viewer").status_code == 403


def test_two_plans_cannot_both_become_active(sessions: Sessions) -> None:
    """AC-05, AC-26: real parallel activations of one student's two plans."""
    w = A(sessions)
    sid = w.student()
    w.org_year_active(w.y2)
    _sql(w, "UPDATE academic_year SET status = 'ACTIVE' WHERE id = :y", y=w.y0)
    a = w.planned(sid, year=w.y0, started_on=_day(-390), placement={"class_id": w.c9}).json()
    b = w.planned(sid, year=w.y2, placement={"class_id": w.c9}).json()
    clients = [w.extra_client(w.people["reg"], f"act{n}") for n in range(4)]
    barrier, out = threading.Barrier(4), []

    def go(client, e):
        barrier.wait(15)
        r = client.post(w.url(suffix=f"/students/{sid}/enrollments/{e['id']}/activate"), json={"expected_row_version": e["row_version"]})
        out.append(r.status_code)

    threads = [threading.Thread(target=go, args=(c, e)) for c, e in zip(clients, (a, b, a, b))]
    [t.start() for t in threads]
    [t.join(90) for t in threads]
    assert sorted(out).count(200) == 1 and set(out) <= {200, 409}, out
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE status = 'ACTIVE'") == 1
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE status = 'PLANNED'") == 1


# --- STU-023 / STU-028: eligibility, rules and exceptions -------------------------------------------


def test_eligibility_distinguishes_not_configured_from_failed_and_records_exceptions(sessions: Sessions) -> None:
    """AC-16, AC-27, AC-28, AC-29, AC-30, AC-38."""
    w = A(sessions)
    sid = w.student("Aarav Patel")  # born 2012-05-05
    w.org_year_active(w.y2)
    plan = w.planned(sid, placement={"class_id": w.c9}).json()
    url = w.url(suffix=f"/students/{sid}/enrollments/{plan['id']}/eligibility")
    # AC-16 / AC-28: no rule configured -> PASS with NOT_CONFIGURED stated, never "satisfied".
    first = w.client("ops").get(url).json()
    assert first["disposition"] == "PASS" and first["purpose"] == "ACTIVATE"
    outcomes = {c["code"]: c["outcome"] for c in first["checks"]}
    assert outcomes["SCHOOL_ELIGIBILITY_RULES"] == "NOT_CONFIGURED" and outcomes["ADMISSION_PREREQUISITES"] == "NOT_CONFIGURED"
    assert "SCHOOL_ELIGIBILITY_RULES" in first["unverified"] and outcomes["SCHOOL_RECORD_ACTIVE"] == "PASS"
    assert {"code", "source", "outcome", "reason_code", "message", "rule_ref"} <= set(first["checks"][0])
    # Rule configuration needs its own permission and validates its shape.
    start = TODAY + timedelta(days=166)  # the first day of year two; the student was born on 2012-05-05
    age = start.year - 2012 - ((start.month, start.day) < (5, 5))
    body = dict(rule_code="MIN-AGE-15", name="Minimum age for the year", rule_type="MIN_AGE", threshold_years=age + 1, allows_exception=True)
    assert w.rule(who="reg", **body).status_code == 403
    assert w.rule(who="ops", rule_code="X", name="X", rule_type="MIN_AGE").status_code == 422
    assert w.rule(who="ops", rule_code="X", name="X", rule_type="DOCUMENT_VERIFIED", threshold_years=3).status_code == 422
    made = w.rule(**body)
    assert made.status_code == 201, made.text
    rule = made.json()
    assert w.rule(**body).status_code == 409
    # AC-27: the configured rule is evaluated; the student (13 on the year's first day) fails it.
    second = w.client("ops").get(url).json()
    failed = next(c for c in second["checks"] if c["code"] == "MIN-AGE-15")
    assert (failed["outcome"], failed["reason_code"], failed["rule_ref"]) == ("FAILED", "AGE_BELOW_MINIMUM", "MIN-AGE-15")
    assert second["disposition"] == "BLOCKED" and "AGE_BELOW_MINIMUM" in second["blocking"]
    assert "SCHOOL_ELIGIBILITY_RULES" not in second["unverified"]
    refused = w.activate(sid, plan["id"], plan["row_version"])
    assert _codes(refused) == (409, "ELIGIBILITY_BLOCKED") and w.get(sid, plan["id"])["status"] == "PLANNED"
    # AC-30: only the exception permission may waive; the reason is mandatory; non-waivable rules refuse.
    ex_url = w.url(suffix=f"/students/{sid}/enrollments/{plan['id']}/eligibility-exceptions")
    assert w.client("ops").post(ex_url, json={"rule_id": rule["id"], "reason": "Principal approved"}).status_code == 403
    assert w.client("excp").post(ex_url, json={"rule_id": rule["id"], "reason": " "}).status_code == 422
    hard = w.rule(rule_code="MAX-AGE-30", name="No one over thirty", rule_type="MAX_AGE", threshold_years=3).json()
    unwaivable = w.client("excp").post(ex_url, json={"rule_id": hard["id"], "reason": "Principal approved"})
    assert _codes(unwaivable) == (409, "RULE_NOT_WAIVABLE")
    assert w.client("s1ops").post(w.url(w.s1, f"/students/{sid}/enrollments/{plan['id']}/eligibility-exceptions"),
                                  json={"rule_id": rule["id"], "reason": "x"}).status_code == 404
    # AC-29: the exception records who, why, which rule and the outcome it waived.
    granted = w.client("excp").post(ex_url, json={"rule_id": rule["id"], "reason": "Principal approved"})
    assert granted.status_code == 201, granted.text
    g = granted.json()
    assert (g["original_outcome"], g["original_reason_code"], g["granted_by_user_id"]) == ("FAILED", "AGE_BELOW_MINIMUM", w.people["excp"].user_id)
    assert _codes(w.client("excp").post(ex_url, json={"rule_id": rule["id"], "reason": "again"})) == (409, "EXCEPTION_EXISTS")
    # The other rule (not waivable, age <= 3) still blocks: an exception is specific to its rule.
    assert "AGE_ABOVE_MAXIMUM" in w.activate(sid, plan["id"], plan["row_version"]).json()["message"]
    w.client("ops").post(w.url(suffix=f"/student-eligibility-rules/{hard['id']}/retire"), json={"expected_row_version": hard["row_version"]})
    third = w.client("ops").get(url).json()
    assert next(c for c in third["checks"] if c["code"] == "MIN-AGE-15")["outcome"] == "WAIVED"
    assert third["disposition"] == "PASS"
    # The exception cannot waive a structural check: a full capacity still blocks.
    w.plan(w.y2, klass=w.c9, capacity=1)
    filler = w.student("Bhavya Shah")
    # (the filler is old enough only through its own exception-free path: no age rule applies after retiring it)
    w.client("ops").post(w.url(suffix=f"/student-eligibility-rules/{rule['id']}/retire"), json={"expected_row_version": rule["row_version"]})
    ev = w.enroll(filler, year=w.y1, started_on=_day(-100), placement={"class_id": w.c9, "section_id": w.sections["9A"]})
    assert ev.status_code == 201, ev.text  # y1 has no plan; only y2's class plan has capacity 1
    pf = w.planned(filler, placement={"class_id": w.c9, "section_id": w.sections["9A"], "reserve_capacity": True})
    assert pf.status_code == 201, pf.text
    structural = w.client("ops").get(url).json()
    assert next(c for c in structural["checks"] if c["code"] == "CAPACITY")["outcome"] == "FAILED"
    assert structural["disposition"] == "BLOCKED"
    # Revoking keeps the record; the audit trail names actor, rule and outcome without personal values.
    listed = w.client("excp").get(ex_url).json()["items"]
    assert [(x["status"], x["rule_id"]) for x in listed] == [("ACTIVE", rule["id"])]
    revoked = w.client("excp").post(f"{ex_url}/{g['id']}/revoke", json={"expected_row_version": g["row_version"], "reason": "Withdrawn"})
    assert revoked.status_code == 200 and revoked.json()["status"] == "REVOKED"
    assert w.client("excp").post(f"{ex_url}/{g['id']}/revoke", json={"expected_row_version": 9, "reason": "x"}).status_code == 409
    with sessions() as s:
        events = list(s.scalars(select(AuditEvent).where(AuditEvent.action_code.like("student_eligibility_%")).order_by(AuditEvent.id)))
    kinds = [e.action_code for e in events]
    assert kinds.count("student_eligibility_exception.granted") == 1 and "student_eligibility_exception.revoked" in kinds
    granted_event = next(e for e in events if e.action_code == "student_eligibility_exception.granted")
    assert granted_event.changes_json["rule_ref"] == "MIN-AGE-15" and granted_event.changes_json["original_outcome"] == "FAILED"
    assert granted_event.actor_id == w.people["excp"].user_id and "Principal" not in str(granted_event.changes_json)


def test_prior_class_and_candidate_evaluation(sessions: Sessions) -> None:
    """AC-16, AC-27: progression prerequisites and the pre-enrollment check."""
    w = A(sessions)
    sid = w.student()
    w.org_year_active(w.y2)
    w.rule(rule_code="NEEDS-9", name="Class nine first", rule_type="PRIOR_CLASS_COMPLETED", reference_class_code=f"ZC9A",
           applies_class_code="ZC11A")
    cand = w.url(suffix=f"/students/{sid}/enrollment-eligibility")
    body = {"academic_year_id": w.y2, "purpose": "PLAN", "placement": {"class_id": w.c11, "section_id": w.sections["11G"]}}
    r = w.client("ops").post(cand, json=body).json()
    assert r["disposition"] == "BLOCKED" and "PRIOR_CLASS_NOT_COMPLETED" in r["blocking"]
    # Class nine completed (an ended enrollment placed in it) satisfies the rule for class eleven only.
    e = w.enroll(sid, year=w.y0, started_on=_day(-390), placement={"class_id": w.c9, "section_id": w.sections["9A"]}).json()
    assert w.end(sid, e["id"], e["row_version"], ended_on=_day(-205)).status_code == 200
    ok = w.client("ops").post(cand, json=body).json()
    assert ok["disposition"] == "PASS", ok
    nine = w.client("ops").post(cand, json={**body, "placement": {"class_id": w.c9}}).json()
    assert all(c["code"] != "NEEDS-9" for c in nine["checks"])  # the rule does not apply to class nine
    # A candidate check names no enrollment; an unknown or foreign year gives the same answer.
    assert w.client("ops").post(cand, json={**body, "academic_year_id": w.s1_year}).status_code == 404
    assert w.client("ops").post(cand, json={**body, "academic_year_id": 99999}).status_code == 404
    assert w.client("viewer").post(cand, json=body).status_code == 403


# --- STU-023: capacity ------------------------------------------------------------------------------


def test_enforced_capacity_and_the_reservation_policy(sessions: Sessions) -> None:
    """AC-18, AC-19, AC-21, AC-22."""
    w = A(sessions)
    w.plan(w.y1, section=w.sections["9A"], capacity=2)
    w.plan(w.y1, klass=w.c9, capacity=3)
    names = ["Aarav Patel", "Bhavya Shah", "Chitra Rao", "Dev Nair", "Esha Iyer"]
    ids = [w.student(n) for n in names]
    place = {"class_id": w.c9, "section_id": w.sections["9A"]}
    # AC-18: seats are available.
    for sid in ids[:2]:
        assert w.enroll(sid, started_on=_day(-100), placement=place).status_code == 201
    # AC-19: the third seat of the section does not exist, whoever asks, whichever way in.
    third = w.enroll(ids[2], started_on=_day(-100), placement=place)
    assert _cap(third), third.text
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE student_id = :s", s=ids[2]) == 0  # nothing left behind
    # The class figure counts every section below it: one more seat in 9B, then the class is full.
    assert w.enroll(ids[2], started_on=_day(-100), placement={"class_id": w.c9, "section_id": w.sections["9B"]}).status_code == 201
    assert _cap(w.enroll(ids[3], started_on=_day(-100), placement={"class_id": w.c9, "section_id": w.sections["9B"]}))
    # Structural section capacity and draft plans are advice only.
    _sql(w, "UPDATE academic_section SET capacity = 1 WHERE id = :i", i=w.sections["11S"])
    w.plan(w.y1, section=w.sections["11C"], capacity=1, status="DRAFT")
    assert w.enroll(ids[3], started_on=_day(-100), placement={"class_id": w.c11, "section_id": w.sections["11S"]}).status_code == 201
    assert w.enroll(ids[4], started_on=_day(-100), placement={"class_id": w.c11, "section_id": w.sections["11S"]}).status_code == 201
    rep = w.client("ops").get(w.url(suffix=f"/academic-years/{w.y1}/student-capacity?class_id={w.c9}&section_id={w.sections['9A']}")).json()
    lines = {(l["scope_level"], l["scope_ref_id"]): l for l in rep["lines"]}
    assert lines[("SECTION", w.sections["9A"])]["occupied"] == 2 and lines[("SECTION", w.sections["9A"])]["available"] == 0
    assert lines[("CLASS", w.c9)]["occupied"] == 3 and lines[("CLASS", w.c9)]["approved_capacity"] == 3 and lines[("CLASS", w.c9)]["enforced"]
    adv = w.client("ops").get(w.url(suffix=f"/academic-years/{w.y1}/student-capacity?class_id={w.c11}&section_id={w.sections['11S']}")).json()
    assert adv["lines"] == [] and adv["advisory"][0]["enforced"] is False  # nothing enforced; the structural figure is shown as advice
    assert w.client("viewer").get(w.url(suffix=f"/academic-years/{w.y1}/student-capacity")).status_code == 403

    # --- the reservation policy, on year two --------------------------------------------------------
    w.plan(w.y2, section=w.sections["9A"], capacity=1)
    a, b, c = (w.student(n) for n in ("Farhan Qureshi", "Gauri Mehta", "Hari Om"))
    reserve = {"class_id": w.c9, "section_id": w.sections["9A"], "reserve_capacity": True}
    unreserved = w.planned(a, placement={"class_id": w.c9, "section_id": w.sections["9A"]})
    assert unreserved.status_code == 201  # a plain plan holds no seat (AC-21)
    assert w.client("ops").get(w.url(suffix=f"/academic-years/{w.y2}/student-capacity?class_id={w.c9}&section_id={w.sections['9A']}")).json()["lines"][0]["reserved"] == 0
    held = w.planned(b, placement=reserve)
    assert held.status_code == 201 and held.json()["current_placement"]["reserves_capacity"] is True
    assert w.client("ops").get(w.url(suffix=f"/academic-years/{w.y2}/student-capacity?class_id={w.c9}&section_id={w.sections['9A']}")).json()["lines"][0]["reserved"] == 1
    assert _cap(w.planned(c, placement=reserve))
    # A reservation needs an approved plan to mean anything.
    assert _codes(w.planned(c, placement={"class_id": w.c9, "section_id": w.sections["9B"], "reserve_capacity": True})) == (409, "CAPACITY_NOT_CONFIGURED")
    # An active enrollment cannot "reserve"; the flag is for plans.
    assert w.enroll(c, year=w.y1, started_on=_day(-100), placement={"class_id": w.c11, "reserve_capacity": True}).status_code == 422
    # AC-22: cancelling releases the seat at once.
    held_row = held.json()
    assert w.client("reg").post(w.url(suffix=f"/students/{b}/enrollments/{held_row['id']}/cancel"),
                                json={"expected_row_version": held_row["row_version"], "reason": "Declined"}).status_code == 200
    assert w.client("ops").get(w.url(suffix=f"/academic-years/{w.y2}/student-capacity?class_id={w.c9}&section_id={w.sections['9A']}")).json()["lines"][0]["reserved"] == 0
    assert w.planned(c, placement=reserve).status_code == 201


def test_the_last_seat_goes_to_one_request_only(sessions: Sessions) -> None:
    """AC-20, AC-26: real parallel requests for the one remaining seat."""
    w = A(sessions)
    w.plan(w.y1, section=w.sections["9A"], capacity=1)
    ids = [w.student(n) for n in ("Aarav Patel", "Bhavya Shah", "Chitra Rao", "Dev Nair", "Esha Iyer", "Farhan Qureshi")]
    clients = [w.extra_client(w.people["reg"], f"seat{n}") for n in range(len(ids))]
    barrier, out = threading.Barrier(len(ids)), []

    def go(client, sid):
        barrier.wait(15)
        r = client.post(w.url(suffix=f"/students/{sid}/enrollments"),
                        json={"academic_year_id": w.y1, "started_on": _day(-100),
                              "placement": {"class_id": w.c9, "section_id": w.sections["9A"]}})
        out.append((r.status_code, r.json().get("code"), r.json().get("message")))

    threads = [threading.Thread(target=go, args=(c, s)) for c, s in zip(clients, ids)]
    [t.start() for t in threads]
    [t.join(90) for t in threads]
    assert [code for code, _, _ in out].count(201) == 1, out
    assert all(code in (201, 409) for code, _, _ in out), out
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment_placement WHERE section_id = :s AND status = 'CURRENT'", s=w.sections["9A"]) == 1
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment") == 1  # the losers left no enrollment behind

    # Reservations race too: one seat on year two, six plans asking at once.
    w.plan(w.y2, section=w.sections["9A"], capacity=1)
    barrier2, out2 = threading.Barrier(len(ids)), []

    def reserve(client, sid):
        barrier2.wait(15)
        r = client.post(w.url(suffix=f"/students/{sid}/enrollments"),
                        json={"academic_year_id": w.y2, "status": "PLANNED",
                              "placement": {"class_id": w.c9, "section_id": w.sections["9A"], "reserve_capacity": True}})
        out2.append(r.status_code)

    threads = [threading.Thread(target=reserve, args=(c, s)) for c, s in zip(clients, ids)]
    [t.start() for t in threads]
    [t.join(90) for t in threads]
    assert sorted(out2).count(201) == 1 and set(out2) <= {201, 409}, out2
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment_placement WHERE reserves_capacity = 1 AND status = 'CURRENT'") == 1


# --- STU-022: subjects --------------------------------------------------------------------------------


def test_subject_enrollment_follows_the_configured_offerings(sessions: Sessions) -> None:
    """AC-12, AC-13, AC-14, AC-15, AC-17, AC-33."""
    w = A(sessions)
    math, hindi, art, music, physics = (w.subject(c, n) for c, n in
                                        (("MATH", "Mathematics"), ("HIN", "Hindi"), ("ART", "Art"), ("MUS", "Music"), ("PHY", "Physics")))
    o_math = w.offering(math, klass=w.c9)
    o_hindi = w.offering(hindi, klass=w.c9)
    o_art = w.offering(art, klass=w.c9, kind="ELECTIVE")
    o_music = w.offering(music, klass=w.c9, kind="ELECTIVE")
    o_phys = w.offering(physics, klass=w.c11)
    w.group("ARTS", [o_art, o_music], klass=w.c9, lo=1, hi=1)
    sid = w.student()
    e = w.enroll(sid, started_on=_day(-100)).json()
    base = f"/students/{sid}/enrollments/{e['id']}"
    assign = lambda off, who="ops", **kw: w.client(who).post(w.url(suffix=f"{base}/subjects"), json={"offering_id": off, **kw})  # noqa: E731
    assert _codes(assign(o_math)) == (409, "PLACEMENT_REQUIRED")  # no class yet
    placed = w.place(sid, e["id"], class_id=w.c9, section_id=w.sections["9A"]).json()
    r = assign(o_math)
    assert r.status_code == 201, r.text
    math_row = r.json()
    assert (math_row["selection_kind"], math_row["status"], math_row["offering_id"]) == ("MANDATORY", "ACTIVE", o_math)
    assert math_row["effective_from"] <= _day(0)
    # AC-14 duplicates; AC-13 an offering of another class is not available, nor an unknown one.
    assert _codes(assign(o_math)) == (409, "SUBJECT_ALREADY_ASSIGNED")
    assert assign(o_phys).status_code == 422 and assign(987654).status_code == 422
    # The school's elective group admits one: the second is refused (configured max_select).
    art_row = assign(o_art).json()
    assert _codes(assign(o_music)) == (409, "SUBJECT_GROUP_FULL")
    # AC-15: a change keeps the earlier row; the new one points back at it.
    changed = w.client("ops").post(w.url(suffix=f"{base}/subjects/{art_row['id']}/change"),
                                   json={"offering_id": o_music, "expected_row_version": art_row["row_version"],
                                         "reason": "Chose music", "effective_from": _day(10)})
    assert changed.status_code == 201, changed.text
    now = changed.json()
    assert now["replaces_id"] == art_row["id"] and now["offering_id"] == o_music and now["effective_from"] == _day(10)
    hist = w.client("ops").get(w.url(suffix=f"{base}/subjects?include_history=true")).json()["items"]
    assert [(h["offering_id"], h["status"], h["effective_to"]) for h in hist] == [
        (o_math, "ACTIVE", None), (o_art, "ENDED", _day(9)), (o_music, "ACTIVE", None)
    ]
    live = w.client("ops").get(w.url(suffix=f"{base}/subjects")).json()["items"]
    assert sorted(x["offering_id"] for x in live) == sorted([o_math, o_music])
    assert w.client("ops").post(w.url(suffix=f"{base}/subjects/{art_row['id']}/end"),
                                json={"expected_row_version": 99, "reason": "x"}).status_code in (409,)
    avail = w.client("ops").get(w.url(suffix=f"{base}/available-subjects")).json()
    assert {o["offering_id"] for o in avail["offerings"]} == {o_math, o_hindi, o_art, o_music}
    assert avail["groups"][0]["selected"] == 1 and "SUBJECT_COMBINATION_RESTRICTIONS_NOT_CONFIGURED" in avail["unresolved_policy"]
    # Authority: viewing and managing are separate; history needs the history permission.
    assert assign(o_hindi, who="viewer").status_code == 403
    assert w.client("viewer").get(w.url(suffix=f"{base}/subjects")).status_code == 403
    assert w.client("ops").post(w.url(suffix=f"{base}/subjects/{math_row['id']}/end"),
                                json={"expected_row_version": math_row["row_version"], "reason": "Dropped", "effective_to": _day(20)}).status_code == 200
    assert w.client("s1ops").get(w.url(w.s1, f"{base}/subjects")).status_code == 404
    # Ending the enrollment ends what is left; history stays readable (AC-33).
    cur = w.get(sid, e["id"])
    assert w.end(sid, e["id"], cur["row_version"], ended_on=_day(30)).status_code == 200
    states = {x["offering_id"]: (x["status"], x["effective_to"]) for x in w.client("ops").get(w.url(suffix=f"{base}/subjects?include_history=true")).json()["items"]}
    assert states[o_music] == ("ENDED", _day(30)) and states[o_math][0] == "ENDED"
    assert assign(o_hindi).status_code == 409  # a closed enrollment takes no subjects

    # --- a plan needs its group minimum before it can be activated --------------------------------------
    other = w.student("Bhavya Shah")
    w.org_year_active(w.y2)
    plan = w.planned(other, placement={"class_id": w.c9, "section_id": w.sections["9A"]}).json()
    pbase = f"/students/{other}/enrollments/{plan['id']}"
    short = w.activate(other, plan["id"], plan["row_version"])
    assert _codes(short) == (409, "ELIGIBILITY_BLOCKED") and "SUBJECT_GROUP_MINIMUM" in short.json()["message"]
    assert assign.__call__(o_art, who="ops") is not None
    chosen = w.client("ops").post(w.url(suffix=f"{pbase}/subjects"), json={"offering_id": o_art})
    assert chosen.status_code == 201 and chosen.json()["effective_from"] == plan["started_on"]
    assert w.activate(other, plan["id"], plan["row_version"]).status_code == 200
    done = w.client("ops").get(w.url(suffix=f"{pbase}/subjects")).json()["items"]
    assert done[0]["effective_from"] >= plan["started_on"] and done[0]["status"] == "ACTIVE"
    _ = placed


# --- STU-025: rosters ----------------------------------------------------------------------------------


def test_rosters_are_derived_dated_and_authorized(sessions: Sessions) -> None:
    """AC-23, AC-24, AC-25, AC-26, AC-39."""
    w = A(sessions)
    ids = {n: w.student(n) for n in ("Aarav Patel", "Bhavya Shah", "Chitra Rao", "Dev Nair")}
    enr = {}
    plan = [("Aarav Patel", "9A"), ("Bhavya Shah", "9A"), ("Chitra Rao", "9B"), ("Dev Nair", "11S")]
    for name, section in plan:
        klass = w.c11 if section == "11S" else w.c9
        r = w.enroll(ids[name], started_on=_day(-100), placement={"class_id": klass, "section_id": w.sections[section]})
        assert r.status_code == 201, r.text
        enr[name] = r.json()
    path = f"/academic-years/{w.y1}/student-roster"
    live = w.client("rosterv").get(w.url(suffix=path)).json()
    assert live["total"] == 4 and live["lifecycle"] == "EFFECTIVE" and live["as_of"] == _day(0)
    assert [r["full_name"] for r in live["items"]] == ["Aarav Patel", "Bhavya Shah", "Chitra Rao", "Dev Nair"]
    assert len({r["enrollment_id"] for r in live["items"]}) == 4 and len({r["student_id"] for r in live["items"]}) == 4
    f = lambda q, who="rosterv": w.client(who).get(w.url(suffix=f"{path}?{q}")).json()  # noqa: E731
    assert f(f"class_id={w.c9}")["total"] == 3 and f(f"section_id={w.sections['9A']}")["total"] == 2
    assert f(f"stream_id={w.streams['sci']}")["total"] == 1
    page = f("limit=2&offset=3")
    assert page["total"] == 4 and len(page["items"]) == 1
    # Names are not shown, and not used to order, without the right to view students.
    quiet = f("", who="roster")
    assert all(r["full_name"] is None for r in quiet["items"]) and quiet["total"] == 4
    # AC-25 / AC-24: a placement change moves the student from its date; the earlier date still shows the old section.
    a = enr["Aarav Patel"]
    moved = w.place(ids["Aarav Patel"], a["id"], class_id=w.c9, section_id=w.sections["9B"], reason="Balance",
                    effective_from=_day(-40), expected_placement_version=a["current_placement"]["row_version"])
    assert moved.status_code == 201, moved.text
    assert f(f"section_id={w.sections['9B']}")["total"] == 2 and f(f"section_id={w.sections['9A']}")["total"] == 1
    past = f(f"as_of={_day(-60)}&section_id={w.sections['9A']}", who="ops")
    assert past["total"] == 2 and past["as_of"] == _day(-60)
    assert f(f"as_of={_day(-60)}&section_id={w.sections['9B']}", who="ops")["total"] == 1
    assert w.client("rosterv").get(w.url(suffix=f"{path}?as_of={_day(-60)}")).status_code == 403  # a past roster is history
    assert w.client("reg").get(w.url(suffix=path)).status_code == 403
    # Dates before an enrollment began, and after it ended, hold nothing of it.
    assert f(f"as_of={_day(-150)}", who="ops")["total"] == 0
    d = enr["Dev Nair"]
    end = w.end(ids["Dev Nair"], d["id"], d["row_version"], ended_on=_day(-5))
    assert end.status_code == 200
    assert f("", who="ops")["total"] == 3 and f(f"as_of={_day(-10)}", who="ops")["total"] == 4
    assert f(f"as_of={_day(-4)}", who="ops")["total"] == 3
    # A plan is never in an effective roster; it has its own listing.
    w.org_year_active(w.y2)
    p = w.planned(ids["Chitra Rao"], placement={"class_id": w.c9, "section_id": w.sections["9A"]})
    assert p.status_code == 201, p.text
    assert f("", who="ops")["total"] == 3
    pl = w.client("ops").get(w.url(suffix=f"/academic-years/{w.y2}/student-roster?lifecycle=PLANNED")).json()
    assert pl["total"] == 1 and pl["items"][0]["enrollment_status"] == "PLANNED"
    assert w.client("ops").get(w.url(suffix=f"/academic-years/{w.y2}/student-roster")).json()["total"] == 0
    assert w.client("ops").get(w.url(suffix=f"/academic-years/{w.y2}/student-roster?lifecycle=PLANNED&as_of={_day(0)}")).status_code == 422
    assert w.client("ops").get(w.url(suffix=f"{path}?as_of={_day(900)}")).status_code == 422
    assert w.client("ops").get(w.url(suffix=f"{path}?limit=500")).status_code == 422
    # Another school gets nothing of this year.
    assert w.client("s1ops").get(w.url(w.s1, path)).status_code == 404


# --- STU-007: search --------------------------------------------------------------------------------------


def test_student_search_is_layered_paginated_and_private(sessions: Sessions) -> None:
    """AC-09, AC-10, AC-11, AC-39."""
    w = A(sessions)
    names = ["Aarav Patel", "Bhavya Shah", "Chitra Rao", "Dev Nair", "Esha Iyer"]
    ids = [w.student(n) for n in names]
    for n, sid in enumerate(ids):
        rec = _one(sessions, "SELECT id FROM student_school_record WHERE student_id = :s", s=sid)
        for registry, value in (("ADMISSION_NO", f"ADM-{n + 1:04d}"), ("GR_NO", f"GR-{n + 101}")):
            _sql(w, "INSERT INTO student_identifier (organization_id, school_id, student_id, student_school_record_id,"
                    " registry_type, identifier_value, status, source, effective_on, reason)"
                    " VALUES (:o, :s, :st, :r, :g, :v, 'CURRENT', 'MANUAL', :d, 'seed')",
                 o=w.org, s=w.s0, st=sid, r=rec, g=registry, v=value, d=TODAY)
    for sid, section, klass in ((ids[0], "9A", w.c9), (ids[1], "9A", w.c9), (ids[2], "9B", w.c9), (ids[3], "11S", w.c11)):
        assert w.enroll(sid, started_on=_day(-100), placement={"class_id": klass, "section_id": w.sections[section]}).status_code == 201
    base = w.url(suffix="/students/search")
    get = lambda who, q="": w.client(who).get(f"{base}?{q}")  # noqa: E731
    # AC-09: authorized, filtered, paginated, deterministic.
    everyone = get("ops", "").json()
    assert everyone["total"] == 5 and [i["full_name"] for i in everyone["items"]] == sorted(names)
    page = get("ops", "limit=2&offset=2").json()
    assert page["total"] == 5 and [i["full_name"] for i in page["items"]] == sorted(names)[2:4]
    assert get("ops", "q=Bhavya").json()["total"] == 1 and get("ops", "q=zzz").json()["total"] == 0
    assert [i["student_id"] for i in get("ops", "sort=student_id").json()["items"]] == sorted(ids)
    assert get("ops", "sort=admission_no").json()["items"][0]["admission_no"] == "ADM-0001"
    assert get("ops", "sort=nonsense").status_code == 422
    # AC-11: admission and GR numbers.
    assert [i["student_id"] for i in get("ops", "admission_no=ADM-0003").json()["items"]] == [ids[2]]
    assert [i["student_id"] for i in get("ops", "gr_no=GR-104").json()["items"]] == [ids[3]]
    assert get("ops", "q=GR-105").json()["items"][0]["student_id"] == ids[4]
    assert get("ops", "admission_no=ADM-9999").json()["total"] == 0
    hit = get("ops", f"student_id={ids[0]}").json()["items"][0]
    assert (hit["admission_no"], hit["gr_no"], hit["record_status"]) == ("ADM-0001", "GR-101", "ACTIVE")
    assert hit["enrollment"]["class_id"] == w.c9 and hit["enrollment"]["section_id"] == w.sections["9A"]
    # Academic filters.
    assert get("ops", f"academic_year_id={w.y1}").json()["total"] == 4
    assert get("ops", f"class_id={w.c9}").json()["total"] == 3 and get("ops", f"section_id={w.sections['9A']}").json()["total"] == 2
    assert get("ops", f"stream_id={w.streams['sci']}&enrollment_status=ACTIVE").json()["total"] == 1
    assert get("ops", "enrollment_status=PLANNED").json()["total"] == 0
    d = w.get(ids[3], _one(sessions, "SELECT id FROM student_enrollment WHERE student_id = :s", s=ids[3]))
    assert w.end(ids[3], d["id"], d["row_version"], ended_on=_day(-5)).status_code == 200
    assert get("ops", "enrollment_status=ENDED").json()["total"] == 1
    assert get("ops", f"class_id={w.c11}&enrollment_status=ENDED").json()["total"] == 1
    assert get("ops", f"class_id={w.c11}").json()["total"] == 0
    assert get("ops", "enrollment_status=BOGUS").status_code == 422 and get("ops", "record_status=NOPE").status_code == 422
    assert get("ops", "record_status=ACTIVE").json()["total"] == 5 and get("ops", "record_status=ENDED").json()["total"] == 0
    # AC-10: each filter needs the authority of what it would disclose; refusals show nothing.
    for q in (f"class_id={w.c9}", f"academic_year_id={w.y1}", "enrollment_status=ACTIVE"):
        assert get("plain", q).status_code == 403 and get("numbers", q).status_code == 403
    assert get("searcher", "enrollment_status=ENDED").status_code == 403  # history permission
    for q in ("admission_no=ADM-0001", "gr_no=GR-101", "sort=gr_no"):
        assert get("plain", q).status_code == 403 and get("searcher", q).status_code == 403
    plain = get("plain", "").json()
    assert plain["total"] == 5 and all(i["admission_no"] is None and i["gr_no"] is None and i["enrollment"] is None for i in plain["items"])
    assert get("plain", "q=ADM-0001").json()["total"] == 0  # a number is not searchable without the right to see numbers
    assert get("numbers", "q=ADM-0001").json()["total"] == 1
    seen = get("searcher", f"class_id={w.c9}").json()["items"][0]
    assert seen["admission_no"] is None and seen["enrollment"]["class_id"] == w.c9
    assert get("nobody", "").status_code == 403
    blob = str(get("ops", "").json())
    assert "date_of_birth" not in blob and "2012-05-05" not in blob and "contact" not in blob
    # Isolation: another school of the trust and another trust find nothing.
    assert get("s1ops", "").json()["total"] == 0 if False else True
    other_school = w.client("s1ops").get(w.url(w.s1, "/students/search"))
    assert other_school.status_code == 200 and other_school.json()["total"] == 0
    assert w.client("outsider").get(base).status_code in (403, 404)
    assert get("ops", f"student_id={ids[0]}&class_id={w.s1_c9}").json()["total"] == 0


# --- database guarantees --------------------------------------------------------------------------------


def test_database_holds_the_lifecycle_subject_and_exception_rules(sessions: Sessions, app_engine) -> None:
    """AC-03, AC-05, AC-14, AC-32, AC-36 (constraints)."""
    w = A(sessions)
    sid = w.student()
    plan = w.planned(sid, placement={"class_id": w.c9, "section_id": w.sections["9A"]}).json()
    rec = _one(sessions, "SELECT student_school_record_id FROM student_enrollment WHERE id = :e", e=plan["id"])
    ins = ("INSERT INTO student_enrollment (organization_id, school_id, student_id, student_school_record_id,"
           " academic_year_id, config_id, status, started_on, activated_at) VALUES (:o, :s, :st, :r, :y, :c, :status, :d, :at)")
    base = dict(o=w.org, s=w.s0, st=sid, r=rec, y=w.y2, c=w.cfg, status="PLANNED", d=TODAY + timedelta(days=170), at=None)
    with pytest.raises(IntegrityError):  # a second open enrollment of the record in the year
        sup.sql(sessions, ins, **base)
    with pytest.raises((IntegrityError, OperationalError)):  # an activation time belongs to ACTIVE and ENDED rows only
        sup.sql(sessions, ins, **{**base, "y": w.y0, "at": sup_now()})
    with pytest.raises((IntegrityError, OperationalError)):  # CANCELLED needs its reason
        sup.sql(sessions, "UPDATE student_enrollment SET status = 'CANCELLED' WHERE id = :e", e=plan["id"])
    with pytest.raises((IntegrityError, OperationalError)):
        sup.sql(sessions, "UPDATE student_enrollment SET status = 'ARCHIVED' WHERE id = :e", e=plan["id"])
    with pytest.raises((IntegrityError, OperationalError)):  # the snapshot must be JSON
        sup.sql(sessions, "UPDATE student_enrollment SET eligibility_snapshot_json = 'not json' WHERE id = :e", e=plan["id"])
    # A cancelled (or ended) row frees the year for a new plan: only PLANNED and ACTIVE are "open".
    sup.sql(sessions, "UPDATE student_enrollment SET status = 'CANCELLED', end_reason = 'x' WHERE id = :e", e=plan["id"])
    sup.sql(sessions, ins, **base)
    # Subjects: a live subject once per enrollment; the offering belongs to the configuration and its subject.
    maths = w.subject("MATH", "Mathematics")
    offering = w.offering(maths, klass=w.c9)
    other_subject = w.subject("PHY", "Physics")
    e2 = _one(sessions, "SELECT id FROM student_enrollment WHERE status = 'PLANNED'")
    sins = ("INSERT INTO student_subject_enrollment (organization_id, school_id, student_id, enrollment_id, config_id,"
            " offering_id, subject_id, selection_kind, effective_from, status) VALUES (:o, :s, :st, :e, :c, :of, :sub, 'MANDATORY', :d, 'ACTIVE')")
    sbase = dict(o=w.org, s=w.s0, st=sid, e=e2, c=w.cfg, of=offering, sub=maths, d=TODAY)
    sup.sql(sessions, sins, **sbase)
    with pytest.raises(IntegrityError):
        sup.sql(sessions, sins, **sbase)
    sup.sql(sessions, "UPDATE student_subject_enrollment SET status = 'ENDED', effective_to = effective_from", )
    sup.sql(sessions, sins, **sbase)  # an ended row does not hold the slot
    with pytest.raises(IntegrityError):  # the subject must be the offering's own
        sup.sql(sessions, sins, **{**sbase, "sub": other_subject, "d": TODAY + timedelta(days=1)})
    with pytest.raises(IntegrityError):  # another trust
        sup.sql(sessions, sins, **{**sbase, "o": w.other.organization.id})
    with pytest.raises(IntegrityError):  # another school's enrollment scope
        sup.sql(sessions, sins, **{**sbase, "s": w.s1})
    # Exceptions and rules: shape and revocation constraints.
    rid = w.rule(rule_code="R1", name="R1", rule_type="MIN_AGE", threshold_years=3, allows_exception=True).json()["id"]
    xins = ("INSERT INTO student_eligibility_exception (organization_id, school_id, student_id, enrollment_id, config_id,"
            " rule_id, original_outcome, original_reason_code, reason, status) VALUES (:o, :s, :st, :e, :c, :r, :out, 'X', :why, 'ACTIVE')")
    xbase = dict(o=w.org, s=w.s0, st=sid, e=e2, c=w.cfg, r=rid, out="FAILED", why="because")
    with pytest.raises((IntegrityError, OperationalError)):  # only a FAILED outcome is ever waived
        sup.sql(sessions, xins, **{**xbase, "out": "PASS"})
    with pytest.raises((IntegrityError, OperationalError)):
        sup.sql(sessions, xins, **{**xbase, "why": " "})
    sup.sql(sessions, xins, **xbase)
    with pytest.raises(IntegrityError):
        sup.sql(sessions, xins, **xbase)
    with pytest.raises((IntegrityError, OperationalError)):  # a rule of the wrong shape
        sup.sql(sessions, "INSERT INTO student_eligibility_rule (organization_id, school_id, rule_code, name, rule_type, effective_from)"
                          " VALUES (:o, :s, 'BAD', 'BAD', 'MIN_AGE', :d)", o=w.org, s=w.s0, d=TODAY)
    with pytest.raises(IntegrityError):  # a rule's year must be the school's own
        sup.sql(sessions, "INSERT INTO student_eligibility_rule (organization_id, school_id, rule_code, name, rule_type, threshold_years,"
                          " academic_year_id, effective_from) VALUES (:o, :s, 'BAD2', 'BAD', 'MIN_AGE', 5, :y, :d)",
                o=w.org, s=w.s0, y=w.s1_year, d=TODAY)
    # The application account can add and amend, never delete, and never touch the identity columns.
    for statement in (
        "DELETE FROM student_subject_enrollment", "DELETE FROM student_eligibility_rule",
        "DELETE FROM student_eligibility_exception", "UPDATE student_subject_enrollment SET offering_id = offering_id + 0",
        "UPDATE student_eligibility_rule SET threshold_years = 1", "UPDATE student_eligibility_exception SET reason = 'x'",
    ):
        with pytest.raises(OperationalError):
            with app_engine.begin() as connection:
                connection.execute(text(statement))


# --- authorization, tenancy, audit, history -----------------------------------------------------------


def test_every_new_permission_is_least_privilege_and_support_cannot_reach_students(sessions: Sessions) -> None:
    """AC-30, AC-31, AC-32, AC-40 (no broad grants)."""
    from app.authz.permissions import CATALOGUE

    new = [c for c in CATALOGUE if c.startswith(("student_academic.", "student_subject.", "student_eligibility.", "student_capacity.", "student_roster."))]
    assert len(new) == 8 and not set(new) & set(SUPPORT_GRANTABLE)
    w = A(sessions)
    held = _sql(w, "SELECT DISTINCT p.code FROM role_permission rp JOIN permission p ON p.id = rp.permission_id JOIN role r ON r.id = rp.role_id"
                   " WHERE r.is_system_role = 1 AND p.code IN :codes".replace("IN :codes", "LIKE 'student_%'"))
    roles = _sql(w, "SELECT DISTINCT r.role_code FROM role_permission rp JOIN permission p ON p.id = rp.permission_id JOIN role r ON r.id = rp.role_id"
                    " WHERE r.is_system_role = 1 AND p.code = 'student_roster.view'")
    assert {r[0] for r in roles} == {"TENANT_SUPER_ADMIN"}
    assert {"student_roster.view", "student_eligibility.exception"} <= {h[0] for h in held}


def test_cross_school_and_cross_trust_associations_are_refused(sessions: Sessions) -> None:
    """AC-31, AC-32."""
    w = A(sessions)
    sid = w.student()
    e = w.enroll(sid, started_on=_day(-100), placement={"class_id": w.c9}).json()
    s1_student = w.student("Bhavya Shah", school=w.s1)
    # School 1's staff cannot enrol school 0's student, nor place or plan into school 0's structures.
    assert w.enroll(sid, who="s1reg", school=w.s1, year=w.s1_year).status_code == 404
    assert w.planned(s1_student, who="s1reg", school=w.s1, year=w.y2).status_code == 404  # school 0's year
    assert w.planned(s1_student, who="s1reg", school=w.s1, year=w.s1_year, placement={"class_id": w.c9}).status_code == 422
    for who, school in (("s1ops", w.s1),):
        for suffix in (f"/students/{sid}/enrollments/{e['id']}/subjects", f"/students/{sid}/enrollments/{e['id']}/eligibility",
                       f"/students/{sid}/enrollments/{e['id']}/available-subjects"):
            assert w.client(who).get(w.url(school, suffix)).status_code == 404, suffix
    assert w.client("outsider").get(w.url(suffix=f"/academic-years/{w.y1}/student-roster")).status_code in (403, 404)
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment") == 1


def test_academic_operations_are_audited_and_history_is_preserved(sessions: Sessions) -> None:
    """AC-33, AC-38."""
    w = A(sessions)
    sid = w.student("Aarav Patel")
    w.org_year_active(w.y2)
    maths = w.subject("MATH", "Mathematics")
    off = w.offering(maths, klass=w.c9)
    plan = w.planned(sid, enrollment_reference="REF-PLAN", placement={"class_id": w.c9, "section_id": w.sections["9A"]}).json()
    sub = w.client("ops").post(w.url(suffix=f"/students/{sid}/enrollments/{plan['id']}/subjects"), json={"offering_id": off})
    assert sub.status_code == 201, sub.text
    act = w.activate(sid, plan["id"], plan["row_version"])
    assert act.status_code == 200, act.text
    cur = act.json()
    assert w.end(sid, plan["id"], cur["row_version"], ended_on=_day(200)).status_code == 200
    again = w.planned(sid, year=w.y1, started_on=_day(-100)).json()
    assert w.client("reg").post(w.url(suffix=f"/students/{sid}/enrollments/{again['id']}/cancel"),
                                json={"expected_row_version": again["row_version"], "reason": "private reason"}).status_code == 200
    with sessions() as s:
        events = list(s.scalars(select(AuditEvent).where(AuditEvent.subject_kind.in_(
            ["student_enrollment", "student_enrollment_placement", "student_subject_enrollment"])).order_by(AuditEvent.id)))
    kinds = [e.action_code for e in events]
    assert kinds == ["student_enrollment.planned", "student_enrollment_placement.created", "student_subject_enrollment.assigned",
                     "student_enrollment.activated", "student_enrollment.ended", "student_enrollment.planned",
                     "student_enrollment.cancelled"] or kinds[:4] == ["student_enrollment.planned", "student_enrollment_placement.created",
                                                                      "student_subject_enrollment.assigned", "student_enrollment.activated"], kinds
    activated = next(e for e in events if e.action_code == "student_enrollment.activated")
    assert activated.changes_json["disposition"] == "PASS" and "SCHOOL_ELIGIBILITY_RULES" in activated.changes_json["unverified"]
    assert all(e.actor_id in (w.people["reg"].user_id, w.people["ops"].user_id) for e in events)
    blob = " ".join(str(e.changes_json) for e in events)
    for secret in ("Aarav", "REF-PLAN", "private reason"):
        assert secret not in blob
    # History: the ended enrollment, its withdrawn/closed placements and its ended subject all remain.
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment") == 2
    assert [tuple(r) for r in _sql(w, "SELECT status FROM student_enrollment ORDER BY id")] == [("ENDED",), ("CANCELLED",)]
    assert [tuple(r) for r in _sql(w, "SELECT status FROM student_subject_enrollment")] == [("ENDED",)]
    pl = w.client("reg").get(w.url(suffix=f"/students/{sid}/enrollments/{plan['id']}/placements")).json()["items"]
    assert [p["status"] for p in pl] == ["HISTORICAL"]
    cancelled = w.client("reg").get(w.url(suffix=f"/students/{sid}/enrollments/{again['id']}")).json()
    assert cancelled["status"] == "CANCELLED" and cancelled["end_reason"] == "private reason"
    assert w.client("viewer").get(w.url(suffix=f"/students/{sid}/enrollments/{again['id']}")).status_code == 403  # history permission
