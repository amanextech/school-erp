"""SCH-029-R1: metadata correction, evidence removal, configurable requirements, identifier
masking and responsible officer names. Disposable MariaDB only; all data is synthetic."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import select, text

from app.audit.models import AuditEvent
from app.documents.models import InstitutionalDocumentLink
from app.documents.storage import LocalTempStorageBackend, configure_storage_backend
from tests import org_support as sup
from tests.historical_schema import build_historical, load_rows, read_records
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import _actor, _client, _ws
from tests.test_db_migrations import _head_config, _reset_disposable_schema, _revisions, fresh_pools  # noqa: F401
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
TODAY = business_today()
MANAGE = (
    "document.view", "document.manage", "document.verify", "school_regulatory.view",
    "school_regulatory.manage", "document_requirement.manage",
)
READ = ("document.view", "school_regulatory.view")


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path: Path):
    configure_storage_backend(LocalTempStorageBackend(tmp_path))
    try:
        yield
    finally:
        configure_storage_backend(None)


class World:
    def __init__(self, sessions: Sessions, label: str) -> None:
        self.sessions = sessions
        self.tenant = sup.make_tenant(sessions, label)
        self.org = self.tenant.organization.id
        self.s1, self.s2 = self.tenant.schools
        self.manager, self.cm, self.hm = _actor(sessions, self.tenant, f"{label}_mgr", MANAGE, self.s1)
        _, self.cr, self.hr = _actor(sessions, self.tenant, f"{label}_read", READ, self.s1)
        _, self.c2, self.h2 = _actor(sessions, self.tenant, f"{label}_other", MANAGE, self.s2)
        trust = sup.make_person(sessions, self.tenant, f"{label}_trust")
        role = sup.make_role(sessions, self.tenant, f"{label}_trust_r", ("document.view", "document_requirement.manage"))
        sup.give(sessions, self.tenant.context, trust, role)
        self.ct = _client(sessions, trust.user_id, f"{label}_trust")
        self.ht = _ws(self.ct, self.org)
        self.base = f"/api/v1/organizations/{self.org}/schools/{self.s1.id}"
        self.base2 = f"/api/v1/organizations/{self.org}/schools/{self.s2.id}"
        self.trust = f"/api/v1/organizations/{self.org}/document-requirements"

    def document(self, category: str = "FIRE_SAFETY", title: str = "Fire NOC", base=None, client=None, headers=None, **data):
        r = (client or self.cm).post(
            f"{base or self.base}/documents",
            headers=headers or self.hm,
            data={"category": category, "title": title, **{k: str(v) for k, v in data.items()}},
            files={"file": ("evidence.pdf", PDF, "application/pdf")},
        )
        assert r.status_code == 201, r.text
        return r.json()["document"]

    def read(self, document_id: int):
        return self.cm.get(f"{self.base}/documents/{document_id}", headers=self.hm).json()

    def patch(self, document, client=None, headers=None, base=None, **body):
        body.setdefault("change_reason", "Typing correction")
        body.setdefault("expected_row_version", document["row_version"])
        return (client or self.cm).patch(
            f"{base or self.base}/documents/{document['id']}", headers=headers or self.hm, json=body
        )

    def verify(self, document):
        r = self.cm.post(
            f"{self.base}/documents/{document['id']}/verify",
            headers=self.hm,
            json={"expected_row_version": document["row_version"], "verification_status": "INTERNALLY_REVIEWED"},
        )
        assert r.status_code == 200, r.text
        return r.json()

    def events(self, action: str):
        with self.sessions() as session:
            return list(
                session.scalars(
                    select(AuditEvent).where(AuditEvent.organization_id == self.org, AuditEvent.action_code == action)
                    .order_by(AuditEvent.id)
                ).all()
            )

    def requirement(self, client, headers, url: str, *, activate: bool = True, **fields):
        body = {
            "requirement_code": "FIRE_NOC",
            "name": "Fire no-objection certificate",
            "category": "FIRE_SAFETY",
            "designation": "MANDATORY",
            "effective_from": (TODAY - timedelta(days=30)).isoformat(),
            "change_reason": "Board direction",
            **fields,
        }
        r = client.post(url, headers=headers, json=body)
        if r.status_code != 201 or not activate:
            return r
        row = r.json()
        return client.post(
            f"{url}/{row['id']}/activate", headers=headers, json={"expected_row_version": row["row_version"]}
        )

    def status_of(self, code: str = "FIRE_NOC", client=None, headers=None):
        r = (client or self.cm).get(f"{self.base}/document-compliance", headers=headers or self.hm)
        assert r.status_code == 200, r.text
        return next((i for i in r.json()["items"] if i["requirement"]["requirement_code"] == code), None)

    def associate(self, requirement_id: int, document_id: int, client=None, headers=None, base=None):
        return (client or self.cm).post(
            f"{base or self.base}/document-requirements/{requirement_id}/evidence",
            headers=headers or self.hm,
            json={"document_id": document_id},
        )


# ── A: metadata correction ──────────────────────────────────────────────────────────────────


def test_correction_is_audited_and_material_changes_reset_verification(sessions: Sessions) -> None:
    w = World(sessions, "R1a")
    doc = w.document(reference_number="F/1", expiry_date=TODAY + timedelta(days=400))
    doc = w.verify(doc)
    version_before = w.read(doc["id"])["versions"][0]

    # Administrative only: verification stands.
    r = w.patch(doc, renewal_reminder_days=45, retention_classification="PERMANENT")
    assert r.status_code == 200, r.text
    doc = r.json()["document"]
    assert doc["verification_status"] == "INTERNALLY_REVIEWED"
    assert len(w.events("institutional_document.updated")) == 1

    # Nothing differs: no new row version and no amendment in the audit.
    r = w.patch(doc, renewal_reminder_days=45, title=doc["title"])
    assert r.status_code == 200, r.text
    assert r.json()["document"]["row_version"] == doc["row_version"]
    assert len(w.events("institutional_document.updated")) == 1

    # Material: verification is reset, the old values are recorded, the file is untouched.
    r = w.patch(doc, reference_number="F/2", change_reason="Number was mistyped")
    assert r.status_code == 200, r.text
    changed = r.json()["document"]
    assert changed["reference_number"] == "F/2" and changed["verification_status"] == "INSTITUTION_PROVIDED"
    assert changed["verified_at"] is None
    assert r.json()["versions"][0] == version_before
    event = w.events("institutional_document.updated")[-1]
    assert event.changes_json["reference_number"] == {"from": "F/1", "to": "F/2"}
    assert event.changes_json["verification_status"]["from"] == "INTERNALLY_REVIEWED"
    assert event.changes_json["change_reason"] == "Number was mistyped"
    assert event.actor_id == w.manager.user_id and event.school_id == w.s1.id and event.correlation_id

    # Stale, blank reason, unknown field, bad dates.
    assert w.patch(doc, title="Stale").status_code == 409
    assert w.patch(changed, title="X", change_reason="   ").status_code == 422
    assert w.patch(changed, status="ARCHIVED").status_code == 422
    assert w.patch(changed, title=None).status_code == 422
    assert w.patch(changed, issue_date=TODAY.isoformat(), expiry_date=(TODAY - timedelta(days=9)).isoformat()).status_code == 422

    # View-only and another School are refused.
    assert w.patch(changed, client=w.cr, headers=w.hr, title="No").status_code == 403
    assert w.patch(changed, client=w.c2, headers=w.h2, title="No").status_code == 403
    assert w.patch(changed, client=w.c2, headers=w.h2, base=w.base2, title="No").status_code == 404

    retired = w.cm.post(
        f"{w.base}/documents/{doc['id']}/retire", headers=w.hm,
        json={"expected_row_version": changed["row_version"], "change_reason": "Replaced"},
    ).json()
    assert w.patch(retired, title="After retirement").status_code == 409


# ── C: evidence removal ─────────────────────────────────────────────────────────────────────


def test_affiliation_evidence_is_ended_not_deleted(sessions: Sessions) -> None:
    w = World(sessions, "R1c")
    aff = w.cm.post(
        f"{w.base}/affiliations", headers=w.hm,
        json={
            "record_kind": "AFFILIATION", "authority_name": "Synthetic Board", "affiliation_number": "A-1",
            "effective_from": TODAY.isoformat(), "change_reason": "Recorded",
        },
    ).json()
    doc = w.document("AFFILIATION_EVIDENCE", "Affiliation letter")
    links = f"{w.base}/affiliations/{aff['id']}/documents"
    first = w.cm.post(links, headers=w.hm, json={"document_id": doc["id"]})
    assert first.status_code == 201, first.text
    assert w.cm.post(links, headers=w.hm, json={"document_id": doc["id"]}).status_code == 409
    remove = f"{links}/{first.json()['id']}/remove"

    assert w.cr.post(remove, headers=w.hr, json={"reason": "No"}).status_code == 403
    assert w.c2.post(remove, headers=w.h2, json={"reason": "No"}).status_code == 403
    assert w.cm.post(remove, headers=w.hm, json={"reason": "  "}).status_code == 422
    done = w.cm.post(remove, headers=w.hm, json={"reason": "Wrong letter attached"})
    assert done.status_code == 200, done.text
    assert done.json()["removed_at"] and done.json()["removal_reason"] == "Wrong letter attached"
    assert w.cm.post(remove, headers=w.hm, json={"reason": "Again"}).status_code == 409

    assert w.cm.get(links, headers=w.hm).json()["items"] == []
    history = w.cm.get(links, headers=w.hm, params={"include_removed": True}).json()["items"]
    assert [x["id"] for x in history] == [first.json()["id"]]
    assert w.read(doc["id"])["document"]["row_version"] == doc["row_version"]
    event = w.events("institutional_document_link.removed")[0]
    assert event.actor_id == w.manager.user_id and event.changes_json["reason"] == "Wrong letter attached"

    # Re-association is a new record; the ended one stays.
    again = w.cm.post(links, headers=w.hm, json={"document_id": doc["id"]})
    assert again.status_code == 201 and again.json()["id"] != first.json()["id"]
    assert len(w.cm.get(links, headers=w.hm, params={"include_removed": True}).json()["items"]) == 2

    # A retired affiliation is closed: nothing can be attached or removed.
    with sessions() as session:
        session.execute(text("UPDATE school_affiliation SET status = 'RETIRED' WHERE id = :i"), {"i": aff["id"]})
        session.commit()
    assert w.cm.post(f"{links}/{again.json()['id']}/remove", headers=w.hm, json={"reason": "No"}).status_code == 409
    other = w.document("AFFILIATION_EVIDENCE", "Second letter")
    assert w.cm.post(links, headers=w.hm, json={"document_id": other["id"]}).status_code == 409


# ── B: configurable requirements ────────────────────────────────────────────────────────────


def test_requirement_states_evidence_and_trust_precedence(sessions: Sessions) -> None:
    w = World(sessions, "R1b")
    created = w.requirement(w.ct, w.ht, w.trust, verification_required=True)
    assert created.status_code == 200, created.text
    requirement = created.json()
    assert w.status_of()["state"] == "MISSING"

    # A School cannot weaken or re-define a mandatory Trust requirement.
    school_url = f"{w.base}/document-requirements"
    for designation in ("RECOMMENDED", "NOT_APPLICABLE", "MANDATORY"):
        assert w.requirement(w.cm, w.hm, school_url, designation=designation).status_code == 409

    # A matching category alone satisfies nothing.
    expired = w.document(expiry_date=TODAY - timedelta(days=1))
    assert w.status_of()["state"] == "MISSING"
    assert w.associate(requirement["id"], expired["id"]).status_code == 201
    assert w.associate(requirement["id"], expired["id"]).status_code == 409
    assert w.status_of()["state"] == "EXPIRED"

    good = w.document(title="Current NOC", expiry_date=TODAY + timedelta(days=400))
    link = w.associate(requirement["id"], good["id"]).json()
    assert w.status_of()["state"] == "UNVERIFIED"
    good = w.verify(good)
    assert w.status_of()["state"] == "SATISFIED"

    due = w.patch(good, renewal_due_on=TODAY.isoformat()).json()["document"]
    assert w.status_of()["state"] == "ATTENTION_REQUIRED"

    # Ineligible evidence never satisfies: another School's, the wrong category, a retired record.
    foreign = w.document(base=w.base2, client=w.c2, headers=w.h2)
    assert w.associate(requirement["id"], foreign["id"]).status_code == 404
    wrong = w.document("SANITATION", "Sanitation certificate")
    assert w.associate(requirement["id"], wrong["id"]).status_code == 409
    assert w.associate(requirement["id"], good["id"], client=w.cr, headers=w.hr).status_code == 403
    w.cm.post(
        f"{w.base}/documents/{due['id']}/retire", headers=w.hm,
        json={"expected_row_version": due["row_version"], "change_reason": "Replaced"},
    )
    item = w.status_of()
    assert item["state"] == "EXPIRED"
    assert any(e["ineligible_reason"] == "The document is retired." for e in item["evidence"])

    # Removal keeps history and recalculates.
    remove = f"{w.base}/document-requirement-evidence/{link['id']}/remove"
    assert w.cr.post(remove, headers=w.hr, json={"reason": "No"}).status_code == 403
    assert w.cm.post(remove, headers=w.hm, json={"reason": "Retired record"}).status_code == 200
    assert w.cm.post(remove, headers=w.hm, json={"reason": "Again"}).status_code == 409
    history = w.cm.get(f"{school_url}/{requirement['id']}/evidence", headers=w.hm).json()["items"]
    assert len(history) == 2 and sum(1 for x in history if x["removed_at"]) == 1

    # View-only reads status but cannot define; a School manager cannot define Trust policy.
    assert w.status_of(client=w.cr, headers=w.hr) is not None
    assert w.requirement(w.cr, w.hr, school_url, requirement_code="OTHER").status_code == 403
    assert w.requirement(w.cm, w.hm, w.trust, requirement_code="OTHER").status_code == 403

    # Supersede: the old definition ends the day before; evidence follows the code.
    newer = w.ct.post(
        f"{w.trust}/{requirement['id']}/supersede", headers=w.ht,
        json={
            "name": "Fire NOC (annual)", "category": "FIRE_SAFETY", "designation": "MANDATORY",
            "effective_from": TODAY.isoformat(), "change_reason": "Annual renewal",
        },
    )
    assert newer.status_code == 201, newer.text
    assert w.status_of()["requirement"]["id"] == requirement["id"]  # a draft applies to nothing
    activated = w.ct.post(
        f"{w.trust}/{newer.json()['id']}/activate", headers=w.ht,
        json={"expected_row_version": newer.json()["row_version"]},
    )
    assert activated.status_code == 200, activated.text
    item = w.status_of()
    assert item["requirement"]["id"] == newer.json()["id"] and item["state"] == "EXPIRED"
    rows = {r["id"]: r for r in w.ct.get(w.trust, headers=w.ht).json()["items"]}
    assert rows[requirement["id"]]["effective_to"] == (TODAY - timedelta(days=1)).isoformat()

    retire = f"{w.trust}/{newer.json()['id']}/retire"
    stale = {"expected_row_version": 1, "change_reason": "Withdrawn"}
    assert w.ct.post(retire, headers=w.ht, json=stale).status_code == 409
    fresh = {"expected_row_version": activated.json()["row_version"], "change_reason": "Withdrawn"}
    assert w.ct.post(retire, headers=w.ht, json=fresh).status_code == 200
    assert w.status_of() is None


def test_school_overrides_only_recommended_requirements_and_overlap_is_refused(sessions: Sessions) -> None:
    w = World(sessions, "R1o")
    school_url = f"{w.base}/document-requirements"
    assert w.requirement(w.ct, w.ht, w.trust, designation="RECOMMENDED").status_code == 200
    assert w.requirement(w.ct, w.ht, w.trust, designation="RECOMMENDED").status_code == 409  # overlap
    assert w.requirement(w.cm, w.hm, school_url, designation="NOT_APPLICABLE").status_code == 200
    item = w.status_of()
    assert item["state"] == "NOT_APPLICABLE" and item["overrides_trust"] is True
    other = w.c2.get(f"{w.base2}/document-compliance", headers=w.h2).json()["items"]
    assert [i["state"] for i in other] == ["MISSING"]

    # Not applicable needs a Trust requirement to answer; bad input is refused.
    assert w.requirement(w.cm, w.hm, school_url, requirement_code="OWN", designation="NOT_APPLICABLE").status_code == 422
    assert w.requirement(w.cm, w.hm, school_url, requirement_code="no spaces").status_code == 422
    assert w.requirement(w.cm, w.hm, school_url, requirement_code="OWN", category="NOPE").status_code == 422
    early = {"effective_to": (TODAY - timedelta(days=90)).isoformat()}
    assert w.requirement(w.cm, w.hm, school_url, requirement_code="OWN", **early).status_code == 422
    # A later mandatory Trust definition wins over the School's exemption.
    later = w.requirement(
        w.ct, w.ht, w.trust, activate=False, effective_from=TODAY.isoformat(), requirement_code="FIRE_NOC_2"
    )
    assert later.status_code == 201
    # A future definition is not yet applied.
    future = (TODAY + timedelta(days=60)).isoformat()
    assert w.requirement(w.cm, w.hm, school_url, requirement_code="LATER", effective_from=future).status_code == 200
    assert w.status_of("LATER") is None


# ── E and F: identifier masking and officer names ───────────────────────────────────────────


def test_sensitive_identifiers_are_masked_for_viewers_only(sessions: Sessions) -> None:
    w = World(sessions, "R1e")
    for kind, value in (("TAX_PAN", "ABCDE1234F"), ("UDISE_PLUS", "27251234567")):
        r = w.cm.post(
            f"{w.base}/regulatory-identifiers", headers=w.hm,
            json={
                "identifier_type": kind, "identifier_value": value, "issuing_authority": "Synthetic authority",
                "effective_from": TODAY.isoformat(), "change_reason": "Recorded",
            },
        )
        assert r.status_code == 201, r.text
    for url in (f"{w.base}/regulatory-identifiers", f"{w.base}/regulatory-profile"):
        key = "items" if url.endswith("identifiers") else "identifiers"
        viewer = w.cr.get(url, headers=w.hr)
        assert viewer.status_code == 200, viewer.text
        assert "ABCDE1234F" not in viewer.text
        rows = {x["identifier_type"]: x for x in viewer.json()[key]}
        assert rows["TAX_PAN"]["value_masked"] is True and rows["TAX_PAN"]["identifier_value"].endswith("234F")
        assert rows["UDISE_PLUS"]["identifier_value"] == "27251234567" and not rows["UDISE_PLUS"]["value_masked"]
        manager = {x["identifier_type"]: x for x in w.cm.get(url, headers=w.hm).json()[key]}
        assert manager["TAX_PAN"]["identifier_value"] == "ABCDE1234F"
    with sessions() as session:
        trail = str([e.changes_json for e in session.scalars(select(AuditEvent)).all()])
    assert "ABCDE1234F" not in trail


def test_responsible_officer_is_named_without_email(sessions: Sessions, migrator_engine) -> None:
    w = World(sessions, "R1f")
    officer = sup.make_person(sessions, w.tenant, "r1f_officer")
    role = sup.make_role(sessions, w.tenant, "r1f_officer_role", ("document.view",))
    sup.give(sessions, w.tenant.context, officer, role, w.s1)
    # The application account cannot rename users; the synthetic name is set by the migrator.
    with migrator_engine.begin() as connection:
        connection.execute(
            text("UPDATE user_account SET first_name = 'Asha', last_name = 'Synthetic' WHERE id = :i"),
            {"i": officer.membership.user_id},
        )

    listed = w.cm.get(f"{w.base}/documents/responsible-officers", headers=w.hm)
    assert listed.status_code == 200, listed.text
    assert {"membership_id": officer.membership.id, "display_name": "Asha Synthetic"} in listed.json()["items"]
    assert "@" not in listed.text
    assert w.cr.get(f"{w.base}/documents/responsible-officers", headers=w.hr).status_code == 403
    assert w.c2.get(f"{w.base}/documents/responsible-officers", headers=w.h2).status_code == 403

    doc = w.document(responsible_membership_id=officer.membership.id)
    assert doc["responsible_officer_name"] == "Asha Synthetic"
    seen = w.cr.get(f"{w.base}/documents/{doc['id']}", headers=w.hr)
    assert seen.json()["document"]["responsible_officer_name"] == "Asha Synthetic"
    assert "@" not in seen.text
    # No name recorded: nothing is invented.
    nameless = w.document(title="Second", responsible_membership_id=w.manager.membership.id)
    assert nameless["responsible_officer_name"] is None


# ── migration 0043 ──────────────────────────────────────────────────────────────────────────


def test_0043_upgrade_preserves_existing_records_and_downgrade_refuses_to_lose_history(
    sessions: Sessions, migrator_engine, migrator_test_settings, fresh_pools
) -> None:
    w = World(sessions, "R1m")
    aff = w.cm.post(
        f"{w.base}/affiliations", headers=w.hm,
        json={
            "record_kind": "AFFILIATION", "authority_name": "Synthetic Board", "affiliation_number": "M-1",
            "effective_from": TODAY.isoformat(), "change_reason": "Recorded",
        },
    ).json()
    doc = w.document("AFFILIATION_EVIDENCE", "Existing letter")
    links = f"{w.base}/affiliations/{aff['id']}/documents"
    link = w.cm.post(links, headers=w.hm, json={"document_id": doc["id"]}).json()

    # Committee and governing-body evidence use the same link table; an identifier gains a column.
    keeper = sup.make_person(sessions, w.tenant, "R1m_keep")
    codes = (
        "committee.view", "committee.manage", "document.view",
        "trust_document.view", "trust_document.manage", "trust_governance.view", "trust_governance.manage",
    )
    sup.give(sessions, w.tenant.context, keeper, sup.make_role(sessions, w.tenant, "R1m_k", codes))
    ck = _client(sessions, keeper.user_id, "R1m_keep")
    hk = _ws(ck, w.org)

    def made(path: str, body: dict) -> int:
        r = ck.post(f"/api/v1/organizations/{w.org}{path}", headers=hk, json=body)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    school = f"/schools/{w.s1.id}"
    person = made(f"{school}/committee-people", {"person_type": "EXTERNAL_PERSON", "full_name": "Synthetic Expert"})
    committee = made(f"{school}/committees", {"body_code": "PTA", "body_type": "PTA", "name": "Parents"})
    appointment = made(
        f"{school}/committees/{committee}/appointments",
        {
            "person_id": person, "designation": "CHAIRPERSON", "is_office_bearer": True,
            "appointed_on": TODAY.isoformat(), "effective_from": TODAY.isoformat(),
        },
    )
    made(f"{school}/committees/{committee}/appointments/{appointment}/documents", {"document_id": doc["id"]})
    board = made("/governance-register/bodies", {"body_code": "BOARD", "name": "Board", "body_type": "BOARD_OF_TRUSTEES"})
    deed = made("/trust-documents", {"category": "TRUST_DEED", "title": "Deed"})
    made(f"/trust-documents/{deed}/links", {"resource_kind": "GOVERNING_BODY", "target_id": board})
    r = w.cm.post(
        f"{w.base}/regulatory-identifiers", headers=w.hm,
        json={
            "identifier_type": "OTHER_INSTITUTIONAL", "identifier_value": "OLD-REF-1", "issuing_authority": "Synthetic",
            "effective_from": TODAY.isoformat(), "change_reason": "Recorded",
        },
    )
    assert r.status_code == 201, r.text

    def rows(table: str) -> list:
        with migrator_engine.connect() as connection:
            columns = "id, organization_id, school_id, document_id, document_version_id, resource_kind, affiliation_id, link_role, created_at"
            if table == "institutional_identifier":
                columns = "id, organization_id, school_id, identifier_type, identifier_value, status, row_version"
            elif table != "institutional_document_link":
                columns = "id, title, row_version, current_version_id, verification_status"
            return list(connection.execute(text(f"SELECT {columns} FROM {table} ORDER BY id")))

    def snapshot() -> list:
        return [
            rows(table)
            for table in ("institutional_document_link", "institutional_document", "institutional_identifier")
        ]

    # The 0042 and 0043 states are built by upgrading an empty database and loading what the
    # application wrote, because head cannot be downgraded past 0044 (RISK-RBAC-001).
    config = _head_config(migrator_test_settings)
    written = snapshot()
    records = read_records(migrator_engine)

    def custom_grants() -> list[dict]:
        codes = {p["id"]: p["code"] for p in records["permission"]}
        custom = {r["id"] for r in records["role"] if not r["is_system_role"]}
        return [
            r for r in records["role_permission"]
            if r["role_id"] in custom and codes[r["permission_id"]] == "document_requirement.manage"
        ]

    def super_admin_grants() -> int:
        with migrator_engine.connect() as connection:
            return connection.scalar(
                text(
                    "SELECT COUNT(*) FROM role_permission rp JOIN permission p ON p.id = rp.permission_id "
                    "JOIN role r ON r.id = rp.role_id WHERE p.code = 'document_requirement.manage' "
                    "AND r.organization_id = :o AND r.role_code = 'TENANT_SUPER_ADMIN'"
                ),
                {"o": w.org},
            )

    def classified() -> int:
        with migrator_engine.connect() as connection:
            return connection.scalar(text("SELECT COUNT(*) FROM institutional_identifier WHERE sensitivity IS NOT NULL"))

    try:
        build_historical(migrator_engine, config, "0042", records)
        before = snapshot()
        assert len(before[0]) == 3
        assert before == written  # the historical schema holds exactly what was recorded
        command.upgrade(config, "0043")
        assert snapshot() == before
        assert super_admin_grants() == 1  # the existing organization's Super Administrator received it
        assert classified() == 0

        # A custom role holding the new permission also blocks the downgrade.
        assert custom_grants()
        load_rows(migrator_engine, "role_permission", custom_grants(), records["permission"])
        with pytest.raises(RuntimeError, match="a custom role holds"):
            command.downgrade(config, "0042")
        assert _revisions(migrator_engine) == ["0043"]
        assert snapshot() == before
        with migrator_engine.begin() as connection:
            connection.execute(
                text(
                    "DELETE rp FROM role_permission rp JOIN permission p ON p.id = rp.permission_id "
                    "JOIN role r ON r.id = rp.role_id "
                    "WHERE p.code = 'document_requirement.manage' AND r.is_system_role = 0"
                )
            )
        command.downgrade(config, "0042")  # disposable only; nothing from 0043 is recorded yet
        assert snapshot() == before
        command.upgrade(config, "head")
        assert snapshot() == before
        assert super_admin_grants() == 1
        assert classified() == 0
        listed = ck.get(f"/api/v1/organizations/{w.org}{school}/committees/{committee}/appointments/{appointment}/documents", headers=hk)
        assert listed.status_code == 200 and len(listed.json()["items"]) == 1
        assert w.cm.post(f"{links}/{link['id']}/remove", headers=w.hm, json={"reason": "Test"}).status_code == 200

        # With an ended association recorded, 0043 refuses to discard it.
        build_historical(migrator_engine, config, "0043", read_records(migrator_engine))
        ended = snapshot()
        with pytest.raises(RuntimeError, match="Refusing to downgrade 0043"):
            command.downgrade(config, "0042")
        assert _revisions(migrator_engine) == ["0043"]
        assert snapshot() == ended
        with migrator_engine.connect() as connection:
            assert connection.scalar(text("SELECT COUNT(*) FROM institutional_document_link WHERE removed_at IS NOT NULL")) == 1
    finally:
        _reset_disposable_schema(migrator_engine)
        command.upgrade(config, "head")
