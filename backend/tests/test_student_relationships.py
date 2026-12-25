"""STU-IMPL-002: related persons, guardian relationships and emergency contacts
(STU-003, STU-027). Synthetic data; HTTP-level plus direct SQL for database guarantees.
Acceptance criteria AC-01 .. AC-24 are named in the test docstrings."""

from __future__ import annotations

import threading
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.audit.models import AuditEvent
from app.authz.permissions import SUPPORT_GRANTABLE
from app.documents.storage import LocalTempStorageBackend, configure_storage_backend
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_students_foundation import FULL, PDF, World as _World
from tests.test_trust_api import _bind_and_issue, _client_for
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

TODAY = business_today()
SECRET_PHONE, SECRET_EMAIL = "+91 98765 12345", "guardian.secret@example.org"


@pytest.fixture
def storage(tmp_path: Path):
    configure_storage_backend(LocalTempStorageBackend(tmp_path))
    try:
        yield tmp_path
    finally:
        configure_storage_backend(None)


class W(_World):
    def __init__(self, sessions: Sessions) -> None:
        super().__init__(sessions)
        p = sup.make_principal
        # STU-020: contact details are masked unless the separate permission is held.
        self.people["mgr"] = p(sessions, self.t, "mgrc", 0, permissions=FULL + ("student_relationship.contact_view",))
        self._clients.pop("mgr", None)
        self.people["relmgr"] = p(sessions, self.t, "relmgr", 0,
                                  permissions=("student_relationship.manage", "student_relationship.view"))
        self.people["relview"] = p(sessions, self.t, "relview", 0, permissions=("student_relationship.view",))
        self.people["verifier"] = p(sessions, self.t, "verifier", 0, permissions=("student_relationship.verify",))
        self.people["studentonly"] = p(sessions, self.t, "studentonly", 0,
                                       permissions=("student.view", "student.manage"))

    def student(self, name="Aarav Patel", dob="2015-05-05", school=None, who="mgr") -> int:
        r = self.create(who, name=name, dob=dob, school=school)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def person(self, who="mgr", name="Sunita Patel", school=None, **extra) -> dict:
        r = self.client(who).post(self.url(school, "/related-persons"), json={"full_name": name, **extra})
        assert r.status_code == 201, r.text
        return r.json()

    def guardians(self, sid, who="mgr", school=None, **params):
        q = "&".join(f"{k}={v}" for k, v in params.items())
        return self.client(who).get(self.url(school, f"/students/{sid}/guardians?{q}"))

    def add_guardian(self, sid, person_id, who="mgr", school=None, rtype="MOTHER", **extra):
        return self.client(who).post(
            self.url(school, f"/students/{sid}/guardians"),
            json={"person_id": person_id, "relationship_type": rtype, **extra},
        )

    def act(self, sid, rid, action, body, who="mgr", kind="guardians", school=None):
        return self.client(who).post(self.url(school, f"/students/{sid}/{kind}/{rid}/{action}"), json=body)


def _count(w: W, table: str) -> int:
    return sup.sql(w.sessions, f"SELECT COUNT(*) FROM {table}")[0][0]


def _events(w: W, prefix: str) -> list[AuditEvent]:
    with w.sessions() as s:
        return [e for e in s.scalars(select(AuditEvent)) if e.action_code.startswith(prefix)]


# --- FR-01 / AC-01, AC-16, AC-18 -----------------------------------------------------------------


