"""STU-IMPL-007: existing-student imports, consolidated history, masked cross-school matching, guardian privacy,
consent, privacy requests and retention (STU-008, STU-014, STU-016, STU-020, STU-026). Synthetic data only;
HTTP-level plus direct SQL for the database guarantees. Acceptance criteria AC-01 .. AC-40 are named in the
docstrings (AC-35 .. AC-40 are evidenced by the migration, privilege and regression runs reported with the
assignment)."""

from __future__ import annotations

import io
import json
import threading
import zipfile
from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from app.audit.models import AuditEvent
from app.authz.permissions import CATALOGUE, SUPPORT_GRANTABLE
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_students_foundation import FULL, PDF, World, _upload, storage  # noqa: F401  (fixture re-export)

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

IMPORT_VIEW = ("student_import.view",)
IMPORT_UP = IMPORT_VIEW + ("student_import.upload",)
IMPORT_EXE = IMPORT_VIEW + ("student_import.execute",)
CONTACT = ("student_relationship.view", "student_relationship.manage", "student_relationship.contact_view")
NEW_PERMISSIONS = (
    "student_import.view", "student_import.upload", "student_import.execute", "student_history.view",
    "student_match.search", "student_match.review", "student_relationship.contact_view", "student_consent.view",
    "student_consent.record", "student_consent.configure", "student_privacy.view", "student_privacy.submit",
    "student_privacy.review", "student_retention.view", "student_retention.manage",
)
HEADER = "full_name,date_of_birth,admission_number,gr_number,joined_on"


def _sql(w, statement: str, **values):
    return sup.sql(w.sessions, statement, **values)


def _n(w, table: str) -> int:
    return _sql(w, f"SELECT COUNT(*) FROM {table}")[0][0]


class G(World):
    """The Student world plus people holding exactly one of the new permissions."""

    def __init__(self, sessions: Sessions) -> None:
        super().__init__(sessions)
        p = sup.make_principal
        t = self.t
        self.people.update(
            imp=p(sessions, t, "imp", 0, permissions=IMPORT_UP),
            exe=p(sessions, t, "exe", 0, permissions=IMPORT_EXE),
            impfull=p(sessions, t, "impfull", 0, permissions=IMPORT_UP + ("student_import.execute", "student_duplicate.review")),
            hist=p(sessions, t, "hist", 0, permissions=("student_history.view", "student.view")),
            histnoid=p(sessions, t, "histnoid", 0, permissions=("student_history.view",)),
            s1hist=p(sessions, t, "s1hist", 1, permissions=("student_history.view", "student.view")),
            msearch=p(sessions, t, "msearch", 0, permissions=("student_match.search",)),
            mrev=p(sessions, t, "mrev", 0, permissions=("student_match.review",)),
            cview=p(sessions, t, "cview", 0, permissions=CONTACT + ("student.view",)),
            cmask=p(sessions, t, "cmask", 0, permissions=CONTACT[:2] + ("student.view",)),
            consent=p(sessions, t, "consent", 0, permissions=("student_consent.view", "student_consent.record",
                                                               "student_consent.configure", "student.view")),
            consent_view=p(sessions, t, "consentview", 0, permissions=("student_consent.view",)),
            priv=p(sessions, t, "priv", 0, permissions=("student_privacy.view", "student_privacy.submit",
                                                         "student_privacy.review")),
            privsub=p(sessions, t, "privsub", 0, permissions=("student_privacy.submit",)),
            ret=p(sessions, t, "ret", 0, permissions=("student_retention.view", "student_retention.manage")),
            retview=p(sessions, t, "retview", 0, permissions=("student_retention.view",)),
        )
        # Contact details are masked unless the separate permission is held, so the usual manager needs it too.
        self.people["mgr"] = p(sessions, t, "mgr2", 0, permissions=FULL + ("student_relationship.contact_view",))
        self._clients.pop("mgr", None)

    def upload(self, who: str, content: bytes, name: str = "students.csv", mapping: dict | None = None,
               key: str | None = None, school: int | None = None):
        data: dict = {}
        if mapping is not None:
            data["mapping"] = json.dumps(mapping)
        if key is not None:
            data["idempotency_key"] = key
        return self.client(who).post(self.url(school, "/student-imports"), data=data,
                                     files={"file": (name, content, "application/octet-stream")})

    def job(self, job_id: int, who: str = "admin"):
        return self.client(who).get(self.url(suffix=f"/student-imports/{job_id}")).json()

    def rows(self, job_id: int, who: str = "admin", **query):
        qs = "&".join(f"{k}={v}" for k, v in query.items())
        return self.client(who).get(self.url(suffix=f"/student-imports/{job_id}/rows?limit=500&{qs}")).json()["items"]

    def execute(self, job_id: int, who: str = "admin"):
        return self.client(who).post(self.url(suffix=f"/student-imports/{job_id}/execute"))

    def post(self, who: str, path: str, school: int | None = None, **body):
        return self.client(who).post(self.url(school, path), json=body)

    def get(self, who: str, path: str, school: int | None = None):
        return self.client(who).get(self.url(school, path))


def _csv(*lines: str, header: str = HEADER) -> bytes:
    return ("\n".join((header, *lines)) + "\n").encode()


