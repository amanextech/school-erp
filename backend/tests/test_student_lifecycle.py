"""STU-IMPL-006: inter-school transfer, bulk promotion, withdrawal, certificates and readmission
(STU-009 .. STU-013). Synthetic data; HTTP-level plus direct SQL for database guarantees. Acceptance
criteria AC-01 .. AC-42 are named in the docstrings (AC-37 .. AC-42 are evidenced by the migration, privilege
and regression runs reported with the assignment)."""

from __future__ import annotations

import json
import threading
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.audit.models import AuditEvent
from app.authz.permissions import SUPPORT_GRANTABLE
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_student_academic_ops import OPS, A
from tests.test_student_enrollment import _day, _sql
from tests.test_student_register import START, TODAY, _one

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

TRANSFER_SRC = ("student_transfer.view", "student_transfer.request")
TRANSFER_DST = ("student_transfer.view", "student_transfer.decide", "student_transfer.complete",
                "student.view", "student_enrollment.view", "student_enrollment.manage", "student_placement.manage")
PROMO = ("student_promotion.preview", "student_promotion.review", "student_promotion.execute")
CERT = ("student_certificate.view", "student_certificate.issue")
LIFE = OPS + TRANSFER_SRC + PROMO + CERT + (
    "student_withdrawal.manage", "student_lifecycle.view", "student_readmission.manage",
    "student_identifier.allocate", "student_register.manage", "student_register.decide",
)


class L(A):
    """A (two schools, three years, students) plus people with the lifecycle permissions."""

    def __init__(self, sessions: Sessions) -> None:
        super().__init__(sessions)
        p = sup.make_principal
        t = self.t
        self.people["life"] = p(sessions, t, "life", 0, permissions=LIFE)
        self.people["promoter"] = p(sessions, t, "promoter", 0, permissions=OPS + PROMO[:1])
        self.people["reviewer"] = p(sessions, t, "reviewer", 0, permissions=("student_promotion.review", "student_promotion.preview"))
        self.people["certfix"] = p(sessions, t, "certfix", 0, permissions=LIFE + ("student_certificate.correct",))
        self.people["certcfg"] = p(sessions, t, "certcfg", 0,
                                   permissions=("student_certificate.configure", "student_certificate.view"))
        self.people["srcdec"] = p(sessions, t, "srcdec", 0, permissions=("student_transfer.decide", "student_transfer.view"))
        self.people["dest"] = p(sessions, t, "dest", 1, permissions=TRANSFER_DST)
        self.people["s1life"] = p(sessions, t, "s1life", 1, permissions=LIFE + TRANSFER_DST)
        self.people["viewer0"] = p(sessions, t, "viewer0", 0, permissions=("student.view", "student_lifecycle.view",
                                                                           "student_certificate.view", "student_transfer.view"))
        self.org_year_active(self.s1_year)

    # --- helpers ------------------------------------------------------------------------------------------
    def scheme(self, registry: str, prefix: str, school: int | None = None) -> dict:
        admin = self.client("admin")
        created = admin.post(self.url(school, "/numbering-schemes"), json={
            "scheme_code": f"{registry[:3]}{prefix.strip('-')}"[:40], "reference_type": registry, "prefix": prefix,
            "padding_width": 4, "start_number": 1, "format_pattern": "{PREFIX}{SEQ}", "reset_policy": "NEVER",
            "effective_from": START})
        assert created.status_code == 201, created.text
        done = admin.post(self.url(school, f"/numbering-schemes/{created.json()['id']}/activate"),
                          json={"expected_row_version": created.json()["row_version"]})
        assert done.status_code == 200, done.text
        return done.json()

    def enrolled(self, name: str = "Aarav Patel", section: str = "9A", klass: int | None = None):
        sid = self.student(name)
        r = self.enroll(sid, placement={"class_id": self.c9 if klass is None else klass,
                                        "section_id": self.sections[section]})
        assert r.status_code == 201, r.text
        return sid, r.json()

    def post(self, who, school, path, **body):
        return self.client(who).post(self.url(school, path), json=body)

    def get(self, who, school, path):
        return self.client(who).get(self.url(school, path))

    def request(self, sid, destination=None, who="life", effective=0, reason="Family relocation"):
        return self.post(who, None, "/student-transfers", student_id=sid,
                         destination_school_id=self.s1 if destination is None else destination,
                         effective_on=_day(effective), reason=reason)

    def decide(self, tid, version, decision="ACCEPT", who="dest", reason="Seat available"):
        return self.post(who, self.s1, f"/student-transfers/{tid}/decision", decision=decision, reason=reason,
                         expected_row_version=version)

    def complete(self, tid, version, who="dest", placement=True, **extra):
        body = {"expected_row_version": version, **extra}
        if placement:
            body["placement"] = {"academic_year_id": self.s1_year, "class_id": self.s1_c9}
        return self.client(who).post(self.url(self.s1, f"/student-transfers/{tid}/complete"), json=body)

    def progression(self, source: int, target: int, outcome="PROMOTE", approval=False, cfg=None) -> None:
        _sql(self, "INSERT INTO academic_progression_rule (organization_id, school_id, config_id, rule_name,"
                   " source_class_id, outcome_type, target_class_id, is_default, requires_approval, effective_from,"
                   " status, created_by_user_id, row_version) VALUES (:o, :s, :c, :n, :src, :out, :t, 1, :ra, :f, 'ACTIVE', :u, 1)",
             o=self.org, s=self.s0, c=self.cfg if cfg is None else cfg, n=f"Rule {source}-{target}", src=source,
             out=outcome, t=target, ra=1 if approval else 0, f=TODAY - timedelta(days=500), u=self.t.admin.user_id)

    def capacity(self, year: int, klass: int, cap: int) -> None:
        self.plan(year, klass=klass, capacity=cap)

    def batch(self, who="life", **extra):
        return self.post(who, None, "/student-promotion-batches", source_year_id=self.y1, target_year_id=self.y2,
                         **extra)

    def items(self, bid, who="life", **query):
        qs = "&".join(f"{k}={v}" for k, v in query.items())
        return self.get(who, None, f"/student-promotion-batches/{bid}/items?{qs}").json()["items"]

    def withdraw(self, sid, who="life", **body):
        return self.post(who, None, f"/students/{sid}/withdrawal", **{"reason": "Moved abroad", **body})

    def cert_config(self, kind="LEAVING", who="certcfg"):
        r = self.post(who, None, "/student-certificate-configs", certificate_type=kind, title=f"{kind.title()} certificate",
                      field_keys=["student_name", "school_name", "left_on", "admission_number", "last_class"],
                      notice_text="Issued by the school office.")
        assert r.status_code == 201, r.text
        return r.json()

    def approve_cert_config(self, cfg: dict, who="certcfg"):
        return self.post(who, None, f"/student-certificate-configs/{cfg['id']}/activate",
                         approval_reference="Trust resolution 21/2026", expected_row_version=cfg["row_version"])