def test_person_profile_needs_no_account_and_is_not_matched(sessions: Sessions) -> None:
    """AC-01, AC-16, AC-18, BR-12, BR-13."""
    w = W(sessions)
    before = {t: _count(w, t) for t in ("user_account", "organization_membership", "role_assignment")}
    a = w.person(mobile_number=SECRET_PHONE, email=SECRET_EMAIL, address={"city": "Surat"})
    assert a["status"] == "ACTIVE" and a["origin_school_id"] == w.s0 and a["mobile_number"] == SECRET_PHONE
    sid = w.student()
    g = w.add_guardian(sid, a["id"], who="relmgr")
    assert g.status_code == 201, g.text
    # No identity, membership or role came with the person or the relationship.
    assert {t: _count(w, t) for t in before} == before
    # Equal phone and name are still a second, separate record: nothing is matched or merged.
    b = w.person(mobile_number=SECRET_PHONE, email=SECRET_EMAIL)
    assert b["id"] != a["id"] and _count(w, "related_person") == 2
    # Search is by name and answers with names only.
    found = w.client("relview").get(w.url(suffix="/related-persons?q=Sunita")).json()["items"]
    assert {x["id"] for x in found} == {a["id"], b["id"]}
    assert all(set(x) == {"id", "full_name", "status"} for x in found)
    assert w.client("relview").get(w.url(suffix="/related-persons?q=98765")).json()["items"] == []
    # Detail (with contact fields) needs the view permission; others get nothing.
    assert w.client("relview").get(w.url(suffix=f"/related-persons/{a['id']}")).status_code == 200
    assert w.client("viewer").get(w.url(suffix=f"/related-persons/{a['id']}")).status_code == 403
    assert w.client("studentonly").get(w.url(suffix="/related-persons")).status_code == 403
    bad = w.client("mgr")
    for body in ({"full_name": "  "}, {"full_name": "X", "email": "nope"}, {"full_name": "X", "mobile_number": "call"},
                 {"full_name": "X", "unknown": 1}):
        assert bad.post(w.url(suffix="/related-persons"), json=body).status_code == 422, body


# --- FR-02 / AC-02, AC-03, AC-12 -----------------------------------------------------------------


def test_one_person_many_students_and_many_guardians_and_dual_roles(sessions: Sessions) -> None:
    """AC-02, AC-03, AC-12, BR-03, BR-04."""
    w = W(sessions)
    s1, s2 = w.student(), w.student("Rhea Shah", "2013-03-03")
    mother = w.person(name="Sunita Patel")
    r1 = w.add_guardian(s1, mother["id"]).json()
    r2 = w.add_guardian(s2, mother["id"]).json()
    assert r1["id"] != r2["id"] and _count(w, "related_person") == 1
    father = w.client("mgr").post(
        w.url(suffix=f"/students/{s1}/guardians"),
        json={"new_person": {"full_name": "Kiran Patel"}, "relationship_type": "FATHER"},
    )
    assert father.status_code == 201 and _count(w, "related_person") == 2
    listed = w.guardians(s1).json()["items"]
    assert sorted(x["relationship_type"] for x in listed) == ["FATHER", "MOTHER"]
    assert len(w.guardians(s2).json()["items"]) == 1
    # The same person is also an emergency contact: still one identity, and no guardianship implied.
    em = w.client("mgr").post(w.url(suffix=f"/students/{s2}/emergency-contacts"),
                              json={"person_id": mother["id"], "relationship_label": "Mother", "priority": 1})
    assert em.status_code == 201, em.text
    assert _count(w, "related_person") == 2
    only_em = w.person(name="Uncle Raj")
    w.client("mgr").post(w.url(suffix=f"/students/{s1}/emergency-contacts"),
                         json={"person_id": only_em["id"], "relationship_label": "Uncle", "priority": 1})
    assert [x["person"]["id"] for x in w.guardians(s1).json()["items"]].count(only_em["id"]) == 0
    # The same type twice for one person and student is refused; a different type is a different role.
    assert w.add_guardian(s1, mother["id"]).status_code == 409
    assert w.add_guardian(s1, mother["id"], rtype="LEGAL_GUARDIAN").status_code == 201
    # Both a guardian relationship and the emergency entry are tied to the same canonical student.
    assert {r[0] for r in sup.sql(sessions, "SELECT DISTINCT student_id FROM student_guardian_relationship")} == {s1, s2}


# --- FR-07 / AC-04, AC-05, AC-17, AC-19 ----------------------------------------------------------


