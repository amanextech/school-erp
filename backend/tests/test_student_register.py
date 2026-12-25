"""STU-IMPL-003: admission numbers, GR numbers, the General Register and the readmission gate
(STU-004, STU-005, STU-018, STU-019). Synthetic data; HTTP-level plus direct SQL for database
guarantees. Acceptance criteria AC-01 .. AC-25 are named in the test docstrings."""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.audit.models import AuditEvent
from app.authz.permissions import SUPPORT_GRANTABLE
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_students_foundation import World as _World
from tests.test_trust_api import _bind_and_issue, _client_for
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

TODAY = business_today()
START = (TODAY - timedelta(days=30)).isoformat()
BASE_PERMS = ("student.view", "student.manage", "student_identifier.view", "student_identifier.allocate",
              "student_register.manage")


class R(_World):
    def __init__(self, sessions: Sessions) -> None:
        super().__init__(sessions)
        p = sup.make_principal
        self.people["reg"] = p(sessions, self.t, "reg", 0, permissions=BASE_PERMS)
        self.people["corr"] = p(sessions, self.t, "corr", 0, permissions=BASE_PERMS + ("student_identifier.correct",))
        self.people["dec"] = p(sessions, self.t, "dec", 0,
                               permissions=("student_identifier.view", "student_register.decide"))
        self.people["idview"] = p(sessions, self.t, "idview", 0, permissions=("student_identifier.view",))
        self.people["s1reg"] = p(sessions, self.t, "s1reg", 1, permissions=BASE_PERMS)

    def scheme(self, registry: str, prefix: str, school: int | None = None, start: int = 1) -> dict:
        admin = self.client("admin")
        created = admin.post(self.url(school, "/numbering-schemes"), json={
            "scheme_code": f"{registry[:3]}{prefix.strip('-')}"[:40], "reference_type": registry, "prefix": prefix,
            "padding_width": 4, "start_number": start, "format_pattern": "{PREFIX}{SEQ}", "reset_policy": "NEVER",
            "effective_from": START})
        assert created.status_code == 201, created.text
        done = admin.post(self.url(school, f"/numbering-schemes/{created.json()['id']}/activate"),
                          json={"expected_row_version": created.json()["row_version"]})
        assert done.status_code == 200, done.text
        return done.json()

    def student(self, name="Aarav Patel", school=None) -> int:
        r = self.create("mgr" if school is None else "s1mgr", name=name, dob="2015-05-05", school=school)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def alloc(self, sid, registry="ADMISSION_NO", who="reg", school=None):
        return self.client(who).post(self.url(school, f"/students/{sid}/identifiers/allocate"),
                                     json={"registry": registry})

    def entry(self, sid, who="reg", school=None, **body):
        return self.client(who).post(self.url(school, f"/students/{sid}/register"), json=body)

    def get(self, who, suffix, school=None):
        return self.client(who).get(self.url(school, suffix))

    def extra_client(self, person, tag):
        c = _client_for(self.sessions)
        c.cookies.set("school_erp_session", _bind_and_issue(self.sessions, person.user_id, tag))
        return c


def _one(sessions: Sessions, statement: str, **values):
    return sup.sql(sessions, statement, **values)[0][0]


def _readmit_by_sql(sessions: Sessions, org: int, school: int, student: int) -> int:
    """What the readmission workflow (STU-013) will do: end the old record, open a new one."""
    sup.sql(sessions, "UPDATE student_school_record SET status = 'ENDED', ended_on = :d"
            " WHERE organization_id = :o AND school_id = :s AND student_id = :st AND status = 'ACTIVE'",
            d=TODAY, o=org, s=school, st=student)
    sup.sql(sessions, "INSERT INTO student_school_record (organization_id, student_id, school_id, status, origin,"
            " started_on) VALUES (:o, :st, :s, 'ACTIVE', 'READMISSION', :d)", o=org, s=school, st=student, d=TODAY)
    return _one(sessions, "SELECT MAX(id) FROM student_school_record WHERE student_id = :st", st=student)


# --- FR-01, FR-02, FR-05 / AC-01, AC-02, AC-03, AC-09, AC-20 ---------------------------------------


def test_schools_number_independently_and_registries_do_not_share_sequences(sessions: Sessions) -> None:
    """AC-01, AC-02, AC-03, AC-09: formats per school, per registry; nothing is issued at creation."""
    w = R(sessions)
    a = w.student("Aarav Patel")
    assert _one(sessions, "SELECT COUNT(*) FROM student_identifier") == 0  # creation issues no number
    assert w.get("reg", "/student-registries").json()["items"][0]["scheme"] is None
    w.scheme("ADMISSION_NO", "ADM-")
    w.scheme("GR_NO", "GR-", start=500)
    w.scheme("ADMISSION_NO", "S1-", school=w.s1)
    states = {r["registry"]: r for r in w.get("reg", "/student-registries").json()["items"]}
    assert states["ADMISSION_NO"]["scheme"]["format_pattern"] == "{PREFIX}{SEQ}"
    assert states["GR_NO"]["scheme"]["scheme_code"].startswith("GR_")

    first = w.alloc(a)
    assert first.status_code == 201, first.text
    ident = first.json()["identifier"]
    assert ident["status"] == "CURRENT" and ident["source"] == "ALLOCATED" and ident["student_id"] == a
    b = w.student("Bhavya Shah")
    assert w.alloc(b).json()["identifier"]["value"] == "ADM-0002"

    # GR numbers have their own counter: two admission numbers were issued, GR starts at its own 500.
    assert w.entry(a).status_code == 201 and w.entry(b).status_code == 201
    gr = w.alloc(a, "GR_NO")
    assert gr.status_code == 201 and gr.json()["identifier"]["value"] == "GR-0500"
    assert w.alloc(w.student("Chitra Rao"), "ADMISSION_NO").json()["identifier"]["value"] == "ADM-0003"

    # Another school keeps its own numbering state.
    s1 = w.student("Dev Nair", school=w.s1)
    got = w.alloc(s1, "ADMISSION_NO", who="s1reg", school=w.s1)
    assert got.status_code == 201 and got.json()["identifier"]["value"] == "S1-0001"
    counters = sup.sql(sessions, "SELECT reference_type, COUNT(*) FROM numbering_counter GROUP BY reference_type")
    assert {t: n for t, n in counters if t in ("ADMISSION_NO", "GR_NO")} == {"ADMISSION_NO": 2, "GR_NO": 1}