# --- STU-009: transfer ----------------------------------------------------------------------------------


def test_transfer_requires_acceptance_then_preserves_identity_history_and_numbers(sessions: Sessions) -> None:
    """AC-01, AC-02, AC-04, AC-05, AC-36: request -> destination acceptance -> completion in the destination."""
    w = L(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    sid, enr = w.enrolled()
    assert w.client("life").post(w.url(suffix=f"/students/{sid}/identifiers/allocate"),
                                 json={"registry": "ADMISSION_NO"}).status_code == 201
    numbers = [tuple(r) for r in _sql(w, "SELECT school_id, identifier_value, status FROM student_identifier")]

    r = w.request(sid)
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["status"] == "REQUESTED" and t["source_school_id"] == w.s0 and t["destination_school_id"] == w.s1
    assert t["student_id"] == sid and t["student_name"] == "Aarav Patel"
    # A request implies nothing: the student is still entirely the source school's.
    assert _one(sessions, "SELECT COUNT(*) FROM student_school_record WHERE student_id = :s", s=sid) == 1
    early = w.complete(t["id"], t["row_version"])
    assert early.status_code == 409 and early.json()["code"] == "TRANSFER_NOT_ACCEPTED"

    # Only the destination decides, and not the person who asked.
    wrong = w.post("srcdec", w.s0, f"/student-transfers/{t['id']}/decision", decision="ACCEPT", reason="x",
                   expected_row_version=t["row_version"])
    assert wrong.status_code == 404                                              # the source cannot decide
    assert w.decide(t["id"], t["row_version"], who="life").status_code == 403    # no decide permission
    # The requester may not decide: make the destination user the requester, as a single administrator would be.
    _sql(w, "UPDATE student_transfer SET requested_by_user_id = :u", u=w.people["dest"].user_id)
    own = w.decide(t["id"], t["row_version"])
    assert own.status_code == 409 and own.json()["code"] == "SEPARATION_OF_DUTIES"
    _sql(w, "UPDATE student_transfer SET requested_by_user_id = :u", u=w.people["life"].user_id)
    accepted = w.decide(t["id"], t["row_version"])
    assert accepted.status_code == 200, accepted.text
    acc = accepted.json()
    assert acc["status"] == "ACCEPTED" and acc["decision_reason"] == "Seat available"
    assert _one(sessions, "SELECT COUNT(*) FROM student_school_record WHERE student_id = :s", s=sid) == 1
    again = w.decide(t["id"], acc["row_version"])
    assert again.status_code == 409 and again.json()["code"] == "TRANSFER_NOT_PENDING"

    done = w.complete(t["id"], acc["row_version"])
    assert done.status_code == 200, done.text
    d = done.json()
    assert d["status"] == "COMPLETED" and d["destination_record_id"] and d["destination_enrollment_id"]

    # AC-04: one canonical student. AC-05: the source school's records are history, not gone.
    assert _one(sessions, "SELECT COUNT(*) FROM student") == 1
    records = [tuple(x) for x in _sql(w, "SELECT school_id, status, origin FROM student_school_record"
                                         " WHERE student_id = :s ORDER BY id", s=sid)]
    assert records == [(w.s0, "ENDED", "CREATED"), (w.s1, "ACTIVE", "TRANSFER")]
    enrollments = [tuple(x) for x in _sql(w, "SELECT school_id, status FROM student_enrollment ORDER BY id")]
    assert enrollments == [(w.s0, "ENDED"), (w.s1, "ACTIVE")]
    assert w.get("viewer0", None, f"/students/{sid}").status_code == 200  # the source still sees its history
    # AC-36: numbers are never carried across or rewritten.
    assert [tuple(r) for r in _sql(w, "SELECT school_id, identifier_value, status FROM student_identifier")] == numbers
    assert _one(sessions, "SELECT COUNT(*) FROM student_identifier WHERE school_id = :s", s=w.s1) == 0
    entry = _sql(w, "SELECT status FROM general_register_entry")
    assert entry == [] or entry[0][0] == "TRANSFERRED"


def test_transfer_conflicts_cross_trust_and_isolation(sessions: Sessions) -> None:
    """AC-03, AC-08, AC-33, AC-34: no cross-trust move, one open transfer per student, other schools see nothing."""
    w = L(sessions)
    sid, _ = w.enrolled()
    other_school = w.other.schools[0].id
    cross = w.request(sid, destination=other_school)
    assert cross.status_code == 404  # the same answer as for a school that does not exist
    assert w.request(sid, destination=999999).status_code == 404
    assert w.request(sid, destination=w.s0).status_code in (400, 422)
    # The database refuses what the service would: a destination in another organization.
    rec = _one(sessions, "SELECT id FROM student_school_record WHERE student_id = :s", s=sid)
    with pytest.raises((IntegrityError, OperationalError)):
        _sql(w, "INSERT INTO student_transfer (organization_id, student_id, source_school_id, destination_school_id,"
                " source_record_id, reason, effective_on) VALUES (:o, :s, :a, :b, :r, 'x', :d)",
             o=w.org, s=sid, a=w.s0, b=other_school, r=rec, d=TODAY)

    first = w.request(sid)
    assert first.status_code == 201
    dup = w.request(sid)
    assert dup.status_code == 409 and dup.json()["code"] == "TRANSFER_IN_PROGRESS"
    assert _one(sessions, "SELECT COUNT(*) FROM student_transfer") == 1
    # Authority: no request permission, no view of other schools' transfers.
    assert w.request(sid, who="viewer0").status_code == 403
    assert w.get("dest", w.s1, f"/student-transfers/{first.json()['id']}").status_code == 200
    assert w.get("dest", w.s1, "/student-transfers?direction=incoming").json()["total"] == 1
    assert w.get("dest", w.s1, "/student-transfers?direction=outgoing").json()["total"] == 0
    # A student of the source school is not reachable from the destination before completion.
    assert w.get("dest", w.s1, f"/students/{sid}").status_code == 404
    assert w.get("dest", w.s1, f"/students/{sid}/lifecycle-history").status_code in (403, 404)
    # The source can still withdraw its request; then a new request is possible.
    t = first.json()
    cancelled = w.post("life", None, f"/student-transfers/{t['id']}/cancel", reason="Plans changed",
                       expected_row_version=t["row_version"])
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"
    assert w.request(sid).status_code == 201
    # Withdrawal and transfer cannot both be live.
    blocked = w.withdraw(sid)
    assert blocked.status_code == 409 and blocked.json()["code"] == "TRANSFER_IN_PROGRESS"


def test_parallel_transfer_requests_create_one(sessions: Sessions) -> None:
    """AC-08, AC-35: concurrent requests for one student leave exactly one open transfer."""
    w = L(sessions)
    sid, _ = w.enrolled()
    clients = [w.extra_client(w.people["life"], f"par{i}") for i in range(4)]
    codes: list[int] = []

    def go(c):
        codes.append(c.post(w.url(suffix="/student-transfers"), json={
            "student_id": sid, "destination_school_id": w.s1, "effective_on": _day(0), "reason": "Move"}).status_code)

    threads = [threading.Thread(target=go, args=(c,)) for c in clients]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert sorted(codes) == [201, 409, 409, 409], codes
    assert _one(sessions, "SELECT COUNT(*) FROM student_transfer WHERE status = 'REQUESTED'") == 1


def test_transfer_blocked_by_destination_placement_or_capacity_leaves_source_intact(sessions: Sessions) -> None:
    """AC-06, AC-07, AC-35: completion is all-or-nothing."""
    w = L(sessions)
    sid, _ = w.enrolled()
    t = w.request(sid).json()
    acc = w.decide(t["id"], t["row_version"]).json()
    # A class of the source school's configuration does not exist in the destination's.
    bad = w.client("dest").post(w.url(w.s1, f"/student-transfers/{t['id']}/complete"), json={
        "expected_row_version": acc["row_version"],
        "placement": {"academic_year_id": w.s1_year, "class_id": w.c9}})
    assert bad.status_code == 409, bad.text
    assert _sql(w, "SELECT status FROM student_transfer")[0][0] == "ACCEPTED"
    assert _sql(w, "SELECT status FROM student_school_record WHERE school_id = :s", s=w.s0)[0][0] == "ACTIVE"
    assert _one(sessions, "SELECT COUNT(*) FROM student_school_record WHERE school_id = :s", s=w.s1) == 0
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE status = 'ACTIVE'") == 1

    # The destination class is full.
    other = w.student("Meera Rao", school=w.s1)
    _sql(w, "INSERT INTO academic_capacity_plan (organization_id, school_id, academic_year_id, config_id, scope_level,"
            " class_id, revision_number, planned_capacity, approved_capacity, effective_from, status,"
            " created_by_user_id, approved_by_user_id, approved_at) VALUES (:o, :s, :y, :c, 'CLASS', :k, 1, 1, 1, :f,"
            " 'APPROVED', :u, :u, UTC_TIMESTAMP(6))",
         o=w.org, s=w.s1, y=w.s1_year, c=w.cfg1, k=w.s1_c9, f=TODAY - timedelta(days=500), u=w.t.admin.user_id)
    taken = w.enroll(other, year=w.s1_year, who="s1reg", school=w.s1, placement={"class_id": w.s1_c9})
    assert taken.status_code == 201, taken.text
    full = w.complete(t["id"], acc["row_version"])
    assert full.status_code == 409, full.text
    assert "CAPACITY" in json.dumps(full.json())
    assert _sql(w, "SELECT status FROM student_transfer")[0][0] == "ACCEPTED"
    assert _sql(w, "SELECT status FROM student_school_record WHERE school_id = :s", s=w.s0)[0][0] == "ACTIVE"
    # Once a seat is free the same accepted transfer completes.
    _sql(w, "UPDATE academic_capacity_plan SET approved_capacity = 2, planned_capacity = 2 WHERE school_id = :s", s=w.s1)
    assert w.complete(t["id"], acc["row_version"]).status_code == 200


# --- STU-010: promotion ---------------------------------------------------------------------------------


def _promo_world(sessions: Sessions) -> tuple[L, list[int]]:
    w = L(sessions)
    w.progression(w.c9, w.c11)
    names = ("Aarav Patel", "Meera Rao", "Kabir Singh", "Zoya Khan")
    sids = [w.enrolled(n)[0] for n in names]
    return w, sids


def test_promotion_preview_review_execute_and_retry(sessions: Sessions) -> None:
    """AC-09, AC-10, AC-11, AC-12, AC-13, AC-14: previewed outcomes, reviewed exception, per-student results."""
    w, sids = _promo_world(sessions)
    # One student has no progression rule (a class-11 placement), one already has a planned enrollment next year.
    nopath = w.student("Ishaan Verma")
    assert w.enroll(nopath, placement={"class_id": w.c11, "section_id": w.sections["11G"]}).status_code == 201
    pre = w.planned(sids[3], placement={"class_id": w.c11, "section_id": w.sections["11G"]})
    assert pre.status_code == 201, pre.text
    # A school rule the oldest candidates fail, but which the school allows to be waived.
    r = w.rule(rule_code="MINAGE", name="Minimum age 16", rule_type="MIN_AGE", threshold_years=16,
               allows_exception=True)
    assert r.status_code == 201, r.text

    b = w.batch(reference="Y1 to Y2")
    assert b.status_code == 201, b.text
    batch = b.json()
    assert batch["status"] == "DRAFT" and batch["total_items"] == 5
    by_student = {i["student_id"]: i for i in w.items(batch["id"])}
    assert by_student[nopath]["outcome"] == "BLOCKED" and by_student[nopath]["reason_codes"] == ["NO_PROGRESSION_RULE"]
    assert by_student[sids[3]]["outcome"] == "ALREADY_PLANNED"
    review_items = [i for i in by_student.values() if i["outcome"] == "REQUIRES_REVIEW"]
    assert len(review_items) == 3 and all(i["reason_codes"] == ["MINAGE"] for i in review_items)
    # AC-10: preview created no enrollment and closed nothing.
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE academic_year_id = :y", y=w.y2) == 1
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE status = 'ACTIVE'") == 5

    # Not reviewed -> not promoted. Review: one approved with a reason, one rejected, one left undecided.
    a, rej, und = review_items
    assert w.post("promoter", None, f"/student-promotion-batches/{batch['id']}/items/{a['id']}/review",
                  decision="APPROVED", reason="Age waived", expected_row_version=a["row_version"]
                  ).status_code == 403
    ok = w.post("reviewer", None, f"/student-promotion-batches/{batch['id']}/items/{a['id']}/review",
                decision="APPROVED", reason="Age waived by the principal", expected_row_version=a["row_version"])
    assert ok.status_code == 200, ok.text
    assert ok.json()["decision"] == "APPROVED" and ok.json()["decided_by_user_id"] == w.people["reviewer"].user_id
    assert ok.json()["decision_rule"] == "MINAGE"
    blank = w.post("reviewer", None, f"/student-promotion-batches/{batch['id']}/items/{rej['id']}/review",
                   decision="REJECTED", reason="  ", expected_row_version=rej["row_version"])
    assert blank.status_code == 422
    no = w.post("reviewer", None, f"/student-promotion-batches/{batch['id']}/items/{rej['id']}/review",
                decision="REJECTED", reason="Not ready", expected_row_version=rej["row_version"])
    assert no.status_code == 200 and no.json()["execution_status"] == "SKIPPED"
    blocked = by_student[nopath]
    assert w.post("reviewer", None, f"/student-promotion-batches/{batch['id']}/items/{blocked['id']}/review",
                  decision="APPROVED", reason="Please", expected_row_version=blocked["row_version"]
                  ).status_code == 409  # structural blocks cannot be waived

    # Executing needs its own permission.
    assert w.post("promoter", None, f"/student-promotion-batches/{batch['id']}/execute").status_code == 403
    done = w.post("life", None, f"/student-promotion-batches/{batch['id']}/execute")
    assert done.status_code == 200, done.text
    res = done.json()
    assert res["status"] == "COMPLETED_WITH_ERRORS" or res["status"] == "COMPLETED"
    assert res["promoted_count"] == 1
    after = {i["student_id"]: i for i in w.items(batch["id"])}
    assert after[a["student_id"]]["execution_status"] == "PROMOTED"
    assert after[und["student_id"]]["execution_status"] == "SKIPPED" and after[und["student_id"]]["execution_code"] == "REVIEW_REQUIRED"
    promoted = [tuple(x) for x in _sql(w, "SELECT student_id, status FROM student_enrollment"
                                          " WHERE academic_year_id = :y ORDER BY student_id", y=w.y2)]
    assert (a["student_id"], "PLANNED") in promoted and len(promoted) == 2
    # AC-10: the current enrollments are untouched.
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE status = 'ACTIVE'") == 5

    # AC-12: re-running changes nothing.
    again = w.post("life", None, f"/student-promotion-batches/{batch['id']}/execute")
    assert again.status_code == 200 and again.json()["promoted_count"] == 1
    assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE academic_year_id = :y", y=w.y2) == 2
    # A later preview recognises what was done.
    second = w.batch().json()
    outcomes = {i["student_id"]: i["outcome"] for i in w.items(second["id"])}
    assert outcomes[a["student_id"]] == "ALREADY_PROCESSED"

    history = w.get("life", None, f"/students/{a['student_id']}/lifecycle-history").json()["items"]
    assert any(e["kind"] == "PROMOTION" and e["status"] == "PROMOTED" for e in history)


def test_promotion_capacity_failure_is_per_student_and_recoverable(sessions: Sessions) -> None:
    """AC-11, AC-12, AC-15: a student the capacity cannot take is FAILED alone; nothing half-created; retry works."""
    w, sids = _promo_world(sessions)
    w.capacity(w.y2, w.c11, 2)
    batch = w.batch().json()
    assert {i["outcome"] for i in w.items(batch["id"])} == {"ELIGIBLE"} and batch["total_items"] == 4
    done = w.post("life", None, f"/student-promotion-batches/{batch['id']}/execute").json()
    assert done["status"] == "COMPLETED_WITH_ERRORS" and done["promoted_count"] == 2 and done["failed_count"] == 2
    items = w.items(batch["id"])
    failed = [i for i in items if i["execution_status"] == "FAILED"]
    assert len(failed) == 2 and all(i["execution_code"] == "CAPACITY_EXCEEDED" for i in failed)
    # No partial state: a failed student has no enrollment in the target year.
    for i in failed:
        assert _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE student_id = :s AND academic_year_id = :y",
                    s=i["student_id"], y=w.y2) == 0
    _sql(w, "UPDATE academic_capacity_plan SET approved_capacity = 4, planned_capacity = 4 WHERE academic_year_id = :y",
         y=w.y2)
    clients = [w.extra_client(w.people["life"], f"pe{i}") for i in range(3)]
    codes: list[int] = []

    def go(c):
        r = c.post(w.url(suffix=f"/student-promotion-batches/{batch['id']}/execute"))
        codes.append(r.status_code if r.status_code == 200 else r.text)

    threads = [threading.Thread(target=go, args=(c,)) for c in clients]
    [t.start() for t in threads]
    [t.join(120) for t in threads]
    # Each caller either completes the batch or is told the data was busy (safe to retry); never a duplicate.
    assert all(c == 200 or "data was busy" in c for c in codes), codes
    assert w.post("life", None, f"/student-promotion-batches/{batch['id']}/execute").status_code == 200
    total = _one(sessions, "SELECT COUNT(*) FROM student_enrollment WHERE academic_year_id = :y", y=w.y2)
    distinct = _one(sessions, "SELECT COUNT(DISTINCT student_school_record_id) FROM student_enrollment"
                              " WHERE academic_year_id = :y", y=w.y2)
    assert total == distinct == 4
    final = w.get("life", None, f"/student-promotion-batches/{batch['id']}").json()
    assert final["status"] == "COMPLETED" and final["promoted_count"] == 4 and final["failed_count"] == 0