def test_school_boundaries_and_shared_person_protection(sessions: Sessions) -> None:
    """AC-04, AC-17, AC-19, BR-02, BR-06."""
    w = W(sessions)
    sid = w.student()
    p = w.person(name="Sunita Patel", mobile_number=SECRET_PHONE)
    assert w.add_guardian(sid, p["id"]).status_code == 201
    b = w.client("s1mgr")
    # School 1 sees nothing of school 0's people or student relationships.
    assert b.get(w.url(w.s1, f"/related-persons/{p['id']}")).status_code == 404
    assert b.get(w.url(w.s1, "/related-persons")).json()["items"] == []
    assert b.get(w.url(w.s1, f"/students/{sid}/guardians")).status_code == 404
    assert b.get(w.url(w.s1, f"/students/{sid}/emergency-contacts")).status_code == 404
    other = w.student("Meera Shah", "2013-03-03", school=w.s1, who="s1mgr")
    probe = w.client("s1mgr").post(w.url(w.s1, f"/students/{other}/guardians"),
                                   json={"person_id": p["id"], "relationship_type": "MOTHER"})
    assert probe.status_code == 404 and SECRET_PHONE not in probe.text
    assert b.patch(w.url(w.s1, f"/related-persons/{p['id']}"),
                   json={"expected_row_version": 1, "mobile_number": "+91 11111 11111"}).status_code == 404
    # The student is later also a student of school 1 (shared): school 1 now sees the person.
    sup.sql(sessions,
            "INSERT INTO student_school_record (organization_id, student_id, school_id, status, origin, started_on)"
            " VALUES (:o, :s, :sc, 'ACTIVE', 'CREATED', :d)", o=w.org, s=sid, sc=w.s1, d=TODAY)
    assert b.get(w.url(w.s1, f"/related-persons/{p['id']}")).status_code == 200
    # ...but neither school alone may rewrite details the other depends on.
    edit = {"expected_row_version": 1, "mobile_number": "+91 22222 22222"}
    assert b.patch(w.url(w.s1, f"/related-persons/{p['id']}"), json=edit).status_code == 403
    assert w.client("mgr").patch(w.url(suffix=f"/related-persons/{p['id']}"), json=edit).status_code == 403
    assert sup.sql(sessions, "SELECT mobile_number FROM related_person")[0][0] == SECRET_PHONE
    # An organization-wide administrator can.
    ok = w.client("admin").patch(w.url(suffix=f"/related-persons/{p['id']}"), json=edit)
    assert ok.status_code == 200 and ok.json()["mobile_number"] == "+91 22222 22222"
    # An unshared person is the school's own to edit.
    solo = w.person(name="Solo Person")
    assert w.client("mgr").patch(w.url(suffix=f"/related-persons/{solo['id']}"),
                                 json={"expected_row_version": 1, "full_name": "Solo Renamed"}).status_code == 200
    # Relationship state stays per student: school 1 giving the person to its own student changes nothing for sid.
    assert w.add_guardian(other, p["id"], who="s1mgr", school=w.s1).status_code == 201
    assert len(w.guardians(sid).json()["items"]) == 1
    # Stale versions are conflicts, not overwrites.
    assert w.client("admin").patch(w.url(suffix=f"/related-persons/{p['id']}"), json=edit).status_code == 409


def test_cross_trust_links_are_impossible(sessions: Sessions) -> None:
    """AC-05, BR-01."""
    w = W(sessions)
    sid = w.student()
    # A person of another trust, inserted directly (the application cannot create it here).
    sup.sql(sessions,
            "INSERT INTO related_person (organization_id, origin_school_id, full_name, status)"
            " VALUES (:o, :s, 'Foreign Person', 'ACTIVE')", o=w.other.organization.id, s=w.other.schools[0].id)
    pid = sup.sql(sessions, "SELECT id FROM related_person WHERE organization_id = :o", o=w.other.organization.id)[0][0]
    with pytest.raises(IntegrityError):
        sup.sql(sessions,
                "INSERT INTO student_guardian_relationship (organization_id, student_id, person_id, relationship_type,"
                " status, started_on) VALUES (:o, :s, :p, 'MOTHER', 'ACTIVE', :d)", o=w.org, s=sid, p=pid, d=TODAY)
    with pytest.raises(IntegrityError):
        sup.sql(sessions,
                "INSERT INTO student_emergency_contact (organization_id, student_id, person_id, relationship_label,"
                " priority, status, started_on) VALUES (:o, :s, :p, 'x', 1, 'ACTIVE', :d)", o=w.org, s=sid, p=pid, d=TODAY)
    # A person of this trust cannot name another trust's school as its origin either.
    with pytest.raises(IntegrityError):
        sup.sql(sessions,
                "INSERT INTO related_person (organization_id, origin_school_id, full_name, status)"
                " VALUES (:o, :s, 'X', 'ACTIVE')", o=w.org, s=w.other.schools[0].id)
    # Over HTTP the other trust's person is simply not there for this caller.
    assert w.add_guardian(sid, pid).status_code == 404
    assert w.client("outsider").get(w.url(suffix=f"/related-persons/{pid}")).status_code in (403, 404)