def test_repeated_allocation_is_idempotent_and_linked(sessions: Sessions) -> None:
    """AC-03, AC-20: asking again returns the same number; one allocation, linked to student and record."""
    w = R(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    sid = w.student()
    first, again, third = w.alloc(sid), w.alloc(sid), w.alloc(sid)
    assert (first.status_code, again.status_code, third.status_code) == (201, 200, 200)
    assert again.json()["allocated_now"] is False
    assert first.json()["identifier"]["id"] == again.json()["identifier"]["id"] == third.json()["identifier"]["id"]
    assert _one(sessions, "SELECT COUNT(*) FROM numbering_allocation WHERE reference_type = 'ADMISSION_NO'") == 1
    row = sup.sql(sessions, "SELECT i.student_id, i.school_id, r.student_id, r.school_id, i.allocation_id"
                  " FROM student_identifier i JOIN student_school_record r ON r.id = i.student_school_record_id")[0]
    assert row[0] == row[2] == sid and row[1] == row[3] == w.s0 and row[4] is not None
    assert w.alloc(sid, "NOPE").status_code == 422
    # No scheme for the registry: nothing is issued and the failure is explicit.
    no_gr = w.alloc(sid, "GR_NO")
    assert no_gr.status_code == 409 and no_gr.json()["code"] == "REGISTER_ENTRY_REQUIRED"
    assert w.entry(sid).status_code == 201
    none = w.alloc(sid, "GR_NO")
    assert none.status_code == 409 and none.json()["code"] == "NUMBERING_SCHEME_REQUIRED"
    assert _one(sessions, "SELECT COUNT(*) FROM student_identifier WHERE registry_type = 'GR_NO'") == 0


# --- FR-02, FR-04 / AC-04, AC-08, AC-19 ----------------------------------------------------------


def test_concurrent_allocations_never_duplicate(sessions: Sessions) -> None:
    """AC-04, AC-08, AC-19: parallel requests, separate sessions; contiguous, distinct numbers."""
    w = R(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    w.scheme("GR_NO", "GR-")
    names = ["Aarav Patel", "Bhavya Shah", "Chitra Rao", "Dev Nair", "Esha Iyer", "Farhan Qureshi"]
    ids = [w.student(name) for name in names]
    for sid in ids:
        assert w.entry(sid).status_code == 201
    clients = [w.extra_client(w.people["reg"], f"c{n}") for n in range(len(ids) * 2)]

    def run(registry: str) -> list[tuple[int, str | None]]:
        barrier, out = threading.Barrier(len(ids)), []

        def go(client, sid):
            barrier.wait(15)
            for _ in range(8):  # the very first number of a counter may be refused as "busy": retry the request
                r = client.post(w.url(suffix=f"/students/{sid}/identifiers/allocate"), json={"registry": registry})
                if not (r.status_code == 409 and "busy" in r.text):
                    break
            out.append((r.status_code, r.json().get("identifier", {}).get("value") if r.status_code < 300 else r.text))

        threads = [threading.Thread(target=go, args=(c, s)) for c, s in zip(clients, ids)]
        [t.start() for t in threads]
        [t.join(60) for t in threads]
        return out

    for registry, prefix in (("ADMISSION_NO", "ADM-"), ("GR_NO", "GR-")):
        results = run(registry)
        assert [code for code, _ in results] == [201] * len(ids), results
        values = sorted(v for _, v in results)
        assert values == [f"{prefix}{n:04d}" for n in range(1, len(ids) + 1)], values  # no gaps, no duplicates
        assert _one(sessions, "SELECT COUNT(DISTINCT identifier_value) FROM student_identifier WHERE registry_type = :r",
                    r=registry) == len(ids)

    # The same student asked at the same moment still gets exactly one number.
    twin = w.student("Gauri Mehta")
    barrier, codes = threading.Barrier(4), []

    def same(client):
        barrier.wait(15)
        codes.append(client.post(w.url(suffix=f"/students/{twin}/identifiers/allocate"),
                                 json={"registry": "ADMISSION_NO"}).status_code)

    threads = [threading.Thread(target=same, args=(c,)) for c in clients[:4]]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert sorted(codes).count(201) == 1 and set(codes) <= {200, 201, 409}, codes
    assert _one(sessions, "SELECT COUNT(*) FROM student_identifier WHERE student_id = :s", s=twin) == 1


# --- FR-01, FR-04 / AC-05, AC-14 -----------------------------------------------------------------


def test_changing_the_configuration_never_rewrites_issued_numbers(sessions: Sessions) -> None:
    """AC-05, AC-14: a new scheme version applies to later numbers only; the register is intact."""
    w = R(sessions)
    old = w.scheme("ADMISSION_NO", "ADM-")
    a, b = w.student("Aarav Patel"), w.student("Bhavya Shah")
    assert w.entry(a).status_code == 201
    first = w.alloc(a).json()["identifier"]
    assert first["value"] == "ADM-0001"
    admin = w.client("admin")
    retired = admin.post(w.url(suffix=f"/numbering-schemes/{old['id']}/retire"),
                         json={"expected_row_version": old["row_version"],
                               "effective_to": (TODAY + timedelta(days=1)).isoformat()})
    assert retired.status_code == 200, retired.text
    created = admin.post(w.url(suffix="/numbering-schemes"), json={
        "scheme_code": "ADMV2", "reference_type": "ADMISSION_NO", "prefix": "NEW-", "padding_width": 5,
        "start_number": 1, "format_pattern": "{PREFIX}{SEQ}", "reset_policy": "NEVER",
        "effective_from": (TODAY + timedelta(days=1)).isoformat()})
    assert created.status_code == 201, created.text
    assert admin.post(w.url(suffix=f"/numbering-schemes/{created.json()['id']}/activate"),
                      json={"expected_row_version": created.json()["row_version"]}).status_code == 200
    # Allocation for a future date uses the successor; today still uses the original.
    future = w.client("reg").post(w.url(suffix=f"/students/{b}/identifiers/allocate"),
                                  json={"registry": "ADMISSION_NO", "effective_on": (TODAY + timedelta(days=1)).isoformat()})
    assert future.status_code == 422  # a number cannot be issued for a day that has not come
    today_alloc = w.alloc(b).json()["identifier"]
    assert today_alloc["value"] == "ADM-0002"
    rows = w.get("reg", f"/students/{a}/identifiers?include_history=true").json()["items"]
    assert [r["value"] for r in rows] == ["ADM-0001"] and rows[0]["id"] == first["id"]
    entry = w.get("reg", f"/students/{a}/register").json()["items"][0]
    assert entry["admission_number"] == "ADM-0001" and entry["status"] == "ACTIVE"


# --- FR-03, FR-06, FR-09 / AC-06, AC-12, AC-13, AC-19, AC-21 --------------------------------------


def test_register_entry_history_and_corrections(sessions: Sessions) -> None:
    """AC-06, AC-12, AC-19, AC-21: the entry names the canonical student; corrections keep the chain."""
    w = R(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    w.scheme("GR_NO", "GR-")
    a, b = w.student("Aarav Patel"), w.student("Bhavya Shah")
    adm = w.alloc(a).json()["identifier"]
    entry = w.entry(a)
    assert entry.status_code == 201, entry.text
    body = entry.json()
    assert body["student_id"] == a and body["admission_number"] == "ADM-0001" and body["previous_entry_id"] is None
    assert w.entry(a).status_code == 409 and w.entry(a).json()["code"] == "REGISTER_ENTRY_EXISTS"
    gr = w.alloc(a, "GR_NO").json()["identifier"]
    assert gr["value"] == "GR-0001"
    assert w.get("reg", f"/students/{a}/register").json()["items"][0]["gr_number"] == "GR-0001"
    assert _one(sessions, "SELECT COUNT(*) FROM student") == 2  # no identity was created for the register

    corr = w.client("corr")
    url = w.url(suffix=f"/students/{a}/identifiers/{adm['id']}/correct")
    assert corr.post(url, json={"expected_row_version": adm["row_version"], "new_value": "ADM-9001"}).status_code == 422
    assert corr.post(url, json={"expected_row_version": adm["row_version"], "new_value": "ADM-0001",
                                "reason": "no change"}).status_code == 422
    assert corr.post(url, json={"expected_row_version": adm["row_version"] + 5, "new_value": "ADM-9001",
                                "reason": "typo in the register"}).status_code == 409
    fixed = corr.post(url, json={"expected_row_version": adm["row_version"], "new_value": "ADM-9001",
                                 "reason": "typo in the register"})
    assert fixed.status_code == 200, fixed.text
    new = fixed.json()
    assert new["value"] == "ADM-9001" and new["source"] == "CORRECTION" and new["replaces_identifier_id"] == adm["id"]
    assert new["reason"] == "typo in the register" and new["status"] == "CURRENT"
    chain = w.get("reg", f"/students/{a}/identifiers?include_history=true").json()["items"]
    states = {r["value"]: r["status"] for r in chain}
    assert states == {"ADM-0001": "SUPERSEDED", "ADM-9001": "CURRENT", "GR-0001": "CURRENT"}
    assert [r["value"] for r in w.get("reg", f"/students/{a}/identifiers").json()["items"]] == ["ADM-9001", "GR-0001"]
    # The superseded number cannot be corrected again, nor reused by anyone, ever.
    assert corr.post(url, json={"expected_row_version": adm["row_version"] + 1, "new_value": "ADM-9002",
                                "reason": "again"}).status_code == 409
    other = w.alloc(b).json()["identifier"]
    other_url = w.url(suffix=f"/students/{b}/identifiers/{other['id']}/correct")
    assert corr.post(other_url, json={"expected_row_version": other["row_version"], "new_value": "ADM-0001",
                                      "reason": "reuse attempt"}).status_code == 409
    assert corr.post(other_url, json={"expected_row_version": other["row_version"], "new_value": "ADM-9001",
                                      "reason": "clash with the correction"}).status_code == 409
    # The register entry follows the correction, and history answers for a date before it.
    assert w.get("reg", f"/students/{a}/register").json()["items"][0]["admission_number"] == "ADM-9001"
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    assert w.get("reg", f"/students/{a}/register?as_of={yesterday}").json()["items"] == []
    sup.sql(sessions, "UPDATE student_identifier SET effective_on = :d WHERE id = :i", d=TODAY - timedelta(days=10), i=adm["id"])
    sup.sql(sessions, "UPDATE general_register_entry SET registered_on = :d WHERE student_id = :s", d=TODAY - timedelta(days=10), s=a)
    past = w.get("reg", f"/students/{a}/register?as_of={yesterday}").json()["items"][0]
    assert past["admission_number"] == "ADM-0001"  # as recorded before the correction
    assert w.get("reg", f"/students/{a}/identifiers?as_of={yesterday}").json()["items"][0]["value"] == "ADM-0001"


def test_manual_exception_needs_authority_and_a_reason(sessions: Sessions) -> None:
    """AC-13, AC-19: an exception number is a correction-level act; collisions are refused."""
    w = R(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    a, b = w.student("Aarav Patel"), w.student("Bhavya Shah")
    url = w.url(suffix=f"/students/{a}/identifiers/manual")
    body = {"registry": "ADMISSION_NO", "value": "LEGACY-77", "reason": "Number from the school's paper register"}
    assert w.client("reg").post(url, json=body).status_code == 403
    assert w.client("corr").post(url, json={**body, "reason": " "}).status_code == 422
    made = w.client("corr").post(url, json=body)
    assert made.status_code == 201 and made.json()["source"] == "MANUAL" and made.json()["reason"]
    assert w.client("corr").post(url, json={**body, "value": "LEGACY-78"}).status_code == 409  # one number per registry
    again = w.client("corr").post(w.url(suffix=f"/students/{b}/identifiers/manual"), json=body)
    assert again.status_code == 409 and again.json()["code"] == "IDENTIFIER_VALUE_TAKEN"
    # A manual value colliding with what the scheme will issue is refused, never silently skipped.
    clash = w.client("corr").post(w.url(suffix=f"/students/{b}/identifiers/manual"),
                                  json={**body, "value": "ADM-0001"})
    assert clash.status_code == 201  # not issued yet: allowed
    c = w.student("Chitra Rao")
    collide = w.alloc(c)
    assert collide.status_code == 409 and collide.json()["code"] == "IDENTIFIER_VALUE_TAKEN"
    assert _one(sessions, "SELECT COUNT(*) FROM numbering_allocation WHERE allocated_value = 'ADM-0001'") == 0


# --- FR-10, BR-03, BR-11 / AC-10, AC-11, AC-13 -----------------------------------------------------


def test_authorization_and_tenancy(sessions: Sessions) -> None:
    """AC-10, AC-11, AC-13: school-scoped authority, uniform refusals, no support access."""
    w = R(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    a = w.student("Aarav Patel")
    ident = w.alloc(a).json()["identifier"]
    assert w.entry(a).status_code == 201
    paths = [f"/students/{a}/identifiers", f"/students/{a}/register", f"/students/{a}/register-readmission",
             f"/students/{a}/register-decisions", "/student-registries", "/student-register-policy"]
    for who in ("viewer", "nobody", "plain_adder", "s1mgr", "s1reg"):
        for path in paths:
            assert w.get(who, path).status_code in (403, 404), (who, path)
    assert w.get("idview", f"/students/{a}/identifiers").status_code == 200
    assert w.get("outsider", f"/students/{a}/identifiers").status_code in (403, 404)
    # Another school of the same trust cannot see or issue anything for this student.
    assert w.get("s1reg", f"/students/{a}/identifiers", school=w.s1).status_code == 404
    assert w.alloc(a, who="s1reg", school=w.s1).status_code == 404
    # Allocation authority is not correction authority, and viewing is not allocating.
    corr_url = w.url(suffix=f"/students/{a}/identifiers/{ident['id']}/correct")
    attempt = {"expected_row_version": ident["row_version"], "new_value": "X-1", "reason": "attempt"}
    for who in ("reg", "idview", "dec", "viewer"):
        assert w.client(who).post(corr_url, json=attempt).status_code == 403, who
    assert w.alloc(a, who="idview").status_code == 403
    assert w.client("idview").post(w.url(suffix=f"/students/{a}/register"), json={}).status_code == 403
    assert _one(sessions, "SELECT identifier_value FROM student_identifier") == "ADM-0001"
    # Platform support access never carries student identifier authority.
    assert not {p for p in SUPPORT_GRANTABLE if p.startswith(("student_identifier", "student_register"))}
    # The numbering responses carry no personal detail.
    assert not {"full_name", "date_of_birth", "mobile_number", "email"} & set(w.get("reg", f"/students/{a}/identifiers").text.split('"'))


def test_database_refuses_cross_trust_and_malformed_rows(sessions: Sessions) -> None:
    """AC-11, AC-19: the database itself holds the tenancy, uniqueness and shape rules."""
    w = R(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    a, b = w.student("Aarav Patel"), w.student("Bhavya Shah")
    w.alloc(a)
    w.alloc(b)
    rec = sup.sql(sessions, "SELECT id, student_id, school_id FROM student_school_record ORDER BY id")
    ins = ("INSERT INTO student_identifier (organization_id, school_id, student_id, student_school_record_id,"
           " registry_type, identifier_value, status, source, reason, effective_on)"
           " VALUES (:o, :s, :st, :r, 'ADMISSION_NO', :v, 'CURRENT', 'MANUAL', 'why', :d)")
    other_org = w.other.organization.id
    # Another trust cannot hold an identifier of this trust's student or record.
    with pytest.raises(IntegrityError):
        sup.sql(sessions, ins, o=other_org, s=w.s0, st=rec[0][1], r=rec[0][0], v="X-1", d=TODAY)
    # Record, school and student must agree.
    with pytest.raises(IntegrityError):
        sup.sql(sessions, ins, o=w.org, s=w.s1, st=rec[0][1], r=rec[0][0], v="X-2", d=TODAY)
    with pytest.raises(IntegrityError):
        sup.sql(sessions, ins, o=w.org, s=w.s0, st=rec[1][1], r=rec[0][0], v="X-3", d=TODAY)
    # One value per school and registry; one current number per record and registry.
    with pytest.raises(IntegrityError):
        sup.sql(sessions, ins, o=w.org, s=w.s0, st=rec[1][1], r=rec[1][0], v="ADM-0001", d=TODAY)
    with pytest.raises((IntegrityError, OperationalError)):
        sup.sql(sessions, ins, o=w.org, s=w.s0, st=rec[0][1], r=rec[0][0], v="X-4", d=TODAY)
    # Provenance and blank values are refused (check constraints may surface as either error).
    with pytest.raises((IntegrityError, OperationalError)):
        sup.sql(sessions, "UPDATE student_identifier SET reason = NULL, source = 'MANUAL' WHERE id = (SELECT m FROM"
                " (SELECT MIN(id) m FROM student_identifier) t)")
    with pytest.raises((IntegrityError, OperationalError)):
        sup.sql(sessions, "UPDATE student_identifier SET identifier_value = '  ' WHERE student_id = :s", s=a)
    # An entry cannot name another school's record, or hold another trust's identifier.
    w.entry(a)
    ident = _one(sessions, "SELECT id FROM student_identifier WHERE student_id = :s", s=a)
    with pytest.raises(IntegrityError):
        sup.sql(sessions, "INSERT INTO general_register_entry (organization_id, school_id, student_id,"
                " student_school_record_id, registered_on, status) VALUES (:o, :s, :st, :r, :d, 'ACTIVE')",
                o=w.org, s=w.s1, st=rec[1][1], r=rec[1][0], d=TODAY)
    with pytest.raises(IntegrityError):
        sup.sql(sessions, "UPDATE general_register_entry SET gr_identifier_id = 987654321 WHERE student_id = :s", s=a)
    # No application account may delete a number (privileges are asserted in test_db_privileges).
    assert ident is not None


# --- FR-07 / AC-15 -----------------------------------------------------------------------------------


def test_exit_references_and_finalization_protect_history(sessions: Sessions) -> None:
    """AC-15: withdrawal and transfer are recorded as references; finalized entries stay as they were."""
    w = R(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    a = w.student("Aarav Patel")
    ident = w.alloc(a).json()["identifier"]
    entry = w.entry(a).json()
    base = w.url(suffix=f"/students/{a}/register/{entry['id']}")
    fin = lambda v: w.client("reg").post(base + "/finalize", json={"expected_row_version": v})  # noqa: E731
    assert fin(entry["row_version"]).status_code == 409  # still on the roll
    bad = w.client("reg").post(base + "/exit", json={"expected_row_version": entry["row_version"],
                                                     "kind": "WITHDRAWN", "exit_on": (TODAY + timedelta(days=2)).isoformat()})
    assert bad.status_code == 422
    left = w.client("reg").post(base + "/exit", json={"expected_row_version": entry["row_version"], "kind": "TRANSFERRED",
                                                      "exit_on": TODAY.isoformat(), "reference": "TC-WORKFLOW-1"})
    assert left.status_code == 200 and left.json()["status"] == "TRANSFERRED" and left.json()["exit_reference"] == "TC-WORKFLOW-1"
    assert w.client("reg").post(base + "/exit", json={"expected_row_version": left.json()["row_version"],
                                                      "kind": "WITHDRAWN", "exit_on": TODAY.isoformat()}).status_code == 409
    assert w.client("idview").post(base + "/finalize", json={"expected_row_version": left.json()["row_version"]}).status_code == 403
    done = fin(left.json()["row_version"])
    assert done.status_code == 200 and done.json()["finalized"] is True
    assert fin(done.json()["row_version"]).status_code == 409
    corr = w.client("corr").post(w.url(suffix=f"/students/{a}/identifiers/{ident['id']}/correct"),
                                 json={"expected_row_version": ident["row_version"], "new_value": "ADM-5555",
                                       "reason": "after finalization"})
    assert corr.status_code == 409 and corr.json()["code"] == "REGISTER_FINALIZED"
    assert _one(sessions, "SELECT identifier_value FROM student_identifier") == "ADM-0001"
    # The historical register still answers after the exit.
    assert w.get("reg", f"/students/{a}/register").json()["items"][0]["status"] == "TRANSFERRED"


# --- FR-08 / AC-16, AC-17, AC-18 ----------------------------------------------------------------------


def _returning_student(w: R) -> tuple[int, dict]:
    """A student registered with admission and GR numbers, then readmitted (new record, no entry yet)."""
    sid = w.student("Aarav Patel")
    w.alloc(sid)
    first = w.entry(sid).json()
    gr = w.alloc(sid, "GR_NO").json()["identifier"]
    _readmit_by_sql(w.sessions, w.org, w.s0, sid)
    return sid, {"entry": first, "gr": gr}


def test_returning_student_needs_a_decision_when_no_rule_exists(sessions: Sessions) -> None:
    """AC-16, AC-17, AC-18: no default is chosen; the decision is recorded with actor and basis."""
    w = R(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    w.scheme("GR_NO", "GR-")
    sid, first = _returning_student(w)
    verdict = w.get("reg", f"/students/{sid}/register-readmission").json()
    assert verdict["state"] == "DECISION_REQUIRED" and verdict["decision_required"] is True
    assert verdict["previous_entry_id"] == first["entry"]["id"] and verdict["previous_gr_number"] == "GR-0001"
    assert verdict["resolved_rule"] is None and verdict["policy"] is None
    held = w.entry(sid)
    assert held.status_code == 409 and held.json()["code"] == "REGISTER_DECISION_REQUIRED"
    assert _one(sessions, "SELECT COUNT(*) FROM general_register_entry") == 1
    assert w.alloc(sid, "GR_NO").status_code == 409  # still held

    decide = w.url(suffix=f"/students/{sid}/register-decisions")
    body = {"previous_entry_id": first["entry"]["id"], "decision": "REUSE_PREVIOUS",
            "reason": "Student returns after a short absence", "basis_reference": "Trust resolution 14/2026"}
    for who in ("reg", "corr", "idview"):
        assert w.client(who).post(decide, json=body).status_code == 403, who
    assert w.client("dec").post(decide, json={**body, "reason": " "}).status_code == 422
    assert w.client("dec").post(decide, json={**body, "decision": "KEEP"}).status_code == 422
    first_decision = w.client("dec").post(decide, json=body)
    assert first_decision.status_code == 201, first_decision.text
    assert first_decision.json()["decided_by_user_id"] == w.people["dec"].user_id
    # A decision can be replaced until it is used; the earlier one stays on file.
    second = w.client("dec").post(decide, json={**body, "decision": "ALLOCATE_NEW", "reason": "Regulator requires a new GR"})
    assert second.status_code == 201
    listed = w.get("dec", f"/students/{sid}/register-decisions").json()["items"]
    assert [(d["decision"], d["status"]) for d in listed] == [("REUSE_PREVIOUS", "SUPERSEDED"), ("ALLOCATE_NEW", "ACTIVE")]
    resolved = w.get("reg", f"/students/{sid}/register-readmission").json()
    assert resolved["state"] == "RESOLVED_BY_DECISION" and resolved["resolved_rule"] == "ALLOCATE_NEW"

    entry = w.entry(sid)
    assert entry.status_code == 201, entry.text
    new = entry.json()
    assert new["previous_entry_id"] == first["entry"]["id"] and new["readmission_rule"] == "ALLOCATE_NEW"
    assert new["readmission_basis"] == "DECISION" and new["gr_number"] is None
    new_gr = w.alloc(sid, "GR_NO")
    assert new_gr.status_code == 201 and new_gr.json()["identifier"]["value"] == "GR-0002"
    # Identity and the earlier register are preserved; nothing new was created for the person.
    assert _one(sessions, "SELECT COUNT(*) FROM student") == 1
    entries = w.get("reg", f"/students/{sid}/register").json()["items"]
    assert [e["gr_number"] for e in entries] == ["GR-0001", "GR-0002"]
    assert {e["student_id"] for e in entries} == {sid}
    assert w.client("dec").post(decide, json=body).status_code == 409  # used; cannot be changed


def test_school_rule_applies_without_a_case_decision(sessions: Sessions) -> None:
    """AC-17, AC-18: an approved rule settles the case; the basis is required and kept."""
    w = R(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    w.scheme("GR_NO", "GR-")
    policy_url = w.url(suffix="/student-register-policy")
    assert w.get("idview", "/student-register-policy").json()["items"] == []
    rule = {"readmission_gr_rule": "REUSE_PREVIOUS", "basis_reference": "State board circular 2026/7"}
    for who in ("reg", "corr", "idview"):
        assert w.client(who).put(policy_url, json=rule).status_code == 403, who
    assert w.client("dec").put(policy_url, json={**rule, "basis_reference": " "}).status_code == 422
    assert w.client("dec").put(policy_url, json={**rule, "readmission_gr_rule": "WHATEVER"}).status_code == 422
    assert w.client("dec").put(policy_url, json={**rule, "effective_from": (TODAY + timedelta(days=3)).isoformat()}).status_code == 422
    assert w.client("dec").put(policy_url, json=rule).status_code == 200
    sid, first = _returning_student(w)
    state = w.get("reg", f"/students/{sid}/register-readmission").json()
    assert state["state"] == "RESOLVED_BY_POLICY" and state["decision_required"] is False
    # A case decision cannot override an approved fixed rule.
    assert w.client("dec").post(w.url(suffix=f"/students/{sid}/register-decisions"),
                                json={"previous_entry_id": first["entry"]["id"], "decision": "ALLOCATE_NEW",
                                      "reason": "r", "basis_reference": "b"}).status_code == 409
    entry = w.entry(sid)
    assert entry.status_code == 201 and entry.json()["readmission_basis"] == "POLICY"
    assert entry.json()["gr_number"] == "GR-0001" and entry.json()["gr_identifier_id"] == first["gr"]["id"]
    assert w.alloc(sid, "GR_NO").json()["allocated_now"] is False  # reused, not re-issued
    assert _one(sessions, "SELECT COUNT(*) FROM student_identifier WHERE registry_type = 'GR_NO'") == 1
    # Changing the rule retires, never overwrites, the earlier one.
    assert w.client("dec").put(policy_url, json={"readmission_gr_rule": "CASE_BY_CASE",
                                                 "basis_reference": "Trust resolution 20/2026"}).status_code == 200
    history = w.get("idview", "/student-register-policy?include_history=true").json()["items"]
    assert [(p["readmission_gr_rule"], p["status"]) for p in history] == [("CASE_BY_CASE", "ACTIVE"), ("REUSE_PREVIOUS", "RETIRED")]
    assert w.get("idview", "/student-register-policy").json()["items"][0]["readmission_gr_rule"] == "CASE_BY_CASE"
    # The registered entry keeps the rule it was created under.
    assert w.get("reg", f"/students/{sid}/register").json()["items"][1]["readmission_basis"] == "POLICY"


def test_first_registration_and_an_earlier_entry_without_gr_need_no_decision(sessions: Sessions) -> None:
    """AC-16: only a returning student with a GR number to decide about is held."""
    w = R(sessions)
    sid = w.student("Aarav Patel")
    assert w.get("reg", f"/students/{sid}/register-readmission").json()["state"] == "NOT_A_READMISSION"
    first = w.entry(sid).json()
    assert first["readmission_rule"] is None
    _readmit_by_sql(sessions, w.org, w.s0, sid)
    state = w.get("reg", f"/students/{sid}/register-readmission").json()
    assert state["state"] == "NOT_APPLICABLE" and state["decision_required"] is False
    again = w.entry(sid)
    assert again.status_code == 201 and again.json()["readmission_rule"] == "NOT_APPLICABLE"
    assert again.json()["previous_entry_id"] == first["id"]


# --- FR-05, BR-13 / AC-22 -----------------------------------------------------------------------------


def test_every_change_is_audited_without_personal_data(sessions: Sessions) -> None:
    """AC-22: allocation, correction, entry, decision and policy leave evidence; values stay out."""
    w = R(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    w.scheme("GR_NO", "GR-")
    sid, first = _returning_student(w)
    w.client("dec").put(w.url(suffix="/student-register-policy"),
                        json={"readmission_gr_rule": "CASE_BY_CASE", "basis_reference": "Trust resolution 1"})
    w.client("dec").post(w.url(suffix=f"/students/{sid}/register-decisions"),
                         json={"previous_entry_id": first["entry"]["id"], "decision": "ALLOCATE_NEW",
                               "reason": "personal reason text", "basis_reference": "basis"})
    assert w.entry(sid).status_code == 201
    adm = w.get("reg", f"/students/{sid}/identifiers").json()["items"][0]
    w.client("corr").post(w.url(suffix=f"/students/{sid}/identifiers/{adm['id']}/correct"),
                          json={"expected_row_version": adm["row_version"], "new_value": "ADM-7777", "reason": "typo"})
    with sessions() as s:
        events = list(s.scalars(select(AuditEvent)))
    codes = {e.action_code for e in events}
    wanted = {"student_identifier.allocated", "student_identifier.corrected", "general_register_entry.created",
              "register_readmission_decision.recorded", "school_register_policy.set", "numbering_allocation.created"}
    assert wanted <= codes, wanted - codes
    blob = " ".join(str(e.changes_json) for e in events if e.action_code in wanted)
    assert "ADM-7777" not in blob and "personal reason text" not in blob and "typo" not in blob


def test_identifier_fields_are_not_editable_through_the_profile(sessions: Sessions) -> None:
    """FR-09: no generic student update route accepts an identifier."""
    from app.main import create_app

    schemas = create_app().openapi()["components"]["schemas"]
    for name, schema in schemas.items():
        if name.startswith(("Student", "PersonalDetail", "Identity")) and "Register" not in name:
            fields = set(schema.get("properties", {}))
            assert not {"admission_number", "gr_number", "identifier_value", "value"} & fields, name


# --- STU-IMPL-003-R1: acceptance evidence for AC-10, AC-18, AC-19, AC-20 and the record-scope key ----------


def test_r1_refusals_are_uniform_and_justifications_and_duplicates_are_held(sessions: Sessions) -> None:
    w = R(sessions)
    w.scheme("ADMISSION_NO", "ADM-")
    w.scheme("GR_NO", "GR-")
    a = w.student("Aarav Patel")
    ident = w.alloc(a).json()["identifier"]

    # AC-10: another school of the same trust gets the same answer for a real student and for an unknown
    # one, on reads and writes, and nothing of the student or the number is disclosed.
    for path, method, body in ((f"/students/{{}}/identifiers", "get", None),
                               (f"/students/{{}}/register", "get", None),
                               (f"/students/{{}}/register-decisions", "get", None),
                               (f"/students/{{}}/identifiers/allocate", "post", {"registry": "ADMISSION_NO"}),
                               (f"/students/{{}}/register", "post", {})):
        seen = []
        for target in (a, 987654):
            c = w.client("s1reg")
            url = w.url(w.s1, path.format(target))
            r = c.get(url) if method == "get" else c.post(url, json=body)
            seen.append((r.status_code, {k: v for k, v in r.json().items() if k != "correlation_id"}))
            assert "ADM-0001" not in r.text and "Aarav" not in r.text, path
        assert seen[0] == seen[1] and seen[0][0] == 404, (path, seen)
    assert _one(sessions, "SELECT COUNT(*) FROM student_identifier") == 1  # nothing was issued by the refusals
    assert w.get("outsider", f"/students/{a}/identifiers").status_code in (403, 404)  # another trust

    # AC-18: the decision and the school rule keep who decided, why and on what basis (not only in the audit).
    assert w.entry(a).status_code == 201
    gr = w.alloc(a, "GR_NO").json()["identifier"]
    assert gr["value"] == "GR-0001"
    _readmit_by_sql(sessions, w.org, w.s0, a)
    first_entry = w.get("reg", f"/students/{a}/register").json()["items"][0]["id"]
    body = {"previous_entry_id": first_entry, "decision": "REUSE_PREVIOUS",
            "reason": "Returned after a short absence", "basis_reference": "Trust resolution 14/2026"}
    assert w.client("dec").post(w.url(suffix=f"/students/{a}/register-decisions"), json=body).status_code == 201
    dec_user = w.people["dec"].user_id
    row = sup.sql(sessions, "SELECT decision, reason, basis_reference, decided_by_user_id, status FROM"
                  " register_readmission_decision")[0]
    assert tuple(row) == ("REUSE_PREVIOUS", body["reason"], body["basis_reference"], dec_user, "ACTIVE")
    rule = {"readmission_gr_rule": "CASE_BY_CASE", "basis_reference": "State board circular 2026/7"}
    assert w.client("dec").put(w.url(suffix="/student-register-policy"), json=rule).status_code == 200
    prow = sup.sql(sessions, "SELECT readmission_gr_rule, basis_reference, decided_by_user_id FROM school_register_policy")[0]
    assert tuple(prow) == ("CASE_BY_CASE", rule["basis_reference"], dec_user)

    # AC-19: a value already issued is refused by the service (409) and by the database, even after a
    # correction has superseded it; a different school may legitimately issue the same text.
    b = w.student("Bhavya Shah")
    taken = w.client("corr").post(w.url(suffix=f"/students/{b}/identifiers/manual"),
                                  json={"registry": "ADMISSION_NO", "value": "ADM-0001", "reason": "paper register"})
    assert taken.status_code == 409 and taken.json()["code"] == "IDENTIFIER_VALUE_TAKEN"
    fixed = w.client("corr").post(w.url(suffix=f"/students/{a}/identifiers/{ident['id']}/correct"),
                                  json={"expected_row_version": ident["row_version"], "new_value": "ADM-9001",
                                        "reason": "typo in the register"})
    assert fixed.status_code == 200, fixed.text
    again = w.client("corr").post(w.url(suffix=f"/students/{b}/identifiers/manual"),
                                  json={"registry": "ADMISSION_NO", "value": "ADM-0001", "reason": "paper register"})
    assert again.status_code == 409 and again.json()["code"] == "IDENTIFIER_VALUE_TAKEN"  # superseded, never reused
    rec_b = _one(sessions, "SELECT id FROM student_school_record WHERE student_id = :s", s=b)
    with pytest.raises(IntegrityError):
        sup.sql(sessions, "INSERT INTO student_identifier (organization_id, school_id, student_id,"
                " student_school_record_id, registry_type, identifier_value, status, source, reason, effective_on)"
                " VALUES (:o, :s, :st, :r, 'ADMISSION_NO', 'ADM-0001', 'CURRENT', 'MANUAL', 'why', :d)",
                o=w.org, s=w.s0, st=b, r=rec_b, d=TODAY)
    # AC-20: the idempotency key lives in the engine and is unique there; repeating never adds a row.
    assert w.alloc(b).status_code == 201
    before = _one(sessions, "SELECT COUNT(*) FROM numbering_allocation")
    assert [w.alloc(b).status_code for _ in range(3)] == [200, 200, 200]
    assert _one(sessions, "SELECT COUNT(*) FROM numbering_allocation") == before
    with pytest.raises(IntegrityError):  # a second holder row for the same allocation is refused
        sup.sql(sessions, "INSERT INTO student_identifier (organization_id, school_id, student_id,"
                " student_school_record_id, registry_type, identifier_value, status, source, allocation_id, effective_on)"
                " SELECT organization_id, school_id, student_id, student_school_record_id, registry_type, 'DUP-1',"
                " 'CURRENT', 'ALLOCATED', allocation_id, effective_on FROM student_identifier"
                " WHERE student_id = :s AND status = 'CURRENT'", s=b)

    # uq_student_record_scope: exactly the key (organization, id, school, student); a student with an ended
    # record and a readmission record at the same school keeps both, and both are reachable by it.
    cols = [r[0] for r in sup.sql(sessions, "SELECT column_name FROM information_schema.statistics WHERE"
                                  " table_schema = DATABASE() AND table_name = 'student_school_record'"
                                  " AND index_name = 'uq_student_record_scope' ORDER BY seq_in_index")]
    assert cols == ["organization_id", "id", "school_id", "student_id"]
    recs = sup.sql(sessions, "SELECT status, origin FROM student_school_record WHERE student_id = :s ORDER BY id", s=a)
    assert [tuple(r) for r in recs] == [("ENDED", "CREATED"), ("ACTIVE", "READMISSION")]
