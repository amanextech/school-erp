"""SCH-029-R3: committee appointment evidence is attached once, and what scanning allows in each
environment. Disposable MariaDB only; all data is synthetic."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.documents import storage
from app.documents.models import InstitutionalDocumentLink
from app.errors import Conflict
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import _actor, _client, _ws
from tests.test_sch_fe_029_r1 import PDF, TODAY, World
from tests.test_sch_fe_029_r2 import _codes, _links, _race, _set_scan, _upload_version

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path: Path):
    storage.configure_storage_backend(storage.LocalTempStorageBackend(tmp_path))
    try:
        yield
    finally:
        storage.configure_storage_backend(None)
        storage.configure_malware_scanner(None)


class Committee:
    """A committee with two appointments in the first School, and a person who may manage them."""

    def __init__(self, sessions: Sessions, prefix: str) -> None:
        self.w = w = World(sessions, prefix)
        codes = ("committee.view", "committee.manage", "document.view", "document.manage")
        self.actor, self.c, self.h = _actor(sessions, w.tenant, f"{prefix}_cm", codes, w.s1)
        school = f"/api/v1/organizations/{w.org}/schools/{w.s1.id}"

        def made(path: str, body: dict) -> int:
            r = self.c.post(f"{school}{path}", headers=self.h, json=body)
            assert r.status_code == 201, r.text
            return r.json()["id"]

        committee = made("/committees", {"body_code": "PTA", "body_type": "PTA", "name": "Parents"})
        self.urls = []
        for name in ("First Expert", "Second Expert"):
            person = made("/committee-people", {"person_type": "EXTERNAL_PERSON", "full_name": name})
            appointment = made(
                f"/committees/{committee}/appointments",
                {
                    "person_id": person, "designation": "MEMBER",
                    "appointed_on": TODAY.isoformat(), "effective_from": TODAY.isoformat(),
                },
            )
            self.urls.append(f"{school}/committees/{committee}/appointments/{appointment}/documents")
        self.path = f"/committees/{committee}/appointments"

    def attach(self, document_id: int, url: str | None = None, client=None, headers=None, **extra):
        return (client or self.c).post(
            url or self.urls[0], headers=headers or self.h, json={"document_id": document_id, **extra}
        )


def test_the_same_appointment_evidence_is_attached_once(sessions: Sessions) -> None:
    k = Committee(sessions, "R3a")
    w = k.w
    doc = w.document("APPOINTMENT_LETTER", "Letter")
    first_version = doc["current_version_id"]
    assert k.attach(doc["id"]).status_code == 201
    again = k.attach(doc["id"])
    assert again.status_code == 409, again.text
    assert k.attach(doc["id"], document_version_id=first_version, link_role="EVIDENCE").status_code == 409

    # A different appointment, and a different version of the same document, are their own evidence.
    assert k.attach(doc["id"], k.urls[1]).status_code == 201
    doc = _upload_version(w, w.read(doc["id"])["document"])
    assert k.attach(doc["id"]).status_code == 201
    assert k.attach(doc["id"], document_version_id=first_version).status_code == 409

    links = _links(w, document_id=doc["id"])
    assert len(links) == 3 and all(link.removed_at is None for link in links)
    assert len(w.events("institutional_document_link.created")) == 3
    assert len(k.c.get(k.urls[0], headers=k.h).json()["items"]) == 2


def test_concurrent_appointment_evidence_is_attached_once(sessions: Sessions, monkeypatch) -> None:
    k = Committee(sessions, "R3b")
    doc = k.w.document("APPOINTMENT_LETTER", "Letter")
    client = _client(sessions, k.actor.user_id, "R3b_second")
    headers = _ws(client, k.w.org, k.w.s1.id)
    results = _race(
        monkeypatch,
        lambda: k.attach(doc["id"]),
        lambda: k.attach(doc["id"], client=client, headers=headers),
    )
    assert _codes(results) == [201, 409], [r.text for r in results]
    assert len(_links(k.w, document_id=doc["id"])) == 1
    assert len(k.w.events("institutional_document_link.created")) == 1


def test_duplicates_recorded_earlier_are_left_as_they_are(sessions: Sessions) -> None:
    k = Committee(sessions, "R3c")
    doc = k.w.document("APPOINTMENT_LETTER", "Letter")
    assert k.attach(doc["id"]).status_code == 201
    with sessions.begin() as session:  # what the earlier code allowed
        first = session.get(InstitutionalDocumentLink, _links(k.w, document_id=doc["id"])[0].id)
        session.add(
            InstitutionalDocumentLink(
                **{
                    name: getattr(first, name)
                    for name in (
                        "organization_id", "school_id", "document_id", "document_version_id", "resource_kind",
                        "appointment_id", "link_role", "created_by_user_id",
                    )
                }
            )
        )
    before = [(link.id, link.created_at, link.removed_at) for link in _links(k.w, document_id=doc["id"])]
    assert len(before) == 2
    assert k.attach(doc["id"]).status_code == 409
    assert len(k.c.get(k.urls[0], headers=k.h).json()["items"]) == 2
    assert [(link.id, link.created_at, link.removed_at) for link in _links(k.w, document_id=doc["id"])] == before


def test_appointment_evidence_stays_inside_its_school_and_authority(sessions: Sessions) -> None:
    k = Committee(sessions, "R3d")
    w = k.w
    doc = w.document("APPOINTMENT_LETTER", "Letter")
    _v, cv, hv = _actor(sessions, w.tenant, "R3d_vw", ("committee.view", "document.view"), w.s1)
    assert k.attach(doc["id"], client=cv, headers=hv).status_code == 403
    _o, co, ho = _actor(sessions, w.tenant, "R3d_oth", ("committee.manage", "document.view"), w.s2)
    assert k.attach(doc["id"], client=co, headers=ho).status_code in (403, 404)
    through_other = k.urls[0].replace(f"/schools/{w.s1.id}/", f"/schools/{w.s2.id}/")
    assert k.attach(doc["id"], through_other, client=co, headers=ho).status_code == 404
    assert _links(w, document_id=doc["id"]) == []


# ── Scanning by environment ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("environment", "strict"), [("production", True), ("staging", True), ("development", False), ("test", False)]
)
def test_the_scan_gate_by_environment(monkeypatch, environment: str, strict: bool) -> None:
    monkeypatch.setenv("SCHOOL_ERP_ENV", environment)
    assert storage.scanning_is_enforced() is strict
    with pytest.raises(Conflict):
        storage.require_consumable_version("REJECTED", purpose="x")
    storage.require_consumable_version("CLEAN", purpose="x")
    if strict:
        with pytest.raises(storage.ScanningUnavailable):
            storage.get_malware_scanner()
        with pytest.raises(storage.ScanningUnavailable):
            storage.require_consumable_version("UNSCANNED", purpose="x")
    else:
        assert storage.get_malware_scanner().scan(PDF, "application/pdf") == "UNSCANNED"
        storage.require_consumable_version("UNSCANNED", purpose="x")


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_a_strict_environment_accepts_no_unchecked_evidence(
    sessions: Sessions, migrator_engine, monkeypatch, environment: str
) -> None:
    k = Committee(sessions, f"R3e{environment[0]}")
    w = k.w
    requirement = w.requirement(w.ct, w.ht, w.trust, verification_required=False).json()
    linked = w.document()
    assert w.associate(requirement["id"], linked["id"]).status_code == 201
    assert w.status_of()["state"] == "SATISFIED"
    spare = w.document(title="Second certificate")
    letter = w.document("APPOINTMENT_LETTER", "Letter")

    monkeypatch.setattr(storage, "scanning_is_enforced", lambda: True)
    monkeypatch.setenv("SCHOOL_ERP_ENV", environment)
    assert storage.is_production_env()

    # No scanner configured: nothing is uploaded, linked or counted.
    r = w.cm.post(
        f"{w.base}/documents", headers=w.hm, data={"category": "FIRE_SAFETY", "title": "New"},
        files={"file": ("n.pdf", PDF, "application/pdf")},
    )
    assert r.status_code == 409 and "fail-closed" in r.text
    assert w.status_of()["state"] == "MISSING"
    for response in (w.associate(requirement["id"], spare["id"]), k.attach(letter["id"])):
        assert response.status_code == 409 and "Unscanned" in response.text, response.text
    assert _links(w, document_id=spare["id"]) == [] and _links(w, document_id=letter["id"]) == []

    _set_scan(migrator_engine, linked, "REJECTED")
    assert w.status_of()["state"] == "MISSING"
    _set_scan(migrator_engine, linked, "CLEAN")  # what a provisioned scanner would record
    assert w.status_of()["state"] == "SATISFIED"