# --- FR-03 / AC-06, AC-07, AC-20 -----------------------------------------------------------------


def test_verification_trail_permission_and_evidence(sessions: Sessions, storage: Path) -> None:
    """AC-06, AC-07, AC-16, AC-20."""
    w = W(sessions)
    sid, other_sid = w.student(), w.student("Rhea Shah", "2013-03-03")
    p = w.person(mobile_number=SECRET_PHONE, email=SECRET_EMAIL)
    rel = w.add_guardian(sid, p["id"]).json()
    assert rel["verification_status"] == "UNVERIFIED" and rel["verified_at"] is None
    path = lambda who: (who, f"/students/{sid}/guardians/{rel['id']}/verify")  # noqa: E731
    body = {"expected_row_version": rel["row_version"], "outcome": "VERIFIED"}
    for who in ("relmgr", "relview", "viewer", "studentonly", "nobody"):
        r = w.client(who).post(w.url(suffix=path(who)[1]), json=body)
        assert r.status_code == 403, who
    assert w.guardians(sid).json()["items"][0]["verification_status"] == "UNVERIFIED"
    # Evidence must be a document of the same student.
    doc = w.client("mgr").post(w.url(suffix=f"/students/{sid}/documents"),
                               data={"category": "OTHER", "title": "Affidavit"},
                               files={"file": ("a.pdf", PDF, "application/pdf")}).json()["document"]
    foreign = w.client("mgr").post(w.url(suffix=f"/students/{other_sid}/documents"),
                                   data={"category": "OTHER", "title": "Other"},
                                   files={"file": ("a.pdf", PDF, "application/pdf")}).json()["document"]
    bad = w.client("verifier").post(w.url(suffix=path("verifier")[1]),
                                    json={**body, "evidence_document_id": foreign["id"]})
    assert bad.status_code == 404
    ok = w.client("verifier").post(w.url(suffix=path("verifier")[1]), json={**body, "evidence_document_id": doc["id"]})
    assert ok.status_code == 200, ok.text
    v = ok.json()
    assert v["verification_status"] == "VERIFIED" and v["verified_by_user_id"] == w.people["verifier"].user_id
    assert v["verified_at"] is not None and v["evidence_document_id"] == doc["id"]
    # Stale version refused; unknown outcome refused; no account was created for the guardian.
    assert w.client("verifier").post(w.url(suffix=path("verifier")[1]), json=body).status_code == 409
    assert w.client("verifier").post(w.url(suffix=path("verifier")[1]),
                                     json={**body, "expected_row_version": v["row_version"], "outcome": "MAYBE"}
                                     ).status_code == 422
    # Changing the relationship type withdraws the earlier verification.
    upd = w.client("relmgr").patch(w.url(suffix=f"/students/{sid}/guardians/{rel['id']}"),
                                   json={"expected_row_version": v["row_version"], "relationship_type": "LEGAL_GUARDIAN"})
    assert upd.status_code == 200 and upd.json()["verification_status"] == "UNVERIFIED"
    assert upd.json()["verified_by_user_id"] is None and upd.json()["evidence_document_id"] is None
    # Audit evidence exists and carries no contact detail.
    events = _events(w, "student_guardian_relationship.")
    assert {e.action_code for e in events} >= {
        "student_guardian_relationship.created", "student_guardian_relationship.verification_recorded",
        "student_guardian_relationship.updated"}
    for e in events + _events(w, "related_person."):
        blob = str(e.changes_json)
        assert SECRET_PHONE not in blob and SECRET_EMAIL not in blob and "Sunita" not in blob


# --- FR-04 / AC-08, AC-09 ------------------------------------------------------------------------


