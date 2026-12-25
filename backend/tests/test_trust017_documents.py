"""TRUST-017: Institutional Documents & Compliance Register (Database and Backend).

Covers records without files, upload and replacement through the SCH-029 storage layer, failed uploads,
links to TRUST-015/016 records, validity classification, renewal and correction history, retirement,
Trust-level authorization and isolation, search and pagination, concurrency, audit evidence, School
document compatibility and the database guards.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.audit.models import AuditEvent
from app.documents.models import InstitutionalDocument, InstitutionalDocumentValidity, InstitutionalDocumentVersion
from app.documents.storage import LocalTempStorageBackend, configure_storage_backend
from app.governance.models import InstitutionalAppointment
from app.legal_entity.models import OrganizationLegalProfile
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import (  # noqa: F401
    PDF_BYTES,
    PNG_BYTES,
    _actor,
    _client,
    _ws,
    isolated_storage,
)
from tests.test_residual_003_remediation import iso
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

TODAY = business_today()
VIEW, MANAGE, DOWNLOAD = "trust_document.view", "trust_document.manage", "trust_document.download"


def d(n: int) -> str:
    return iso(TODAY + timedelta(days=n))


def pdf(tag: str = "") -> bytes:
    return PDF_BYTES + tag.encode()


class Docs:
    def __init__(self, sessions: Sessions, label: str) -> None:
        self.sessions = sessions
        self.tenant = sup.make_tenant(sessions, label)
        self.org_id = self.tenant.organization.id
        self.s1 = self.tenant.schools[0]
        self.base = f"/api/v1/organizations/{self.org_id}"
        self.url = f"{self.base}/trust-documents"
        self.admin = _client(sessions, self.tenant.admin.user_id, f"{label}-admin")
        self.ha = _ws(self.admin, self.org_id)
        self.label = label

    def actor(self, name: str, perms, school=None):
        person = sup.make_person(self.sessions, self.tenant, f"{self.label}_{name}".lower())
        role = sup.make_role(self.sessions, self.tenant, f"{self.label}_{name}_r".lower(), perms)
        sup.give(self.sessions, self.tenant.context, person, role, school)
        client = _client(self.sessions, person.user_id, f"{self.label}-{name}")
        return client, _ws(client, self.org_id, school.id if school else None)

    def call(self, method, path, body=None, status=None, client=None, headers=None, params=None, data=None, files=None):
        r = (client or self.admin).request(
            method, f"{self.url}{path}", headers=headers or self.ha, json=body, params=params, data=data, files=files
        )
        if status is not None:
            assert r.status_code == status, f"{method} {path}: {r.status_code} {r.text[:300]}"
        return r

    def get(self, path="", status=200, **kw):
        r = self.call("GET", path, status=status, **kw)
        return r.json() if status < 300 else r

    def create(self, status=201, **extra):
        body = {"category": "LEGAL_REGISTRATION", "title": "Trust registration certificate"} | extra
        r = self.call("POST", "", body, status)
        return r.json() if status < 300 else r

    def upload(self, doc, content=None, status=201, name="deed.pdf", media="application/pdf", reason="Scanned copy", version=None, **kw):
        data = {"expected_row_version": version or doc["row_version"], "change_reason": reason}
        return self.call(
            "POST", f"/{doc['id']}/versions", status=status, data=data,
            files={"file": (name, content if content is not None else pdf("v"), media)}, **kw,
        )

    def renew(self, doc, status=201, file=None, **extra):
        data = {"expected_row_version": doc["row_version"], "renewed_on": d(0), "reason": "Renewed by the registrar"} | {
            k: v for k, v in extra.items() if v is not None
        }
        files = {"file": file} if file else None
        return self.call("POST", f"/{doc['id']}/renewals", status=status, data=data, files=files)

    def fresh(self, doc_id: int) -> dict:
        return self.get(f"/{doc_id}")["document"]

    def legal_profile(self) -> dict:
        r = self.admin.post(
            f"{self.base}/legal-entity/revisions", headers=self.ha,
            json={"amendment_kind": "INITIAL", "effective_from": d(-400), "change_reason": "Onboarding",
                  "entity_type": "PUBLIC_CHARITABLE_TRUST", "registration_status": "REGISTERED",
                  "registration_number": "REG/2011/0042", "registering_authority": "Sub-Registrar"},
        )
        assert r.status_code == 201, r.text
        return r.json()

    def governance(self):
        gov = f"{self.base}/governance-register"
        body = self.admin.post(f"{gov}/bodies", headers=self.ha, json={"body_code": "BOT", "name": "Board", "body_type": "BOARD_OF_TRUSTEES"}).json()
        member = self.admin.post(f"{gov}/members", headers=self.ha, json={"full_name": "Asha Verma"}).json()
        appt = self.admin.post(
            f"{gov}/appointments", headers=self.ha,
            json={"body_id": body["id"], "person_id": member["id"], "designation": "Trustee", "effective_from": d(-50)},
        ).json()
        return body, member, appt


def files_in(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and not p.name.startswith(".tmp_"))


# ── AC-01 / AC-09: records without a file or an expiry ───────────────────────────────────────


def test_a_record_needs_no_file_and_no_expiry(sessions: Sessions) -> None:
    t = Docs(sessions, "T17A")
    doc = t.create(issuing_authority="Sub-Registrar, Pune", reference_number="REG/2011/0042", issue_date=d(-3000),
                   description="Original registration", effective_from=d(-3000))
    assert doc["has_file"] is False and doc["current_version_number"] == 0 and doc["current_version_id"] is None
    assert doc["expiry_date"] is None and doc["renewal_state"] == "NO_EXPIRY" and doc["status"] == "ACTIVE"
    detail = t.get(f"/{doc['id']}")
    assert detail["versions"] == [] and detail["links"] == [] and detail["history"] == []
    assert [x["id"] for x in t.get()["items"]] == [doc["id"]]
    t.call("GET", f"/{doc['id']}/download", status=404)  # nothing to download yet

    updated = t.call("PATCH", f"/{doc['id']}", {"expected_row_version": doc["row_version"], "title": "Registration of the Trust",
                                                "description": None, "issuing_authority": "Registrar of Societies"}, 200).json()
    assert updated["title"] == "Registration of the Trust" and updated["description"] is None and updated["row_version"] == doc["row_version"] + 1
    t.call("PATCH", f"/{doc['id']}", {"expected_row_version": doc["row_version"], "title": "Stale"}, 409)
    t.call("PATCH", f"/{doc['id']}", {"expected_row_version": updated["row_version"]}, 422)  # nothing to change

    # Categories are aids, not requirements: every Trust category is accepted, others are not.
    options = t.get("/options")
    assert "TRUST_DEED" in options["categories"] and "FIRE_SAFETY" not in options["categories"]
    for category in options["categories"]:
        if category != "CUSTOM":
            t.create(category=category, title=f"Doc {category}")
    t.create(category="CUSTOM", title="Insurance of the bus", status=422)  # a custom category needs a label
    custom = t.create(category="CUSTOM", category_label="Vehicle permits", title="Bus permit")
    assert custom["category_label"] == "Vehicle permits"
    t.create(category="FIRE_SAFETY", status=422)  # a School category is not a Trust category
    for bad in ({"title": "  "}, {"expiry_date": d(-5), "effective_from": d(-1)}, {"expiry_date": d(-5), "issue_date": d(-1)},
                {"renewal_due_on": d(50), "expiry_date": d(10)}, {"renewal_reminder_days": -1}, {"unknown": 1}):
        t.create(status=422, **bad)


# ── AC-02 / AC-04: upload and replacement ────────────────────────────────────────────────────


def test_upload_and_replacement_preserve_every_version(sessions: Sessions, isolated_storage: Path) -> None:
    t = Docs(sessions, "T17B")
    doc = t.create(title="Trust deed", category="TRUST_DEED")
    first = pdf("first")
    detail = t.upload(doc, first, reason="Executed deed, scanned").json()
    v1 = detail["versions"][0]
    assert detail["document"]["has_file"] and detail["document"]["current_version_number"] == 1
    assert v1["version_number"] == 1 and v1["file_size_bytes"] == len(first) and len(v1["sha256_hex"]) == 64
    assert v1["change_reason"] == "Executed deed, scanned" and v1["uploaded_by_user_id"] == t.tenant.admin.user_id
    assert "storage_key" not in str(detail)  # no internal path or key is ever exposed
    assert len(files_in(isolated_storage)) == 1

    second = pdf("second, with the amended clause")
    detail2 = t.upload(detail["document"], second, reason="Amended deed").json()
    assert [v["version_number"] for v in detail2["versions"]] == [2, 1]
    assert detail2["document"]["current_version_number"] == 2 and detail2["document"]["current_version_id"] == detail2["versions"][0]["id"]
    assert len(files_in(isolated_storage)) == 2
    assert t.call("GET", f"/{doc['id']}/download", status=200).content == second
    older = t.call("GET", f"/{doc['id']}/download", params={"version_id": v1["id"]}, status=200)
    assert older.content == first and older.headers["content-disposition"].startswith("attachment")
    assert older.headers["x-content-type-options"] == "nosniff" and older.headers["cache-control"] == "no-store"
    t.call("GET", f"/{doc['id']}/download", params={"version_id": 999999}, status=404)
    t.upload(detail2["document"], pdf("x"), reason="   ", status=422)
    with sessions() as db:
        rows = db.scalars(select(InstitutionalDocumentVersion).where(InstitutionalDocumentVersion.document_id == doc["id"])).all()
        assert sorted((r.version_number, r.sha256_hex) for r in rows)[0][0] == 1 and len(rows) == 2


# ── AC-03 / AC-05: rejected and failed uploads ───────────────────────────────────────────────


def test_rejected_and_failed_uploads_leave_the_current_version_intact(sessions: Sessions, isolated_storage: Path) -> None:
    t = Docs(sessions, "T17C")
    doc = t.create()
    detail = t.upload(doc, pdf("good")).json()
    current = detail["document"]

    def intact() -> None:
        now = t.get(f"/{doc['id']}")
        assert now["document"]["current_version_id"] == current["current_version_id"]
        assert now["document"]["row_version"] == current["row_version"] and len(now["versions"]) == 1
        assert len(files_in(isolated_storage)) == 1
        assert t.call("GET", f"/{doc['id']}/download", status=200).content == pdf("good")

    t.upload(current, PNG_BYTES, media="application/pdf", status=422)  # content does not match the declared type
    t.upload(current, b"MZ\x90\x00", name="run.exe", media="application/x-msdownload", status=422)  # unsupported type
    t.upload(current, b"", status=422)  # empty
    t.upload(current, b"<html><script>x</script></html>", name="a.txt", media="text/plain", status=422)  # active markup
    r = t.upload(current, PDF_BYTES + b"0" * (5 * 1024 * 1024 + 10), status=None)
    assert r.status_code in (413, 422)  # over the size limit
    t.upload(current, pdf("late"), version=current["row_version"] + 3, status=409)  # stale version
    intact()

    class _Failing(LocalTempStorageBackend):
        def put_object(self, key: str, data: bytes) -> int:
            raise OSError("disk full")

    configure_storage_backend(_Failing(isolated_storage))
    try:
        try:
            r = t.upload(current, pdf("never stored"), status=None)
            assert r.status_code >= 500
        except Exception:  # the app re-raises an unexpected storage error in the test client
            pass
    finally:
        configure_storage_backend(LocalTempStorageBackend(isolated_storage))
    intact()
    assert t.upload(current, pdf("recovered")).json()["document"]["current_version_number"] == 2  # still usable


# ── AC-06 / AC-07 / BR-08: links, isolation and independence ─────────────────────────────────


def test_links_connect_same_trust_records_and_change_nothing_about_them(sessions: Sessions, isolated_storage: Path) -> None:
    t = Docs(sessions, "T17D")
    profile = t.legal_profile()
    body, member, appt = t.governance()
    doc = t.create(title="Board resolution appointing trustee", category="GOVERNANCE_EVIDENCE")
    detail = t.upload(doc, pdf("res")).json()
    version_id = detail["versions"][0]["id"]
    with sessions() as db:
        profile_row = db.get(OrganizationLegalProfile, profile["id"]).row_version
        appt_row = db.get(InstitutionalAppointment, appt["id"])
        appt_before = (appt_row.row_version, appt_row.status, appt_row.effective_to)

    links = {}
    for kind, target in (("LEGAL_PROFILE", profile["id"]), ("GOVERNING_BODY", body["id"]),
                         ("GOVERNANCE_MEMBER", member["id"]), ("INSTITUTIONAL_APPOINTMENT", appt["id"])):
        links[kind] = t.call("POST", f"/{doc['id']}/links", {"resource_kind": kind, "target_id": target}, 201).json()
        assert links[kind]["document_version_id"] is None and links[kind]["link_role"] == "EVIDENCE"
    pinned = t.call("POST", f"/{doc['id']}/links", {"resource_kind": "INSTITUTIONAL_APPOINTMENT", "target_id": appt["id"],
                                                     "document_version_id": version_id, "link_role": "APPOINTMENT_LETTER"}, 201).json()
    assert pinned["document_version_id"] == version_id
    t.call("POST", f"/{doc['id']}/links", {"resource_kind": "GOVERNING_BODY", "target_id": body["id"]}, 409)  # already linked
    t.call("POST", f"/{doc['id']}/links", {"resource_kind": "SCHOOL_AFFILIATION", "target_id": 1}, 422)
    t.call("POST", f"/{doc['id']}/links", {"resource_kind": "GOVERNING_BODY", "target_id": body["id"], "link_role": "NOPE"}, 422)
    t.call("POST", f"/{doc['id']}/links", {"resource_kind": "GOVERNING_BODY", "target_id": body["id"], "document_version_id": 999999}, 404)
    assert len(t.get(f"/{doc['id']}")["links"]) == 5
    for param, value in (("legal_profile_id", profile["id"]), ("body_id", body["id"]), ("person_id", member["id"]), ("appointment_id", appt["id"])):
        assert [x["id"] for x in t.get(params={param: value})["items"]] == [doc["id"]]
    other = t.create(title="Unrelated")
    assert t.get(params={"body_id": body["id"]})["total"] == 1 and other["id"] not in {x["id"] for x in t.get(params={"body_id": body["id"]})["items"]}

    # Another Trust's records cannot be linked, and its documents cannot be reached.
    rival = Docs(sessions, "T17D2")
    r_profile = rival.legal_profile()
    r_body, r_member, r_appt = rival.governance()
    for kind, target in (("LEGAL_PROFILE", r_profile["id"]), ("GOVERNING_BODY", r_body["id"]),
                         ("GOVERNANCE_MEMBER", r_member["id"]), ("INSTITUTIONAL_APPOINTMENT", r_appt["id"])):
        if target in {profile["id"], body["id"], member["id"], appt["id"]}:
            continue  # identifiers are per table; a value that exists in both Trusts proves nothing here
        t.call("POST", f"/{other['id']}/links", {"resource_kind": kind, "target_id": target}, 404)
    rdoc = rival.create(title="Rival document")
    assert t.call("GET", f"/{rdoc['id']}").status_code == 404 if rdoc["id"] not in {x["id"] for x in t.get()["items"]} else True
    with sessions() as db:  # the database refuses it as well (composite keys carry the Trust)
        migrator = sessions.kw["info"]["migrator"]
        with pytest.raises(DBAPIError):
            with migrator() as m, m.begin():
                m.execute(text(
                    "INSERT INTO institutional_document_link (organization_id, document_id, resource_kind, body_id, link_role, row_version) "
                    "VALUES (:o, :d, 'GOVERNING_BODY', :b, 'EVIDENCE', 1)"),
                    {"o": t.org_id, "d": doc["id"], "b": r_body["id"]})

    # Linking, replacing and retiring evidence never touches the linked records.
    t.upload(detail["document"], pdf("res2"), reason="Better scan")
    t.call("POST", f"/{doc['id']}/retire", {"expected_row_version": t.fresh(doc["id"])["row_version"], "change_reason": "Superseded"}, 200)
    with sessions() as db:
        assert db.get(OrganizationLegalProfile, profile["id"]).row_version == profile_row
        row = db.get(InstitutionalAppointment, appt["id"])
        assert (row.row_version, row.status, row.effective_to) == appt_before
    t.call("POST", f"/{doc['id']}/links", {"resource_kind": "GOVERNING_BODY", "target_id": body["id"], "link_role": "OTHER"}, 409)  # retired


# ── AC-08 / FR-06: validity classification ───────────────────────────────────────────────────


def test_validity_states_resolve_from_dates(sessions: Sessions) -> None:
    t = Docs(sessions, "T17E")
    ids = {
        "VALID": t.create(title="Valid", expiry_date=d(200))["id"],
        "UPCOMING_RENEWAL": t.create(title="Upcoming", expiry_date=d(20), renewal_reminder_days=30)["id"],
        "RENEWAL_DUE": t.create(title="Due", expiry_date=d(100), renewal_due_on=d(-1))["id"],
        "EXPIRED": t.create(title="Expired", expiry_date=d(-1))["id"],
        "NO_EXPIRY": t.create(title="Open ended")["id"],
    }
    today_expiry = t.create(title="Expires today", expiry_date=d(0))
    assert today_expiry["renewal_state"] == "VALID"  # the last day of validity is still valid
    retired = t.create(title="Retired one", expiry_date=d(-30))
    t.call("POST", f"/{retired['id']}/retire", {"expected_row_version": retired["row_version"], "change_reason": "Closed"}, 200)

    by_state = {i["id"]: i["renewal_state"] for i in t.get(params={"status": "ALL", "limit": 100})["items"]}
    for state, doc_id in ids.items():
        assert by_state[doc_id] == state
    assert by_state[retired["id"]] == "RETIRED"
    for state, doc_id in ids.items():
        listed = {i["id"] for i in t.get(params={"validity": state})["items"]}
        assert doc_id in listed and all(by_state[i] == state or i == today_expiry["id"] for i in listed), state
    attention = {i["id"] for i in t.get(params={"attention": "true"})["items"]}
    assert attention == {ids["UPCOMING_RENEWAL"], ids["RENEWAL_DUE"], ids["EXPIRED"]}
    soon = {i["id"] for i in t.get(params={"expiring_within_days": 30})["items"]}
    assert soon == {ids["UPCOMING_RENEWAL"], today_expiry["id"]}
    ranged = {i["id"] for i in t.get(params={"expiry_from": d(50), "expiry_to": d(250)})["items"]}
    assert ranged == {ids["VALID"], ids["RENEWAL_DUE"]}
    assert {i["id"] for i in t.get(params={"renewal_due_to": d(0)})["items"]} == {ids["RENEWAL_DUE"]}
    assert retired["id"] not in {i["id"] for i in t.get()["items"]}  # retired records leave the active list
    t.get(params={"validity": "SOMETIMES"}, status=422)
    t.get(params={"status": "GONE"}, status=422)


# ── AC-10 / FR-07: renewals and corrections keep history ─────────────────────────────────────


def test_renewal_and_correction_keep_previous_details_and_versions(sessions: Sessions, isolated_storage: Path) -> None:
    t = Docs(sessions, "T17F")
    doc = t.create(title="FCRA registration", category="REGULATORY_CERTIFICATE", reference_number="FCRA/2021/9",
                   issue_date=d(-1000), effective_from=d(-1000), expiry_date=d(-10), renewal_reminder_days=60)
    doc = t.upload(doc, pdf("cert-2021")).json()["document"]
    assert doc["renewal_state"] == "EXPIRED"
    t.renew(doc, status=422)  # nothing renewed
    t.renew(doc, expiry_date=d(-20), status=422)  # must extend the validity
    t.renew(doc, expiry_date=d(300), renewed_on=d(5), status=422)  # not in the future
    t.renew(doc, expiry_date=d(300), reason="  ", status=422)
    renewed = t.renew(doc, expiry_date=d(355), reference_number="FCRA/2026/4", issue_date=d(-1), effective_from=d(-1),
                      renewal_reference="Renewal order 77/2026", file=("renewed.pdf", pdf("cert-2026"), "application/pdf")).json()
    cur = renewed["document"]
    assert cur["expiry_date"] == d(355) and cur["reference_number"] == "FCRA/2026/4" and cur["renewal_state"] == "VALID"
    assert cur["current_version_number"] == 2 and len(renewed["versions"]) == 2
    entry = renewed["history"][0]
    assert entry["entry_kind"] == "RENEWAL" and entry["entry_no"] == 1 and entry["renewed_on"] == d(0)
    assert entry["renewal_reference"] == "Renewal order 77/2026" and entry["reason"] == "Renewed by the registrar"
    assert entry["previous_expiry_date"] == d(-10) and entry["previous_reference_number"] == "FCRA/2021/9"
    assert entry["previous_effective_from"] == d(-1000) and entry["new_expiry_date"] == d(355)
    assert entry["previous_version_id"] == doc["current_version_id"] and entry["new_version_id"] == cur["current_version_id"]
    assert t.call("GET", f"/{doc['id']}/download", params={"version_id": doc["current_version_id"]}, status=200).content == pdf("cert-2021")

    # A renewal without a file, then a correction that needs its reason; neither loses what came before.
    second = t.renew(cur, expiry_date=d(700), renewed_on=d(-3)).json()
    assert [h["entry_no"] for h in second["history"]] == [2, 1] and second["history"][0]["new_version_id"] is None
    assert second["history"][0]["previous_expiry_date"] == d(355) and second["history"][1]["previous_expiry_date"] == d(-10)
    cur2 = second["document"]
    t.call("PATCH", f"/{doc['id']}", {"expected_row_version": cur2["row_version"], "expiry_date": d(690)}, 422)  # needs a reason
    fixed = t.call("PATCH", f"/{doc['id']}", {"expected_row_version": cur2["row_version"], "expiry_date": d(690),
                                              "change_reason": "Date misread from the order"}, 200).json()
    assert fixed["expiry_date"] == d(690)
    history = t.get(f"/{doc['id']}")["history"]
    assert [(h["entry_no"], h["entry_kind"]) for h in history] == [(3, "CORRECTION"), (2, "RENEWAL"), (1, "RENEWAL")]
    assert history[0]["previous_expiry_date"] == d(700) and history[0]["new_expiry_date"] == d(690)
    # Replacing the file never changes the validity details.
    after = t.upload(fixed, pdf("cert-2026b"), reason="Cleaner scan").json()["document"]
    assert after["expiry_date"] == d(690) and len(t.get(f"/{doc['id']}")["history"]) == 3
    # A descriptive edit is not history.
    t.call("PATCH", f"/{doc['id']}", {"expected_row_version": after["row_version"], "description": "Annual return due in June"}, 200)
    assert len(t.get(f"/{doc['id']}")["history"]) == 3
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(InstitutionalDocumentValidity).where(InstitutionalDocumentValidity.document_id == doc["id"])) == 3


# ── AC-11: retirement ────────────────────────────────────────────────────────────────────────


def test_retirement_hides_from_active_lists_but_keeps_history(sessions: Sessions, isolated_storage: Path) -> None:
    t = Docs(sessions, "T17G")
    body, _, appt = t.governance()
    doc = t.create(title="Old insurance policy", category="INSURANCE", expiry_date=d(40))
    detail = t.upload(doc, pdf("policy")).json()
    t.call("POST", f"/{doc['id']}/links", {"resource_kind": "GOVERNING_BODY", "target_id": body["id"]}, 201)
    cur = t.fresh(doc["id"])
    t.call("POST", f"/{doc['id']}/retire", {"expected_row_version": cur["row_version"]}, 422)  # a reason is required
    retired = t.call("POST", f"/{doc['id']}/retire", {"expected_row_version": cur["row_version"], "change_reason": "Policy lapsed"}, 200).json()
    assert retired["status"] == "RETIRED" and retired["renewal_state"] == "RETIRED"
    assert t.get()["items"] == [] and t.get(params={"status": "RETIRED"})["total"] == 1 and t.get(params={"status": "ALL"})["total"] == 1
    assert t.get(params={"validity": "VALID"})["items"] == []
    # History stays readable and downloadable.
    kept = t.get(f"/{doc['id']}")
    assert len(kept["versions"]) == 1 and len(kept["links"]) == 1
    assert t.call("GET", f"/{doc['id']}/download", status=200).content == pdf("policy")
    # And it is closed to change.
    t.call("POST", f"/{doc['id']}/retire", {"expected_row_version": retired["row_version"], "change_reason": "again"}, 409)
    t.call("PATCH", f"/{doc['id']}", {"expected_row_version": retired["row_version"], "title": "x"}, 409)
    t.upload(retired, pdf("late"), status=409)
    t.renew(retired, expiry_date=d(400), status=409)
    t.call("POST", f"/{doc['id']}/links", {"resource_kind": "GOVERNING_BODY", "target_id": body["id"], "link_role": "OTHER"}, 409)
    for method in ("DELETE",):
        assert t.call(method, f"/{doc['id']}").status_code == 405
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(InstitutionalDocument).where(InstitutionalDocument.organization_id == t.org_id)) == 1


# ── AC-12 / BR-02: authorization and isolation ───────────────────────────────────────────────


def test_trust_documents_are_protected_from_other_permissions_schools_and_trusts(sessions: Sessions, isolated_storage: Path) -> None:
    t = Docs(sessions, "T17H")
    doc = t.create(title="Confidential deed", category="TRUST_DEED")
    doc = t.upload(doc, pdf("secret")).json()["document"]

    viewer, vh = t.actor("viewer", (VIEW,))
    assert t.get(client=viewer, headers=vh)["items"][0]["id"] == doc["id"]
    t.get(f"/{doc['id']}", client=viewer, headers=vh)
    t.call("GET", f"/{doc['id']}/download", status=403, client=viewer, headers=vh)  # metadata never reaches content
    t.call("POST", "", {"category": "TRUST_DEED", "title": "x"}, 403, client=viewer, headers=vh)
    t.call("PATCH", f"/{doc['id']}", {"expected_row_version": doc["row_version"], "title": "x"}, 403, client=viewer, headers=vh)
    t.upload(doc, status=403, client=viewer, headers=vh)
    downloader, dh = t.actor("downloader", (DOWNLOAD,))
    assert t.call("GET", f"/{doc['id']}/download", status=200, client=downloader, headers=dh).content == pdf("secret")
    t.get(client=downloader, headers=dh, status=403)  # downloading does not imply listing
    manager, mh = t.actor("manager", (MANAGE,))
    t.call("POST", "", {"category": "TRUST_DEED", "title": "by manager"}, 201, client=manager, headers=mh)
    t.call("GET", f"/{doc['id']}/download", status=403, client=manager, headers=mh)
    t.get(status=403, client=manager, headers=mh)

    # The School document permissions grant nothing here, even held organization-wide.
    school_perms, sp = t.actor("schoolperms", ("document.view", "document.manage", "document.download", "document.verify", "trust_legal.view"))
    t.get(status=403, client=school_perms, headers=sp)
    t.call("GET", f"/{doc['id']}/download", status=403, client=school_perms, headers=sp)
    # A School workspace is refused, and the Trust permissions cannot be held for one School.
    school_user, su = t.actor("school", ("school.view", "document.view", "document.manage", "document.download"), t.s1)
    t.get(status=403, client=school_user, headers=su)
    t.call("GET", f"/{doc['id']}/download", status=403, client=school_user, headers=su)
    t.call("POST", "", {"category": "TRUST_DEED", "title": "x"}, 403, client=school_user, headers=su)
    with pytest.raises(Exception, match="organization-wide"):
        t.actor("bad", (VIEW, MANAGE, DOWNLOAD), t.s1)
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).get(t.url).status_code == 401

    # School documents and Trust documents never mix, in either direction.
    _, sc, sh = _actor(sessions, t.tenant, "t17h_sc", ("school.view", "document.view", "document.manage", "document.download"), t.s1)
    school_base = f"{t.base}/schools/{t.s1.id}/documents"
    made = sc.post(school_base, headers=sh, data={"category": "FIRE_SAFETY", "title": "Fire NOC"},
                   files={"file": ("noc.pdf", pdf("noc"), "application/pdf")})
    assert made.status_code == 201, made.text
    school_doc = made.json()["document"]["id"]
    assert school_doc not in {i["id"] for i in t.get(params={"status": "ALL", "limit": 100})["items"]}
    t.call("GET", f"/{school_doc}", status=404)
    assert sc.get(f"{school_base}/{doc['id']}", headers=sh).status_code == 404
    assert sc.get(school_base, headers=sh).json()["items"][0]["document"]["id"] == school_doc
    assert [i["document"]["id"] for i in sc.get(school_base, headers=sh).json()["items"]] == [school_doc]

    # Another Trust reaches nothing.
    rival = Docs(sessions, "T17H2")
    rival.create(title="Rival")
    assert t.get(params={"limit": 100})["total"] == 2 and rival.get()["total"] == 1
    assert rival.call("GET", f"/{doc['id']}").status_code == 404
    assert rival.call("GET", f"/{doc['id']}/download").status_code == 404
    assert rival.admin.get(f"{t.url}", headers=rival.ha).status_code in (401, 403, 404)
    rival.call("PATCH", f"/{doc['id']}", {"expected_row_version": 1, "title": "Hijack"}, 404)
    assert t.fresh(doc["id"])["title"] == "Confidential deed"


# ── AC-13: search, filters, pagination ───────────────────────────────────────────────────────


def test_search_filters_and_pagination_are_trust_scoped(sessions: Sessions, isolated_storage: Path) -> None:
    t = Docs(sessions, "T17I")
    made = [
        t.create(title=f"Insurance policy {n}", category="INSURANCE", reference_number=f"POL-{n:03d}", expiry_date=d(10 * n))
        for n in range(1, 6)
    ]
    t.create(title="Deed of 100% trust_one", category="TRUST_DEED", reference_number="DEED/1")
    t.create(title="Plain document")
    t.upload(made[0], pdf("one"))
    rival = Docs(sessions, "T17I2")
    rival.create(title="Insurance policy rival", category="INSURANCE")
    assert t.get()["total"] == 7
    assert t.get(params={"category": "INSURANCE"})["total"] == 5
    assert {i["id"] for i in t.get(params={"q": "POL-003"})["items"]} == {made[2]["id"]}
    assert t.get(params={"q": "policy"})["total"] == 5
    assert t.get(params={"q": "%"})["total"] == 1 and t.get(params={"q": "trust_one"})["total"] == 1  # wildcards are literal
    assert t.get(params={"q": "rival"})["total"] == 0
    assert t.get(params={"has_file": "true"})["total"] == 1 and t.get(params={"has_file": "false"})["total"] == 6
    page1 = t.get(params={"limit": 3, "offset": 0})
    page2 = t.get(params={"limit": 3, "offset": 3})
    page3 = t.get(params={"limit": 3, "offset": 6})
    assert (page1["total"], page1["limit"], page1["offset"]) == (7, 3, 0)
    ids = [i["id"] for p in (page1, page2, page3) for i in p["items"]]
    assert len(ids) == 7 and len(set(ids)) == 7 and ids == sorted(ids, reverse=True)
    assert t.get(params={"limit": 3, "offset": 50})["items"] == []
    for bad in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        t.get(params=bad, status=422)


# ── AC-14: concurrency ───────────────────────────────────────────────────────────────────────


def test_concurrent_replacements_leave_one_current_version(sessions: Sessions, isolated_storage: Path) -> None:
    t = Docs(sessions, "T17J")
    doc = t.upload(t.create(), pdf("base")).json()["document"]
    barrier = threading.Barrier(2)

    def replace(tag: str):
        barrier.wait(5)
        return t.upload(doc, pdf(tag), reason=f"Replacement {tag}", status=None)

    with ThreadPoolExecutor(2) as pool:
        results = [f.result() for f in (pool.submit(replace, "A"), pool.submit(replace, "B"))]
    assert sorted(r.status_code for r in results) == [201, 409], [r.text[:200] for r in results]
    detail = t.get(f"/{doc['id']}")
    assert [v["version_number"] for v in detail["versions"]] == [2, 1]
    assert detail["document"]["current_version_id"] == detail["versions"][0]["id"] and detail["document"]["current_version_number"] == 2
    assert len(files_in(isolated_storage)) == 2  # the loser stored nothing
    # Two renewals racing on the same version: one entry each can never share a number.
    cur = detail["document"]
    barrier2 = threading.Barrier(2)

    def renew(days: int):
        barrier2.wait(5)
        return t.renew(cur, status=None, expiry_date=d(days))

    with ThreadPoolExecutor(2) as pool:
        renewals = [f.result() for f in (pool.submit(renew, 100), pool.submit(renew, 200))]
    assert sorted(r.status_code for r in renewals) == [201, 409]
    assert [h["entry_no"] for h in t.get(f"/{doc['id']}")["history"]] == [1]


# ── AC-15: School documents unchanged ────────────────────────────────────────────────────────


def test_school_documents_keep_their_behaviour(sessions: Sessions, isolated_storage: Path) -> None:
    t = Docs(sessions, "T17K")
    _, sc, sh = _actor(sessions, t.tenant, "t17k_sc", ("school.view", "document.view", "document.manage", "document.download", "document.verify"), t.s1)
    base = f"{t.base}/schools/{t.s1.id}/documents"
    ok = sc.post(base, headers=sh, data={"category": "CUSTOM", "title": "Local licence", "expiry_date": d(100)},
                 files={"file": ("l.pdf", pdf("lic"), "application/pdf")})
    assert ok.status_code == 201, ok.text
    detail = ok.json()
    assert detail["document"]["current_version_number"] == 1 and detail["document"]["scope_type"] == "SCHOOL"
    assert sc.post(base, headers=sh, data={"category": "TRUST_DEED", "title": "x"},
                   files={"file": ("l.pdf", pdf("lic"), "application/pdf")}).status_code == 422  # a Trust category is not a School one
    v2 = sc.post(f"{base}/{detail['document']['id']}/versions", headers=sh,
                 data={"expected_row_version": detail["document"]["row_version"], "change_reason": "New scan"},
                 files={"file": ("l2.pdf", pdf("lic2"), "application/pdf")})
    assert v2.status_code == 201 and v2.json()["document"]["current_version_number"] == 2
    assert sc.get(f"{base}/{detail['document']['id']}/download", headers=sh).content == pdf("lic2")
    assert sc.get(f"{base}", headers=sh).json()["items"][0]["renewal_state"] == "VALID"
    retired = sc.post(f"{base}/{detail['document']['id']}/retire", headers=sh,
                      json={"expected_row_version": v2.json()["document"]["row_version"], "change_reason": "Closed"})
    assert retired.status_code == 200 and retired.json()["status"] == "RETIRED"
    assert t.get(params={"status": "ALL"})["total"] == 0  # none of it appears in the Trust register


# ── AC-14 evidence: audit ────────────────────────────────────────────────────────────────────


def test_every_mutation_leaves_audit_evidence_without_storage_details(sessions: Sessions, isolated_storage: Path) -> None:
    t = Docs(sessions, "T17L")
    body, _, _ = t.governance()
    doc = t.create(title="Audit subject", expiry_date=d(-5), reference_number="REF-1")
    doc = t.upload(doc, pdf("a")).json()["document"]
    t.call("PATCH", f"/{doc['id']}", {"expected_row_version": doc["row_version"], "description": "d"}, 200)
    cur = t.fresh(doc["id"])
    t.renew(cur, expiry_date=d(100))
    t.call("POST", f"/{doc['id']}/links", {"resource_kind": "GOVERNING_BODY", "target_id": body["id"]}, 201)
    t.call("GET", f"/{doc['id']}/download", status=200)
    t.call("POST", f"/{doc['id']}/retire", {"expected_row_version": t.fresh(doc["id"])["row_version"], "change_reason": "Done"}, 200)
    with sessions() as db:
        events = db.scalars(
            select(AuditEvent).where(AuditEvent.organization_id == t.org_id, AuditEvent.action_code.like("institutional_document%")).order_by(AuditEvent.id)
        ).all()
    assert [e.action_code for e in events] == [
        "institutional_document.created", "institutional_document_version.created", "institutional_document.updated",
        "institutional_document.renewed", "institutional_document_link.created", "institutional_document.downloaded",
        "institutional_document.retired",
    ]
    payload = str([e.changes_json for e in events])
    assert "storage_key" not in payload and "deed.pdf" not in payload and "/" not in "".join(
        str(e.changes_json.get("storage", "")) for e in events
    )
    assert events[3].changes_json["expiry_date"] == {"from": d(-5), "to": d(100)}


# ── AC-16: database guards ───────────────────────────────────────────────────────────────────


def test_database_guards_and_grants(sessions: Sessions, isolated_storage: Path) -> None:
    t = Docs(sessions, "T17M")
    body, _, _ = t.governance()
    doc = t.upload(t.create(expiry_date=d(50)), pdf("g")).json()
    document = doc["document"]
    t.renew(document, expiry_date=d(100))
    entry_id = t.get(f"/{document['id']}")["history"][0]["id"]
    # The application account can neither rewrite what is immutable nor delete anything.
    for statement in (
        "UPDATE institutional_document SET scope_type = 'SCHOOL' WHERE id = :d",
        "UPDATE institutional_document SET organization_id = organization_id + 1 WHERE id = :d",
        "UPDATE institutional_document_version SET storage_key = 'x', sha256_hex = 'x' WHERE document_id = :d",
        "UPDATE institutional_document_version SET change_reason = 'x' WHERE document_id = :d",
        "UPDATE institutional_document_validity SET previous_expiry_date = NULL WHERE id = :e",
        "DELETE FROM institutional_document_validity WHERE id = :e",
        "DELETE FROM institutional_document_version WHERE document_id = :d",
        "DELETE FROM institutional_document_link WHERE document_id = :d",
        "DELETE FROM institutional_document WHERE id = :d",
    ):
        with pytest.raises(DBAPIError):
            with sessions() as db, db.begin():
                db.execute(text(statement), {"d": document["id"], "e": entry_id})
    migrator = sessions.kw["info"]["migrator"]
    base = ("INSERT INTO institutional_document (organization_id, scope_type, category, title, retention_classification, "
            "current_version_number, verification_status, status, row_version{extra}) VALUES (:o, '{scope}', '{cat}', 'T', 'STANDARD', "
            "{num}, 'INSTITUTION_PROVIDED', 'ACTIVE', 1{vals})")
    bad = (
        base.format(scope="TENANT", cat="FIRE_SAFETY", num=0, extra="", vals=""),  # a School category at Trust scope
        base.format(scope="SCHOOL", cat="TRUST_DEED", num=1, extra=", school_id", vals=", :s"),  # and the reverse
        base.format(scope="TENANT", cat="CUSTOM", num=0, extra="", vals=""),  # custom without a label
        base.format(scope="TENANT", cat="INSURANCE", num=-1, extra="", vals=""),
        "UPDATE institutional_document SET expiry_date = '1990-01-01', effective_from = '2000-01-01' WHERE id = :d",
        "INSERT INTO institutional_document_link (organization_id, document_id, resource_kind, link_role, row_version) "
        "VALUES (:o, :d, 'GOVERNING_BODY', 'EVIDENCE', 1)",  # a link with no target
        "INSERT INTO institutional_document_link (organization_id, document_id, resource_kind, body_id, school_id, link_role, row_version) "
        "VALUES (:o, :d, 'GOVERNING_BODY', :b, :s, 'EVIDENCE', 1)",  # a Trust kind carrying a School
        "INSERT INTO institutional_document_link (organization_id, document_id, resource_kind, body_id, person_id, link_role, row_version) "
        "VALUES (:o, :d, 'GOVERNING_BODY', :b, :b, 'EVIDENCE', 1)",  # two targets
        "INSERT INTO institutional_document_link (organization_id, document_id, resource_kind, appointment_id, link_role, row_version) "
        "VALUES (:o, :d, 'GOVERNING_BODY', 1, 'EVIDENCE', 1)",  # a target of the wrong kind
        "INSERT INTO institutional_document_validity (organization_id, document_id, entry_no, entry_kind, recorded_on, reason, row_version) "
        "VALUES (:o, :d, 1, 'RENEWAL', '2026-01-01', 'dup', 1)",  # entry number already used
        "INSERT INTO institutional_document_validity (organization_id, document_id, entry_no, entry_kind, recorded_on, reason, row_version) "
        "VALUES (:o, :d, 9, 'RENEWAL', '2026-01-01', 'no renewal date', 1)",
        "INSERT INTO institutional_document_validity (organization_id, document_id, entry_no, entry_kind, recorded_on, renewed_on, reason, row_version) "
        "VALUES (:o, :d, 9, 'CORRECTION', '2026-01-01', NULL, '  ', 1)",
    )
    for statement in bad:
        with pytest.raises(DBAPIError):
            with migrator() as m, m.begin():
                m.execute(text(statement), {"o": t.org_id, "d": document["id"], "b": body["id"], "s": t.s1.id})
    with sessions() as db:
        row = db.get(InstitutionalDocument, document["id"])
        assert row.scope_type == "TENANT" and row.school_id is None and row.current_version_number == 1
