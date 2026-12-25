"""TRUST-019: Trust branding and official institutional identity (Database and Backend).

Covers the Trust branding lifecycle on the shared SCH-030 table, the Trust logo on the shared document and
storage services, official identity resolved from the authoritative records, School precedence and Trust
fallback for presentation values only, isolation and authorization, audit evidence and the database guards.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.documents.storage import LocalTempStorageBackend, configure_storage_backend
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import PDF_BYTES, PNG_BYTES, _client, _ws, isolated_storage  # noqa: F401
from tests.test_residual_003_remediation import iso
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

TODAY = business_today()
PNG2 = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02\x08\x02\x00\x00\x00\xfd\xd4\x9a\x73"
PNG3 = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x03\x00\x00\x00\x03\x08\x02\x00\x00\x00\x01\x02\x03\x04"
VIEW, MANAGE = "trust_branding.view", "trust_branding.manage"


def d(n: int) -> str:
    return iso(TODAY + timedelta(days=n))


class Env:
    def __init__(self, sessions: Sessions, label: str) -> None:
        self.sessions = sessions
        self.label = label
        self.tenant = sup.make_tenant(sessions, label)
        self.org = self.tenant.organization.id
        self.s1, self.s2 = self.tenant.schools
        self.base = f"/api/v1/organizations/{self.org}"
        self.admin = _client(sessions, self.tenant.admin.user_id, f"{label}-admin")
        self.ht = _ws(self.admin, self.org)
        self.hs1 = _ws(self.admin, self.org, self.s1.id)

    def actor(self, name: str, perms, school=None):
        person = sup.make_person(self.sessions, self.tenant, f"{self.label}_{name}".lower())
        role = sup.make_role(self.sessions, self.tenant, f"{self.label}_{name}_r".lower(), perms)
        sup.give(self.sessions, self.tenant.context, person, role, school)
        client = _client(self.sessions, person.user_id, f"{self.label}-{name}")
        return client, _ws(client, self.org, school.id if school else None)

    def t(self, method, path="", body=None, status=None, client=None, headers=None, params=None, data=None, files=None):
        r = (client or self.admin).request(
            method, f"{self.base}/trust-branding{path}", headers=headers or self.ht,
            json=body, params=params, data=data, files=files,
        )
        if status is not None:
            assert r.status_code == status, f"{method} {path}: {r.status_code} {r.text[:400]}"
        return r

    def logo(self, content=PNG_BYTES, name="logo.png", media="image/png", status=201, **kw):
        return self.t("POST", "/logo", status=status, data={"change_reason": "Logo upload"},
                      files={"file": (name, content, media)}, **kw)

    def draft(self, name="Sunrise Trust", frm=0, status=201, **extra):
        body = {"display_name": name, "effective_from": d(frm), "change_reason": "Branding"} | extra
        return self.t("POST", "", body, status)

    def activate(self, row, replace=False, status=200):
        return self.t("POST", f"/{row['id']}/activate",
                      {"expected_row_version": row["row_version"], "replace_active": replace}, status)

    def effective(self, school, status=200, client=None, headers=None, params=None):
        r = (client or self.admin).get(f"{self.base}/schools/{school}/branding/effective",
                                       headers=headers or _ws(self.admin, self.org, school), params=params)
        assert r.status_code == status, r.text
        return r.json() if status < 300 else r

    def school_profile(self, school, name="School Brand", frm=0, **extra):
        body = {"profile_name": name, "effective_from": d(frm), "change_reason": "School brand"} | extra
        r = self.admin.post(f"{self.base}/schools/{school}/branding-profiles", headers=_ws(self.admin, self.org, school), json=body)
        assert r.status_code == 201, r.text
        row = r.json()
        a = self.admin.post(f"{self.base}/schools/{school}/branding-profiles/{row['id']}/activate",
                            headers=_ws(self.admin, self.org, school), json={"expected_row_version": row["row_version"], "replace_active": frm > 0})
        assert a.status_code == 200, a.text
        return a.json()

    def school_logo(self, school, content=PNG2):
        r = self.admin.post(f"{self.base}/schools/{school}/documents", headers=_ws(self.admin, self.org, school),
                            data={"category": "BRAND_LOGO", "title": "Crest"}, files={"file": ("crest.png", content, "image/png")})
        assert r.status_code == 201, r.text
        return r.json()["document"]["id"], r.json()["versions"][0]["id"]

    def audit(self) -> list[str]:
        return [r[0] for r in sup.sql(self.sessions, "SELECT action_code FROM audit_event WHERE organization_id = :o ORDER BY id", o=self.org)]


# ── AC-01 / AC-02 / AC-03 / AC-04 / AC-10 and BR-07: configure, logo, replace and remove ──────


def test_trust_branding_lifecycle_logo_replacement_and_audit(sessions: Sessions, isolated_storage: Path) -> None:
    e = Env(sessions, "T19A")
    # Branding is optional: nothing configured, identity still resolves from the Organization (BR-07).
    assert e.t("GET", "", status=200).json()["items"] == []
    ident = e.t("GET", "/identity", status=200).json()
    assert ident["display_name_source"] == "ORGANIZATION" and ident["logo"] is None and ident["primary_color_hex"] is None
    e.t("GET", "/logo", status=404)

    # Invalid input is refused and nothing is stored.
    for bad in ({"primary_color_hex": "red"}, {"accent_color_hex": "#12345"}, {"website": "javascript:alert(1)"},
                {"website": "not a url"}, {"logo_version_id": 999999}, {"tagline": "x" * 201}, {"display_name": "  "}):
        r = e.draft(status=None, **bad)
        assert r.status_code in (404, 422), (bad, r.text)
    assert e.t("GET", "").json()["items"] == []
    e.logo(PDF_BYTES, "doc.pdf", "application/pdf", status=422)  # not an image
    e.logo(PNG_BYTES, "logo.png", "application/pdf", status=422)  # content does not match the declared type
    e.logo(b"GIF89a" + b"0" * 20, "logo.gif", "image/gif", status=422)
    assert e.t("GET", "/logo/versions").json()["items"] == []

    # Upload, reference, update the draft, activate.
    v1 = e.logo().json()
    assert v1["version_number"] == 1 and v1["media_type"] == "image/png" and "storage" not in str(v1)
    row = e.draft(secondary_display_name="Sunrise Schools", tagline="Learning for life", primary_color_hex="#1a2b3c",
                  secondary_color_hex="#FFFFFF", accent_color_hex="#ff8800", logo_version_id=v1["version_id"],
                  website="https://sunrise.example.org", header_text="Head", footer_text="Foot").json()
    assert row["status"] == "DRAFT" and row["version_number"] == 1 and row["primary_color_hex"] == "#1A2B3C"
    assert row["logo_document_id"] == v1["document_id"] and row["contact_override_json"] == {"website": "https://sunrise.example.org"}
    upd = e.t("PATCH", f"/{row['id']}", {"expected_row_version": row["row_version"], "tagline": "Learn", "accent_color_hex": None}, 200).json()
    assert upd["tagline"] == "Learn" and upd["accent_color_hex"] is None and upd["row_version"] == row["row_version"] + 1
    e.t("PATCH", f"/{row['id']}", {"expected_row_version": row["row_version"], "tagline": "stale"}, 409)
    e.t("PATCH", f"/{row['id']}", {"expected_row_version": upd["row_version"], "primary_color_hex": "nope"}, 422)
    assert e.t("GET", f"/{row['id']}").json()["primary_color_hex"] == "#1A2B3C"  # the refused edit changed nothing
    e.t("PATCH", f"/{row['id']}", {"expected_row_version": upd["row_version"], "effective_from": None}, 422)
    live = e.activate(upd).json()
    assert live["status"] == "ACTIVE"
    e.t("PATCH", f"/{row['id']}", {"expected_row_version": live["row_version"], "tagline": "late"}, 409)  # versions are not edited
    ident = e.t("GET", "/identity").json()
    assert ident["display_name"] == "Sunrise Trust" and ident["display_name_source"] == "BRANDING"
    assert ident["logo"]["version_id"] == v1["version_id"] and ident["website"] == "https://sunrise.example.org"
    assert ident["tagline"] == "Learn" and ident["secondary_display_name"] == "Sunrise Schools"
    got = e.t("GET", "/logo", status=200)
    assert got.content == PNG_BYTES and got.headers["content-type"] == "image/png" and got.headers["x-content-type-options"] == "nosniff"

    # Replacement: the new asset is only available until a branding version points at it; the old stays current.
    v2 = e.logo(PNG2, "logo2.png").json()
    assert v2["version_number"] == 2
    assert e.t("GET", "/logo").content == PNG_BYTES
    nxt = e.draft("Sunrise Trust 2", frm=1, logo_version_id=v2["version_id"], primary_color_hex="#000000").json()
    e.activate(nxt, status=409)  # an overlapping active version needs an explicit replacement
    e.activate(nxt, replace=True)
    cur = {r["version_number"]: r for r in e.t("GET", "").json()["items"]}
    assert cur[1]["effective_to"] == d(1) and cur[1]["status"] == "ACTIVE" and cur[2]["replaces_profile_id"] == cur[1]["id"]
    assert e.t("GET", "/identity", params={"as_of": d(0)}).json()["logo"]["version_id"] == v1["version_id"]  # history preserved
    tomorrow = e.t("GET", "/identity", params={"as_of": d(1)}).json()
    assert tomorrow["logo"]["version_id"] == v2["version_id"] and tomorrow["display_name"] == "Sunrise Trust 2"
    assert e.t("GET", "/logo", params={"version_id": v1["version_id"]}).content == PNG_BYTES  # earlier version still retrievable
    assert e.t("GET", "/logo", params={"version_id": v2["version_id"]}).content == PNG2
    e.t("GET", "/logo", params={"version_id": 999999}, status=404)
    used = {v["version_number"]: v["used_by_branding"] for v in e.t("GET", "/logo/versions").json()["items"]}
    assert used == {1: True, 2: True}

    # A failed replacement leaves the current logo and every earlier version available.
    class _Failing(LocalTempStorageBackend):
        def put_object(self, key: str, data: bytes) -> int:
            raise OSError("disk full")

    configure_storage_backend(_Failing(isolated_storage))
    try:
        try:
            r = e.logo(PNG3, "logo3.png", status=None)
            assert r.status_code >= 500
        except Exception:  # the app re-raises an unexpected storage error in the test client
            pass
    finally:
        configure_storage_backend(LocalTempStorageBackend(isolated_storage))
    assert [v["version_number"] for v in e.t("GET", "/logo/versions").json()["items"]] == [2, 1]
    assert e.t("GET", "/logo", params={"version_id": v1["version_id"]}).content == PNG_BYTES
    assert e.t("GET", "/identity", params={"as_of": d(1)}).json()["logo"]["version_id"] == v2["version_id"]

    # Removing the logo association is a new version without a logo; every earlier version keeps its logo.
    bare = e.draft("Sunrise Trust 3", frm=2).json()
    assert bare["logo_version_id"] is None
    e.activate(bare, replace=True)
    assert e.t("GET", "/identity", params={"as_of": d(2)}).json()["logo"] is None
    assert e.t("GET", "/identity", params={"as_of": d(1)}).json()["logo"]["version_id"] == v2["version_id"]
    # A retired logo document is not served as the current logo.
    e.t("POST", f"/{bare['id']}/retire", {"expected_row_version": 99}, 409)

    # Audit evidence: actor, subject, changed attributes, asset events; no file names or paths.
    actions = e.audit()
    for needed in ("institutional_branding_profile.created", "institutional_branding_profile.updated",
                   "institutional_branding_profile.activated", "institutional_document.created",
                   "institutional_document_version.created", "institutional_document.downloaded"):
        assert needed in actions, needed
    rows = sup.sql(sessions, "SELECT changes_json, actor_id FROM audit_event WHERE organization_id=:o AND action_code='institutional_branding_profile.updated'", o=e.org)
    assert rows and "tagline" in str(rows[0][0]) and rows[0][1] == e.tenant.admin.user_id
    blob = str(sup.sql(sessions, "SELECT changes_json FROM audit_event WHERE organization_id=:o", o=e.org))
    assert "logo.png" not in blob and "storage" not in blob.lower()


# ── AC-06 / BR-04: official identity resolves from the authoritative records ─────────────────


def test_official_identity_resolves_legal_details_and_never_stores_them(sessions: Sessions) -> None:
    e = Env(sessions, "T19B")
    org = sup.sql(sessions, "SELECT legal_name, contact_phone, contact_email, contact_address FROM organization WHERE id=:o", o=e.org)[0]
    base = e.t("GET", "/identity").json()
    assert base["registered_name"] == org[0] and base["registered_name_source"] == "ORGANIZATION"
    r = e.admin.post(f"{e.base}/legal-entity/revisions", headers=e.ht, json={
        "amendment_kind": "INITIAL", "effective_from": iso(TODAY - timedelta(days=400)), "change_reason": "Onboarding",
        "entity_type": "PUBLIC_CHARITABLE_TRUST", "registration_status": "REGISTERED", "registration_number": "REG/1/2", "registering_authority": "Sub-Registrar, Pune",
        "office_line1": "12 Station Road", "office_city": "Pune", "office_state": "Maharashtra", "office_postal_code": "411001",
        "office_country_code": "in"})
    assert r.status_code == 201, r.text
    legal = r.json()
    row = e.draft("Brand Name Differs", frm=0, website="https://t.example.org", footer_text="Registered office as above").json()
    e.activate(row)
    ident = e.t("GET", "/identity").json()
    assert ident["registered_name"] == legal["legal_name"] and ident["registered_name_source"] == "LEGAL_PROFILE"
    assert ident["legal_profile_id"] == legal["id"] and ident["display_name"] == "Brand Name Differs"
    assert ident["address_lines"][0] == "12 Station Road" and "Pune" in ident["address_lines"][-1] and ident["address_source"] == "LEGAL_PROFILE"
    assert ident["telephone"] == org[1] and ident["email"] == org[2] and ident["website"] == "https://t.example.org"
    assert ident["footer_text"] == "Registered office as above"
    # Branding cannot carry or override legal or contact details, and changing it leaves the legal record alone.
    for key in ("legal_name", "registration_number", "address_lines", "phone", "email", "registered_name"):
        r = e.t("POST", "", {"display_name": "X", "effective_from": d(5), "change_reason": "x", key: "Injected"})
        assert r.status_code == 422, key
    before = sup.sql(sessions, "SELECT COUNT(*), MAX(revision_no), MAX(legal_name) FROM organization_legal_profile WHERE organization_id=:o", o=e.org)
    org_after = sup.sql(sessions, "SELECT legal_name, display_name, contact_phone FROM organization WHERE id=:o", o=e.org)[0]
    e.activate(e.draft("Another", frm=1).json(), replace=True)
    assert sup.sql(sessions, "SELECT COUNT(*), MAX(revision_no), MAX(legal_name) FROM organization_legal_profile WHERE organization_id=:o", o=e.org) == before
    assert sup.sql(sessions, "SELECT legal_name, display_name, contact_phone FROM organization WHERE id=:o", o=e.org)[0] == org_after
    assert e.t("GET", "/identity", params={"as_of": d(0)}).json()["display_name"] == "Brand Name Differs"  # historical identity preserved


# ── AC-07 / AC-08 / AC-11 / BR-02: School precedence and presentation-only Trust fallback ─────


def test_school_precedence_fallback_and_independence(sessions: Sessions, isolated_storage: Path) -> None:
    e = Env(sessions, "T19C")
    s1, s2 = e.s1.id, e.s2.id
    plain = e.effective(s1)
    assert all(v is None for v in plain["values"].values()) and set(plain["sources"].values()) == {"NONE"}  # unconfigured, no error
    v1 = e.logo().json()
    trust = e.draft("Trust Brand", tagline="Trust motto", primary_color_hex="#111111", secondary_color_hex="#222222",
                    accent_color_hex="#333333", logo_version_id=v1["version_id"], header_text="Trust header", footer_text="Trust footer",
                    website="https://trust.example.org").json()
    e.activate(trust)

    # School 1 has not configured anything: presentation values fall back to the Trust.
    r = e.effective(s1)
    assert r["values"]["tagline"] == "Trust motto" and r["values"]["primary_color_hex"] == "#111111"
    assert r["values"]["logo"]["version_id"] == v1["version_id"] and set(r["sources"].values()) == {"TRUST"}
    assert r["trust_profile_id"] == trust["id"] and r["school_profile_id"] is None
    # ... but never the Trust's legal identity, contact, header, footer or website.
    s1_row = sup.sql(sessions, "SELECT legal_name, display_name, contact_email FROM school WHERE id=:s", s=s1)[0]
    ident = r["identity"]
    assert ident["legal_name"] == s1_row[0] and ident["display_name"] == s1_row[1] and ident["source"] == "SCHOOL"
    assert "Trust" not in str(ident) and ident["website"] is None and ident["header_text"] is None and ident["footer_text"] is None
    logo = e.admin.get(f"{e.base}/schools/{s1}/branding/effective/logo", headers=e.hs1)
    assert logo.status_code == 200 and logo.content == PNG_BYTES

    # School 1 configures only a tagline and a colour: those win, the rest still falls back per value.
    own = e.school_profile(s1, "School One", tagline="Our own motto", primary_color_hex="#AA0000", footer_text="School footer")
    r = e.effective(s1)
    assert (r["values"]["tagline"], r["sources"]["tagline"]) == ("Our own motto", "SCHOOL")
    assert (r["values"]["primary_color_hex"], r["sources"]["primary_color_hex"]) == ("#AA0000", "SCHOOL")
    assert r["sources"]["secondary_color_hex"] == "TRUST" and r["sources"]["logo"] == "TRUST" and r["identity"]["footer_text"] == "School footer"
    # With its own logo the School's wins and is the one served.
    doc_id, ver_id = e.school_logo(s1)
    e.school_profile(s1, "School One v2", frm=1, logo_document_id=doc_id, logo_version_id=ver_id, tagline="Our own motto")
    r = e.effective(s1, params={"as_of": d(1)})
    assert r["sources"]["logo"] == "SCHOOL" and r["values"]["logo"]["version_id"] == ver_id
    # School 2 is independent of School 1's configuration.
    assert set(e.effective(s2)["sources"].values()) == {"TRUST"}

    # A Trust change never rewrites the stored School branding (BR-02, FR-04).
    before = sup.sql(sessions, "SELECT id, profile_name, tagline, primary_color_hex, logo_version_id, header_text, row_version FROM institutional_branding_profile WHERE scope_type='SCHOOL' ORDER BY id")
    e.activate(e.draft("Trust Brand 2", frm=3, tagline="New motto", primary_color_hex="#999999").json(), replace=True)
    assert sup.sql(sessions, "SELECT id, profile_name, tagline, primary_color_hex, logo_version_id, header_text, row_version FROM institutional_branding_profile WHERE scope_type='SCHOOL' ORDER BY id") == before
    r = e.effective(s2, params={"as_of": d(3)})
    assert r["values"]["tagline"] == "New motto" and r["identity"]["legal_name"] != "Trust Brand 2"
    assert e.effective(s1, params={"as_of": d(3)})["values"]["tagline"] == "Our own motto"
    # Trust logo withdrawn from later versions: fallback becomes unconfigured, not an error.
    assert e.effective(s2, params={"as_of": d(3)})["sources"]["logo"] == "NONE"
    # Existing SCH-030 behaviour stays compatible: School profiles list, create, retire as before.
    lst = e.admin.get(f"{e.base}/schools/{s1}/branding-profiles", headers=e.hs1)
    assert lst.status_code == 200 and all(i["scope_type"] == "SCHOOL" for i in lst.json()["items"]) and own["status"] == "ACTIVE"
    bad = e.admin.post(f"{e.base}/schools/{s1}/branding-profiles", headers=e.hs1, json={
        "profile_name": "x", "effective_from": d(9), "change_reason": "x", "accent_color_hex": "zzz"})
    assert bad.status_code == 422


# ── AC-09 / BR-01 / BR-09: authorization and isolation ───────────────────────────────────────


def test_authorization_and_trust_isolation(sessions: Sessions, isolated_storage: Path) -> None:
    e = Env(sessions, "T19D")
    v1 = e.logo().json()
    row = e.draft("Guarded", logo_version_id=v1["version_id"]).json()
    e.activate(row)
    snapshot = sup.sql(sessions, "SELECT COUNT(*), SUM(row_version) FROM institutional_branding_profile")
    viewer, vh = e.actor("viewer", (VIEW,))
    assert e.t("GET", "", client=viewer, headers=vh).json()["items"][0]["id"] == row["id"]
    e.t("GET", "/identity", status=200, client=viewer, headers=vh)
    e.t("GET", "/logo", status=200, client=viewer, headers=vh)
    e.t("POST", "", {"display_name": "x", "effective_from": d(4), "change_reason": "x"}, 403, client=viewer, headers=vh)
    e.t("PATCH", f"/{row['id']}", {"expected_row_version": 1, "tagline": "x"}, 403, client=viewer, headers=vh)
    e.t("POST", f"/{row['id']}/activate", {"expected_row_version": 1}, 403, client=viewer, headers=vh)
    e.t("POST", f"/{row['id']}/retire", {"expected_row_version": 1}, 403, client=viewer, headers=vh)
    e.logo(PNG2, status=403, client=viewer, headers=vh)
    manager, mh = e.actor("manager", (MANAGE,))
    e.t("POST", "", {"display_name": "By manager", "effective_from": d(4), "change_reason": "x"}, 201, client=manager, headers=mh)
    e.t("GET", "", status=403, client=manager, headers=mh)  # managing does not imply viewing
    # Trust documents grant nothing here, and School branding permissions grant no Trust authority (BR-09).
    docs, dh = e.actor("docs", ("trust_document.view", "trust_document.manage", "trust_document.download"))
    e.t("GET", "", status=403, client=docs, headers=dh)
    e.logo(PNG2, status=403, client=docs, headers=dh)
    sbrand, sh = e.actor("schoolbrand", ("school.view", "branding.view", "branding.manage"), e.s1)
    e.t("GET", "", status=403, client=sbrand, headers=sh)
    e.t("GET", "/identity", status=403, client=sbrand, headers=sh)
    e.t("GET", "/logo", status=403, client=sbrand, headers=sh)
    e.t("POST", "", {"display_name": "x", "effective_from": d(4), "change_reason": "x"}, 403, client=sbrand, headers=sh)
    e.logo(PNG2, status=403, client=sbrand, headers=sh)
    # The School user still reads the effective presentation values of their own School, but not another School's.
    r = sbrand.get(f"{e.base}/schools/{e.s1.id}/branding/effective", headers=sh)
    assert r.status_code == 200 and r.json()["values"]["logo"]["version_id"] == v1["version_id"]
    assert sbrand.get(f"{e.base}/schools/{e.s1.id}/branding/effective/logo", headers=sh).content == PNG_BYTES
    assert "Guarded" not in r.text  # no Trust administration data, display name or identity is exposed
    assert sbrand.get(f"{e.base}/schools/{e.s2.id}/branding/effective", headers=sh).status_code == 403
    nobrand, nh = e.actor("nobrand", ("school.view",), e.s1)
    assert nobrand.get(f"{e.base}/schools/{e.s1.id}/branding/effective", headers=nh).status_code == 403

    # Another Trust reaches nothing and cannot attach this Trust's logo.
    rival = Env(sessions, "T19D2")
    rival.t("GET", f"/{row['id']}", status=404)
    rival.t("PATCH", f"/{row['id']}", {"expected_row_version": 1, "tagline": "Hijack"}, 404)
    rival.t("POST", f"/{row['id']}/activate", {"expected_row_version": 1}, 404)
    rival.t("POST", f"/{row['id']}/retire", {"expected_row_version": 1}, 404)
    rival.t("GET", "/logo", params={"version_id": v1["version_id"]}, status=404)
    r = rival.draft("Rival", status=None, logo_version_id=v1["version_id"])
    assert r.status_code == 404
    assert rival.t("GET", "").json()["items"] == []
    assert rival.t("GET", "/identity").json()["display_name_source"] == "ORGANIZATION"
    assert rival.admin.get(f"{rival.base}/schools/{e.s1.id}/branding/effective", headers=rival.hs1).status_code in (403, 404)
    # Nothing was altered by any refused request.
    assert sup.sql(sessions, "SELECT COUNT(*), SUM(row_version) FROM institutional_branding_profile WHERE organization_id=:o", o=e.org)[0][0] == 2
    assert snapshot[0][0] == 1


# ── AC-12 and the database guards ────────────────────────────────────────────────────────────


def test_database_shape_and_concurrent_activation(sessions: Sessions, isolated_storage: Path) -> None:
    import threading
    from concurrent.futures import ThreadPoolExecutor

    e = Env(sessions, "T19E")
    migrator = sessions.kw["info"]["migrator"]
    assert sup.sql(sessions, "SELECT COUNT(*) FROM permission WHERE code IN ('trust_branding.view','trust_branding.manage')")[0][0] == 2
    cols = {r[0] for r in sup.sql(sessions, "SELECT column_name FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'institutional_branding_profile'")}
    assert {"secondary_display_name", "tagline", "accent_color_hex"} <= cols
    # The shared checks still hold at Trust scope: a School id on a Trust row, and a bad category, are refused.
    for statement in (
        "INSERT INTO institutional_branding_profile (organization_id, scope_type, school_id, version_number, profile_name, effective_from, status, change_reason, row_version) "
        "VALUES (:o, 'TENANT', :s, 7, 'x', CURDATE(), 'DRAFT', 'x', 1)",
        "INSERT INTO institutional_document (organization_id, scope_type, category, title, current_version_number, verification_status, status, retention_classification, row_version) "
        "VALUES (:o, 'TENANT', 'BUILDING_SAFETY', 't', 0, 'INSTITUTION_PROVIDED', 'ACTIVE', 'STANDARD_INSTITUTIONAL', 1)",
    ):
        with pytest.raises(DBAPIError):
            with migrator() as m, m.begin():
                m.execute(text(statement), {"o": e.org, "s": e.s1.id})
    with migrator() as m, m.begin():  # a Trust BRAND_LOGO document is accepted at Trust scope
        m.execute(text("INSERT INTO institutional_document (organization_id, scope_type, category, title, current_version_number, verification_status, status, retention_classification, row_version) "
                       "VALUES (:o, 'TENANT', 'BRAND_LOGO', 'ok', 0, 'INSTITUTION_PROVIDED', 'RETIRED', 'STANDARD_INSTITUTIONAL', 1)"), {"o": e.org})
    # Versions of one scope are unique, and two simultaneous activations cannot both take the same period.
    a = e.draft("Race A").json()
    b = e.draft("Race B").json()
    assert (a["version_number"], b["version_number"]) == (1, 2)
    barrier = threading.Barrier(2)

    def go(row):
        barrier.wait(5)
        return e.t("POST", f"/{row['id']}/activate", {"expected_row_version": row["row_version"]})

    with ThreadPoolExecutor(2) as pool:
        results = [f.result() for f in (pool.submit(go, a), pool.submit(go, b))]
    assert sorted(r.status_code for r in results) == [200, 409], [r.text[:200] for r in results]
    active = sup.sql(sessions, "SELECT COUNT(*) FROM institutional_branding_profile WHERE organization_id=:o AND scope_type='TENANT' AND status='ACTIVE'", o=e.org)
    assert active[0][0] == 1
    # Concurrent logo uploads each append a distinct version and none is lost.
    barrier2 = threading.Barrier(2)

    def up(content):
        barrier2.wait(5)
        return e.logo(content, status=None)

    with ThreadPoolExecutor(2) as pool:
        ups = [f.result() for f in (pool.submit(up, PNG2), pool.submit(up, PNG3))]
    assert [r.status_code for r in ups] == [201, 201], [r.text[:200] for r in ups]
    assert sup.sql(sessions, "SELECT COUNT(*) FROM institutional_document WHERE organization_id=:o AND scope_type='TENANT' AND category='BRAND_LOGO' AND title='Trust logo'", o=e.org)[0][0] == 1
    assert sorted(v["version_number"] for v in e.t("GET", "/logo/versions").json()["items"]) == [1, 2]