def test_single_primary_contact_with_history(sessions: Sessions) -> None:
    """AC-08, BR-10."""
    w = W(sessions)
    sid = w.student()
    a = w.add_guardian(sid, w.person(name="Alpha")["id"], is_primary=True)
    assert a.status_code == 201 and a.json()["is_primary"] is True
    b = w.add_guardian(sid, w.person(name="Bravo")["id"], rtype="FATHER").json()
    assert w.add_guardian(sid, w.person(name="Charlie")["id"], rtype="RELATIVE", is_primary=True).status_code == 409
    moved = w.act(sid, b["id"], "primary", {"expected_row_version": b["row_version"]})
    assert moved.status_code == 200 and moved.json()["is_primary"] is True
    prim = {r["person"]["full_name"] for r in w.guardians(sid).json()["items"] if r["is_primary"]}
    assert prim == {"Bravo"}
    assert sup.sql(sessions, "SELECT COUNT(*) FROM student_guardian_relationship WHERE is_primary = 1")[0][0] == 1
    # The database itself refuses a second live primary.
    a_id = a.json()["id"]
    with pytest.raises(IntegrityError):
        sup.sql(sessions, "UPDATE student_guardian_relationship SET is_primary = 1 WHERE id = :i", i=a_id)
    # The move is traceable in the audit trail.
    codes = [e.action_code for e in _events(w, "student_guardian_relationship.primary")]
    assert codes.count("student_guardian_relationship.primary_designated") == 1
    assert codes.count("student_guardian_relationship.primary_cleared") == 1
    # Ending the primary leaves no active primary and keeps the flag as history.
    cur = next(r for r in w.guardians(sid).json()["items"] if r["id"] == b["id"])
    end = w.act(sid, b["id"], "end", {"expected_row_version": cur["row_version"]})
    assert end.status_code == 200 and end.json()["status"] == "ENDED"
    assert [r for r in w.guardians(sid).json()["items"] if r["is_primary"]] == []
    hist = {r["id"]: r for r in w.guardians(sid, include_history="true").json()["items"]}
    assert hist[b["id"]]["is_primary"] is True and hist[b["id"]]["status"] == "ENDED"
    # Clearing, and designating when none exists, both work; a future-dated one cannot be primary.
    again = next(r for r in w.guardians(sid).json()["items"] if r["id"] == a_id)
    assert w.act(sid, a_id, "primary", {"expected_row_version": again["row_version"]}).status_code == 200
    future = w.add_guardian(sid, w.person(name="Delta")["id"], rtype="OTHER",
                            started_on=(TODAY + timedelta(days=30)).isoformat())
    assert future.status_code == 201
    assert w.add_guardian(sid, w.person(name="Echo")["id"], rtype="OTHER",
                          started_on=(TODAY + timedelta(days=30)).isoformat(), is_primary=True).status_code == 422
    assert w.act(sid, future.json()["id"], "primary",
                 {"expected_row_version": future.json()["row_version"]}).status_code == 409


def test_concurrent_primary_changes_leave_one_primary(sessions: Sessions) -> None:
    """AC-09."""
    w = W(sessions)
    sid = w.student()
    rows = [w.add_guardian(sid, w.person(name=f"P{i}")["id"], rtype=t).json()
            for i, t in enumerate(("MOTHER", "FATHER", "RELATIVE"))]
    clients = []
    for i in range(3):
        c = _client_for(sessions)
        c.cookies.set("school_erp_session", _bind_and_issue(sessions, w.people["mgr"].user_id, f"prim{i}"))
        clients.append(c)
    barrier, codes = threading.Barrier(3), []

    def go(client, row):
        barrier.wait(10)
        codes.append(client.post(w.url(suffix=f"/students/{sid}/guardians/{row['id']}/primary"),
                                 json={"expected_row_version": row["row_version"]}).status_code)

    threads = [threading.Thread(target=go, args=(c, r)) for c, r in zip(clients, rows)]
    [t.start() for t in threads]
    [t.join(40) for t in threads]
    assert all(code in (200, 409) for code in codes) and 200 in codes, codes
    assert sup.sql(sessions, "SELECT COUNT(*) FROM student_guardian_relationship WHERE primary_marker = 1")[0][0] == 1


# --- FR-08 / AC-10, AC-11, AC-24 ----------------------------------------------------------------


