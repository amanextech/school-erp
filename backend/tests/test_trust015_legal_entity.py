"""TRUST-015: Legal Entity & Registration Profile (Database and Backend).

Covers the append-only revision history, amendments and their audit evidence, applicability by
entity type (nothing is ever required by type), registration validity, statutory identifiers with
format validation and masking, Trust-level authorization, School/organization isolation, concurrency
and the insert-only database grants.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.audit.models import AuditEvent
from app.errors import Conflict
from app.legal_entity.models import OrganizationLegalProfile
from app.organizations.models import Organization
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import _client, _ws
from tests.test_residual_003_remediation import iso
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

TODAY = business_today()
LONG_AGO = TODAY - timedelta(days=4000)
VIEW, MANAGE, VERIFY = "trust_legal.view", "trust_legal.manage", "trust_legal.verify"
PAN, TAN, GSTIN = "AABCT1234F", "BLRA12345B", "29AABCT1234F1Z5"


class Legal:
    def __init__(self, sessions: Sessions, label: str) -> None:
        self.sessions = sessions
        self.tenant = sup.make_tenant(sessions, label)
        self.org_id = self.tenant.organization.id
        self.s1 = self.tenant.schools[0]
        self.url = f"/api/v1/organizations/{self.org_id}/legal-entity"
        self.admin = _client(sessions, self.tenant.admin.user_id, f"{label}-admin")
        self.ha = _ws(self.admin, self.org_id)
        self.label = label

    def actor(self, name: str, perms, school=None):
        person = sup.make_person(self.sessions, self.tenant, f"{self.label}_{name}".lower())
        role = sup.make_role(self.sessions, self.tenant, f"{self.label}_{name}_r".lower(), perms)
        sup.give(self.sessions, self.tenant.context, person, role, school)
        client = _client(self.sessions, person.user_id, f"{self.label}-{name}")
        return client, _ws(client, self.org_id, school.id if school else None)

    def post(self, path, body, status=None, client=None, headers=None):
        r = (client or self.admin).post(f"{self.url}{path}", headers=headers or self.ha, json=body)
        if status is not None:
            assert r.status_code == status, f"POST {path}: {r.status_code} {r.text}"
        return r

    def get(self, path="", status=200, client=None, headers=None):
        r = (client or self.admin).get(f"{self.url}{path}", headers=headers or self.ha)
        assert r.status_code == status, f"GET {path}: {r.status_code} {r.text}"
        return r.json() if status < 300 else r

    def initial(self, **extra) -> dict:
        body = {
            "amendment_kind": "INITIAL",
            "effective_from": iso(LONG_AGO),
            "change_reason": "Onboarding record",
            "entity_type": "PUBLIC_CHARITABLE_TRUST",
            "registration_status": "REGISTERED",
            "registration_number": "REG/2011/0042",
            "registration_date": iso(LONG_AGO),
            "registering_authority": "Sub-Registrar, Pune",
            "jurisdiction": "Maharashtra",
            "office_line1": "12 Station Road",
            "office_city": "Pune",
            "office_state": "Maharashtra",
            "office_postal_code": "411001",
            "office_country_code": "in",
        } | extra
        return self.post("/revisions", body, 201).json()

    def amend(self, current: dict, kind: str, status=201, **extra):
        body = {
            "amendment_kind": kind,
            "effective_from": iso(TODAY),
            "expected_revision_no": current["revision_no"],
            "change_reason": "Amendment under test",
        } | extra
        r = self.post("/revisions", body, status)
        return r.json()


# ── history, amendments and evidence ─────────────────────────────────────────────────────────


def test_first_statement_and_amendments_preserve_history_and_evidence(sessions: Sessions) -> None:
    t = Legal(sessions, "T15A")
    assert t.get()["current"] is None and t.get()["revision_count"] == 0
    first = t.initial()
    assert first["revision_no"] == 1 and first["status"] == "CURRENT"
    assert first["legal_name"] == t.tenant.organization.legal_name  # the one live name seeds revision 1
    assert first["office_country_code"] == "IN" and first["registration_state"] == "REGISTERED"

    renamed = t.amend(first, "NAME_CHANGE", legal_name="Sunrise Education Trust", amendment_reference="Deed amendment 7/2026")
    assert renamed["revision_no"] == 2 and renamed["legal_name"] == "Sunrise Education Trust"
    # Everything else carried over, nothing was cleared.
    assert renamed["registration_number"] == first["registration_number"] and renamed["office_city"] == "Pune"
    moved = t.amend(renamed, "ADDRESS_CHANGE", office_line1="99 Ring Road", office_city="Mumbai")
    assert moved["revision_no"] == 3

    history = t.get("/revisions")["items"]
    assert [h["revision_no"] for h in history] == [3, 2, 1]
    assert [h["status"] for h in history] == ["CURRENT", "SUPERSEDED", "SUPERSEDED"]
    # A superseded revision keeps its own recorded content and is closed on the day its successor starts.
    original = history[2]
    assert original["legal_name"] == first["legal_name"] and original["office_line1"] == "12 Station Road"
    assert original["effective_to"] == iso(TODAY) and original["row_version"] > first["row_version"]
    assert t.get()["revision_count"] == 3 and t.get()["current"]["office_city"] == "Mumbai"

    with sessions() as db:
        org = db.get(Organization, t.org_id)
        assert org.legal_name == "Sunrise Education Trust"  # the live name follows the current revision
        events = db.scalars(
            select(AuditEvent).where(
                AuditEvent.organization_id == t.org_id, AuditEvent.action_code == "organization_legal_profile.recorded"
            ).order_by(AuditEvent.id)
        ).all()
    assert [e.changes_json["revision_no"] for e in events] == [1, 2, 3]
    assert events[1].changes_json["legal_name"] == {"from": first["legal_name"], "to": "Sunrise Education Trust"}
    assert events[2].changes_json["fields_changed"] == ["office_line1", "office_city"]
    assert "REG/2011/0042" not in str([e.changes_json for e in events])


def test_legal_name_is_changed_only_by_amendment_once_a_profile_exists(sessions: Sessions) -> None:
    t = Legal(sessions, "T15B")
    org_url = f"/api/v1/organizations/{t.org_id}"
    with sessions() as db:
        row_version = db.get(Organization, t.org_id).row_version
    # Before any profile the ordinary organization update still works (existing behaviour preserved).
    r = t.admin.patch(org_url, headers=t.ha, json={"expected_row_version": row_version, "legal_name": "Early Rename Trust"})
    assert r.status_code == 200, r.text
    first = t.initial()
    assert first["legal_name"] == "Early Rename Trust"
    row_version = r.json()["row_version"]
    refused = t.admin.patch(org_url, headers=t.ha, json={"expected_row_version": row_version, "legal_name": "Sneaky Rename"})
    assert refused.status_code == 409 and "amendment" in refused.text.lower()
    # Other organization fields are untouched by the guard.
    ok = t.admin.patch(org_url, headers=t.ha, json={"expected_row_version": row_version, "display_name": "Sunrise"})
    assert ok.status_code == 200, ok.text
    with sessions() as db:
        assert db.get(Organization, t.org_id).legal_name == "Early Rename Trust"


def test_amendment_rules_are_deterministic(sessions: Sessions) -> None:
    t = Legal(sessions, "T15C")
    # The first revision must be INITIAL and cannot be future-dated.
    t.post("/revisions", {"amendment_kind": "NAME_CHANGE", "effective_from": iso(TODAY), "change_reason": "x",
                          "entity_type": "COMPANY", "registration_status": "APPLIED"}, 422)
    t.post("/revisions", {"amendment_kind": "INITIAL", "effective_from": iso(TODAY + timedelta(days=1)),
                          "change_reason": "x", "entity_type": "COMPANY", "registration_status": "APPLIED"}, 422)
    first = t.initial()
    t.post("/revisions", {"amendment_kind": "INITIAL", "effective_from": iso(TODAY), "change_reason": "again",
                          "expected_revision_no": 1}, 422)
    # Stale and missing revision numbers are refused as concurrent modification.
    t.amend(first, "RENEWAL", 409, expected_revision_no=7, registration_valid_until=iso(TODAY + timedelta(days=300)))
    t.post("/revisions", {"amendment_kind": "RENEWAL", "effective_from": iso(TODAY), "change_reason": "x",
                          "registration_valid_until": iso(TODAY + timedelta(days=300))}, 409)
    # An amendment that changes nothing, or none of the fields of its kind, is refused.
    t.amend(first, "OTHER_AMENDMENT", 422)
    t.amend(first, "NAME_CHANGE", 422, office_city="Nagpur")
    t.amend(first, "ADDRESS_CHANGE", 422, legal_name="Another Name")
    # It cannot take effect before the revision it amends, or in the future.
    t.amend(first, "RENEWAL", 422, effective_from=iso(LONG_AGO - timedelta(days=1)),
            registration_valid_until=iso(TODAY + timedelta(days=30)))
    t.amend(first, "RENEWAL", 422, effective_from=iso(TODAY + timedelta(days=2)),
            registration_valid_until=iso(TODAY + timedelta(days=30)))
    assert t.get()["revision_count"] == 1  # none of the refused attempts left a trace
    ok = t.amend(first, "RENEWAL", registration_valid_until=iso(TODAY + timedelta(days=30)), amendment_date=iso(TODAY))
    assert ok["registration_valid_until"] == iso(TODAY + timedelta(days=30)) and ok["amendment_date"] == iso(TODAY)


@pytest.mark.parametrize(
    "extra",
    [
        {"entity_type": "FAMILY_TRUST"},
        {"entity_type": "OTHER"},
        {"entity_type_other": "A described type"},
        {"registration_status": "REGISTERED", "registration_number": None},
        {"registration_status": "REGISTERED", "registering_authority": None},
        {"registration_status": "NOT_REQUIRED"},
        {"registration_status": "SOMETHING"},
        {"registration_valid_until": iso(LONG_AGO - timedelta(days=5))},
        {"registration_date": iso(TODAY + timedelta(days=3))},
        {"office_country_code": "India"},
        {"legal_name": "   "},
        {"jurisdiction": "x" * 121},
        {"office_line1": "Line\x07break"},
        {"unexpected": "field"},
    ],
)
def test_invalid_statements_are_refused_and_record_nothing(sessions: Sessions, extra: dict) -> None:
    t = Legal(sessions, "T15D")
    body = {
        "amendment_kind": "INITIAL", "effective_from": iso(LONG_AGO), "change_reason": "Test",
        "entity_type": "PUBLIC_CHARITABLE_TRUST", "registration_status": "REGISTERED",
        "registration_number": "R/1", "registration_date": iso(LONG_AGO), "registering_authority": "Registrar",
    } | extra
    r = t.post("/revisions", body)
    assert r.status_code in (400, 422), r.text
    assert t.get()["revision_count"] == 0
    with sessions() as db:
        assert db.scalar(select(func.count(OrganizationLegalProfile.id))) == 0


# ── different institutional types are not forced into Trust-specific requirements ─────────────


def test_entity_types_are_supported_without_type_specific_requirements(sessions: Sessions) -> None:
    catalogue = Legal(sessions, "T15E").get("/entity-types")
    codes = {i["code"] for i in catalogue["items"]}
    assert {"PUBLIC_CHARITABLE_TRUST", "REGISTERED_SOCIETY", "SECTION_8_COMPANY", "PROPRIETORSHIP", "OTHER"} <= codes
    assert all(set(i["suggested_identifier_types"]) <= {"TAX_PAN", "TAX_TAN", "TAX_GSTIN", "TAX_12A", "TAX_80G",
                                                        "FCRA_REG_NO", "CSR1_REG_NO"} for i in catalogue["items"])
    # A proprietorship needs no registration number and holds no identifiers at all.
    solo = Legal(sessions, "T15F")
    row = solo.post("/revisions", {
        "amendment_kind": "INITIAL", "effective_from": iso(TODAY), "change_reason": "Sole proprietor school",
        "entity_type": "PROPRIETORSHIP", "registration_status": "NOT_REQUIRED",
    }, 201).json()
    assert row["registration_number"] is None and row["registration_state"] == "NOT_REQUIRED"
    assert solo.get("/identifiers")["items"] == []
    # An entity type outside the catalogue is described, not forced into another type.
    other = Legal(sessions, "T15G")
    row = other.post("/revisions", {
        "amendment_kind": "INITIAL", "effective_from": iso(TODAY), "change_reason": "Unusual body",
        "entity_type": "OTHER", "entity_type_other": "Diocesan education board", "registration_status": "APPLIED",
    }, 201).json()
    assert row["entity_type_other"] == "Diocesan education board"
    changed = other.amend(row, "ENTITY_TYPE_CHANGE", entity_type="REGISTERED_SOCIETY", entity_type_other=None)
    assert changed["entity_type"] == "REGISTERED_SOCIETY" and changed["entity_type_other"] is None


def test_registration_validity_is_derived_from_the_school_local_date(sessions: Sessions) -> None:
    t = Legal(sessions, "T15H")
    first = t.initial(registration_valid_until=iso(TODAY - timedelta(days=1)))
    assert first["registration_status"] == "REGISTERED" and first["registration_state"] == "EXPIRED"
    assert t.get()["registration_state"] == "EXPIRED"
    renewed = t.amend(first, "RENEWAL", registration_valid_until=iso(TODAY + timedelta(days=365)))
    assert renewed["registration_state"] == "REGISTERED"
    lapsed = t.amend(renewed, "REGISTRATION_UPDATE", registration_status="LAPSED")
    assert lapsed["registration_state"] == "LAPSED"
    verified = t.post("/verify", {"expected_row_version": lapsed["row_version"], "verification_status": "EXTERNALLY_VERIFIED",
                                  "verification_notes": "Checked against the register"}, 200).json()
    assert verified["verification_status"] == "EXTERNALLY_VERIFIED" and verified["verified_by_user_id"]
    assert verified["registration_status"] == "LAPSED"  # verification never changes the recorded content
    t.post("/verify", {"expected_row_version": lapsed["row_version"], "verification_status": "INTERNALLY_REVIEWED"}, 409)
    t.post("/verify", {"expected_row_version": verified["row_version"], "verification_status": "NONSENSE"}, 422)


# ── statutory identifiers ────────────────────────────────────────────────────────────────────


def _identifier(t: Legal, kind: str, value: str, status: int = 201, **extra):
    body = {"identifier_type": kind, "identifier_value": value, "issuing_authority": "Income Tax Department",
            "effective_from": iso(LONG_AGO), "change_reason": "Recorded from the certificate"} | extra
    r = t.post("/identifiers", body, status)
    return r.json()


def test_statutory_identifiers_are_validated_masked_audited_and_never_required(sessions: Sessions) -> None:
    t = Legal(sessions, "T15I")
    viewer, vh = t.actor("viewer", (VIEW,))
    verifier, ver_h = t.actor("verifier", (VIEW, VERIFY))
    pan = _identifier(t, "TAX_PAN", " aabct 1234f ")
    assert pan["identifier_value"] == PAN and pan["value_masked"] is False  # the manager sees and normalises
    _identifier(t, "TAX_TAN", TAN)
    _identifier(t, "TAX_GSTIN", GSTIN, issuing_authority="GST Council", jurisdiction="Karnataka")
    _identifier(t, "TAX_80G", "AAATS1234F/80G/2020", issuing_authority="Commissioner of Income Tax")
    for kind, bad in (("TAX_PAN", "AABCT1234"), ("TAX_PAN", "1234567890"), ("TAX_TAN", PAN),
                      ("TAX_GSTIN", "29AABCT1234F1Y5"), ("TAX_GSTIN", PAN)):
        assert _identifier(t, kind, bad, 422)
    # The registration number has one source, the legal profile.
    assert "legal entity profile" in str(_identifier(t, "TRUST_REG_NO", "R/1", 422)).lower()
    _identifier(t, "TAX_PAN", PAN, 409)  # overlapping duplicate

    masked = t.get("/identifiers", client=viewer, headers=vh)["items"]
    by_type = {i["identifier_type"]: i for i in masked}
    assert by_type["TAX_PAN"]["identifier_value"] == "******234F" and by_type["TAX_PAN"]["value_masked"] is True
    assert by_type["TAX_GSTIN"]["identifier_value"].endswith("F1Z5") and "AABCT" not in by_type["TAX_GSTIN"]["identifier_value"]
    assert by_type["TAX_80G"]["value_masked"] is False  # only PAN, TAN and GSTIN are masked
    revealed = t.get("/identifiers", client=verifier, headers=ver_h)["items"]
    assert {i["identifier_value"] for i in revealed if i["identifier_type"] == "TAX_PAN"} == {PAN}

    verified = t.post(f"/identifiers/{pan['id']}/verify", {"expected_row_version": pan["row_version"],
                      "verification_status": "EXTERNALLY_VERIFIED"}, 200, client=verifier, headers=ver_h).json()
    assert verified["verification_status"] == "EXTERNALLY_VERIFIED"
    t.post(f"/identifiers/{pan['id']}/retire", {"expected_row_version": verified["row_version"],
           "change_reason": "Replaced"}, 403, client=verifier, headers=ver_h)
    retired = t.post(f"/identifiers/{pan['id']}/retire", {"expected_row_version": verified["row_version"],
                     "change_reason": "Replaced by a new PAN"}, 200).json()
    assert retired["status"] == "RETIRED"
    # A retired identifier no longer blocks recording the value again from a later date.
    _identifier(t, "TAX_PAN", PAN, effective_from=iso(TODAY))

    with sessions() as db:
        events = db.scalars(select(AuditEvent).where(AuditEvent.organization_id == t.org_id,
                            AuditEvent.action_code.like("institutional_identifier.%"))).all()
    assert events and PAN not in str([e.changes_json for e in events])
    assert GSTIN not in str([e.changes_json for e in events])


# ── authorization and isolation ──────────────────────────────────────────────────────────────


def test_authorization_is_trust_level_and_separated_by_action(sessions: Sessions) -> None:
    t = Legal(sessions, "T15J")
    first = t.initial()
    view, vh = t.actor("view", (VIEW,))
    manage, mh = t.actor("manage", (VIEW, MANAGE))
    verify, rh = t.actor("verify", (VERIFY,))
    nobody, nh = t.actor("none", ("organization.view",))
    # Reading needs the view permission, and only that.
    t.get(client=view, headers=vh)
    t.get("/revisions", client=view, headers=vh)
    for client, headers in ((nobody, nh), (verify, rh)):
        t.get("", 403, client, headers)
        t.get("/revisions", 403, client, headers)
        t.get("/identifiers", 403, client, headers)
    # Recording needs manage; verifying needs verify; neither implies the other.
    body = {"amendment_kind": "RENEWAL", "effective_from": iso(TODAY), "expected_revision_no": 1, "change_reason": "x",
            "registration_valid_until": iso(TODAY + timedelta(days=90))}
    t.post("/revisions", body, 403, view, vh)
    t.post("/revisions", body, 403, verify, rh)
    t.post("/verify", {"expected_row_version": first["row_version"], "verification_status": "INTERNALLY_REVIEWED"}, 403, manage, mh)
    t.post("/verify", {"expected_row_version": first["row_version"], "verification_status": "INTERNALLY_REVIEWED"}, 200, verify, rh)
    t.post("/revisions", body, 201, manage, mh)
    # The existing organization and school-regulatory permissions grant nothing here.
    board, bh = t.actor("board", ("organization.manage", "school_regulatory.manage", "school_regulatory.view", "audit.view"))
    t.get("", 403, board, bh)
    t.post("/revisions", body | {"expected_revision_no": 2}, 403, board, bh)
    t.get("/identifiers", 403, board, bh)
    # Unauthenticated callers get nothing.
    anonymous = _client(sessions, t.tenant.admin.user_id, "T15J-anon")
    anonymous.cookies.clear()
    assert anonymous.get(t.url).status_code in (401, 403)


def test_a_school_workspace_and_another_organization_cannot_reach_the_profile(sessions: Sessions) -> None:
    t = Legal(sessions, "T15K")
    t.initial()
    _identifier(t, "TAX_PAN", PAN)
    # The Trust-level permissions cannot be held for one School at all; a School workspace with the
    # School-level regulatory permissions still reaches nothing here.
    with pytest.raises(Conflict, match="organization-wide"):
        t.actor("school_bad", (VIEW, MANAGE, VERIFY), t.s1)
    school_holder, sh = t.actor("school", ("school.view", "school_regulatory.view", "school_regulatory.manage"), t.s1)
    t.get("", 403, school_holder, sh)
    t.get("/identifiers", 403, school_holder, sh)
    t.post("/revisions", {"amendment_kind": "RENEWAL", "effective_from": iso(TODAY), "expected_revision_no": 1,
                          "change_reason": "x", "registration_valid_until": iso(TODAY + timedelta(days=9))}, 403, school_holder, sh)
    # A Trust administrator of a different organization sees and changes nothing here.
    stranger = Legal(sessions, "T15L")
    stranger.initial()
    for method, path in (("get", ""), ("get", "/revisions"), ("get", "/identifiers")):
        r = getattr(stranger.admin, method)(f"{t.url}{path}", headers=stranger.ha)
        assert r.status_code in (401, 403, 404), r.text
    r = stranger.admin.post(f"{t.url}/revisions", headers=stranger.ha,
                            json={"amendment_kind": "RENEWAL", "effective_from": iso(TODAY), "expected_revision_no": 1,
                                  "change_reason": "x", "registration_valid_until": iso(TODAY + timedelta(days=9))})
    assert r.status_code in (401, 403, 404), r.text
    assert t.get()["revision_count"] == 1
    assert stranger.get()["current"]["registration_number"] == "REG/2011/0042"  # its own record, untouched


# ── concurrency and database guarantees ──────────────────────────────────────────────────────


def test_concurrent_first_statements_record_exactly_one(sessions: Sessions) -> None:
    t = Legal(sessions, "T15M")
    barrier = threading.Barrier(2)

    def record(label: str):
        barrier.wait(5)
        return t.post("/revisions", {"amendment_kind": "INITIAL", "effective_from": iso(TODAY), "change_reason": label,
                                     "entity_type": "COMPANY", "registration_status": "APPLIED"})

    with ThreadPoolExecutor(2) as pool:
        results = [f.result() for f in (pool.submit(record, "one"), pool.submit(record, "two"))]
    assert sorted(r.status_code for r in results) == [201, 409], [r.text for r in results]
    assert t.get()["revision_count"] == 1


def test_database_keeps_one_current_revision_and_content_is_insert_only(sessions: Sessions) -> None:
    t = Legal(sessions, "T15N")
    first = t.initial()
    second = t.amend(first, "RENEWAL", registration_valid_until=iso(TODAY + timedelta(days=60)))
    # Content columns carry no UPDATE grant for the application account.
    for statement in (
        "UPDATE organization_legal_profile SET legal_name = 'Rewritten' WHERE id = :i",
        "UPDATE organization_legal_profile SET registration_number = 'X' WHERE id = :i",
        "UPDATE organization_legal_profile SET change_reason = 'Rewritten' WHERE id = :i",
        "UPDATE organization_legal_profile SET amendment_kind = 'CORRECTION' WHERE id = :i",
    ):
        with pytest.raises(DBAPIError):
            with sessions() as db, db.begin():
                db.execute(text(statement), {"i": first["id"]})
    # Two CURRENT revisions, or a revision number used twice, are refused by the database itself.
    migrator = sessions.kw["info"]["migrator"]
    for statement in (
        "UPDATE organization_legal_profile SET status = 'CURRENT', effective_to = NULL WHERE id = :i",
        "UPDATE organization_legal_profile SET revision_no = 2 WHERE id = :i",
        "UPDATE organization_legal_profile SET registration_status = 'REGISTERED', registration_number = NULL WHERE id = :j",
        "UPDATE organization_legal_profile SET entity_type = 'OTHER', entity_type_other = NULL WHERE id = :j",
    ):
        with pytest.raises(DBAPIError):
            with migrator() as db, db.begin():
                db.execute(text(statement), {"i": first["id"], "j": second["id"]})
    with sessions() as db:
        rows = db.scalars(select(OrganizationLegalProfile).where(OrganizationLegalProfile.organization_id == t.org_id)).all()
        assert sorted((r.revision_no, r.status) for r in rows) == [(1, "SUPERSEDED"), (2, "CURRENT")]