def _xlsx(rows: list[list]) -> bytes:
    def cell(col: int, row: int, value) -> str:
        ref = f"{chr(65 + col)}{row}"
        if isinstance(value, (int, float)):
            return f'<c r="{ref}"><v>{value}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'

    sheet = "".join(
        f'<row r="{r}">' + "".join(cell(c, r, v) for c, v in enumerate(vals)) + "</row>"
        for r, vals in enumerate(rows, start=1)
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'/>")
        z.writestr("xl/workbook.xml", "<workbook xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'/>")
        z.writestr(
            "xl/worksheets/sheet1.xml",
            "<worksheet xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'><sheetData>"
            + sheet + "</sheetData></worksheet>",
        )
    return buffer.getvalue()


def _no_personal_data(w, *needles: str) -> None:
    with w.sessions() as s:
        events = list(s.scalars(select(AuditEvent).where(AuditEvent.action_code.like("student%"))))
    assert events
    blob = " ".join(str(e.changes_json) for e in events)
    for needle in needles:
        assert needle not in blob, needle


# --- STU-008: imports -------------------------------------------------------------------------------------------------


def test_csv_import_previews_without_changes_then_executes_once(sessions: Sessions) -> None:
    """AC-01, AC-04, AC-05, AC-06, AC-07, AC-08, AC-09, AC-32."""
    w = G(sessions)
    existing = w.create("mgr", "Farhan Qureshi", "2012-12-12").json()["id"]
    record = _sql(w, "SELECT id FROM student_school_record WHERE student_id = :s", s=existing)[0][0]
    _sql(w, "INSERT INTO student_identifier (organization_id, school_id, student_id, student_school_record_id,"
            " registry_type, identifier_value, status, source, effective_on, reason, issued_by_user_id, row_version)"
            " VALUES (:o, :sc, :st, :r, 'ADMISSION_NO', 'TAKEN-1', 'CURRENT', 'MANUAL', '2024-04-01', 'Synthetic', :u, 1)",
         o=w.org, sc=w.s0, st=existing, r=record, u=w.t.admin.user_id)
    content = _csv(
        "Ananya Rao,2014-06-30,ADM-101,,2020-04-01",
        "Bharat Singh,30/06/2013,ADM-102,GR-9,",
        ",2012-01-01,,,",
        "Charu Mehta,not-a-date,,,",
        "Ananya Rao,2014-06-30,,,",
        "Dev Kapoor,,ADM-101,,",
        "Esha Nair,2011-02-02,TAKEN-1,,",
        "Farhan Qureshi,2012-12-12,,,",
        "=SUM(A1),2010-01-01,,,",
    )
    before = {t: _n(w, t) for t in ("student", "student_school_record", "student_identity_version", "student_identifier",
                                    "user_account")}
    up = w.upload("imp", content)
    assert up.status_code == 201, up.text
    job = up.json()
    assert job["status"] == "PREVIEWED" and job["total_rows"] == 9 and job["file_format"] == "CSV"
    assert job["outcomes"] == {"VALID": 2, "INVALID": 3, "POSSIBLE_DUPLICATE": 2, "NUMBER_CONFLICT": 2}
    assert before == {t: _n(w, t) for t in before}  # AC-04: previewing changed nothing
    rows = {r["row_number"]: r for r in w.rows(job["id"], "imp")}
    assert rows[4]["reason_codes"] == ["NAME_REQUIRED"] and rows[5]["reason_codes"] == ["INVALID_DATE_OF_BIRTH"]
    assert rows[6]["reason_codes"] == ["POSSIBLE_DUPLICATE_IN_FILE"]
    assert rows[7]["reason_codes"] == ["ADMISSION_NO_REPEATED_IN_FILE"] and rows[8]["reason_codes"] == ["ADMISSION_NO_TAKEN"]
    assert rows[9]["outcome"] == "POSSIBLE_DUPLICATE" and rows[10]["reason_codes"] == ["UNSAFE_FULL_NAME"]
    assert "GR_NUMBER_NOT_ISSUED" in rows[3]["reason_codes"]
    assert "Ananya" not in json.dumps(rows) and "ADM-101" not in json.dumps(rows)  # codes, never values

    assert w.execute(job["id"], "imp").status_code == 403  # uploading is not executing
    done = w.execute(job["id"], "exe")
    assert done.status_code == 200, done.text
    out = done.json()
    assert out["status"] == "COMPLETED" and (out["imported_count"], out["skipped_count"], out["failed_count"]) == (2, 7, 0)
    assert _n(w, "student") == before["student"] + 2 and _n(w, "user_account") == before["user_account"]
    origins = _sql(w, "SELECT origin, status FROM student_school_record WHERE origin = 'IMPORT'")
    assert [tuple(x) for x in origins] == [("IMPORT", "ACTIVE")] * 2
    numbers = _sql(w, "SELECT identifier_value, source FROM student_identifier WHERE identifier_value LIKE 'ADM-%'"
                      " ORDER BY identifier_value")
    assert [tuple(x) for x in numbers] == [("ADM-101", "MANUAL"), ("ADM-102", "MANUAL")]
    assert _sql(w, "SELECT COUNT(*) FROM student_identifier WHERE registry_type = 'GR_NO'")[0][0] == 0
    done_rows = {r["row_number"]: r for r in w.rows(job["id"])}
    assert done_rows[2]["execution_status"] == "IMPORTED" and done_rows[3]["execution_code"] == "IMPORTED_GR_NOT_ISSUED"
    assert done_rows[6]["execution_code"] == "REVIEW_PENDING" and done_rows[9]["execution_code"] == "REVIEW_PENDING"
    assert _sql(w, "SELECT COUNT(*) FROM student_import_row WHERE data_json IS NOT NULL")[0][0] == 0  # values cleared
    # AC-09: a retry and a re-upload of the same file create nothing.
    again = w.execute(job["id"], "exe").json()
    assert again["replayed"] is True and again["imported_count"] == 2
    replay = w.upload("imp", content)
    assert replay.status_code == 201 and replay.json()["id"] == job["id"] and replay.json()["replayed"] is True
    assert _n(w, "student") == before["student"] + 2
    _no_personal_data(w, "Ananya", "Bharat", "ADM-10", "Farhan", "TAKEN-1")


def test_xlsx_import_reads_dates_and_refuses_unsafe_cells(sessions: Sessions) -> None:
    """AC-02, AC-05, AC-08."""
    w = G(sessions)
    serial = (date(2014, 6, 30) - date(1899, 12, 30)).days
    content = _xlsx([
        ["full_name", "date_of_birth", "admission_number"],
        ["Gauri Desai", serial, "X-1"],
        ["+cmd|calc", 41000, "X-2"],
        ["Hari Om", "2013-03-03", "X-3"],
    ])
    up = w.upload("admin", content, name="students.xlsx")
    assert up.status_code == 201, up.text
    assert up.json()["file_format"] == "XLSX" and up.json()["outcomes"] == {"VALID": 2, "INVALID": 1}
    assert _n(w, "student") == 0
    assert w.execute(up.json()["id"]).json()["imported_count"] == 2
    dob = _sql(w, "SELECT date_of_birth FROM student_identity_version WHERE full_name = 'Gauri Desai'")[0][0]
    assert dob == date(2014, 6, 30)


def test_files_that_are_not_students_csv_or_xlsx_are_refused(sessions: Sessions) -> None:
    """AC-03: type is decided from the bytes; size, row, column and mapping limits hold."""
    w = G(sessions)
    refused = {
        "pdf": w.upload("admin", b"%PDF-1.7\n..."),
        "exe": w.upload("admin", b"MZ\x90\x00 not text", name="students.csv"),
        "xls": w.upload("admin", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 50, name="students.xls"),
        "nul": w.upload("admin", b"full_name\x00,x\nA,B\n"),
        "empty": w.upload("admin", b""),
        "header only": w.upload("admin", _csv()),
        "bad zip": w.upload("admin", b"PK\x03\x04 broken"),
        "latin1": w.upload("admin", "full_name\nZo\xeb\n".encode("latin-1")),
        "too many rows": w.upload("admin", _csv(*["N%d,2014-01-01,,," % i for i in range(2001)])),
        "no name column": w.upload("admin", b"admission_number\nA-1\n"),
        "unknown column": w.upload("admin", _csv("A B,2014-01-01,,,"), mapping={"full_name": "nope"}),
        "unknown field": w.upload("admin", _csv("A B,2014-01-01,,,"), mapping={"password": "full_name"}),
        "duplicate columns": w.upload("admin", b"full_name,full_name\nA,B\n"),
    }
    for label, response in refused.items():
        assert response.status_code in (400, 413, 422), (label, response.status_code, response.text)
    huge = w.upload("admin", b"a," * (3 * 1024 * 1024))
    assert huge.status_code in (400, 413, 422)
    assert _n(w, "student_import_job") == 0 and _n(w, "student") == 0
    custom = w.upload("admin", b"Name,Born\nIna Joshi,2014-02-02\n", mapping={"full_name": "name", "date_of_birth": "born"})
    assert custom.status_code == 201 and custom.json()["outcomes"] == {"VALID": 1}  # configurable mapping


def test_duplicate_review_partial_failure_and_review_permission(sessions: Sessions) -> None:
    """AC-06, AC-10: a look-alike needs a reviewer; a number taken since the preview fails only its own row."""
    w = G(sessions)
    existing = w.create("mgr", "Kavya Menon", "2014-04-04").json()["id"]
    content = _csv(
        "Kavya Menon,2014-04-04,,,",
        "Lata Iyer,2013-01-01,NUM-1,,",
        "Manoj Pillai,2013-02-02,NUM-2,,",
        "Nisha Roy,2013-03-03,,,",
    )
    job = w.upload("impfull", content).json()
    assert job["outcomes"] == {"POSSIBLE_DUPLICATE": 1, "VALID": 3}
    row2 = f"/student-imports/{job['id']}/rows/2/decision"
    assert w.post("exe", row2, decision="CREATE_NEW", reason="Different child").status_code == 403  # no duplicate review
    assert w.post("impfull", row2, decision="CREATE_NEW", reason="").status_code == 422
    assert w.post("impfull", f"/student-imports/{job['id']}/rows/3/decision", decision="SKIP", reason="x").status_code == 409
    ok = w.post("impfull", row2, decision="CREATE_NEW", reason="Twin of the existing child")
    assert ok.status_code == 200 and ok.json()["decision"] == "CREATE_NEW"
    # Between preview and execution another process issues NUM-2.
    record = _sql(w, "SELECT id FROM student_school_record WHERE student_id = :s", s=existing)[0][0]
    _sql(w, "INSERT INTO student_identifier (organization_id, school_id, student_id, student_school_record_id,"
            " registry_type, identifier_value, status, source, effective_on, reason, issued_by_user_id, row_version)"
            " VALUES (:o, :sc, :st, :r, 'ADMISSION_NO', 'NUM-2', 'CURRENT', 'MANUAL', '2024-04-01', 'Synthetic', :u, 1)",
         o=w.org, sc=w.s0, st=existing, r=record, u=w.t.admin.user_id)
    out = w.execute(job["id"], "impfull").json()
    assert out["status"] == "COMPLETED_WITH_ERRORS"
    assert (out["imported_count"], out["failed_count"], out["skipped_count"]) == (3, 1, 0)
    by_row = {r["row_number"]: r for r in w.rows(job["id"])}
    assert by_row[4]["execution_status"] == "FAILED" and by_row[4]["execution_code"] == "ADMISSION_NO_TAKEN"
    assert [by_row[n]["execution_status"] for n in (2, 3, 5)] == ["IMPORTED"] * 3
    assert _n(w, "student") == 4
    case = _sql(w, "SELECT status, decision_reason FROM student_duplicate_case")
    assert [tuple(x) for x in case] == [("NOT_DUPLICATE", "Twin of the existing child")]  # the review is kept


def test_cancelled_import_and_import_authorization_and_tenant_isolation(sessions: Sessions) -> None:
    """AC-31 (authorization), AC-34: schools and trusts cannot reach each other's imports."""
    w = G(sessions)
    job = w.upload("imp", _csv("Omkar Bhat,2014-01-01,,,")).json()
    assert w.client("viewer").get(w.url(suffix="/student-imports")).status_code == 403
    assert w.client("nobody").get(w.url(suffix=f"/student-imports/{job['id']}")).status_code == 403
    assert w.upload("viewer", _csv("A B,2014-01-01,,,")).status_code == 403
    assert w.client("s1mgr").get(w.url(w.s1, f"/student-imports/{job['id']}")).status_code in (403, 404)
    admin_s1 = w.client("admin").get(w.url(w.s1, f"/student-imports/{job['id']}"))
    assert admin_s1.status_code == 404  # a job belongs to its school only
    assert w.client("outsider").get(w.url(suffix=f"/student-imports/{job['id']}")).status_code in (403, 404)
    assert w.client("exe").get(w.url(suffix=f"/student-imports/{job['id']}")).json()["id"] == job["id"]
    cancelled = w.client("exe").post(w.url(suffix=f"/student-imports/{job['id']}/cancel"))
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"
    assert w.execute(job["id"], "exe").json()["replayed"] is True and _n(w, "student") == 0
    assert _sql(w, "SELECT COUNT(*) FROM student_import_row WHERE data_json IS NOT NULL")[0][0] == 0
    w.upload("imp", _csv("Omkar Bhat,2014-01-01,,,"), key="a-different-key")  # an explicit key allows a re-run
    assert w.upload("imp", _csv("Other Person,2014-01-01,,,"), key="a-different-key").status_code == 409
    assert _n(w, "student_import_job") == 2


def test_parallel_execution_imports_each_row_once(sessions: Sessions) -> None:
    """AC-33."""
    w = G(sessions)
    names = ["Aditi Bhatt", "Rohan Chopra", "Sunita Dutt", "Tarun Ghosh", "Uma Hegde", "Vikram Jain"]
    job = w.upload("admin", _csv(*[f"{n},2014-01-0{i + 1},PAR-{i},," for i, n in enumerate(names)])).json()
    results: list[int] = []
    barrier = threading.Barrier(2)

    def run(who: str) -> None:
        barrier.wait()
        results.append(w.execute(job["id"], who).status_code)

    threads = [threading.Thread(target=run, args=(who,)) for who in ("admin", "impfull")]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert sorted(results)[0] == 200 and set(results) <= {200, 409}, results
    final = w.job(job["id"])
    assert final["status"] == "COMPLETED" and final["imported_count"] == 6
    assert _n(w, "student") == 6 and _n(w, "student_identifier") == 6


# --- STU-014: consolidated history ------------------------------------------------------------------------------------


def test_history_is_consolidated_bounded_traceable_and_school_scoped(sessions: Sessions) -> None:
    """AC-11, AC-12, AC-13, AC-35."""
    w = G(sessions)
    job = w.upload("admin", _csv("Prem Kulkarni,2014-05-05,H-1,,2021-04-01")).json()
    w.execute(job["id"])
    sid = w.rows(job["id"])[0]["student_id"]
    fix = w.post("mgr", f"/students/{sid}/identity-corrections", expected_version_number=1,
                 reason="Spelling corrected from the birth certificate", full_name="Prem Kulkarni Jr")
    assert fix.status_code == 201, fix.text
    h = w.get("hist", f"/students/{sid}/history")
    assert h.status_code == 200, h.text
    body = h.json()
    kinds = [e["kind"] for e in body["items"]]
    assert {"IDENTITY_VERSION", "SCHOOL_RECORD", "IDENTIFIER"} <= set(kinds) and body["total"] == len(kinds)
    record = next(e for e in body["items"] if e["kind"] == "SCHOOL_RECORD")["detail"]
    assert record["origin"] == "IMPORT" and record["import_job_id"] == job["id"] and record["import_row"] == 2
    versions = [e["detail"] for e in body["items"] if e["kind"] == "IDENTITY_VERSION"]
    assert [(v["version_number"], v["change_kind"]) for v in versions] == [(1, "INITIAL"), (2, "CORRECTION")]
    assert versions[0]["full_name"] == "Prem Kulkarni" and versions[0]["superseded_at"] is not None  # previous value
    assert versions[1]["correction_reason"].startswith("Spelling corrected") and versions[1]["changed_by_user_id"]
    # Without the right to view students the values are withheld but the trail is not.
    blind = [e["detail"] for e in w.get("histnoid", f"/students/{sid}/history").json()["items"]
             if e["kind"] == "IDENTITY_VERSION"]
    assert all("full_name" not in v for v in blind) and blind[1]["correction_reason"]
    paged = w.get("hist", f"/students/{sid}/history?limit=1&offset=1").json()
    assert len(paged["items"]) == 1 and paged["total"] == body["total"] and paged["limit"] == 1
    assert w.get("hist", f"/students/{sid}/history?limit=500").status_code == 422
    assert w.get("hist", f"/students/{sid}/history?kind=BOGUS").status_code == 422
    only = w.get("hist", f"/students/{sid}/history?kind=IDENTIFIER").json()["items"]
    assert [e["kind"] for e in only] == ["IDENTIFIER"] and only[0]["detail"]["value"] == "H-1"
    assert w.get("viewer", f"/students/{sid}/history").status_code == 403  # AC-13
    assert w.get("s1hist", f"/students/{sid}/history", school=w.s1).status_code == 404
    assert w.client("outsider").get(w.url(suffix=f"/students/{sid}/history")).status_code in (403, 404)
    # Nothing offers to rewrite it.
    assert w.client("admin").patch(w.url(suffix=f"/students/{sid}/history")).status_code in (404, 405)
    assert w.client("admin").delete(w.url(suffix=f"/students/{sid}/history")).status_code in (404, 405)


# --- STU-016: masked matching -----------------------------------------------------------------------------------------


def test_masked_matching_stays_in_the_trust_and_never_merges(sessions: Sessions) -> None:
    """AC-14, AC-15, AC-16, AC-17, AC-33."""
    w = G(sessions)
    here = w.create("mgr", "Aarav Patel", "2015-05-05").json()["id"]
    there = w.create("s1mgr", "Aarav Patel", "2015-05-05", school=w.s1).json()["id"]
    foreign = w.client("outsider").post(
        f"/api/v1/organizations/{w.other.organization.id}/schools/{w.other.schools[0].id}/students",
        json={"full_name": "Aarav Patel", "date_of_birth": "2015-05-05"})
    assert foreign.status_code == 201, foreign.text
    before = {t: _n(w, t) for t in ("student", "student_school_record", "student_identity_version")}

    found = w.post("msearch", f"/students/{here}/identity-matches/search")
    assert found.status_code == 200, found.text
    items = found.json()["items"]
    assert len(items) == 1  # the other trust's namesake is never a candidate
    case = items[0]
    assert case["masked_name"] == "A**** P****" and case["birth_year"] == 2015 and case["status"] == "POTENTIAL_MATCH"
    assert set(case) == {"id", "student_id", "masked_name", "birth_year", "basis", "similarity_permille", "status",
                         "decision_reason", "decided_at", "row_version"}
    assert case["student_id"] == here
    assert "Aarav Patel" not in found.text
    # A parallel search opens no second case.
    out: list[int] = []
    gate = threading.Barrier(2)

    def search() -> None:
        gate.wait()
        out.append(w.post("msearch", f"/students/{here}/identity-matches/search").status_code)

    ts = [threading.Thread(target=search) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert set(out) <= {200, 409} and 200 in out
    assert _n(w, "student_identity_match_case") == 1
    assert w.client("outsider").post(w.url(suffix=f"/students/{here}/identity-matches/search")).status_code in (403, 404)
    assert w.post("viewer", f"/students/{here}/identity-matches/search").status_code == 403

    path = f"/student-identity-matches/{case['id']}/review"
    assert w.post("msearch", path, decision="CONFIRMED_MATCH", reason="Same child",
                  expected_row_version=case["row_version"]).status_code == 403
    assert w.post("mrev", path, decision="CONFIRMED_MATCH", reason="Same child",
                  expected_row_version=case["row_version"] + 5).status_code == 409
    assert w.post("mrev", path, decision="CONFIRMED_MATCH", reason="", expected_row_version=case["row_version"]).status_code == 422
    confirmed = w.post("mrev", path, decision="CONFIRMED_MATCH", reason="Birth certificate seen",
                       evidence_reference="DOC-77", expected_row_version=case["row_version"])
    assert confirmed.status_code == 200 and confirmed.json()["status"] == "CONFIRMED_MATCH"
    # AC-17: a confirmation merges nothing and discloses nothing.
    assert before == {t: _n(w, t) for t in before}
    assert w.client("mgr").get(w.url(suffix=f"/students/{there}")).status_code == 404
    assert w.get("mgr", f"/students/{there}/identity-versions").status_code == 404
    flip = w.post("mrev", path, decision="NOT_A_MATCH", reason="Changed mind",
                  expected_row_version=confirmed.json()["row_version"])
    assert flip.status_code == 409
    reopened = w.post("mrev", path, decision="REQUIRES_REVIEW", reason="Second opinion wanted",
                      expected_row_version=confirmed.json()["row_version"])
    assert reopened.status_code == 200 and reopened.json()["status"] == "REQUIRES_REVIEW"
    final = w.post("mrev", path, decision="NOT_A_MATCH", reason="Different child",
                   expected_row_version=reopened.json()["row_version"])
    assert final.status_code == 200
    trail = w.get("mrev", f"/student-identity-matches/{case['id']}/decisions").json()["items"]
    assert [(d["from_status"], d["decision"]) for d in trail] == [
        ("POTENTIAL_MATCH", "CONFIRMED_MATCH"), ("CONFIRMED_MATCH", "REQUIRES_REVIEW"),
        ("REQUIRES_REVIEW", "NOT_A_MATCH")]
    assert w.get("mrev", "/student-identity-matches?status=NOT_A_MATCH").json()["items"][0]["id"] == case["id"]
    assert w.get("s1mgr", f"/student-identity-matches/{case['id']}", school=w.s1).status_code in (403, 404)
    _no_personal_data(w, "Aarav", "Patel", "DOC-77", "Birth certificate")


# --- STU-020: guardian privacy and documents ---------------------------------------------------------------------------


def test_guardian_contact_details_are_masked_without_the_contact_permission(sessions: Sessions) -> None:
    """AC-18, AC-19."""
    w = G(sessions)
    sid = w.create("mgr", "Ishaan Verma", "2014-02-02").json()["id"]
    made = w.post("mgr", f"/students/{sid}/guardians",
                  new_person={"full_name": "Rekha Verma", "mobile_number": "+91 90000 00012",
                              "email": "rekha@example.org", "alternate_number": "+91 90000 00034",
                              "address": {"line1": "1 Synthetic Road", "city": "Pune"}},
                  relationship_type="MOTHER")
    assert made.status_code == 201, made.text
    person_id = made.json()["person"]["id"]
    assert made.json()["person"]["mobile_number"] == "+91 90000 00012"  # the manager holds the permission
    for who in ("cmask",):
        guardians = w.get(who, f"/students/{sid}/guardians").json()["items"]
        person = guardians[0]["person"]
        assert person["full_name"] == "Rekha Verma" and person["status"] == "ACTIVE"
        assert person["mobile_number"].endswith("12") and "9000" not in person["mobile_number"]
        assert person["email"] == "r***@example.org" and person["alternate_number"].endswith("34")
        assert person["address"] is None
        masked = w.get(who, f"/related-persons/{person_id}").json()
        assert masked["mobile_number"].endswith("12") and "9000" not in masked["mobile_number"]
    clear = w.get("cview", f"/students/{sid}/guardians").json()["items"][0]["person"]
    assert clear["mobile_number"] == "+91 90000 00012" and clear["address"] == {"line1": "1 Synthetic Road", "city": "Pune"}
    assert w.get("admin", f"/related-persons/{person_id}").json()["email"] == "rekha@example.org"
    # A person who also belongs to another school's student cannot be changed by one school alone.
    other = w.create("s1mgr", "Jaya Verma", "2016-06-06", school=w.s1).json()["id"]
    _sql(w, "INSERT INTO student_guardian_relationship (organization_id, student_id, person_id, relationship_type,"
            " status, started_on, row_version) VALUES (:o, :s, :p, 'MOTHER', 'ACTIVE', '2024-01-01', 1)",
         o=w.org, s=other, p=person_id)
    version = w.get("mgr", f"/related-persons/{person_id}").json()["row_version"]
    refused = w.client("cview").patch(w.url(suffix=f"/related-persons/{person_id}"),
                                      json={"expected_row_version": version, "mobile_number": "+91 90000 99999"})
    assert refused.status_code == 403
    assert w.client("admin").patch(w.url(suffix=f"/related-persons/{person_id}"),
                                   json={"expected_row_version": version, "mobile_number": "+91 90000 99999"}).status_code == 200


def test_documents_and_evidence_remain_owned_authorized_and_private(sessions: Sessions, storage) -> None:
    """AC-20, AC-21: downloads need their own permission, ownership holds across schools and trusts, no public URL."""
    w = G(sessions)
    sid = w.create("mgr", "Kabir Anand", "2013-03-03").json()["id"]
    up = _upload(w.client("mgr"), w.url(suffix=f"/students/{sid}/documents"))
    assert up.status_code == 201, up.text
    doc = up.json()["document"]
    base = w.url(suffix=f"/students/{sid}/documents/{doc['id']}")
    assert w.client("mgr").get(base + "/download").content == PDF
    assert w.client("nodoc").get(base + "/download").status_code == 403
    assert w.client("s1mgr").get(w.url(w.s1, f"/students/{sid}/documents/{doc['id']}/download")).status_code == 404
    assert w.client("outsider").get(base + "/download").status_code in (403, 404)
    assert "storage_key" not in up.text and "http" not in json.dumps(doc)
    evidence = w.client("mgr").post(
        w.url(suffix=f"/students/{sid}/guardians"),
        json={"new_person": {"full_name": "Meena Anand"}, "relationship_type": "MOTHER"}).json()
    other_student = w.create("mgr", "Lakshya Bose", "2012-02-02").json()["id"]
    wrong = w.client("mgr").post(
        w.url(suffix=f"/students/{other_student}/guardians/{evidence['id']}/verify"),
        json={"verification_status": "VERIFIED", "evidence_document_id": doc["id"], "expected_row_version": 1})
    assert wrong.status_code in (403, 404, 409, 422)  # not this student's relationship or document


# --- STU-026: consent --------------------------------------------------------------------------------------------------


def test_consent_lifecycle_is_versioned_and_withdrawal_keeps_data(sessions: Sessions) -> None:
    """AC-22, AC-23, AC-24, AC-31."""
    w = G(sessions)
    sid = w.create("mgr", "Mira Sethi", "2014-07-07").json()["id"]
    purpose = w.post("consent", "/student-processing-purposes", purpose_code="photo release", description="School photos",
                     lawful_basis="CONSENT", policy_reference="Privacy notice v3", notice_version="3")
    assert purpose.status_code == 201, purpose.text
    pid = purpose.json()["id"]
    assert purpose.json()["purpose_code"] == "PHOTO_RELEASE"
    assert w.post("consent", "/student-processing-purposes", purpose_code="PHOTO_RELEASE", description="x",
                  lawful_basis="CONSENT", policy_reference="x").status_code == 409
    statutory = w.post("consent", "/student-processing-purposes", purpose_code="ATTENDANCE", description="Attendance records",
                       lawful_basis="LEGAL_OBLIGATION", policy_reference="School policy 4").json()
    assert w.post("consent_view", "/student-processing-purposes", purpose_code="X", description="x",
                  lawful_basis="CONSENT", policy_reference="x").status_code == 403

    ev = lambda code: w.get("consent", f"/students/{sid}/consents/evaluate?purpose_code={code}").json()  # noqa: E731
    assert ev("PHOTO_RELEASE") == {"purpose_code": "PHOTO_RELEASE", "allowed": False, "ground": "CONSENT",
                                   "reason_code": "CONSENT_NOT_RECORDED"}
    assert ev("ATTENDANCE")["allowed"] is True and ev("ATTENDANCE")["reason_code"] == "CONFIGURED_GROUND_NOT_CONSENT"
    assert ev("UNKNOWN")["reason_code"] == "PURPOSE_NOT_CONFIGURED"

    base = dict(purpose_id=pid, given_by_kind="STUDENT")
    assert w.post("consent_view", f"/students/{sid}/consents", decision="GRANTED", **base).status_code == 403
    assert w.post("consent", f"/students/{sid}/consents", decision="WITHDRAWN", reason="no", **base).status_code == 409
    granted = w.post("consent", f"/students/{sid}/consents", decision="GRANTED", evidence_reference="FORM-12", **base)
    assert granted.status_code == 201 and granted.json()["version_number"] == 1
    assert granted.json()["notice_version"] == "3" and granted.json()["recorded_by_user_id"]
    assert ev("PHOTO_RELEASE")["allowed"] is True
    assert w.post("consent", f"/students/{sid}/consents", decision="WITHDRAWN", **base).status_code == 422  # reason needed
    assert w.post("consent", f"/students/{sid}/consents", decision="GRANTED", purpose_id=pid,
                  given_by_kind="GUARDIAN").status_code == 422  # a guardian must be named
    assert w.post("consent", f"/students/{sid}/consents", decision="GRANTED", purpose_id=pid,
                  given_by_kind="GUARDIAN", representative_person_id=999999).status_code == 422
    withdrawn = w.post("consent", f"/students/{sid}/consents", decision="WITHDRAWN", reason="Parent asked", **base)
    assert withdrawn.status_code == 201 and withdrawn.json()["version_number"] == 2
    assert ev("PHOTO_RELEASE")["reason_code"] == "CONSENT_WITHDRAWN" and ev("PHOTO_RELEASE")["allowed"] is False
    assert w.post("consent", f"/students/{sid}/consents", decision="WITHDRAWN", reason="again", **base).status_code == 409
    history = w.get("consent", f"/students/{sid}/consents?purpose_id={pid}").json()["items"]
    assert [(c["version_number"], c["decision"], c["superseded_at"] is not None) for c in history] == [
        (1, "GRANTED", True), (2, "WITHDRAWN", False)]
    # Withdrawal deletes nothing: identity, school record and the earlier consent row remain.
    assert w.client("mgr").get(w.url(suffix=f"/students/{sid}")).status_code == 200
    assert _n(w, "student_consent_decision") == 2
    # A guardian's decision needs a recorded guardian of this student.
    guardian = w.post("mgr", f"/students/{sid}/guardians", new_person={"full_name": "Nina Sethi"},
                      relationship_type="MOTHER").json()["person"]["id"]
    again = w.post("consent", f"/students/{sid}/consents", decision="GRANTED", purpose_id=pid,
                   given_by_kind="GUARDIAN", representative_person_id=guardian)
    assert again.status_code == 201 and again.json()["version_number"] == 3
    assert w.post("consent", f"/student-processing-purposes/{statutory['id']}/retire").json()["status"] == "RETIRED"
    assert ev("ATTENDANCE")["reason_code"] == "PURPOSE_RETIRED"
    _no_personal_data(w, "Mira", "Sethi", "FORM-12", "Parent asked")


# --- STU-026: privacy requests -----------------------------------------------------------------------------------------


def test_privacy_request_workflow_and_erasure_assessment_never_deletes(sessions: Sessions) -> None:
    """AC-25, AC-26, AC-27, AC-31."""
    w = G(sessions)
    sid = w.create("mgr", "Neel Ghosh", "2014-08-08").json()["id"]
    sub = w.post("privsub", "/student-privacy-requests", student_id=sid, category="ERASURE_ASSESSMENT",
                 requester_kind="STUDENT", details="Please delete everything about me")
    assert sub.status_code == 201, sub.text
    req = sub.json()
    assert req["status"] == "SUBMITTED" and req["reference"].startswith("PR-") and "details" not in req
    rid = req["id"]
    assert w.get("privsub", f"/student-privacy-requests/{rid}").status_code == 403  # submit is not view
    assert w.get("priv", f"/student-privacy-requests/{rid}").json()["details"].startswith("Please delete")
    assert w.post("privsub", f"/student-privacy-requests/{rid}/verify", verification_reference="ID seen",
                  expected_row_version=req["row_version"]).status_code == 403  # AC-31
    assert w.post("priv", f"/student-privacy-requests/{rid}/decide", disposition="REJECTED", reason="x",
                  expected_row_version=req["row_version"]).status_code == 409  # not verified yet
    verified = w.post("priv", f"/student-privacy-requests/{rid}/verify", verification_reference="Parent ID card seen",
                      expected_row_version=req["row_version"])
    assert verified.status_code == 200 and verified.json()["status"] == "VERIFIED"
    assert w.post("priv", f"/student-privacy-requests/{rid}/verify", verification_reference="again",
                  expected_row_version=req["row_version"]).status_code == 409  # stale + wrong state
    # A hold and an active policy exist: the assessment records them.
    assert w.post("ret", f"/students/{sid}/retention-holds", hold_kind="LEGAL", reason="Court order 12").status_code == 201
    v = verified.json()["row_version"]
    deleted = w.post("priv", f"/student-privacy-requests/{rid}/decide", disposition="FULFILLED",
                     reason="Delete it", expected_row_version=v)
    assert deleted.status_code == 409 and "never deletes" in deleted.text
    assert w.get("priv", f"/student-privacy-requests/{rid}").json()["status"] == "VERIFIED"
    decided = w.post("priv", f"/student-privacy-requests/{rid}/decide", disposition="RETAINED_UNDER_POLICY",
                     reason="Records must be kept while the hold stands", expected_row_version=v)
    assert decided.status_code == 200, decided.text
    d = decided.json()
    assert d["status"] == "DECIDED" and d["disposition"] == "RETAINED_UNDER_POLICY"
    assert "active_holds=1" in d["retention_assessment"] and "deletion_available=false" in d["retention_assessment"]
    assert w.post("priv", f"/student-privacy-requests/{rid}/complete", completion_evidence="",
                  expected_row_version=d["row_version"]).status_code == 422
    done = w.post("priv", f"/student-privacy-requests/{rid}/complete",
                  completion_evidence="Reply sent to the requester on file", expected_row_version=d["row_version"])
    assert done.status_code == 200 and done.json()["status"] == "COMPLETED"
    trail = w.get("priv", f"/student-privacy-requests/{rid}/events").json()["items"]
    assert [e["to_status"] for e in trail] == ["SUBMITTED", "VERIFIED", "DECIDED", "COMPLETED"]
    assert w.client("mgr").get(w.url(suffix=f"/students/{sid}")).status_code == 200  # AC-27: nothing was deleted
    assert _sql(w, "SELECT COUNT(*) FROM student WHERE id = :s", s=sid)[0][0] == 1
    other = w.post("privsub", "/student-privacy-requests", student_id=sid, category="ACCESS", requester_kind="STUDENT",
                   details="Copy please").json()
    assert w.post("privsub", f"/student-privacy-requests/{other['id']}/withdraw",
                  expected_row_version=other["row_version"]).json()["status"] == "WITHDRAWN"
    assert w.post("privsub", "/student-privacy-requests", student_id=sid, category="ACCESS", requester_kind="GUARDIAN",
                  details="x").status_code == 422
    assert w.get("priv", "/student-privacy-requests?status=COMPLETED").json()["items"][0]["id"] == rid
    assert w.client("s1mgr").get(w.url(w.s1, f"/student-privacy-requests/{rid}")).status_code in (403, 404)
    _no_personal_data(w, "Neel", "Ghosh", "delete everything", "Parent ID card", "Court order")


# --- STU-026: retention ------------------------------------------------------------------------------------------------


def test_retention_policies_are_versioned_evaluated_and_never_acted_on(sessions: Sessions) -> None:
    """AC-28, AC-29, AC-30, AC-31."""
    w = G(sessions)
    sid = w.create("mgr", "Om Prakash", "2008-01-01").json()["id"]
    today = date.today()
    body = dict(data_category="IDENTITY", retention_basis="School policy 9", retention_days=365,
                clock_start="SCHOOL_RECORD_END", effective_from=str(today - timedelta(days=3000)))
    assert w.post("retview", "/student-retention-policies", **body).status_code == 403
    draft = w.post("ret", "/student-retention-policies", **body)
    assert draft.status_code == 201 and draft.json()["status"] == "DRAFT" and draft.json()["policy_version"] == 1
    assert w.post("ret", "/student-retention-policies", **{**body, "retention_days": 0}).status_code == 422
    assert w.get("ret", f"/students/{sid}/retention-evaluation").json()["categories"] == []  # a draft rules nothing
    assert w.post("ret", f"/student-retention-policies/{draft.json()['id']}/activate", approval_reference="",
                  expected_row_version=draft.json()["row_version"]).status_code == 422
    active = w.post("ret", f"/student-retention-policies/{draft.json()['id']}/activate",
                    approval_reference="Trustee minute 4/2026", expected_row_version=draft.json()["row_version"])
    assert active.status_code == 200 and active.json()["status"] == "ACTIVE"
    # Still at the school: the clock has not started.
    first = w.get("ret", f"/students/{sid}/retention-evaluation").json()
    assert first["categories"][0]["state"] == "CLOCK_NOT_STARTED" and first["action_available"] is False
    _sql(w, "UPDATE student_school_record SET status = 'ENDED', started_on = :b, ended_on = :d WHERE student_id = :s",
         b=str(today - timedelta(days=2000)), d=str(today - timedelta(days=500)), s=sid)
    second = w.get("ret", f"/students/{sid}/retention-evaluation").json()["categories"][0]
    assert second["state"] == "EXPIRED" and second["policy_version"] == 1
    hold = w.post("ret", f"/students/{sid}/retention-holds", hold_kind="INSTITUTIONAL", reason="Audit in progress")
    assert hold.status_code == 201
    assert w.get("ret", f"/students/{sid}/retention-evaluation").json()["categories"][0]["state"] == "HELD"  # AC-30
    released = w.post("ret", f"/student-retention-holds/{hold.json()['id']}/release", reason="Audit closed",
                      expected_row_version=hold.json()["row_version"])
    assert released.status_code == 200 and released.json()["status"] == "RELEASED"
    assert w.post("ret", f"/student-retention-holds/{hold.json()['id']}/release", reason="again",
                  expected_row_version=released.json()["row_version"]).status_code == 409
    assert w.get("retview", f"/students/{sid}/retention-evaluation").json()["categories"][0]["state"] == "EXPIRED"
    # A new version replaces the old one; the old stays as history.
    v2 = w.post("ret", "/student-retention-policies", **{**body, "retention_days": 5000}).json()
    assert v2["policy_version"] == 2
    w.post("ret", f"/student-retention-policies/{v2['id']}/activate", approval_reference="Trustee minute 5/2026",
           expected_row_version=v2["row_version"])
    versions = w.get("ret", "/student-retention-policies").json()["items"]
    assert [(p["policy_version"], p["status"]) for p in versions] == [(1, "RETIRED"), (2, "ACTIVE")]
    assert w.get("ret", f"/students/{sid}/retention-evaluation").json()["categories"][0]["state"] == "WITHIN_PERIOD"
    # A school-level administrator cannot set a trust-wide policy.
    assert w.post("ret", "/student-retention-policies", **{**body, "trust_wide": True}).status_code == 422
    assert w.post("admin", "/student-retention-policies", **{**body, "trust_wide": True}).status_code == 201
    # Nothing was removed by any of this.
    assert _sql(w, "SELECT COUNT(*) FROM student WHERE id = :s", s=sid)[0][0] == 1
    assert w.client("mgr").get(w.url(suffix=f"/students/{sid}")).status_code == 200


# --- database guarantees, permissions and audit ------------------------------------------------------------------------


def test_database_refuses_cross_school_cross_trust_and_uncontrolled_rows(sessions: Sessions) -> None:
    """AC-34."""
    w = G(sessions)
    a = w.create("mgr", "Pia Rao", "2014-01-01").json()["id"]
    b = w.create("s1mgr", "Quin Das", "2014-02-02", school=w.s1).json()["id"]
    foreign = w.client("outsider").post(
        f"/api/v1/organizations/{w.other.organization.id}/schools/{w.other.schools[0].id}/students",
        json={"full_name": "Rhea Sen", "date_of_birth": "2014-03-03"}).json()["id"]
    record_b = _sql(w, "SELECT id FROM student_school_record WHERE student_id = :s", s=b)[0][0]
    admin = w.t.admin.user_id
    _sql(w, "INSERT INTO student_import_job (organization_id, school_id, idempotency_key, file_format, file_sha256,"
            " mapping_json, status, total_rows, imported_count, failed_count, skipped_count, created_by_user_id,"
            " row_version) VALUES (:o, :s, 'k', 'CSV', 'x', '{}', 'PREVIEWED', 1, 0, 0, 0, :u, 1)", o=w.org, s=w.s0, u=admin)
    job = _sql(w, "SELECT id FROM student_import_job")[0][0]
    insert_row = ("INSERT INTO student_import_row (organization_id, school_id, job_id, row_number, outcome, reason_codes,"
                  " execution_status, student_id, record_id, row_version) VALUES (:o, :s, :j, 2, 'VALID', '', 'IMPORTED',"
                  " :st, :r, 1)")
    with pytest.raises(DBAPIError):  # a record of another school cannot be claimed by this school's import
        _sql(w, insert_row, o=w.org, s=w.s0, j=job, st=b, r=record_b)
    with pytest.raises(DBAPIError):  # an imported row must name its record
        _sql(w, insert_row.replace(":st, :r", "NULL, NULL"), o=w.org, s=w.s0, j=job)
    with pytest.raises(DBAPIError):  # a candidate from another trust
        _sql(w, "INSERT INTO student_identity_match_case (organization_id, school_id, student_id, candidate_student_id,"
                " basis, similarity_permille, status, row_version) VALUES (:o, :s, :a, :c, 'NAME_ONLY', 990,"
                " 'POTENTIAL_MATCH', 1)", o=w.org, s=w.s0, a=a, c=foreign)
    with pytest.raises(DBAPIError):  # a decided case needs its decision evidence
        _sql(w, "INSERT INTO student_identity_match_case (organization_id, school_id, student_id, candidate_student_id,"
                " basis, similarity_permille, status, row_version) VALUES (:o, :s, :a, :c, 'NAME_ONLY', 990,"
                " 'CONFIRMED_MATCH', 1)", o=w.org, s=w.s0, a=a, c=b)
    _sql(w, "INSERT INTO student_processing_purpose (organization_id, purpose_code, description, lawful_basis,"
            " policy_reference, status, row_version) VALUES (:o, 'P', 'd', 'CONSENT', 'ref', 'ACTIVE', 1)", o=w.other.organization.id)
    foreign_purpose = _sql(w, "SELECT id FROM student_processing_purpose")[0][0]
    with pytest.raises(DBAPIError):  # a purpose of another trust
        _sql(w, "INSERT INTO student_consent_decision (organization_id, school_id, student_id, purpose_id, version_number,"
                " decision, given_by_kind, decided_on, recorded_by_user_id) VALUES (:o, :s, :a, :p, 1, 'GRANTED', 'STUDENT',"
                " '2026-01-01', :u)", o=w.org, s=w.s0, a=a, p=foreign_purpose, u=admin)
    _sql(w, "INSERT INTO student_processing_purpose (organization_id, purpose_code, description, lawful_basis,"
            " policy_reference, status, row_version) VALUES (:o, 'P', 'd', 'CONSENT', 'ref', 'ACTIVE', 1)", o=w.org)
    own = _sql(w, "SELECT id FROM student_processing_purpose WHERE organization_id = :o", o=w.org)[0][0]
    consent = ("INSERT INTO student_consent_decision (organization_id, school_id, student_id, purpose_id, version_number,"
               " decision, given_by_kind, decided_on, recorded_by_user_id) VALUES (:o, :s, :a, :p, :v, 'GRANTED',"
               " 'STUDENT', '2026-01-01', :u)")
    _sql(w, consent, o=w.org, s=w.s0, a=a, p=own, v=1, u=admin)
    with pytest.raises(DBAPIError):  # a second live decision for the same purpose
        _sql(w, consent, o=w.org, s=w.s0, a=a, p=own, v=2, u=admin)
    with pytest.raises(DBAPIError):  # a decided privacy request without a disposition
        _sql(w, "INSERT INTO student_privacy_request (organization_id, school_id, student_id, reference, category,"
                " requester_kind, details, status, verification_reference, verified_by_user_id, submitted_by_user_id,"
                " row_version) VALUES (:o, :s, :a, 'PR-X', 'ACCESS', 'STUDENT', 'd', 'DECIDED', 'v', :u, :u, 1)",
             o=w.org, s=w.s0, a=a, u=admin)
    with pytest.raises(DBAPIError):  # a policy cannot be active without its approval
        _sql(w, "INSERT INTO student_retention_policy (organization_id, data_category, policy_version, retention_basis,"
                " clock_start, effective_from, status, row_version) VALUES (:o, 'IDENTITY', 1, 'b', 'SCHOOL_RECORD_END',"
                " '2026-01-01', 'ACTIVE', 1)", o=w.org)


def test_new_permissions_are_least_privilege_and_never_support_grantable(sessions: Sessions) -> None:
    """AC-31, AC-38 (catalogue side): held only by trust administrators until a role grants them; no support access."""
    assert set(NEW_PERMISSIONS) <= set(CATALOGUE)
    assert not (set(NEW_PERMISSIONS) & set(SUPPORT_GRANTABLE))
    w = G(sessions)
    granted = _sql(w, "SELECT p.code, COUNT(*) FROM role_permission rp JOIN permission p ON p.id = rp.permission_id"
                      " JOIN role r ON r.id = rp.role_id WHERE p.code IN :codes GROUP BY p.code".replace(
                          ":codes", "(" + ",".join(f"'{c}'" for c in NEW_PERMISSIONS) + ")"))
    holders = {row[0] for row in granted}
    assert holders >= {"student_import.view", "student_consent.record"}  # roles built for this test hold them
    assert w.client("admin").get(w.url(suffix="/student-imports")).status_code == 200
    # The ordinary student manager of the world does not gain them.
    assert w.client("adder").get(w.url(suffix="/student-imports")).status_code == 403
    assert w.client("adder").get(w.url(suffix="/student-retention-policies")).status_code == 403
    assert w.client("adder").get(w.url(suffix="/student-privacy-requests")).status_code == 403