def test_history_reestablishment_and_effective_dates(sessions: Sessions) -> None:
    """AC-10, AC-11, AC-24, BR-07, BR-08, BR-14."""
    w = W(sessions)
    sid = w.student()
    p = w.person()
    first = w.add_guardian(sid, p["id"], started_on="2026-01-01").json()
    ended = w.act(sid, first["id"], "end", {"expected_row_version": first["row_version"], "ended_on": "2026-06-30"})
    assert ended.status_code == 200 and ended.json()["ended_on"] == "2026-06-30"
    assert ended.json()["is_current"] is False
    # Current view excludes it; history keeps it; as-of dates answer both sides of the end.
    assert w.guardians(sid).json()["items"] == []
    assert [r["id"] for r in w.guardians(sid, include_history="true").json()["items"]] == [first["id"]]
    assert [r["id"] for r in w.guardians(sid, as_of="2026-06-30").json()["items"]] == [first["id"]]
    assert w.guardians(sid, as_of="2026-07-01").json()["items"] == []
    assert w.guardians(sid, as_of="2025-12-31").json()["items"] == []
    # An ended row is final: no edits, no second end, and no delete route exists.
    row_v = ended.json()["row_version"]
    assert w.client("mgr").patch(w.url(suffix=f"/students/{sid}/guardians/{first['id']}"),
                                 json={"expected_row_version": row_v, "relationship_type": "FATHER"}).status_code == 409
    assert w.act(sid, first["id"], "end", {"expected_row_version": row_v}).status_code == 409
    assert w.act(sid, first["id"], "verify", {"expected_row_version": row_v, "outcome": "VERIFIED"}).status_code == 409
    assert w.client("mgr").delete(w.url(suffix=f"/students/{sid}/guardians/{first['id']}")).status_code in (404, 405)
    # Re-establishing may not overlap the earlier period; afterwards both periods exist.
    assert w.add_guardian(sid, p["id"], started_on="2026-06-30").status_code == 409
    second = w.add_guardian(sid, p["id"], started_on="2026-07-01")
    assert second.status_code == 201, second.text
    hist = w.guardians(sid, include_history="true").json()["items"]
    assert [(r["started_on"], r["ended_on"]) for r in hist] == [("2026-01-01", "2026-06-30"), ("2026-07-01", None)]
    assert _count(w, "related_person") == 1 and _count(w, "student_guardian_relationship") == 2
    # Ending is bounded by today and by the start date; future-dated rows are not current yet.
    cur = next(r for r in hist if r["ended_on"] is None)
    assert w.act(sid, cur["id"], "end", {"expected_row_version": cur["row_version"],
                                         "ended_on": (TODAY + timedelta(days=5)).isoformat()}).status_code == 422
    assert w.act(sid, cur["id"], "end", {"expected_row_version": cur["row_version"],
                                         "ended_on": "2026-06-01"}).status_code == 422
    fut = w.add_guardian(sid, w.person(name="Later")["id"], started_on=(TODAY + timedelta(days=10)).isoformat())
    assert fut.status_code == 201
    assert fut.json()["id"] not in [r["id"] for r in w.guardians(sid).json()["items"]]
    assert fut.json()["id"] in [r["id"] for r in w.guardians(sid, as_of=(TODAY + timedelta(days=11)).isoformat()).json()["items"]]
    # History needs the same authority as the current view.
    assert w.client("viewer").get(w.url(suffix=f"/students/{sid}/guardians?include_history=true")).status_code == 403


# --- FR-05 / FR-06 / AC-13, AC-14, AC-15 ---------------------------------------------------------


