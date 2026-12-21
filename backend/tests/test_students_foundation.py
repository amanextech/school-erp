"""STU-IMPL-001: student identity, personal records, documents, corrections and duplicate
review. Synthetic data only; HTTP-level so that authorization, CSRF and error mapping are
exercised as a client would see them."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.audit.models import AuditEvent
from app.documents.storage import LocalTempStorageBackend, configure_storage_backend
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
FULL = (
    "student.view", "student.manage", "student_identity.correct", "student_duplicate.review",
    "student_sensitive.view", "student_sensitive.manage",
    "student_document.view", "student_document.manage", "student_document.download",
    "student_document.verify",
    "student_relationship.view", "student_relationship.manage", "student_relationship.verify",
)
DENIED = {1044, 1045, 1142, 1143, 1227}


@pytest.fixture
def storage(tmp_path: Path):
    configure_storage_backend(LocalTempStorageBackend(tmp_path))
    try:
        yield tmp_path
    finally:
        configure_storage_backend(None)


class World:
    """One organization with two schools, people with different authority, and another tenant."""

    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions
        self.t = sup.make_tenant(sessions, "StuOrg")
        self.other = sup.make_tenant(sessions, "StuOther")
        self.org = self.t.organization.id
        self.s0, self.s1 = self.t.schools[0].id, self.t.schools[1].id
        sup.grant_module_entitlement(sessions, self.org)
        sup.grant_module_entitlement(sessions, self.other.organization.id)
        self.people = {
            "mgr": sup.make_principal(sessions, self.t, "mgr", 0, permissions=FULL),
            "viewer": sup.make_principal(sessions, self.t, "viewer", 0, permissions=("student.view",)),
            "adder": sup.make_principal(
                sessions, self.t, "adder", 0, permissions=("student.manage", "student_duplicate.review")
            ),
            "plain_adder": sup.make_principal(sessions, self.t, "plainadder", 0, permissions=("student.manage",)),
            "nodoc": sup.make_principal(
                sessions, self.t, "nodoc", 0, permissions=("student.view", "student_document.view")
            ),
            "s1mgr": sup.make_principal(sessions, self.t, "s1mgr", 1, permissions=FULL),
            "nobody": sup.make_principal(sessions, self.t, "nobody", 0, permissions=("school.view",)),
        }
        self._clients: dict[str, object] = {}

    def client(self, who: str):
        if who not in self._clients:
            c = _client_for(self.sessions)
            if who == "admin":
                person = self.t.admin
            elif who == "outsider":
                person = self.other.admin
            else:
                person = self.people[who]
            c.cookies.set("school_erp_session", _bind_and_issue(self.sessions, person.user_id, f"c-{who}"))
            self._clients[who] = c
        return self._clients[who]

    def url(self, school: int | None = None, suffix: str = "") -> str:
        return f"/api/v1/organizations/{self.org}/schools/{self.s0 if school is None else school}{suffix}"

    def create(self, who: str = "mgr", name: str = "Aarav Patel", dob: str | None = "2015-05-05",
               school=None, **extra):
        body = {"full_name": name, "date_of_birth": dob, **extra}
        return self.client(who).post(self.url(school, "/students"), json=body)


def _sql(world: World, statement: str, **values):
    return sup.sql(world.sessions, statement, **values)


def _events(world: World, action: str) -> list[AuditEvent]:
    with world.sessions() as s:
        return list(s.scalars(select(AuditEvent).where(AuditEvent.action_code == action)))


# --- STU-001 -------------------------------------------------------------------------


def test_creation_ownership_visibility_and_no_account(sessions: Sessions) -> None:
    w = World(sessions)
    accounts_before = _sql(w, "SELECT COUNT(*) FROM user_account")[0][0]
    r = w.create()
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["organization_id"] == w.org and body["origin_school_id"] == w.s0
    assert body["record_status"] == "ACTIVE" and body["status"] == "ACTIVE"
    assert body["identity"]["version_number"] == 1 and body["identity"]["change_kind"] == "INITIAL"
    assert _sql(w, "SELECT COUNT(*) FROM user_account")[0][0] == accounts_before  # never a login
    rec = _sql(w, "SELECT school_id, status, origin FROM student_school_record WHERE student_id = :i", i=body["id"])
    assert [tuple(x) for x in rec] == [(w.s0, "ACTIVE", "CREATED")]

    sid = body["id"]
    assert w.client("viewer").get(w.url(suffix=f"/students/{sid}")).status_code == 200
    listed = w.client("viewer").get(w.url(suffix="/students")).json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == sid
    assert w.client("viewer").get(w.url(suffix="/students?q=Aarav")).json()["total"] == 1
    assert w.client("viewer").get(w.url(suffix="/students?q=Zzz")).json()["total"] == 0
    created = _events(w, "student.created")
    assert len(created) == 1 and created[0].school_id == w.s0 and created[0].subject_id == sid
    assert "Aarav" not in str(created[0].changes_json)


def test_school_and_tenant_isolation_and_bad_identifiers(sessions: Sessions) -> None:
    w = World(sessions)
    sid = w.create().json()["id"]
    other_school = w.client("s1mgr")
    assert other_school.get(w.url(w.s1, f"/students/{sid}")).status_code == 404
    assert other_school.get(w.url(w.s1, "/students")).json()["total"] == 0
    assert other_school.patch(
        w.url(w.s1, f"/students/{sid}/personal-details"), json={"gender": "FEMALE"}
    ).status_code == 404
    assert w.client("mgr").get(w.url(suffix="/students/999999")).status_code == 404
    assert w.client("mgr").get(w.url(suffix="/students/abc")).status_code == 422
    out = w.client("outsider")
    assert out.get(w.url(suffix=f"/students/{sid}")).status_code in (403, 404)
    assert out.post(w.url(suffix="/students"), json={"full_name": "X"}).status_code in (403, 404)
    own_org, own_school = w.other.organization.id, w.other.schools[0].id
    assert out.get(
        f"/api/v1/organizations/{own_org}/schools/{own_school}/students/{sid}"
    ).status_code == 404


def test_permissions_are_required_and_not_implied(sessions: Sessions) -> None:
    w = World(sessions)
    sid = w.create().json()["id"]
    assert w.client("viewer").post(w.url(suffix="/students"), json={"full_name": "Nope"}).status_code == 403
    assert w.client("nobody").get(w.url(suffix="/students")).status_code == 403
    assert w.client("viewer").patch(
        w.url(suffix=f"/students/{sid}/personal-details"), json={"gender": "MALE"}
    ).status_code == 403
    assert w.client("viewer").post(
        w.url(suffix=f"/students/{sid}/identity-corrections"),
        json={"expected_version_number": 1, "reason": "x", "full_name": "Y"},
    ).status_code == 403
    assert w.client("viewer").get(w.url(suffix=f"/students/{sid}/sensitive-details")).status_code == 403
    assert w.client("viewer").get(w.url(suffix=f"/students/{sid}/documents")).status_code == 403
    assert w.client("viewer").get(w.url(suffix="/student-duplicate-cases")).status_code == 403
    assert _client_for(sessions).get(w.url(suffix="/students")).status_code == 401


def test_create_validation(sessions: Sessions) -> None:
    w = World(sessions)
    assert w.create(name="   ").status_code == 422
    assert w.create(dob="2999-01-01").status_code == 422
    assert w.create(dob="1850-01-01").status_code == 422
    assert w.create(extra_field=1).status_code == 422
    assert w.create(dob=None, name="Rhea Shah").status_code == 201  # DOB is optional
    assert w.create(name="આરવ પટેલ", dob="2014-02-02").json()["identity"]["full_name"] == "આરવ પટેલ"


def test_database_refuses_cross_tenant_links_and_identity_rewrites(
    sessions: Sessions, app_engine: Engine
) -> None:
    w = World(sessions)
    sid = w.create().json()["id"]
    other_org, other_school = w.other.organization.id, w.other.schools[0].id
    with pytest.raises(IntegrityError):
        _sql(
            w,
            "INSERT INTO student_school_record (organization_id, student_id, school_id, status, origin, started_on)"
            " VALUES (:o, :s, :sc, 'ACTIVE', 'CREATED', '2026-01-01')",
            o=other_org, s=sid, sc=other_school,
        )
    with pytest.raises(IntegrityError):
        _sql(
            w,
            "INSERT INTO student (organization_id, origin_school_id, status) VALUES (:o, :sc, 'ACTIVE')",
            o=w.org, sc=other_school,
        )
    with pytest.raises(IntegrityError):  # one live relationship per student and school
        _sql(
            w,
            "INSERT INTO student_school_record (organization_id, student_id, school_id, status, origin, started_on)"
            " VALUES (:o, :s, :sc, 'ACTIVE', 'CREATED', '2026-01-01')",
            o=w.org, s=sid, sc=w.s0,
        )
    with pytest.raises(IntegrityError):  # exactly one current identity version
        _sql(
            w,
            "INSERT INTO student_identity_version (organization_id, student_id, version_number, full_name,"
            " change_kind) VALUES (:o, :s, 1, 'Dup', 'INITIAL')",
            o=w.org, s=sid,
        )
    with pytest.raises((IntegrityError, OperationalError)):  # a correction without a reason (CHECK)
        _sql(
            w,
            "INSERT INTO student_identity_version (organization_id, student_id, version_number, full_name,"
            " change_kind, superseded_at) VALUES (:o, :s, 2, 'Dup', 'CORRECTION', UTC_TIMESTAMP(6))",
            o=w.org, s=sid,
        )
    for statement in (
        "UPDATE student_identity_version SET full_name = 'X' WHERE id = 0",
        "UPDATE student SET organization_id = organization_id WHERE id = 0",
        "DELETE FROM student WHERE id = 0",
        "DELETE FROM student_identity_version WHERE id = 0",
        "UPDATE student_document_version SET sha256_hex = 'x' WHERE id = 0",
    ):
        with pytest.raises(OperationalError) as error:
            with app_engine.begin() as connection:
                connection.execute(text(statement))
        assert error.value.orig.args[0] in DENIED, statement


def test_readmission_reuses_identity_and_history_stays_visible(sessions: Sessions) -> None:
    from app.db.transaction import service_transaction
    from app.errors import Conflict
    from app.students import service as svc

    w = World(sessions)
    sid = w.create().json()["id"]
    ctx = sup.school_context(w.org, w.people["mgr"].user_id, w.s0)

    def run(fn, *args):
        with sessions() as s, service_transaction(s):
            return fn(s, ctx, w.org, w.s0, sid, *args)

    run(svc.end_school_record)
    rows = _sql(w, "SELECT status, origin FROM student_school_record WHERE student_id = :i", i=sid)
    assert [tuple(r) for r in rows] == [("ENDED", "CREATED")]
    assert w.client("mgr").get(w.url(suffix=f"/students/{sid}")).json()["record_status"] == "ENDED"
    assert w.client("mgr").patch(
        w.url(suffix=f"/students/{sid}/personal-details"), json={"gender": "MALE"}
    ).status_code == 404
    run(svc.readmit_student)
    rows = _sql(w, "SELECT status, origin FROM student_school_record WHERE student_id = :i ORDER BY id", i=sid)
    assert [tuple(r) for r in rows] == [("ENDED", "CREATED"), ("ACTIVE", "READMISSION")]
    assert _sql(w, "SELECT COUNT(*) FROM student")[0][0] == 1
    with pytest.raises(Conflict):
        run(svc.readmit_student)


# --- STU-002: personal and sensitive details ----------------------------------------------


def test_personal_details_versioning_validation_and_audit(sessions: Sessions) -> None:
    w = World(sessions)
    sid = w.create().json()["id"]
    url = w.url(suffix=f"/students/{sid}/personal-details")
    mgr = w.client("mgr")
    r = mgr.patch(url, json={"gender": "FEMALE", "contact_phone": "+91 98765 43210"})
    assert r.status_code == 200, r.text
    assert r.json()["gender"] == "FEMALE" and r.json()["row_version"] == 1
    assert mgr.patch(url, json={"gender": "MALE"}).status_code == 409
    assert mgr.patch(url, json={"expected_row_version": 7, "gender": "MALE"}).status_code == 409
    ok = mgr.patch(url, json={"expected_row_version": 1, "contact_email": "a@example.org",
                              "address": {"city": "Surat"}})
    assert ok.status_code == 200 and ok.json()["row_version"] == 2
    assert ok.json()["gender"] == "FEMALE"
    assert mgr.patch(url, json={"expected_row_version": 2, "gender": "robot"}).status_code == 422
    assert mgr.patch(url, json={"expected_row_version": 2, "contact_phone": "call me"}).status_code == 422
    assert mgr.patch(url, json={"expected_row_version": 2, "contact_email": "nope"}).status_code == 422
    detail = mgr.get(w.url(suffix=f"/students/{sid}")).json()
    assert detail["personal"]["contact_email"] == "a@example.org"
    for ev in _events(w, "student_personal_detail.created") + _events(w, "student_personal_detail.updated"):
        blob = str(ev.changes_json)
        assert "98765" not in blob and "example.org" not in blob and "Surat" not in blob


def test_sensitive_details_are_gated_audited_and_minimal(sessions: Sessions) -> None:
    w = World(sessions)
    sid = w.create().json()["id"]
    url = w.url(suffix=f"/students/{sid}/sensitive-details")
    assert "blood" not in str(w.client("viewer").get(w.url(suffix=f"/students/{sid}")).json())
    assert w.client("viewer").get(url).status_code == 403
    assert w.client("viewer").patch(url, json={"blood_group": "O+"}).status_code == 403
    mgr = w.client("mgr")
    assert mgr.get(url).json() is None
    assert mgr.patch(url, json={"blood_group": "ab+"}).status_code == 422
    r = mgr.patch(url, json={"blood_group": "AB+", "special_needs_note": "Needs front-row seating"})
    assert r.status_code == 200 and r.json()["blood_group"] == "AB+"
    assert mgr.patch(url, json={"expected_row_version": 1, "religion": "x"}).status_code == 422  # not collected
    assert mgr.get(url).json()["special_needs_note"] == "Needs front-row seating"
    viewed = _events(w, "student_sensitive_detail.viewed")
    assert len(viewed) == 2 and all("seating" not in str(v.changes_json) for v in viewed)
    assert w.client("s1mgr").get(w.url(w.s1, f"/students/{sid}/sensitive-details")).status_code == 404


# --- STU-024: identity correction ---------------------------------------------------------


def test_identity_correction_preserves_history_and_validates(sessions: Sessions) -> None:
    w = World(sessions)
    sid = w.create(name="Aarav Patell", dob="2015-05-05").json()["id"]
    url = w.url(suffix=f"/students/{sid}/identity-corrections")
    mgr = w.client("mgr")
    assert mgr.post(url, json={"expected_version_number": 1, "reason": "", "full_name": "x"}).status_code == 422
    assert mgr.post(url, json={"expected_version_number": 1, "reason": "typo"}).status_code == 422
    assert mgr.post(url, json={"expected_version_number": 1, "reason": "typo",
                               "date_of_birth": "2999-01-01"}).status_code == 422
    r = mgr.post(url, json={"expected_version_number": 1, "reason": "Spelling per birth certificate",
                            "full_name": "Aarav Patel"})
    assert r.status_code == 201, r.text
    assert r.json()["version_number"] == 2 and r.json()["change_kind"] == "CORRECTION"
    stale = mgr.post(url, json={"expected_version_number": 1, "reason": "again", "full_name": "Someone Else"})
    assert stale.status_code == 409
    history = mgr.get(w.url(suffix=f"/students/{sid}/identity-versions")).json()["items"]
    assert [(v["version_number"], v["full_name"]) for v in history] == [(1, "Aarav Patell"), (2, "Aarav Patel")]
    assert history[0]["superseded_at"] is not None and history[1]["superseded_at"] is None
    assert history[1]["correction_reason"] == "Spelling per birth certificate"
    assert mgr.get(w.url(suffix=f"/students/{sid}")).json()["id"] == sid
    assert _sql(w, "SELECT COUNT(*) FROM student")[0][0] == 1
    events = _events(w, "student.identity_corrected")
    assert len(events) == 1 and "Patel" not in str(events[0].changes_json)
    cleared = mgr.post(url, json={"expected_version_number": 2, "reason": "DOB unknown", "date_of_birth": None})
    assert cleared.status_code == 201 and cleared.json()["date_of_birth"] is None


def test_inactive_student_cannot_be_corrected_or_changed(sessions: Sessions) -> None:
    w = World(sessions)
    sid = w.create().json()["id"]
    _sql(w, "UPDATE student SET status = 'INACTIVE' WHERE id = :i", i=sid)
    mgr = w.client("mgr")
    assert mgr.post(
        w.url(suffix=f"/students/{sid}/identity-corrections"),
        json={"expected_version_number": 1, "reason": "r", "full_name": "New"},
    ).status_code == 409


def test_concurrent_corrections_have_one_winner(sessions: Sessions) -> None:
    w = World(sessions)
    sid = w.create().json()["id"]
    url = w.url(suffix=f"/students/{sid}/identity-corrections")
    clients = [_client_for(sessions), _client_for(sessions)]
    for index, client in enumerate(clients):
        client.cookies.set("school_erp_session",
                           _bind_and_issue(sessions, w.people["mgr"].user_id, f"race{index}"))
    barrier = threading.Barrier(2)
    codes: list[int] = []

    def attempt(client, name: str) -> None:
        barrier.wait(10)
        codes.append(
            client.post(url, json={"expected_version_number": 1, "reason": "race", "full_name": name}).status_code
        )

    threads = [threading.Thread(target=attempt, args=(c, n)) for c, n in zip(clients, ("Racer One", "Racer Two"))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(codes) == [201, 409], codes
    live = "SELECT COUNT(*) FROM student_identity_version WHERE student_id = :i AND superseded_at IS NULL"
    assert _sql(w, live, i=sid)[0][0] == 1
    assert _sql(w, "SELECT MAX(version_number) FROM student_identity_version WHERE student_id = :i", i=sid)[0][0] == 2


# --- STU-024: duplicates ------------------------------------------------------------------


def test_duplicate_screening_acknowledgement_and_masking(sessions: Sessions) -> None:
    w = World(sessions)
    w.create(name="Aarav Patel", dob="2015-05-05")
    again = w.create(name="Aarav Patel", dob="2015-05-05")
    assert again.status_code == 409
    assert w.create(name="Patel Aarav", dob="2015-05-05").status_code == 409
    assert _sql(w, "SELECT COUNT(*) FROM student")[0][0] == 1
    assert w.create(name="Aarav Patel", dob="2012-01-01").status_code == 201
    assert w.create("plain_adder", name="Aarav Patel", dob="2015-05-05",
                    duplicate_acknowledgement_reason="twins").status_code == 403
    ok = w.create("adder", name="Aarav Patel", dob="2015-05-05", duplicate_acknowledgement_reason="Twin brother")
    assert ok.status_code == 201, ok.text
    cases = _sql(w, "SELECT status, decision_reason FROM student_duplicate_case")
    assert [tuple(c) for c in cases] == [("NOT_DUPLICATE", "Twin brother")]
    assert _sql(w, "SELECT COUNT(*) FROM student")[0][0] == 3  # nothing merged

    check = {"full_name": "Aarav Patel", "date_of_birth": "2015-05-05"}
    masked = w.client("adder").post(w.url(suffix="/student-duplicate-checks"), json=check).json()["candidates"]
    assert masked and all(c["masked"] for c in masked)
    assert all("Aarav" not in c["name"] and c["date_of_birth"] is None for c in masked)
    clear = w.client("mgr").post(w.url(suffix="/student-duplicate-checks"), json=check).json()["candidates"]
    assert clear and not clear[0]["masked"] and clear[0]["name"] == "Aarav Patel"
    assert w.client("viewer").post(w.url(suffix="/student-duplicate-checks"), json=check).status_code == 403
    other = w.client("s1mgr").post(w.url(w.s1, "/student-duplicate-checks"), json=check).json()["candidates"]
    assert other == []  # no cross-school matching
    assert w.create("s1mgr", name="Aarav Patel", dob="2015-05-05", school=w.s1).status_code == 201


def test_duplicate_review_is_recorded_not_applied(sessions: Sessions) -> None:
    w = World(sessions)
    a = w.create(name="Meera Shah", dob="2013-03-03").json()["id"]
    b = w.create(name="Different Person", dob="2013-03-03").json()["id"]
    mgr = w.client("mgr")
    assert mgr.post(
        w.url(suffix=f"/students/{b}/identity-corrections"),
        json={"expected_version_number": 1, "reason": "Registered under wrong name", "full_name": "Meera Shaah"},
    ).status_code == 201
    scan = mgr.post(w.url(suffix=f"/students/{b}/duplicate-scan"))
    assert scan.status_code == 201 and len(scan.json()["items"]) == 1
    case = scan.json()["items"][0]
    assert case["status"] == "OPEN" and sorted(s["student_id"] for s in case["students"]) == sorted([a, b])
    assert mgr.post(w.url(suffix=f"/students/{b}/duplicate-scan")).json()["items"] == []

    decide = w.url(suffix=f"/student-duplicate-cases/{case['id']}/decision")
    base = {"expected_row_version": 1, "reason": "r"}
    assert mgr.post(decide, json={**base, "outcome": "MERGE"}).status_code == 422
    assert w.client("viewer").post(decide, json={**base, "outcome": "NOT_DUPLICATE"}).status_code == 403
    assert w.client("s1mgr").post(
        w.url(w.s1, f"/student-duplicate-cases/{case['id']}/decision"), json={**base, "outcome": "NOT_DUPLICATE"}
    ).status_code == 404
    assert mgr.post(decide, json={"expected_row_version": 9, "outcome": "CONFIRMED_DUPLICATE",
                                  "reason": "same"}).status_code == 409
    done = mgr.post(decide, json={"expected_row_version": 1, "outcome": "CONFIRMED_DUPLICATE",
                                  "reason": "Same child, two admissions"})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "CONFIRMED_DUPLICATE"
    assert mgr.post(decide, json={"expected_row_version": 2, "outcome": "NOT_DUPLICATE",
                                  "reason": "oops"}).status_code == 409
    assert [tuple(r) for r in _sql(w, "SELECT status FROM student ORDER BY id")] == [("ACTIVE",), ("ACTIVE",)]
    assert _sql(w, "SELECT COUNT(*) FROM student_identity_version WHERE superseded_at IS NULL")[0][0] == 2
    assert _sql(w, "SELECT COUNT(*) FROM student_school_record")[0][0] == 2
    assert mgr.post(w.url(suffix=f"/students/{b}/duplicate-scan")).json()["items"] == []
    assert len(_events(w, "student_duplicate_case.decided")) == 1
    assert mgr.get(w.url(suffix="/student-duplicate-cases?status=CONFIRMED_DUPLICATE")).json()["total"] == 1
    assert w.client("s1mgr").get(w.url(w.s1, "/student-duplicate-cases")).json()["total"] == 0


# --- STU-002: documents -----------------------------------------------------------------


def _upload(client, url: str, *, category="BIRTH_CERTIFICATE", title="Birth certificate", data=PDF,
            media="application/pdf"):
    return client.post(url, data={"category": category, "title": title},
                       files={"file": ("birth.pdf", data, media)})


def test_student_documents_ownership_download_and_enumeration(sessions: Sessions, storage: Path) -> None:
    w = World(sessions)
    a = w.create(name="Aarav Patel").json()["id"]
    b = w.create(name="Meera Shah", dob="2013-03-03").json()["id"]
    mgr = w.client("mgr")
    up = _upload(mgr, w.url(suffix=f"/students/{a}/documents"))
    assert up.status_code == 201, up.text
    doc = up.json()["document"]
    assert doc["student_id"] == a and doc["current_version_number"] == 1
    assert "storage_key" not in up.text and "sha256" not in up.text
    assert _upload(mgr, w.url(suffix=f"/students/{a}/documents"), category="PASSPORT").status_code == 422
    assert _upload(mgr, w.url(suffix=f"/students/{a}/documents"), data=b"not a pdf").status_code == 422
    assert _upload(mgr, w.url(suffix=f"/students/{a}/documents"),
                   media="application/x-msdownload").status_code == 422

    durl = w.url(suffix=f"/students/{a}/documents/{doc['id']}")
    dl = mgr.get(durl + "/download")
    assert dl.status_code == 200 and dl.content == PDF
    assert dl.headers["cache-control"] == "no-store" and dl.headers["x-content-type-options"] == "nosniff"
    assert len(_events(w, "student_document.downloaded")) == 1
    nodoc = w.client("nodoc")
    assert nodoc.get(durl).status_code == 200
    assert nodoc.get(durl + "/download").status_code == 403
    assert nodoc.post(durl + "/versions", data={"expected_row_version": 1, "change_reason": "x"},
                      files={"file": ("a.pdf", PDF, "application/pdf")}).status_code == 403
    assert mgr.get(w.url(suffix=f"/students/{b}/documents/{doc['id']}")).status_code == 404
    assert mgr.get(w.url(suffix=f"/students/{b}/documents/{doc['id']}/download")).status_code == 404
    assert mgr.get(w.url(suffix=f"/students/{b}/documents")).json()["items"] == []
    assert w.client("s1mgr").get(w.url(w.s1, f"/students/{a}/documents/{doc['id']}")).status_code == 404
    assert w.client("outsider").get(durl).status_code in (403, 404)
    assert mgr.get(w.url(suffix=f"/students/{a}/documents/999999")).status_code == 404
    assert str(storage) not in up.text


def test_document_versions_verification_and_retirement(sessions: Sessions, storage: Path) -> None:
    w = World(sessions)
    a = w.create().json()["id"]
    mgr = w.client("mgr")
    doc = _upload(mgr, w.url(suffix=f"/students/{a}/documents")).json()["document"]
    durl = w.url(suffix=f"/students/{a}/documents/{doc['id']}")
    v = mgr.post(durl + "/verify", json={"expected_row_version": doc["row_version"],
                                         "verification_status": "INTERNALLY_REVIEWED"})
    assert v.status_code == 200 and v.json()["verification_status"] == "INTERNALLY_REVIEWED"
    assert w.client("nodoc").post(durl + "/verify", json={"expected_row_version": 2,
                                  "verification_status": "EXTERNALLY_VERIFIED"}).status_code == 403
    v2 = PDF + b"%second\n"
    nv = mgr.post(durl + "/versions", data={"expected_row_version": v.json()["row_version"],
                                            "change_reason": "Clearer scan"},
                  files={"file": ("birth2.pdf", v2, "application/pdf")})
    assert nv.status_code == 201, nv.text
    assert nv.json()["document"]["current_version_number"] == 2
    assert nv.json()["document"]["verification_status"] == "INSTITUTION_PROVIDED"
    assert [x["version_number"] for x in nv.json()["versions"]] == [1, 2]
    assert mgr.get(durl + "/download").content == v2
    old = nv.json()["versions"][0]["id"]
    assert mgr.get(durl + f"/download?version_id={old}").content == PDF
    rv = nv.json()["document"]["row_version"]
    retired = mgr.post(durl + "/retire", json={"expected_row_version": rv})
    assert retired.status_code == 200 and retired.json()["status"] == "RETIRED"
    assert mgr.post(durl + "/retire", json={"expected_row_version": retired.json()["row_version"]}).status_code == 409
    assert _sql(w, "SELECT COUNT(*) FROM student_document_version")[0][0] == 2


def test_documents_need_a_live_school_record(sessions: Sessions, storage: Path) -> None:
    w = World(sessions)
    a = w.create().json()["id"]
    _sql(w, "UPDATE student_school_record SET status = 'ENDED', ended_on = started_on WHERE student_id = :i",
         i=a)
    assert _upload(w.client("mgr"), w.url(suffix=f"/students/{a}/documents")).status_code == 404
