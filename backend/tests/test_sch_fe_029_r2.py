"""SCH-029-R2: eligibility of evidence, the India date boundary, concurrent requests, identifier
sensitivity, verification reset for Trust and School documents and the history read of evidence.
Disposable MariaDB only; all data is synthetic."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.documents import requirements as requirement_service
from app.documents import service as document_service
from app.documents import trust_service
from app.documents.models import ComplianceRequirement, InstitutionalDocumentLink
from app.documents.storage import LocalTempStorageBackend, configure_storage_backend
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_residual_002_governance_documents import _client, _ws
from tests.test_sch_fe_029_r1 import PDF, TODAY, World

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path: Path):
    configure_storage_backend(LocalTempStorageBackend(tmp_path))
    try:
        yield
    finally:
        configure_storage_backend(None)


def _second(w: World):
    """A second signed-in browser of the same manager, so two requests can run at once."""
    client = _client(w.sessions, w.manager.user_id, f"{w.org}_second")
    return client, _ws(client, w.org, w.s1.id)


def _race(monkeypatch, *calls) -> list:
    """Run two requests together. Each pauses at its audit write, after its checks and before its
    commit, until the other arrives there too. Where locking is right the other cannot arrive, the
    pause times out and the two are served one after the other."""
    barrier = threading.Barrier(len(calls))
    for module in (document_service, requirement_service, trust_service):
        original = module.tenant_event

        def paused(*args, _original=original, **kwargs):
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                pass
            return _original(*args, **kwargs)

        monkeypatch.setattr(module, "tenant_event", paused)
    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        results = [f.result(timeout=60) for f in [pool.submit(call) for call in calls]]
    monkeypatch.undo()
    return results


def _codes(results) -> list[int]:
    return sorted(r.status_code for r in results)


def _links(w: World, **where) -> list[InstitutionalDocumentLink]:
    with w.sessions() as session:
        stmt = select(InstitutionalDocumentLink).filter_by(organization_id=w.org, **where)
        return list(session.scalars(stmt.order_by(InstitutionalDocumentLink.id)).all())


def _affiliation(w: World) -> str:
    r = w.cm.post(
        f"{w.base}/affiliations", headers=w.hm,
        json={
            "record_kind": "AFFILIATION", "authority_name": "Synthetic Board", "affiliation_number": "R2-1",
            "effective_from": TODAY.isoformat(), "change_reason": "Recorded",
        },
    )
    assert r.status_code == 201, r.text
    return f"{w.base}/affiliations/{r.json()['id']}/documents"


def _upload_version(w: World, document: dict) -> dict:
    r = w.cm.post(
        f"{w.base}/documents/{document['id']}/versions", headers=w.hm,
        data={"expected_row_version": str(document["row_version"]), "change_reason": "New scan"},
        files={"file": ("new.pdf", PDF, "application/pdf")},
    )
    assert r.status_code == 201, r.text
    return r.json()["document"]


def _set_scan(migrator_engine, document: dict, status: str) -> None:
    """What a scanner would record; the application account cannot write it."""
    with migrator_engine.begin() as connection:
        connection.execute(
            text("UPDATE institutional_document_version SET scan_status = :s WHERE id = :i"),
            {"s": status, "i": document["current_version_id"]},
        )


# ── A: eligibility ──────────────────────────────────────────────────────────────────────────


def test_a_rejected_current_version_never_satisfies(sessions: Sessions, migrator_engine, monkeypatch) -> None:
    w = World(sessions, "R2a")
    requirement = w.requirement(w.ct, w.ht, w.trust, verification_required=True).json()
    doc = w.document()
    assert w.associate(requirement["id"], doc["id"]).status_code == 201
    doc = w.verify(w.read(doc["id"])["document"])
    assert w.status_of()["state"] == "SATISFIED"

    # Verified by the institution, rejected by the scan: the scan wins.
    _set_scan(migrator_engine, doc, "REJECTED")
    item = w.status_of()
    assert item["state"] == "MISSING"
    assert item["evidence"][0]["verification_status"] == "INTERNALLY_REVIEWED"
    assert "Rejected" in item["evidence"][0]["ineligible_reason"]

    # An eligible replacement is judged afresh, and needs its own verification.
    doc = _upload_version(w, w.read(doc["id"])["document"])
    assert w.status_of()["state"] == "UNVERIFIED"
    assert w.status_of()["evidence"][0]["scan_status"] == "UNSCANNED"  # never reported as clean
    doc = w.verify(doc)
    assert w.status_of()["state"] == "SATISFIED"

    # The acceptable earlier version does not stand in for a rejected current one.
    doc = _upload_version(w, doc)
    _set_scan(migrator_engine, doc, "REJECTED")
    assert w.status_of()["state"] == "MISSING"

    # Where scanning is enforced, an unscanned file satisfies nothing.
    _set_scan(migrator_engine, doc, "UNSCANNED")
    assert w.status_of()["state"] == "UNVERIFIED"
    monkeypatch.setattr("app.documents.storage.scanning_is_enforced", lambda: True)
    assert w.status_of()["state"] == "MISSING"
    monkeypatch.undo()

    retired = w.cm.post(
        f"{w.base}/documents/{doc['id']}/retire", headers=w.hm,
        json={"expected_row_version": doc["row_version"], "change_reason": "Withdrawn"},
    )
    assert retired.status_code == 200, retired.text
    assert w.status_of()["state"] == "MISSING"


# ── B: the India date boundary ──────────────────────────────────────────────────────────────


def _clock(monkeypatch, instant: datetime) -> None:
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    monkeypatch.setattr(document_service, "datetime", Fixed)


def test_dates_change_at_midnight_in_india(sessions: Sessions, monkeypatch) -> None:
    w = World(sessions, "R2b")
    day = TODAY + timedelta(days=10)
    w.requirement(w.ct, w.ht, w.trust, effective_from=day.isoformat(), requirement_code="STARTS")
    last = w.requirement(w.ct, w.ht, w.trust, requirement_code="EXPIRY", verification_required=False).json()
    due = w.requirement(
        w.ct, w.ht, w.trust, requirement_code="RENEWAL", category="BUILDING_SAFETY", verification_required=False
    ).json()
    expiring = w.document(expiry_date=day - timedelta(days=1))
    renewing = w.document(
        "BUILDING_SAFETY", "Structural certificate", expiry_date=day + timedelta(days=300), renewal_due_on=day
    )
    assert w.associate(last["id"], expiring["id"]).status_code == 201
    assert w.associate(due["id"], renewing["id"]).status_code == 201
    before_midnight = datetime.combine(day - timedelta(days=1), datetime.min.time(), UTC).replace(
        hour=18, minute=29, second=59
    )

    _clock(monkeypatch, before_midnight)  # 23:59:59 in India
    assert w.status_of("STARTS") is None
    assert w.status_of("EXPIRY")["state"] != "EXPIRED"  # the expiry date itself is still valid
    assert w.status_of("RENEWAL")["state"] == "SATISFIED"

    _clock(monkeypatch, before_midnight + timedelta(seconds=1))  # 00:00:00 the next day
    assert w.status_of("STARTS")["state"] == "MISSING"
    assert w.status_of("EXPIRY")["state"] == "EXPIRED"
    assert w.status_of("RENEWAL")["state"] == "ATTENTION_REQUIRED"
    r = w.cm.get(f"{w.base}/document-compliance", headers=w.hm)
    assert r.json()["evaluated_on"] == day.isoformat()


# ── C: concurrent requests ──────────────────────────────────────────────────────────────────


def test_one_draft_is_activated_or_retired_once(sessions: Sessions, monkeypatch) -> None:
    w = World(sessions, "R2c1")
    draft = w.requirement(w.cm, w.hm, f"{w.base}/document-requirements", activate=False).json()
    client, headers = _second(w)
    url = f"{w.base}/document-requirements/{draft['id']}"
    body = {"expected_row_version": draft["row_version"]}
    results = _race(
        monkeypatch,
        lambda: w.cm.post(f"{url}/activate", headers=w.hm, json=body),
        lambda: client.post(f"{url}/retire", headers=headers, json={**body, "change_reason": "Not needed"}),
    )
    assert _codes(results) == [200, 409]
    assert len(w.events("compliance_requirement.activated")) + len(w.events("compliance_requirement.retired")) == 1


def test_two_overlapping_definitions_cannot_both_become_active(sessions: Sessions, monkeypatch) -> None:
    w = World(sessions, "R2c2")
    url = f"{w.base}/document-requirements"
    first = w.requirement(w.cm, w.hm, url, activate=False).json()
    other = w.requirement(w.cm, w.hm, url, activate=False, name="Another wording").json()
    client, headers = _second(w)
    results = _race(
        monkeypatch,
        lambda: w.cm.post(f"{url}/{first['id']}/activate", headers=w.hm, json={"expected_row_version": first["row_version"]}),
        lambda: client.post(f"{url}/{other['id']}/activate", headers=headers, json={"expected_row_version": other["row_version"]}),
    )
    assert _codes(results) == [200, 409]
    with sessions() as session:
        states = session.scalars(select(ComplianceRequirement.status).where(ComplianceRequirement.organization_id == w.org)).all()
    assert sorted(states) == ["ACTIVE", "DRAFT"]


@pytest.mark.parametrize("target", ["affiliation", "requirement"])
def test_identical_evidence_is_attached_once(sessions: Sessions, monkeypatch, target: str) -> None:
    w = World(sessions, f"R2c3{target[:3]}")
    if target == "affiliation":
        url = _affiliation(w)
        doc = w.document("AFFILIATION_EVIDENCE", "Letter")
    else:
        requirement = w.requirement(w.ct, w.ht, w.trust).json()
        url = f"{w.base}/document-requirements/{requirement['id']}/evidence"
        doc = w.document()
    client, headers = _second(w)
    results = _race(
        monkeypatch,
        lambda: w.cm.post(url, headers=w.hm, json={"document_id": doc["id"]}),
        lambda: client.post(url, headers=headers, json={"document_id": doc["id"]}),
    )
    assert _codes(results) == [201, 409], [r.text for r in results]
    assert len(_links(w, document_id=doc["id"])) == 1
    assert len(w.events("institutional_document_link.created")) == 1


def test_a_trust_document_is_linked_once(sessions: Sessions, monkeypatch) -> None:
    w = World(sessions, "R2c3t")
    manager = sup.make_person(sessions, w.tenant, "R2c3t_docs")
    role = sup.make_role(
        sessions, w.tenant, "R2c3t_r", ("trust_document.view", "trust_document.manage", "trust_governance.view", "trust_governance.manage")
    )
    sup.give(sessions, w.tenant.context, manager, role)
    clients = [_client(sessions, manager.user_id, f"R2c3t_{n}") for n in (1, 2)]
    heads = [_ws(c, w.org) for c in clients]
    org = f"/api/v1/organizations/{w.org}"
    body = clients[0].post(
        f"{org}/governance-register/bodies", headers=heads[0],
        json={"body_code": "BOARD", "name": "Board", "body_type": "BOARD_OF_TRUSTEES"},
    )
    assert body.status_code == 201, body.text
    doc = clients[0].post(
        f"{org}/trust-documents", headers=heads[0], json={"category": "TRUST_DEED", "title": "Deed"}
    ).json()
    url = f"{org}/trust-documents/{doc['id']}/links"
    link = {"resource_kind": "GOVERNING_BODY", "target_id": body.json()["id"]}
    results = _race(
        monkeypatch,
        lambda: clients[0].post(url, headers=heads[0], json=link),
        lambda: clients[1].post(url, headers=heads[1], json=link),
    )
    assert _codes(results) == [201, 409], [r.text for r in results]
    assert len(_links(w, document_id=doc["id"])) == 1


def test_attach_and_remove_keep_a_consistent_history(sessions: Sessions, monkeypatch) -> None:
    w = World(sessions, "R2c4")
    url = _affiliation(w)
    doc = w.document("AFFILIATION_EVIDENCE", "Letter")
    first = w.cm.post(url, headers=w.hm, json={"document_id": doc["id"]}).json()
    client, headers = _second(w)
    removed, attached = _race(
        monkeypatch,
        lambda: w.cm.post(f"{url}/{first['id']}/remove", headers=w.hm, json={"reason": "Wrong year"}),
        lambda: client.post(url, headers=headers, json={"document_id": doc["id"]}),
    )
    assert removed.status_code == 200, removed.text
    assert attached.status_code in (201, 409), attached.text
    links = _links(w, document_id=doc["id"])
    assert links[0].removed_at is not None and links[0].removal_reason == "Wrong year"
    assert sum(link.removed_at is None for link in links) == (1 if attached.status_code == 201 else 0)
    assert len(links) == (2 if attached.status_code == 201 else 1)

    # Two removals of the same association: one ends it, the other is told it has gone.
    again = w.cm.post(url, headers=w.hm, json={"document_id": doc["id"]})
    current = again.json()["id"] if again.status_code == 201 else attached.json()["id"]
    target = f"{url}/{current}/remove"
    before = len(w.events("institutional_document_link.removed"))
    results = _race(
        monkeypatch,
        lambda: w.cm.post(target, headers=w.hm, json={"reason": "One"}),
        lambda: client.post(target, headers=headers, json={"reason": "Two"}),
    )
    assert _codes(results) == [200, 409], [r.text for r in results]
    assert len(w.events("institutional_document_link.removed")) == before + 1


def test_retirement_and_evidence_changes_do_not_cross(sessions: Sessions, monkeypatch) -> None:
    w = World(sessions, "R2c5")
    requirement = w.requirement(w.cm, w.hm, f"{w.base}/document-requirements").json()
    evidence = f"{w.base}/document-requirements/{requirement['id']}/evidence"
    doc = w.document()
    client, headers = _second(w)
    retired, attached = _race(
        monkeypatch,
        lambda: w.cm.post(
            f"{w.base}/document-requirements/{requirement['id']}/retire", headers=w.hm,
            json={"expected_row_version": requirement["row_version"], "change_reason": "Withdrawn"},
        ),
        lambda: client.post(evidence, headers=headers, json={"document_id": doc["id"]}),
    )
    assert retired.status_code == 200, retired.text
    assert attached.status_code in (201, 404), attached.text
    assert len(_links(w, document_id=doc["id"])) == (1 if attached.status_code == 201 else 0)
    assert w.status_of() is None
    assert client.post(evidence, headers=headers, json={"document_id": doc["id"]}).status_code == 404


@pytest.mark.parametrize("competitor", ["verify", "replace"])
def test_a_correction_never_leaves_an_unchecked_value_verified(sessions: Sessions, monkeypatch, competitor: str) -> None:
    w = World(sessions, f"R2c6{competitor[:3]}")
    doc = w.document(reference_number="F/1")
    if competitor == "replace":
        doc = w.verify(doc)
    client, headers = _second(w)

    def other():
        url = f"{w.base}/documents/{doc['id']}"
        if competitor == "verify":
            return client.post(
                f"{url}/verify", headers=headers,
                json={"expected_row_version": doc["row_version"], "verification_status": "INTERNALLY_REVIEWED"},
            )
        return client.post(
            f"{url}/versions", headers=headers,
            data={"expected_row_version": str(doc["row_version"]), "change_reason": "New scan"},
            files={"file": ("new.pdf", PDF, "application/pdf")},
        )

    corrected, competing = _race(monkeypatch, lambda: w.patch(doc, reference_number="F/2"), other)
    assert sorted([corrected.status_code, competing.status_code])[1] == 409, (corrected.text, competing.text)
    detail = w.read(doc["id"])
    now = detail["document"]
    assert now["row_version"] > doc["row_version"]
    if corrected.status_code == 200:
        assert now["reference_number"] == "F/2" and now["verification_status"] == "INSTITUTION_PROVIDED"
        assert len(detail["versions"]) == 1
        assert len(w.events("institutional_document.verified")) == (1 if competitor == "replace" else 0)
        assert len(w.events("institutional_document_version.created")) == 0
    else:
        assert now["reference_number"] == "F/1"
        assert not w.events("institutional_document.updated")
        assert len(detail["versions"]) == (2 if competitor == "replace" else 1)


# ── D: history ──────────────────────────────────────────────────────────────────────────────


def test_history_names_the_document_and_who_removed_it(sessions: Sessions, migrator_engine) -> None:
    w = World(sessions, "R2d")
    with migrator_engine.begin() as connection:
        connection.execute(
            text("UPDATE user_account SET first_name = 'Asha', last_name = 'Rao' WHERE id = :i"),
            {"i": w.manager.user_id},
        )
    requirement = w.requirement(w.ct, w.ht, w.trust).json()
    evidence = f"{w.base}/document-requirements/{requirement['id']}/evidence"
    doc = w.document()
    link = w.associate(requirement["id"], doc["id"]).json()
    remove = f"{w.base}/document-requirement-evidence/{link['id']}/remove"
    assert w.cm.post(remove, headers=w.hm, json={"reason": "Superseded"}).status_code == 200
    assert w.associate(requirement["id"], doc["id"]).status_code == 201

    with migrator_engine.begin() as connection:  # the person has since left
        connection.execute(
            text("UPDATE organization_membership SET membership_status = 'SUSPENDED' WHERE user_id = :i"),
            {"i": w.manager.user_id},
        )
    items = w.cr.get(evidence, headers=w.hr).json()["items"]
    assert [i["document_title"] for i in items] == ["Fire NOC", "Fire NOC"]
    ended = next(i for i in items if i["removed_at"])
    assert ended["removed_by_name"] == "Asha Rao" and ended["removal_reason"] == "Superseded"
    assert "@" not in str(items)
    assert w.c2.get(evidence, headers=w.h2).status_code == 403

    # Someone who may read affiliations but not documents learns neither title nor name.
    narrow = sup.make_person(sessions, w.tenant, "R2d_narrow")
    role = sup.make_role(sessions, w.tenant, "R2d_narrow_r", ("school_regulatory.view",))
    sup.give(sessions, w.tenant.context, narrow, role, w.s1)
    with migrator_engine.begin() as connection:
        connection.execute(
            text("UPDATE organization_membership SET membership_status = 'ACTIVE' WHERE user_id = :i"),
            {"i": w.manager.user_id},
        )
    url = _affiliation(w)
    letter = w.document("AFFILIATION_EVIDENCE", "Confidential letter")
    attached = w.cm.post(url, headers=w.hm, json={"document_id": letter["id"]}).json()
    assert w.cm.post(f"{url}/{attached['id']}/remove", headers=w.hm, json={"reason": "Old"}).status_code == 200
    client = _client(sessions, narrow.user_id, "R2d_narrow")
    shown = client.get(f"{url}?include_removed=true", headers=_ws(client, w.org, w.s1.id)).json()["items"]
    assert shown[0]["document_title"] is None and shown[0]["removed_by_name"] is None


# ── E: identifier sensitivity ───────────────────────────────────────────────────────────────


def test_other_identifiers_are_sensitive_unless_classified_public(sessions: Sessions) -> None:
    w = World(sessions, "R2e")
    url = f"{w.base}/regulatory-identifiers"

    def record(identifier_type: str, value: str, client=None, headers=None, **extra):
        return (client or w.cm).post(
            url, headers=headers or w.hm,
            json={
                "identifier_type": identifier_type, "identifier_value": value, "issuing_authority": "Synthetic",
                "effective_from": TODAY.isoformat(), "change_reason": "Recorded", **extra,
            },
        )

    assert record("OTHER_INSTITUTIONAL", "SECRET-9876").status_code == 201
    assert record("OTHER_INSTITUTIONAL", "AB1").status_code == 201
    assert record("OTHER_INSTITUTIONAL", "OPEN-5555", sensitivity="PUBLIC").json()["sensitivity"] == "PUBLIC"
    assert record("UDISE_PLUS", "29010100101").status_code == 201
    assert record("UDISE_PLUS", "29010100102", sensitivity="PUBLIC").status_code == 422
    assert record("OTHER_INSTITUTIONAL", "X-1", sensitivity="OPEN").status_code == 422
    assert record("OTHER_INSTITUTIONAL", "X-2", client=w.cr, headers=w.hr, sensitivity="PUBLIC").status_code == 403

    for path in (url, f"{w.base}/regulatory-profile"):
        body = w.cr.get(path, headers=w.hr)
        if body.status_code == 404:
            continue
        assert "SECRET-9876" not in body.text and '"AB1"' not in body.text
    shown = {i["identifier_value"]: i["value_masked"] for i in w.cr.get(url, headers=w.hr).json()["items"]}
    assert shown == {"*******9876": True, "***": True, "OPEN-5555": False, "29010100101": False}
    assert "SECRET-9876" in w.cm.get(url, headers=w.hm).text
    for event in w.events("institutional_identifier.created"):
        assert "SECRET" not in str(event.changes_json)

    # The same rule on the Trust register.
    viewer = sup.make_person(sessions, w.tenant, "R2e_view")
    keeper = sup.make_person(sessions, w.tenant, "R2e_keep")
    for person, codes, name in (
        (viewer, ("trust_legal.view",), "R2e_v"), (keeper, ("trust_legal.view", "trust_legal.manage"), "R2e_k"),
    ):
        sup.give(sessions, w.tenant.context, person, sup.make_role(sessions, w.tenant, name, codes))
    cv = _client(sessions, viewer.user_id, "R2e_view")
    ck = _client(sessions, keeper.user_id, "R2e_keep")
    trust_url = f"/api/v1/organizations/{w.org}/legal-entity/identifiers"
    base = {"identifier_type": "OTHER_INSTITUTIONAL", "issuing_authority": "Synthetic",
            "effective_from": TODAY.isoformat(), "change_reason": "Recorded"}
    r = ck.post(trust_url, headers=_ws(ck, w.org), json={**base, "identifier_value": "TRUSTSECRET1234"})
    assert r.status_code == 201, r.text
    r = ck.post(trust_url, headers=_ws(ck, w.org), json={**base, "identifier_value": "TRUSTOPEN", "sensitivity": "PUBLIC"})
    assert r.status_code == 201, r.text
    listed = cv.get(trust_url, headers=_ws(cv, w.org))
    assert listed.status_code == 200 and "TRUSTSECRET" not in listed.text and "TRUSTOPEN" in listed.text
    assert "TRUSTSECRET1234" in ck.get(trust_url, headers=_ws(ck, w.org)).text


# ── F: one verification rule ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("change", "resets"),
    [
        ({"title": "Deed (amended)"}, True),
        ({"category": "LEGAL_REGISTRATION"}, True),
        ({"issuing_authority": "Registrar"}, True),
        ({"reference_number": "T/2", "change_reason": "Mistyped"}, True),
        ({"issue_date": "2020-01-02", "change_reason": "Mistyped"}, True),
        ({"effective_from": "2020-01-03", "change_reason": "Mistyped"}, True),
        ({"expiry_date": "2099-01-01", "change_reason": "Mistyped"}, True),
        ({"conditions_text": "Subject to renewal"}, True),
        ({"renewal_reminder_days": 45}, False),
        ({"retention_classification": "PERMANENT"}, False),
        ({"renewal_due_on": "2098-01-01", "change_reason": "Plan"}, False),
        ({"description": "A note"}, False),
    ],
)
def test_trust_amendments_reset_verification_only_for_material_changes(
    sessions: Sessions, migrator_engine, change: dict, resets: bool
) -> None:
    w = World(sessions, "R2f")
    manager = sup.make_person(sessions, w.tenant, "R2f_docs")
    role = sup.make_role(sessions, w.tenant, "R2f_r", ("trust_document.view", "trust_document.manage"))
    sup.give(sessions, w.tenant.context, manager, role)
    client = _client(sessions, manager.user_id, "R2f_docs")
    headers = _ws(client, w.org)
    url = f"/api/v1/organizations/{w.org}/trust-documents"
    doc = client.post(url, headers=headers, json={"category": "TRUST_DEED", "title": "Deed", "reference_number": "T/1"}).json()
    # Trust documents have no verification action of their own, so the state is seeded.
    with migrator_engine.begin() as connection:
        connection.execute(
            text("UPDATE institutional_document SET verification_status = 'INTERNALLY_REVIEWED' WHERE id = :i"),
            {"i": doc["id"]},
        )
    r = client.patch(f"{url}/{doc['id']}", headers=headers, json={"expected_row_version": doc["row_version"], **change})
    assert r.status_code == 200, r.text
    assert r.json()["verification_status"] == ("INSTITUTION_PROVIDED" if resets else "INTERNALLY_REVIEWED")
    event = w.events("institutional_document.updated")[-1]
    assert ("verification_status" in event.changes_json) is resets


def test_a_trust_renewal_without_a_file_resets_verification(sessions: Sessions, migrator_engine) -> None:
    w = World(sessions, "R2fr")
    manager = sup.make_person(sessions, w.tenant, "R2fr_docs")
    role = sup.make_role(sessions, w.tenant, "R2fr_r", ("trust_document.view", "trust_document.manage"))
    sup.give(sessions, w.tenant.context, manager, role)
    client = _client(sessions, manager.user_id, "R2fr_docs")
    headers = _ws(client, w.org)
    url = f"/api/v1/organizations/{w.org}/trust-documents"
    doc = client.post(
        url, headers=headers,
        json={"category": "INSURANCE", "title": "Policy", "expiry_date": (TODAY + timedelta(days=30)).isoformat()},
    ).json()
    with migrator_engine.begin() as connection:
        connection.execute(
            text("UPDATE institutional_document SET verification_status = 'INTERNALLY_REVIEWED' WHERE id = :i"),
            {"i": doc["id"]},
        )
    r = client.post(
        f"{url}/{doc['id']}/renewals", headers=headers,
        data={
            "expected_row_version": str(doc["row_version"]), "renewed_on": TODAY.isoformat(), "reason": "Renewed",
            "expiry_date": (TODAY + timedelta(days=400)).isoformat(),
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["document"]["verification_status"] == "INSTITUTION_PROVIDED"
    assert w.events("institutional_document.renewed")[-1].changes_json["verification_status"] == {
        "from": "INTERNALLY_REVIEWED", "to": "INSTITUTION_PROVIDED",
    }