def test_emergency_contacts_priorities_and_authority(sessions: Sessions) -> None:
    """AC-13, AC-15, AC-12, BR-04, BR-11."""
    w = W(sessions)
    sid = w.student()
    url = w.url(suffix=f"/students/{sid}/emergency-contacts")
    mgr = w.client("mgr")
    mk = lambda name, prio, **x: mgr.post(url, json={  # noqa: E731
        "new_person": {"full_name": name, "mobile_number": "+91 90000 0000" + str(prio)},
        "relationship_label": "Neighbour", "priority": prio, **x})
    one, two = mk("One", 1), mk("Two", 2, is_authorized_pickup=True)
    assert one.status_code == two.status_code == 201
    assert two.json()["is_authorized_pickup"] is True and one.json()["is_authorized_pickup"] is False
    assert mk("Dup", 1).status_code == 409 and _count(w, "related_person") == 2  # the refused request left no person behind
    for bad in (0, -1, 100):
        assert mgr.post(url, json={"new_person": {"full_name": "B"}, "relationship_label": "x", "priority": bad}).status_code == 422
    assert mgr.post(url, json={"person_id": one.json()["person"]["id"], "relationship_label": "again", "priority": 5}).status_code == 409
    items = mgr.get(url).json()["items"]
    assert [(i["priority"], i["person"]["full_name"]) for i in items] == [(1, "One"), (2, "Two")]
    # Changing priority never displaces another contact.
    upd = w.url(suffix=f"/students/{sid}/emergency-contacts/{two.json()['id']}")
    assert mgr.patch(upd, json={"expected_row_version": 1, "priority": 1}).status_code == 409
    assert [i["priority"] for i in mgr.get(url).json()["items"]] == [1, 2]
    moved = mgr.patch(upd, json={"expected_row_version": 1, "priority": 3, "is_authorized_pickup": False})
    assert moved.status_code == 200 and moved.json()["priority"] == 3 and moved.json()["is_authorized_pickup"] is False
    assert mgr.patch(upd, json={"expected_row_version": 1, "priority": 4}).status_code == 409  # stale
    # A freed priority can be reused after the holder ends; history is kept.
    end = mgr.post(upd + "/end", json={"expected_row_version": moved.json()["row_version"]})
    assert end.status_code == 200 and end.json()["status"] == "ENDED"
    assert mk("Three", 3).status_code == 201
    assert len(mgr.get(url + "?include_history=true").json()["items"]) == 3
    # Only authorized users may change contacts; being an emergency contact is not guardianship.
    for who in ("relview", "viewer", "verifier", "studentonly", "nobody"):
        assert w.client(who).patch(upd, json={"expected_row_version": 2, "priority": 9}).status_code == 403, who
        assert w.client(who).post(url, json={"new_person": {"full_name": "Z"}, "relationship_label": "x", "priority": 8}).status_code == 403, who
    assert w.guardians(sid).json()["items"] == []
    assert w.client("relview").get(url).status_code == 200
    # The database refuses a duplicate live priority and a non-positive one.
    with pytest.raises(IntegrityError):
        sup.sql(sessions, "UPDATE student_emergency_contact SET priority = 1 WHERE priority = 3 AND status = 'ACTIVE'")
    other = w.student("Rhea Shah", "2013-03-03")
    assert w.client("mgr").get(w.url(suffix=f"/students/{other}/emergency-contacts")).json()["items"] == []
    assert w.client("s1mgr").get(w.url(w.s1, f"/students/{sid}/emergency-contacts")).status_code == 404


def test_concurrent_priority_claims_have_one_winner(sessions: Sessions) -> None:
    """AC-14."""
    w = W(sessions)
    sid = w.student()
    url = w.url(suffix=f"/students/{sid}/emergency-contacts")
    clients = []
    for i in range(2):
        c = _client_for(sessions)
        c.cookies.set("school_erp_session", _bind_and_issue(sessions, w.people["mgr"].user_id, f"prio{i}"))
        clients.append(c)
    barrier, codes = threading.Barrier(2), []

    def go(client, name):
        barrier.wait(10)
        codes.append(client.post(url, json={"new_person": {"full_name": name}, "relationship_label": "Friend",
                                            "priority": 1}).status_code)

    threads = [threading.Thread(target=go, args=(c, n)) for c, n in zip(clients, ("Racer A", "Racer B"))]
    [t.start() for t in threads]
    [t.join(40) for t in threads]
    assert sorted(codes) == [201, 409], codes
    assert sup.sql(sessions, "SELECT COUNT(*) FROM student_emergency_contact WHERE priority = 1 AND status = 'ACTIVE'")[0][0] == 1


def test_expired_emergency_contact_dates(sessions: Sessions) -> None:
    """AC-24 for emergency contacts."""
    w = W(sessions)
    sid = w.student()
    url = w.url(suffix=f"/students/{sid}/emergency-contacts")
    c = w.client("mgr").post(url, json={"new_person": {"full_name": "Old"}, "relationship_label": "Aunt",
                                        "priority": 1, "started_on": "2026-01-01"}).json()
    end = w.client("mgr").post(f"{url}/{c['id']}/end", json={"expected_row_version": c["row_version"],
                                                              "ended_on": "2026-03-31"})
    assert end.status_code == 200
    assert w.client("mgr").get(url).json()["items"] == []
    assert len(w.client("mgr").get(url + "?as_of=2026-02-01").json()["items"]) == 1
    assert w.client("mgr").get(url + "?as_of=2026-04-01").json()["items"] == []
    # The same person may be listed again afterwards (a new period), but not inside the old one.
    pid = c["person"]["id"]
    assert w.client("mgr").post(url, json={"person_id": pid, "relationship_label": "Aunt", "priority": 1,
                                           "started_on": "2026-03-31"}).status_code == 409
    assert w.client("mgr").post(url, json={"person_id": pid, "relationship_label": "Aunt", "priority": 1,
                                           "started_on": "2026-04-01"}).status_code == 201