def test_promotion_authority_and_scope(sessions: Sessions) -> None:
    """AC-24-style isolation for batches: another school cannot see or run them."""
    w, _ = _promo_world(sessions)
    batch = w.batch().json()
    assert w.batch(who="viewer0").status_code == 403
    assert w.get("s1life", w.s1, f"/student-promotion-batches/{batch['id']}").status_code == 404
    assert w.post("s1life", w.s1, f"/student-promotion-batches/{batch['id']}/execute").status_code == 404
    same = w.post("life", None, "/student-promotion-batches", source_year_id=w.y1, target_year_id=w.y1)
    assert same.status_code in (400, 422)
    back = w.post("life", None, "/student-promotion-batches", source_year_id=w.y2, target_year_id=w.y1)
    assert back.status_code in (400, 422)
    other_year = w.post("life", None, "/student-promotion-batches", source_year_id=w.y1, target_year_id=w.s1_year)
    assert other_year.status_code == 404
    cancelled = w.post("life", None, f"/student-promotion-batches/{batch['id']}/cancel",
                       expected_row_version=batch["row_version"])
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"
    assert w.post("life", None, f"/student-promotion-batches/{batch['id']}/execute").status_code == 409


# --- STU-011: withdrawal --------------------------------------------------------------------------------


def test_withdrawal_closes_enrollments_keeps_history_and_is_not_repeatable(sessions: Sessions) -> None:
    """AC-16, AC-17, AC-18, AC-19, AC-20."""
    w = L(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    sid, enr = w.enrolled()
    assert w.client("life").post(w.url(suffix=f"/students/{sid}/identifiers/allocate"),
                                 json={"registry": "ADMISSION_NO"}).status_code == 201
    assert w.client("life").post(w.url(suffix=f"/students/{sid}/register"), json={}).status_code == 201
    planned = w.planned(sid, placement={"class_id": w.c11, "section_id": w.sections["11G"]})
    assert planned.status_code == 201

    assert w.withdraw(sid, who="viewer0").status_code == 403
    assert w.withdraw(sid, leaving_on=_day(5)).status_code in (400, 422)       # AC-20: in the future
    assert w.withdraw(sid, leaving_on=_day(-1000)).status_code in (400, 422)   # before the record began
    assert w.withdraw(sid, reason="  ").status_code == 422
    r = w.withdraw(sid, institutional_reference="WD/2026/17", remarks="Parent letter on file")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["leaving_on"] == _day(0) and body["ended_enrollment_id"] == enr["id"]
    assert body["cancelled_planned_count"] == 1 and body["clearance"] == "NOT_CONFIGURED"

    assert [tuple(x) for x in _sql(w, "SELECT status FROM student_enrollment ORDER BY id")] == [("ENDED",), ("CANCELLED",)]
    assert _sql(w, "SELECT status, ended_on FROM student_school_record")[0][0] == "ENDED"
    assert _sql(w, "SELECT status, exit_on FROM general_register_entry")[0][0] == "WITHDRAWN"
    # AC-18: the canonical student, numbers and history remain.
    assert _one(sessions, "SELECT COUNT(*) FROM student") == 1 and _sql(w, "SELECT status FROM student")[0][0] == "ACTIVE"
    assert _one(sessions, "SELECT COUNT(*) FROM student_identifier WHERE status = 'CURRENT'") == 1
    assert w.get("viewer0", None, f"/students/{sid}").status_code == 200
    # AC-19: a second withdrawal is a stable conflict, not a second row.
    dup = w.withdraw(sid)
    assert dup.status_code == 409 and dup.json()["code"] == "ALREADY_WITHDRAWN"
    assert _one(sessions, "SELECT COUNT(*) FROM student_withdrawal") == 1
    # The database allows one withdrawal per school record.
    with pytest.raises((IntegrityError, OperationalError)):
        _sql(w, "INSERT INTO student_withdrawal (organization_id, school_id, student_id, record_id, leaving_on, reason)"
                " SELECT organization_id, school_id, student_id, record_id, leaving_on, 'again' FROM student_withdrawal")
    listed = w.get("viewer0", None, f"/students/{sid}/withdrawals").json()["items"]
    assert [x["reason"] for x in listed] == ["Moved abroad"]


def test_parallel_withdrawals_record_one(sessions: Sessions) -> None:
    """AC-19, AC-35."""
    w = L(sessions)
    sid, _ = w.enrolled()
    clients = [w.extra_client(w.people["life"], f"wd{i}") for i in range(4)]
    codes: list[int] = []

    def go(c):
        codes.append(c.post(w.url(suffix=f"/students/{sid}/withdrawal"), json={"reason": "Left"}).status_code)

    threads = [threading.Thread(target=go, args=(c,)) for c in clients]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert sorted(codes) == [201, 409, 409, 409], codes
    assert _one(sessions, "SELECT COUNT(*) FROM student_withdrawal") == 1


# --- STU-012: certificates ------------------------------------------------------------------------------


def test_certificates_need_approved_configuration_numbering_and_keep_every_version(sessions: Sessions) -> None:
    """AC-21, AC-22, AC-23, AC-24, AC-25, AC-33. A transfer certificate; the student is live elsewhere, so the
    identity can be corrected there while the source school's issued versions stay as printed."""
    w = L(sessions)
    sid, _ = w.enrolled()
    # A student who is still at the school has nothing to certify.
    early = w.post("life", None, f"/students/{sid}/certificates", certificate_type="TRANSFER")
    assert early.status_code == 409 and early.json()["code"] == "STUDENT_NOT_DEPARTED"
    t = w.request(sid).json()
    acc = w.decide(t["id"], t["row_version"]).json()
    assert w.complete(t["id"], acc["row_version"], placement=False).status_code == 200

    gate = w.post("life", None, f"/students/{sid}/certificates", certificate_type="TRANSFER")
    assert gate.status_code == 409 and gate.json()["code"] == "CERTIFICATE_CONFIG_REQUIRED"
    bad = w.post("certcfg", None, "/student-certificate-configs", certificate_type="TRANSFER", title="T",
                 field_keys=["student_name"])
    assert bad.status_code == 422                                      # required facts are missing
    unknown = w.post("certcfg", None, "/student-certificate-configs", certificate_type="TRANSFER", title="T",
                     field_keys=["student_name", "school_name", "left_on", "religion"])
    assert unknown.status_code == 422
    assert w.post("life", None, "/student-certificate-configs", certificate_type="TRANSFER", title="T",
                  field_keys=["student_name", "school_name", "left_on"]).status_code == 403
    cfg = w.cert_config("TRANSFER")
    still_draft = w.post("life", None, f"/students/{sid}/certificates", certificate_type="TRANSFER")
    assert still_draft.json()["code"] == "CERTIFICATE_CONFIG_REQUIRED"   # a draft is not an approval
    assert w.approve_cert_config(cfg, who="life").status_code == 403
    assert w.post("certcfg", None, f"/student-certificate-configs/{cfg['id']}/activate", approval_reference=" ",
                  expected_row_version=cfg["row_version"]).status_code == 422
    assert w.approve_cert_config(cfg).status_code == 200
    noscheme = w.post("life", None, f"/students/{sid}/certificates", certificate_type="TRANSFER")
    assert noscheme.status_code == 409 and noscheme.json()["code"] == "NUMBERING_SCHEME_REQUIRED"
    w.scheme("CERTIFICATE", "TC-")

    assert w.post("viewer0", None, f"/students/{sid}/certificates", certificate_type="TRANSFER").status_code == 403
    issued = w.post("life", None, f"/students/{sid}/certificates", certificate_type="TRANSFER")
    assert issued.status_code == 201, issued.text
    c = issued.json()
    assert c["certificate_number"] == "TC-0001" and c["current_version_number"] == 1 and c["status"] == "ISSUED"
    assert c["snapshot"]["fields"]["student_name"] == "Aarav Patel"
    assert c["snapshot"]["fields"]["last_class"] and c["snapshot"]["meta"]["version"] == 1
    assert len(c["version"]["snapshot_sha256"]) == 64
    dup = w.post("life", None, f"/students/{sid}/certificates", certificate_type="TRANSFER")
    assert dup.status_code == 409 and dup.json()["code"] == "CERTIFICATE_EXISTS"

    # Later corrections to the student's data (made where the student now is) do not change what was issued.
    fixed = w.client("admin").post(w.url(w.s1, f"/students/{sid}/identity-corrections"), json={
        "expected_version_number": 1, "reason": "Spelling", "full_name": "Aarav Patel-Shah"})
    assert fixed.status_code == 201, fixed.text
    got = w.get("viewer0", None, f"/students/{sid}/certificates/{c['id']}").json()
    assert got["snapshot"]["fields"]["student_name"] == "Aarav Patel"
    assert got["version"]["snapshot_sha256"] == c["version"]["snapshot_sha256"]

    # AC-23: a correction needs the higher permission and a reason, and adds a version.
    amend = f"/students/{sid}/certificates/{c['id']}/amend"
    assert w.post("life", None, amend, kind="CORRECTION", reason="Name", expected_row_version=c["row_version"]
                  ).status_code == 403
    assert w.post("certfix", None, amend, kind="CORRECTION", reason=" ", expected_row_version=c["row_version"]
                  ).status_code == 422
    new = w.post("certfix", None, amend, kind="CORRECTION", reason="Name corrected after identity correction",
                 expected_row_version=c["row_version"])
    assert new.status_code == 200, new.text
    n = new.json()
    assert n["certificate_number"] == "TC-0001" and n["current_version_number"] == 2
    assert n["snapshot"]["fields"]["student_name"] == "Aarav Patel-Shah" and n["version"]["version_kind"] == "CORRECTION"
    assert [v["version_number"] for v in n["versions"]] == [1, 2]
    old = w.get("viewer0", None, f"/students/{sid}/certificates/{c['id']}?version=1").json()
    assert old["snapshot"]["fields"]["student_name"] == "Aarav Patel"
    assert w.get("viewer0", None, f"/students/{sid}/certificates/{c['id']}?version=9").status_code == 404
    assert _one(sessions, "SELECT COUNT(*) FROM student_certificate_version") == 2

    # AC-33: another school (here the student's present school) has no access to the source school's certificate.
    assert w.get("s1life", w.s1, f"/students/{sid}/certificates/{c['id']}").status_code == 404
    voided = w.post("certfix", None, f"/students/{sid}/certificates/{c['id']}/void", reason="Issued in error",
                    expected_row_version=n["row_version"])
    assert voided.status_code == 200 and voided.json()["status"] == "VOIDED"
    assert w.post("certfix", None, amend, kind="REISSUE", reason="again",
                  expected_row_version=voided.json()["row_version"]).status_code == 409


def test_leaving_certificate_after_withdrawal_and_parallel_issue(sessions: Sessions) -> None:
    """AC-21, AC-35: a withdrawal is a departure too; concurrent issues create one certificate and one number."""
    w = L(sessions)
    w.scheme("CERTIFICATE", "LC-")
    assert w.approve_cert_config(w.cert_config("LEAVING")).status_code == 200
    sid, _ = w.enrolled()
    assert w.withdraw(sid).status_code == 201
    clients = [w.extra_client(w.people["life"], f"ci{i}") for i in range(4)]
    codes: list[int] = []

    def go(c):
        codes.append(c.post(w.url(suffix=f"/students/{sid}/certificates"), json={"certificate_type": "LEAVING"}).status_code)

    threads = [threading.Thread(target=go, args=(c,)) for c in clients]
    [t_.start() for t_ in threads]
    [t_.join(60) for t_ in threads]
    assert sorted(codes) == [201, 409, 409, 409], codes
    assert _one(sessions, "SELECT COUNT(*) FROM student_certificate") == 1
    row = _sql(w, "SELECT departure_kind, certificate_number FROM student_certificate")[0]
    assert tuple(row) == ("WITHDRAWAL", "LC-0001")
    snap = json.loads(_sql(w, "SELECT snapshot_json FROM student_certificate_version")[0][0])
    assert snap["certificate_type"] == "LEAVING"
    assert snap["fields"]["admission_number"] is None and "student_name" in snap["fields"]


# --- STU-013: readmission -------------------------------------------------------------------------------


def test_readmission_reuses_identity_and_requires_explicit_number_decisions(sessions: Sessions) -> None:
    """AC-26, AC-27, AC-28, AC-30, AC-31."""
    w = L(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    sid, _ = w.enrolled()
    assert w.client("life").post(w.url(suffix=f"/students/{sid}/identifiers/allocate"),
                                 json={"registry": "ADMISSION_NO"}).status_code == 201
    live = w.post("life", None, f"/students/{sid}/readmission", reason="x", admission_number_decision="DEFER")
    assert live.status_code == 409 and live.json()["code"] == "RECORD_LIVE_EXISTS"  # AC-30
    assert w.withdraw(sid).status_code == 201

    missing = w.post("life", None, f"/students/{sid}/readmission", reason="Returned")
    assert missing.status_code == 409 and missing.json()["code"] == "ADMISSION_NUMBER_DECISION_REQUIRED"  # AC-28
    reuse = w.post("life", None, f"/students/{sid}/readmission", reason="Returned",
                   admission_number_decision="REUSE_PREVIOUS")
    assert reuse.status_code == 409 and reuse.json()["code"] == "ADMISSION_REUSE_NOT_SUPPORTED"
    assert w.post("viewer0", None, f"/students/{sid}/readmission", reason="R",
                  admission_number_decision="DEFER").status_code == 403
    assert w.post("life", None, f"/students/{sid}/readmission", reason="R",
                  admission_number_decision="SOMETHING").status_code in (400, 422)
    assert _one(sessions, "SELECT COUNT(*) FROM student_school_record") == 1  # nothing created by refusals

    # AC-31: eligibility and capacity apply to the placement; a full class leaves nothing behind.
    w.capacity(w.y2, w.c9, 1)
    other = w.student("Other Child")
    assert w.planned(other, placement={"class_id": w.c9, "section_id": w.sections["9A"], "reserve_capacity": True}
                     ).status_code == 201
    full = w.post("life", None, f"/students/{sid}/readmission", reason="Returned", admission_number_decision="DEFER",
                  placement={"academic_year_id": w.y2, "class_id": w.c9, "section_id": w.sections["9A"],
                             "reserve_capacity": True})
    assert full.status_code == 409, full.text
    assert _one(sessions, "SELECT COUNT(*) FROM student_school_record WHERE student_id = :s", s=sid) == 1
    assert _one(sessions, "SELECT COUNT(*) FROM student_readmission") == 0

    ok = w.post("life", None, f"/students/{sid}/readmission", reason="Returned after one term",
                admission_number_decision="ALLOCATE_NEW",
                placement={"academic_year_id": w.y2, "class_id": w.c11, "section_id": w.sections["11G"]})
    assert ok.status_code == 201, ok.text
    body = ok.json()
    assert body["admission_number"] == "ADM-0002"
    assert body["readmission"]["new_enrollment_id"] and body["readmission"]["gr_state"] == "NOT_A_READMISSION"
    records = [tuple(x) for x in _sql(w, "SELECT status, origin FROM student_school_record WHERE student_id = :s"
                                         " ORDER BY id", s=sid)]
    assert records == [("ENDED", "CREATED"), ("ACTIVE", "READMISSION")]
    assert _one(sessions, "SELECT COUNT(*) FROM student WHERE id = :s", s=sid) == 1        # AC-26: same person
    assert _one(sessions, "SELECT COUNT(*) FROM student") == 2                           # no duplicate for the returner
    assert [tuple(x) for x in _sql(w, "SELECT status FROM student_enrollment ORDER BY id")][-1] == ("PLANNED",)
    assert _one(sessions, "SELECT COUNT(*) FROM student_identifier WHERE student_id = :s", s=sid) == 2  # old one kept
    again = w.post("life", None, f"/students/{sid}/readmission", reason="again", admission_number_decision="DEFER")
    assert again.status_code == 409 and again.json()["code"] == "RECORD_LIVE_EXISTS"
    history = w.get("life", None, f"/students/{sid}/lifecycle-history").json()["items"]
    assert [e["kind"] for e in history] == ["WITHDRAWAL", "READMISSION"]                  # AC-32


def test_readmission_keeps_the_gr_decision_gate_and_parallel_attempts_conflict(sessions: Sessions) -> None:
    """AC-29, AC-30, AC-35."""
    w = L(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    w.scheme("GR_NO", "GR-")
    sid, _ = w.enrolled()
    c = w.client("life")
    assert c.post(w.url(suffix=f"/students/{sid}/identifiers/allocate"), json={"registry": "ADMISSION_NO"}).status_code == 201
    entry = c.post(w.url(suffix=f"/students/{sid}/register"), json={})
    assert entry.status_code == 201, entry.text
    assert c.post(w.url(suffix=f"/students/{sid}/identifiers/allocate"), json={"registry": "GR_NO"}).status_code == 201
    assert w.withdraw(sid).status_code == 201

    blocked = w.post("life", None, f"/students/{sid}/readmission", reason="Returned", admission_number_decision="DEFER")
    assert blocked.status_code == 409 and blocked.json()["code"] == "REGISTER_DECISION_REQUIRED"
    assert _one(sessions, "SELECT COUNT(*) FROM student_school_record WHERE student_id = :s", s=sid) == 1
    decided = c.post(w.url(suffix=f"/students/{sid}/register-decisions"), json={
        "previous_entry_id": entry.json()["id"], "decision": "ALLOCATE_NEW", "reason": "New GR for the return",
        "basis_reference": "Trust resolution 3/2026"})
    assert decided.status_code == 201, decided.text

    clients = [w.extra_client(w.people["life"], f"ra{i}") for i in range(4)]
    codes: list[int] = []

    def go(cl):
        codes.append(cl.post(w.url(suffix=f"/students/{sid}/readmission"), json={
            "reason": "Returned", "admission_number_decision": "DEFER"}).status_code)

    threads = [threading.Thread(target=go, args=(cl,)) for cl in clients]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert sorted(codes) == [201, 409, 409, 409], codes
    assert _one(sessions, "SELECT COUNT(*) FROM student_school_record WHERE student_id = :s AND status = 'ACTIVE'", s=sid) == 1
    row = _sql(w, "SELECT gr_state, previous_gr_number, admission_number_decision FROM student_readmission")[0]
    assert tuple(row) == ("RESOLVED_BY_DECISION", "GR-0001", "DEFER")
    # The GR gate stays in force for the register entry itself: nothing was issued silently.
    assert _one(sessions, "SELECT COUNT(*) FROM student_identifier WHERE registry_type = 'GR_NO'") == 1


# --- history, audit, authority --------------------------------------------------------------------------


def test_lifecycle_is_audited_without_personal_data_and_not_support_grantable(sessions: Sessions) -> None:
    """AC-32, AC-33, AC-40."""
    w = L(sessions)
    w.scheme("CERTIFICATE", "LC-")
    sid, _ = w.enrolled("Zainab Quraishi")
    assert w.withdraw(sid, reason="private family reason").status_code == 201
    w.approve_cert_config(w.cert_config())
    assert w.post("life", None, f"/students/{sid}/certificates", certificate_type="LEAVING").status_code == 201
    assert w.post("life", None, f"/students/{sid}/readmission", reason="private return reason",
                  admission_number_decision="DEFER").status_code == 201
    t = w.request(sid, who="life")  # live record again, so a new request is possible
    assert t.status_code == 201
    with sessions() as s:
        events = list(s.scalars(select(AuditEvent)))
    codes = {e.action_code for e in events}
    wanted = {"student_withdrawal.recorded", "student_certificate.issued", "student_certificate_config.activated",
              "student_readmission.recorded", "student_transfer.requested", "student_school_record.ended",
              "student_enrollment.ended"}
    assert wanted <= codes, wanted - codes
    blob = " ".join(str(e.changes_json) for e in events)
    assert "Zainab" not in blob and "private family reason" not in blob and "private return reason" not in blob
    lifecycle_perms = {p for p in LIFE + ("student_certificate.correct", "student_certificate.configure")
                       if p.startswith(("student_transfer", "student_promotion", "student_withdrawal",
                                        "student_certificate", "student_readmission", "student_lifecycle"))}
    assert lifecycle_perms and not (lifecycle_perms & SUPPORT_GRANTABLE)
    # Reading history needs the view permission and a visible student.
    assert w.get("nodoc", None, f"/students/{sid}/lifecycle-history").status_code == 403
    assert w.get("s1life", w.s1, f"/students/{sid}/lifecycle-history").status_code == 404
    kinds = [e["kind"] for e in w.get("viewer0", None, f"/students/{sid}/lifecycle-history").json()["items"]]
    assert kinds == ["WITHDRAWAL", "CERTIFICATE", "READMISSION", "TRANSFER"]