# --- Authorization conventions / AC-19 ------------------------------------------------------------


def test_error_conventions_and_support_boundary(sessions: Sessions) -> None:
    """AC-19, authorization requirements 6 and 9."""
    w = W(sessions)
    sid = w.student()
    for code in ("student_relationship.view", "student_relationship.manage", "student_relationship.verify"):
        assert code not in SUPPORT_GRANTABLE
    mgr = w.client("mgr")
    assert mgr.get(w.url(suffix="/students/999999/guardians")).status_code == 404
    assert mgr.get(w.url(suffix="/students/abc/guardians")).status_code == 422
    assert mgr.get(w.url(suffix=f"/students/{sid}/guardians/999999")).status_code in (404, 405)
    assert mgr.post(w.url(suffix=f"/students/{sid}/guardians/999999/end"), json={"expected_row_version": 1}).status_code == 404
    assert mgr.post(w.url(suffix=f"/students/{sid}/guardians"), json={"relationship_type": "MOTHER"}).status_code == 422
    assert mgr.post(w.url(suffix=f"/students/{sid}/guardians"),
                    json={"person_id": 1, "new_person": {"full_name": "x"}, "relationship_type": "MOTHER"}).status_code == 422
    assert mgr.post(w.url(suffix=f"/students/{sid}/guardians"),
                    json={"new_person": {"full_name": "x"}, "relationship_type": "PIRATE"}).status_code == 422
    assert mgr.get(w.url(suffix=f"/students/{sid}/guardians?as_of=not-a-date")).status_code == 422
    # An inactive person takes no new relationships.
    p = w.person(name="Dormant")
    assert mgr.patch(w.url(suffix=f"/related-persons/{p['id']}"),
                     json={"expected_row_version": 1, "status": "INACTIVE"}).status_code == 200
    assert w.add_guardian(sid, p["id"]).status_code == 409
    assert _client_for(sessions).get(w.url(suffix=f"/students/{sid}/guardians")).status_code == 401
    # A failed request leaves no half-created person behind.
    before = _count(w, "related_person")
    assert mgr.post(w.url(suffix=f"/students/{sid}/guardians"),
                    json={"new_person": {"full_name": "Ghost"}, "relationship_type": "MOTHER",
                          "started_on": "1800-01-01"}).status_code == 422
    assert _count(w, "related_person") == before


# --- FR-09 / AC-23 -------------------------------------------------------------------------------


def test_identity_correction_and_duplicate_decisions_leave_relationships(sessions: Sessions) -> None:
    """AC-23, FR-09."""
    w = W(sessions)
    a = w.student("Meera Shah", "2013-03-03")
    b = w.student("Different Person", "2013-03-03")
    pa, pb = w.person(name="Guardian A"), w.person(name="Guardian B")
    ga, gb = w.add_guardian(a, pa["id"]).json(), w.add_guardian(b, pb["id"]).json()
    mgr = w.client("mgr")
    assert mgr.post(w.url(suffix=f"/students/{b}/identity-corrections"),
                    json={"expected_version_number": 1, "reason": "Registered under wrong name",
                          "full_name": "Meera Shaah"}).status_code == 201
    case = mgr.post(w.url(suffix=f"/students/{b}/duplicate-scan")).json()["items"][0]
    done = mgr.post(w.url(suffix=f"/student-duplicate-cases/{case['id']}/decision"),
                    json={"expected_row_version": 1, "outcome": "CONFIRMED_DUPLICATE", "reason": "Same child"})
    assert done.status_code == 200
    rows = sup.sql(sessions, "SELECT id, student_id, person_id FROM student_guardian_relationship ORDER BY id")
    assert [tuple(r) for r in rows] == [(ga["id"], a, pa["id"]), (gb["id"], b, pb["id"])]  # no repointing
    assert [g["id"] for g in w.guardians(b).json()["items"]] == [gb["id"]]
    # A student whose school record ended keeps its history readable but cannot be changed.
    sup.sql(sessions, "UPDATE student_school_record SET status = 'ENDED', ended_on = started_on WHERE student_id = :i", i=a)
    assert len(w.guardians(a).json()["items"]) == 1
    assert w.add_guardian(a, w.person(name="Late")["id"], rtype="FATHER").status_code == 404
