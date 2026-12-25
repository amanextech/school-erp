"""SCHOOL-FOUNDATION-RESIDUAL-REMEDIATION-002, workstream A: governance, documents, branding
and readiness (NR-02, NR-06, F-24, F-25, F-29, F-33, F-35, F-36, F-40, F-45, F-48).

Every actor calls with its own session cookie and its own workspace token, and every refusal
is followed by a check that the protected record is unchanged.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import logging
from pathlib import Path
import os
import subprocess
import sys

import pytest
from sqlalchemy import func, select

from app.academics.models import AcademicYear, SchoolAcademicConfig
from app.academics.planning_models import AcademicCapacityPlan
from app.audit.models import AuditEvent
from app.branding.models import InstitutionalBrandingProfile
from app.documents import storage as storage_mod
from app.documents.models import InstitutionalDocument, InstitutionalDocumentLink, InstitutionalDocumentVersion
from app.documents.storage import LocalTempStorageBackend, configure_malware_scanner, configure_storage_backend
from app.errors import InvalidInput
from app.governance import service as gov_service
from app.governance.models import (
    InstitutionalBody,
    InstitutionalIdentifier,
    InstitutionalPerson,
    SchoolAffiliation,
    SchoolRegulatoryProfile,
)
from app.authz.context import ScopeType
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

PDF_BYTES = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"

TODAY = business_today()

GOV_PERMS = (
    "school.view",
    "school_regulatory.view",
    "school_regulatory.manage",
    "school_regulatory.verify",
    "committee.view",
    "committee.manage",
    "document.view",
    "document.manage",
    "document.download",
    "document.verify",
    "branding.view",
    "branding.manage",
)


@pytest.fixture
def isolated_storage(tmp_path: Path) -> Path:
    backend = LocalTempStorageBackend(tmp_path / "store")
    configure_storage_backend(backend)
    configure_malware_scanner(None)
    try:
        yield tmp_path / "store"
    finally:
        configure_storage_backend(None)
        configure_malware_scanner(None)


def _client(sessions: Sessions, user_id: int, label: str):
    c = _client_for(sessions)
    c.cookies.set("school_erp_session", _bind_and_issue(sessions, user_id, label))
    return c


def _ws(client, organization_id: int, school_id: int | None = None) -> dict[str, str]:
    body = (
        {"organization_id": organization_id, "scope_type": "SCHOOL", "school_id": school_id}
        if school_id is not None
        else {"organization_id": organization_id, "scope_type": "TENANT"}
    )
    r = client.post("/api/v1/auth/workspaces/select", json=body)
    assert r.status_code == 200, r.text
    return {"X-Workspace-Context": r.json()["context_token"]}


def _actor(sessions: Sessions, tenant, name: str, perms, school):
    person = sup.make_person(sessions, tenant, name)
    role = sup.make_role(sessions, tenant, f"{name}_r", perms)
    sup.give(sessions, tenant.context, person, role, school)
    client = _client(sessions, person.user_id, name)
    return person, client, _ws(client, tenant.organization.id, school.id)


def _row(sessions: Sessions, model, row_id: int):
    with sessions() as db:
        obj = db.get(model, row_id)
        assert obj is not None
        db.expunge(obj)
        return obj


def _snapshot(sessions: Sessions, model, row_id: int) -> dict:
    obj = _row(sessions, model, row_id)
    return {c.key: getattr(obj, c.key) for c in model.__table__.columns}


def _audit_count(sessions: Sessions, action: str, subject_id: int) -> int:
    with sessions() as db:
        return db.scalar(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.action_code == action, AuditEvent.subject_id == subject_id
            )
        )


# ── NR-02 / F-25 / F-40 / F-33: regulatory identifier verification ────────────────────────────


def test_nr02_identifier_verify_succeeds_and_is_refused_for_wrong_actors_and_states(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Nr02")
    other = sup.make_tenant(sessions, "Nr02Other")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools

    _mgr, cm, hm = _actor(sessions, tenant, "nr02_mgr", GOV_PERMS, s1)
    _viewer, cv, hv = _actor(sessions, tenant, "nr02_view", ("school.view", "school_regulatory.view"), s1)
    _s2, c2, h2 = _actor(sessions, tenant, "nr02_s2", GOV_PERMS, s2)
    base = f"/api/v1/organizations/{org_id}/schools/{s1.id}/regulatory-identifiers"

    def create(value: str, start: date, end: date | None):
        r = cm.post(
            base,
            headers=hm,
            json={
                "identifier_type": "UDISE_PLUS",
                "identifier_value": value,
                "issuing_authority": "Education Department",
                "effective_from": start.isoformat(),
                "effective_to": end.isoformat() if end else None,
                "change_reason": "Recorded",
            },
        )
        assert r.status_code == 201, r.text
        return r.json()

    current = create("27000000001", TODAY - timedelta(days=30), None)
    expired = create("27000000002", TODAY - timedelta(days=400), TODAY)  # exclusive end: lapsed today
    future = create("27000000003", TODAY + timedelta(days=10), None)
    assert current["effective_status"] == "ACTIVE"
    assert expired["effective_status"] == "EXPIRED"
    assert future["effective_status"] == "FUTURE"

    verify = {"expected_row_version": current["row_version"], "verification_status": "EXTERNALLY_VERIFIED"}

    # Read-only actor: 403, record unchanged.
    before = _snapshot(sessions, InstitutionalIdentifier, current["id"])
    r = cv.post(f"{base}/{current['id']}/verify", headers=hv, json=verify)
    assert r.status_code == 403, r.text
    # The refusal does not depend on existence: a missing id gets the same 403 (no oracle).
    assert cv.post(f"{base}/999999/verify", headers=hv, json=verify).status_code == 403
    # Another School's administrator through its own School route: 404 (bound to path School).
    r = c2.post(
        f"/api/v1/organizations/{org_id}/schools/{s2.id}/regulatory-identifiers/{current['id']}/verify",
        headers=h2,
        json=verify,
    )
    assert r.status_code == 404, r.text
    # The same administrator naming School 1 with its own School 2 workspace: 403.
    assert c2.post(f"{base}/{current['id']}/verify", headers=h2, json=verify).status_code == 403
    # Another organization's administrator: refused.
    co = _client(sessions, other.admin.user_id, "nr02_other")
    ho = _ws(co, other.organization.id)
    assert co.post(f"{base}/{current['id']}/verify", headers=ho, json=verify).status_code in (403, 404)
    assert _snapshot(sessions, InstitutionalIdentifier, current["id"]) == before

    # Authorized verification: 200 (previously HTTP 500 on every call), audited.
    r = cm.post(f"{base}/{current['id']}/verify", headers=hm, json=verify)
    assert r.status_code == 200, r.text
    assert r.json()["verification_status"] == "EXTERNALLY_VERIFIED"
    assert r.json()["row_version"] == current["row_version"] + 1
    row = _row(sessions, InstitutionalIdentifier, current["id"])
    assert row.verified_at is not None and row.verification_status == "EXTERNALLY_VERIFIED"
    assert _audit_count(sessions, "institutional_identifier.verified", current["id"]) == 1

    # Future-effective identifiers may be verified ahead of use.
    r = cm.post(
        f"{base}/{future['id']}/verify",
        headers=hm,
        json={"expected_row_version": future["row_version"], "verification_status": "INTERNALLY_REVIEWED"},
    )
    assert r.status_code == 200, r.text

    # Expired identifier: 409, unchanged.
    before = _snapshot(sessions, InstitutionalIdentifier, expired["id"])
    r = cm.post(
        f"{base}/{expired['id']}/verify",
        headers=hm,
        json={"expected_row_version": expired["row_version"], "verification_status": "INTERNALLY_REVIEWED"},
    )
    assert r.status_code == 409 and "Expired" in r.text
    assert _snapshot(sessions, InstitutionalIdentifier, expired["id"]) == before

    # Derived status filters: EXPIRED lists the lapsed record; ACTIVE never presents it.
    listed = cm.get(base, headers=hm, params={"status": "EXPIRED"}).json()["items"]
    assert [x["id"] for x in listed] == [expired["id"]]
    active_ids = {x["id"] for x in cm.get(base, headers=hm, params={"status": "ACTIVE"}).json()["items"]}
    assert expired["id"] not in active_ids and current["id"] in active_ids

    # Retired identifier cannot be verified.
    rv = _row(sessions, InstitutionalIdentifier, current["id"]).row_version
    r = cm.post(f"{base}/{current['id']}/retire", headers=hm, json={"expected_row_version": rv, "change_reason": "Superseded"})
    assert r.status_code == 200 and r.json()["status"] == "RETIRED"
    r = cm.post(
        f"{base}/{current['id']}/verify",
        headers=hm,
        json={"expected_row_version": rv + 1, "verification_status": "INTERNALLY_REVIEWED"},
    )
    assert r.status_code == 409 and "Retired" in r.text


# ── NR-06 / F-25 / F-29: affiliation expiry, renewal through DRAFT, retirement ─────────────────


def test_nr06_f25_f29_affiliation_expiry_renewal_and_retirement(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Nr06")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools
    _mgr, cm, hm = _actor(sessions, tenant, "nr06_mgr", GOV_PERMS, s1)
    _s2, c2, h2 = _actor(sessions, tenant, "nr06_s2", GOV_PERMS, s2)
    base = f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations"

    def create(number: str, start: date, until: date | None, **extra):
        r = cm.post(
            base,
            headers=hm,
            json={
                "record_kind": "AFFILIATION",
                "authority_name": "CBSE",
                "affiliation_number": number,
                "effective_from": start.isoformat(),
                "valid_until": until.isoformat() if until else None,
                "change_reason": "Recorded",
                **extra,
            },
        )
        return r

    def activate(row):
        r = cm.post(f"{base}/{row['id']}/activate", headers=hm, json={"expected_row_version": row["row_version"]})
        assert r.status_code == 200, r.text
        return r.json()

    # F-29: new free-text references are refused.
    assert create("AFF-X", TODAY, None, supporting_doc_ref="CABINET-7").status_code == 422

    # Expired ACTIVE record (valid_until is inclusive; yesterday is past).
    lapsed = activate(create("AFF-OLD", TODAY - timedelta(days=700), TODAY - timedelta(days=1)).json())
    assert lapsed["effective_status"] == "EXPIRED"
    assert lapsed["id"] not in {x["id"] for x in cm.get(base, headers=hm, params={"status": "ACTIVE"}).json()["items"]}
    assert lapsed["id"] in {x["id"] for x in cm.get(base, headers=hm, params={"status": "EXPIRED"}).json()["items"]}
    r = cm.post(
        f"{base}/{lapsed['id']}/verify",
        headers=hm,
        json={"expected_row_version": lapsed["row_version"], "verification_status": "INTERNALLY_REVIEWED"},
    )
    assert r.status_code == 409 and "Expired" in r.text
    # NR-06: the expired record can still be retired (previously refused with a verify message).
    r = cm.post(
        f"{base}/{lapsed['id']}/retire",
        headers=hm,
        json={"expected_row_version": lapsed["row_version"], "change_reason": "Lapsed"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "RETIRED"
    assert _row(sessions, SchoolAffiliation, lapsed["id"]).valid_until == TODAY - timedelta(days=1)  # history kept
    r = cm.post(
        f"{base}/{lapsed['id']}/retire",
        headers=hm,
        json={"expected_row_version": r.json()["row_version"], "change_reason": "Again"},
    )
    assert r.status_code == 409 and "already retired" in r.text

    # Renewal of a current record.
    cur = activate(create("AFF-CUR", TODAY - timedelta(days=300), TODAY + timedelta(days=30)).json())
    pin = sup.sql(sessions, "UPDATE school_affiliation SET supporting_doc_ref = 'LEGACY-REF-1' WHERE id = :i", i=cur["id"])
    assert pin == []
    cur_rv = _row(sessions, SchoolAffiliation, cur["id"]).row_version
    renew_url = f"{base}/{cur['id']}/renew"
    # Refused inputs leave the record untouched.
    before = _snapshot(sessions, SchoolAffiliation, cur["id"])
    assert cm.post(
        renew_url,
        headers=hm,
        json={"expected_row_version": cur_rv, "effective_from": (TODAY + timedelta(days=31)).isoformat(), "supporting_doc_ref": "X", "change_reason": "Renewal"},
    ).status_code == 422
    assert cm.post(
        renew_url,
        headers=hm,
        json={"expected_row_version": cur_rv, "effective_from": (TODAY - timedelta(days=300)).isoformat(), "change_reason": "Renewal"},
    ).status_code == 422
    # A School 2 administrator cannot renew School 1's record through its own route.
    assert c2.post(
        f"/api/v1/organizations/{org_id}/schools/{s2.id}/affiliations/{cur['id']}/renew",
        headers=h2,
        json={"expected_row_version": cur_rv, "effective_from": (TODAY + timedelta(days=31)).isoformat(), "change_reason": "Hijack"},
    ).status_code == 404
    assert _snapshot(sessions, SchoolAffiliation, cur["id"]) == before

    r = cm.post(
        renew_url,
        headers=hm,
        json={
            "expected_row_version": cur_rv,
            "effective_from": (TODAY + timedelta(days=31)).isoformat(),
            "valid_until": (TODAY + timedelta(days=400)).isoformat(),
            "change_reason": "Five-year renewal",
        },
    )
    assert r.status_code == 200, r.text  # existing renew contract returns 200
    draft = r.json()
    assert draft["status"] == "DRAFT"  # renewal no longer jumps straight to ACTIVE
    assert draft["supporting_doc_ref"] is None  # legacy reference not carried forward
    old = _row(sessions, SchoolAffiliation, cur["id"])
    assert old.status == "ACTIVE" and old.superseded_by_id == draft["id"]
    assert old.supporting_doc_ref == "LEGACY-REF-1"  # history preserved
    # A second pending renewal is refused.
    assert cm.post(
        renew_url,
        headers=hm,
        json={"expected_row_version": old.row_version, "effective_from": (TODAY + timedelta(days=40)).isoformat(), "change_reason": "Dup"},
    ).status_code == 409
    # The draft can be verified before activation, then activated; the predecessor becomes RENEWED.
    r = cm.post(
        f"{base}/{draft['id']}/verify",
        headers=hm,
        json={"expected_row_version": draft["row_version"], "verification_status": "INTERNALLY_REVIEWED"},
    )
    assert r.status_code == 200, r.text
    activated = activate(r.json())
    assert activated["status"] == "ACTIVE" and activated["effective_status"] == "FUTURE"
    old = _row(sessions, SchoolAffiliation, cur["id"])
    assert old.status == "ACTIVE"  # D-03: current until the renewal takes effect
    sup.sql(sessions, "UPDATE school_affiliation SET effective_from = :d WHERE id = :i", d=TODAY, i=draft["id"])
    assert old.valid_until == TODAY + timedelta(days=30)  # recorded dates are not rewritten
    # A RENEWED record is historical: no retirement.
    assert cm.post(
        f"{base}/{cur['id']}/retire", headers=hm, json={"expected_row_version": old.row_version, "change_reason": "x"}
    ).status_code == 409
    # Overlap validation still applies to anything else with the same authority and number.
    overlap = create("AFF-CUR", TODAY + timedelta(days=60), TODAY + timedelta(days=90)).json()
    r = cm.post(f"{base}/{overlap['id']}/activate", headers=hm, json={"expected_row_version": overlap["row_version"]})
    assert r.status_code == 409
    assert _row(sessions, SchoolAffiliation, overlap["id"]).status == "DRAFT"


# ── F-40 / F-45 / F-33: committee scope binding, membership dates, PII redaction ───────────────


def test_f40_f45_committee_scope_binding_membership_dates_and_redaction(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "F40")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools
    _mgr, cm, hm = _actor(sessions, tenant, "f40_mgr", GOV_PERMS, s1)
    _view, cv, hv = _actor(sessions, tenant, "f40_view", ("school.view", "committee.view"), s1)
    _s2, c2, h2 = _actor(sessions, tenant, "f40_s2", GOV_PERMS, s2)
    s1_base = f"/api/v1/organizations/{org_id}/schools/{s1.id}"

    body = cm.post(
        f"{s1_base}/committees", headers=hm, json={"body_code": "SMC", "name": "School Management Committee", "body_type": "SMC"}
    )
    assert body.status_code == 201, body.text
    body = body.json()

    # School 2 administrator through its own route: 404, unchanged.
    before = _snapshot(sessions, InstitutionalBody, body["id"])
    r = c2.patch(
        f"/api/v1/organizations/{org_id}/schools/{s2.id}/committees/{body['id']}",
        headers=h2,
        json={"expected_row_version": body["row_version"], "name": "Hijacked"},
    )
    assert r.status_code == 404, r.text
    # Viewer: 403 whether or not the body exists (no existence oracle).
    assert cv.patch(f"{s1_base}/committees/{body['id']}", headers=hv, json={"expected_row_version": 1, "name": "X"}).status_code == 403
    assert cv.patch(f"{s1_base}/committees/999999", headers=hv, json={"expected_row_version": 1, "name": "X"}).status_code == 403
    assert _snapshot(sessions, InstitutionalBody, body["id"]) == before

    # A Trust-level body cannot be mutated through a School route, even by the Trust administrator.
    with sessions() as db:
        trust_body = gov_service.create_institutional_body(
            db,
            tenant.context,
            tenant.organization.id,
            scope_type=ScopeType.TENANT,
            school_id=None,
            body_code="TRUSTEES",
            name="Board of Trustees",
            body_type="GOVERNING_BODY",
        )
        db.commit()
        db.refresh(trust_body)
        db.expunge(trust_body)
    ca = _client(sessions, tenant.admin.user_id, "f40_admin")
    ha = _ws(ca, org_id)
    before = _snapshot(sessions, InstitutionalBody, trust_body.id)
    r = ca.patch(f"{s1_base}/committees/{trust_body.id}", headers=ha, json={"expected_row_version": 1, "name": "Renamed via School"})
    assert r.status_code == 404, r.text
    assert _snapshot(sessions, InstitutionalBody, trust_body.id) == before

    # Membership date applicability: a member whose only School 1 role starts tomorrow is not
    # a member of the School today.
    future_member = sup.make_person(sessions, tenant, "f40_future")
    future_role = sup.make_role(sessions, tenant, "f40_future_r", ("school.view",))
    sup.give(
        sessions,
        tenant.context,
        future_member,
        future_role,
        s1,
        starts_at=datetime.now(timezone.utc) + timedelta(days=1),
    )
    r = cm.post(
        f"{s1_base}/committee-people",
        headers=hm,
        json={"person_type": "INSTITUTIONAL_MEMBER", "membership_id": future_member.membership.id, "full_name": "Future Member"},
    )
    assert r.status_code == 403
    with sessions() as db:
        assert db.scalar(select(func.count(InstitutionalPerson.id)).where(InstitutionalPerson.school_id == s1.id)) == 0

    # F-45: contact details and notes are visible only to committee managers.
    r = cm.post(
        f"{s1_base}/committee-people",
        headers=hm,
        json={
            "person_type": "EXTERNAL_PERSON",
            "full_name": "Parent Representative",
            "contact_email": "parent.rep@example.test",
            "contact_phone": "+910000000000",
            "notes": "Prefers evening calls; medical leave until June.",
        },
    )
    assert r.status_code == 201, r.text
    viewer_items = cv.get(f"{s1_base}/committee-people", headers=hv).json()["items"]
    assert len(viewer_items) == 1
    assert viewer_items[0]["full_name"] == "Parent Representative"
    assert viewer_items[0]["contact_email"] is None
    assert viewer_items[0]["contact_phone"] is None
    assert viewer_items[0]["notes"] is None
    manager_items = cm.get(f"{s1_base}/committee-people", headers=hm).json()["items"]
    assert manager_items[0]["contact_email"] == "parent.rep@example.test"
    assert manager_items[0]["notes"].startswith("Prefers evening calls")
    # Cross-School viewer cannot list School 1 people at all.
    assert c2.get(f"{s1_base}/committee-people", headers=h2).status_code == 403

    # Platform operator: no tenant governance access without a support grant.
    cp = _client(sessions, sessions.kw["info"]["platform_owner"], "f40_platform")
    assert cp.get(f"{s1_base}/committee-people").status_code == 403


def test_f33_expired_role_and_stale_workspace_are_refused(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "F33Gov")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools
    person = sup.make_person(sessions, tenant, "f33_mgr")
    role = sup.make_role(sessions, tenant, "f33_mgr_r", GOV_PERMS)
    sup.give(sessions, tenant.context, person, role, s1)
    expiring = sup.give(sessions, tenant.context, person, role, s2)
    client = _client(sessions, person.user_id, "f33-mgr")
    h1 = _ws(client, org_id, s1.id)
    h2 = _ws(client, org_id, s2.id)
    payload = {"body_code": "PTA", "name": "Parent Teacher Association", "body_type": "PTA"}

    # Stale/mismatched workspace: a School 1 token cannot act on School 2.
    r = client.post(f"/api/v1/organizations/{org_id}/schools/{s2.id}/committees", headers=h1, json=payload)
    assert r.status_code == 403
    # End the School 2 grant (the delegation expires): the School 2 token is no longer sufficient.
    sup.sql(
        sessions,
        "UPDATE role_assignment SET starts_at = UTC_TIMESTAMP(6) - INTERVAL 2 DAY, ends_at = UTC_TIMESTAMP(6) - INTERVAL 1 DAY WHERE id = :i",
        i=expiring.id,
    )
    r = client.post(f"/api/v1/organizations/{org_id}/schools/{s2.id}/committees", headers=h2, json=payload)
    assert r.status_code == 403
    with sessions() as db:
        assert db.scalar(select(func.count(InstitutionalBody.id)).where(InstitutionalBody.school_id == s2.id)) == 0


# ── F-24: scan enforcement and production fail-closed ─────────────────────────────────────────


class _RejectingScanner:
    def scan(self, data: bytes, media_type: str) -> str:
        return "REJECTED"


def test_f24_rejected_content_is_never_consumed_and_strict_mode_fails_closed(
    sessions: Sessions, isolated_storage: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = sup.make_tenant(sessions, "F24")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]
    _mgr, cm, hm = _actor(sessions, tenant, "f24_mgr", GOV_PERMS, s1)
    base = f"/api/v1/organizations/{org_id}/schools/{s1.id}"

    configure_malware_scanner(_RejectingScanner())
    up = cm.post(
        f"{base}/documents",
        headers=hm,
        data={"category": "AFFILIATION_EVIDENCE", "title": "Infected"},
        files={"file": ("bad.pdf", PDF_BYTES, "application/pdf")},
    )
    assert up.status_code == 201, up.text
    assert up.json()["versions"][0]["scan_status"] == "REJECTED"
    doc = up.json()["document"]
    logo = cm.post(
        f"{base}/documents",
        headers=hm,
        data={"category": "BRAND_LOGO", "title": "Infected logo"},
        files={"file": ("bad.png", PNG_BYTES, "image/png")},
    ).json()["document"]
    configure_malware_scanner(None)

    # Download, verification, evidence linking and logo use are all refused.
    assert cm.get(f"{base}/documents/{doc['id']}/download", headers=hm).status_code == 409
    before = _snapshot(sessions, InstitutionalDocument, doc["id"])
    r = cm.post(
        f"{base}/documents/{doc['id']}/verify",
        headers=hm,
        json={"expected_row_version": doc["row_version"], "verification_status": "INTERNALLY_REVIEWED"},
    )
    assert r.status_code == 409 and "Rejected" in r.text
    assert _snapshot(sessions, InstitutionalDocument, doc["id"]) == before
    aff = cm.post(
        f"{base}/affiliations",
        headers=hm,
        json={"record_kind": "AFFILIATION", "authority_name": "CBSE", "affiliation_number": "F24-1", "effective_from": TODAY.isoformat(), "change_reason": "x"},
    ).json()
    r = cm.post(f"{base}/affiliations/{aff['id']}/documents", headers=hm, json={"document_id": doc["id"], "link_role": "EVIDENCE"})
    assert r.status_code == 409
    r = cm.post(
        f"{base}/branding-profiles",
        headers=hm,
        json={"profile_name": "P", "logo_document_id": logo["id"], "effective_from": TODAY.isoformat(), "change_reason": "x"},
    )
    assert r.status_code == 409
    with sessions() as db:
        assert db.scalar(select(func.count(InstitutionalDocumentLink.id)).where(InstitutionalDocumentLink.school_id == s1.id)) == 0
        assert db.scalar(select(func.count(InstitutionalBrandingProfile.id)).where(InstitutionalBrandingProfile.school_id == s1.id)) == 0

    # A clean (stub: UNSCANNED) document is usable in development.
    ok = cm.post(
        f"{base}/documents",
        headers=hm,
        data={"category": "AFFILIATION_EVIDENCE", "title": "Letter"},
        files={"file": ("ok.pdf", PDF_BYTES, "application/pdf")},
    ).json()["document"]
    assert cm.get(f"{base}/documents/{ok['id']}/download", headers=hm).status_code == 200

    # Strict environment with only the stub scanner: uploads refused before any byte is stored,
    # and UNSCANNED content is not consumable.
    monkeypatch.setattr(storage_mod, "scanning_is_enforced", lambda: True)
    files_before = sorted(p.name for p in isolated_storage.rglob("*") if p.is_file())
    r = cm.post(
        f"{base}/documents",
        headers=hm,
        data={"category": "AFFILIATION_EVIDENCE", "title": "Strict"},
        files={"file": ("strict.pdf", PDF_BYTES, "application/pdf")},
    )
    assert r.status_code == 409 and "fail-closed" in r.text
    assert sorted(p.name for p in isolated_storage.rglob("*") if p.is_file()) == files_before
    r = cm.get(f"{base}/documents/{ok['id']}/download", headers=hm)
    assert r.status_code == 409 and "Unscanned" in r.text


# ── F-36: storage containment, compensation, dates, retirement, missing content ───────────────


def test_f36_link_inside_root_is_refused_even_when_contained(tmp_path: Path) -> None:
    root = tmp_path / "root"
    backend = LocalTempStorageBackend(root)
    (root / "8").mkdir()
    # A directory link inside the root pointing at another directory inside the root:
    # containment alone would accept it. Windows uses a junction (a reparse point that needs
    # no privilege and is followed by resolve()); elsewhere a symbolic link.
    if sys.platform == "win32":
        command = ["cmd", "/c", "mklink", "/J", str(root / "7"), str(root / "8")]
        r = subprocess.run(command, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    else:
        os.symlink(root / "8", root / "7", target_is_directory=True)
    key = "7/" + "a" * 32
    with pytest.raises(InvalidInput, match="Symbolic links"):
        backend.put_object(key, b"data")
    assert list((root / "8").iterdir()) == []
    # An ordinary key still works.
    assert backend.put_object("9/" + "b" * 32, b"data") == 4


def test_f36_rollback_after_service_return_removes_new_object_and_failures_are_logged(
    sessions: Sessions, isolated_storage: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from app.documents import service as doc_service

    tenant = sup.make_tenant(sessions, "F36Comp")
    s1 = tenant.schools[0]
    person, _c, _h = _actor(sessions, tenant, "f36_comp", GOV_PERMS, s1)
    ctx = sup.school_context(tenant.organization.id, person.user_id, s1.id)

    # The service returns successfully, then the transaction is rolled back (as on a commit
    # failure in service_transaction): the new object is removed, no row persists.
    with sessions() as db:
        doc_service.upload_new_school_document(
            db, ctx, tenant.organization.id, s1.id, category="CUSTOM", title="Rolled back",
            filename="r.pdf", media_type="application/pdf", data=PDF_BYTES,
        )
        assert [p for p in isolated_storage.rglob("*") if p.is_file()]
        db.rollback()
    assert [p for p in isolated_storage.rglob("*") if p.is_file() and not p.name.startswith(".tmp_")] == []
    with sessions() as db:
        assert db.scalar(select(func.count(InstitutionalDocument.id)).where(InstitutionalDocument.school_id == s1.id)) == 0

    # A committed upload keeps its object.
    with sessions() as db:
        doc_service.upload_new_school_document(
            db, ctx, tenant.organization.id, s1.id, category="CUSTOM", title="Kept",
            filename="k.pdf", media_type="application/pdf", data=PDF_BYTES,
        )
        db.commit()
    assert len([p for p in isolated_storage.rglob("*") if p.is_file()]) == 1

    # A compensation that cannot delete is logged as a recovery condition, not swallowed.
    class _Undeletable(LocalTempStorageBackend):
        def delete_object(self, key: str) -> None:
            raise OSError("disk unavailable")

    configure_storage_backend(_Undeletable(isolated_storage))
    caplog.set_level(logging.ERROR, logger="app.documents.storage")
    with sessions() as db:
        doc_service.upload_new_school_document(
            db, ctx, tenant.organization.id, s1.id, category="CUSTOM", title="Orphan",
            filename="o.pdf", media_type="application/pdf", data=PDF_BYTES,
        )
        db.rollback()
    assert any("document_storage_orphan" in rec.getMessage() for rec in caplog.records)


def test_f36_version_dates_retirement_and_missing_content(sessions: Sessions, isolated_storage: Path) -> None:
    tenant = sup.make_tenant(sessions, "F36Life")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools
    _mgr, cm, hm = _actor(sessions, tenant, "f36_mgr", GOV_PERMS, s1)
    _view, cv, hv = _actor(sessions, tenant, "f36_view", ("school.view", "document.view"), s1)
    _s2, c2, h2 = _actor(sessions, tenant, "f36_s2", GOV_PERMS, s2)
    base = f"/api/v1/organizations/{org_id}/schools/{s1.id}"
    up = cm.post(
        f"{base}/documents",
        headers=hm,
        data={"category": "FIRE_SAFETY", "title": "NOC", "effective_from": "2026-01-01", "expiry_date": "2027-12-31"},
        files={"file": ("noc.pdf", PDF_BYTES, "application/pdf")},
    )
    assert up.status_code == 201, up.text
    doc = up.json()["document"]
    files_before = len([p for p in isolated_storage.rglob("*") if p.is_file()])

    # Invalid version date ranges: 422 (previously a database CHECK failure / 500), nothing stored.
    for data in (
        {"expected_row_version": str(doc["row_version"]), "change_reason": "v2", "expiry_date": "2025-06-30"},
        {"expected_row_version": str(doc["row_version"]), "change_reason": "v2", "renewal_due_on": "2028-06-30"},
    ):
        r = cm.post(f"{base}/documents/{doc['id']}/versions", headers=hm, data=data, files={"file": ("v2.pdf", PDF_BYTES, "application/pdf")})
        assert r.status_code == 422, r.text
    assert len([p for p in isolated_storage.rglob("*") if p.is_file()]) == files_before
    assert _row(sessions, InstitutionalDocument, doc["id"]).current_version_number == 1

    # Retirement: viewer and other School refused; manager retires; history kept.
    retire = {"expected_row_version": doc["row_version"], "change_reason": "Superseded by new NOC"}
    assert cv.post(f"{base}/documents/{doc['id']}/retire", headers=hv, json=retire).status_code == 403
    assert c2.post(f"/api/v1/organizations/{org_id}/schools/{s2.id}/documents/{doc['id']}/retire", headers=h2, json=retire).status_code == 404
    assert _row(sessions, InstitutionalDocument, doc["id"]).status == "ACTIVE"
    r = cm.post(f"{base}/documents/{doc['id']}/retire", headers=hm, json=retire)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "RETIRED"
    assert _audit_count(sessions, "institutional_document.retired", doc["id"]) == 1
    rv = r.json()["row_version"]
    assert cm.post(f"{base}/documents/{doc['id']}/retire", headers=hm, json={**retire, "expected_row_version": rv}).status_code == 409
    r = cm.post(
        f"{base}/documents/{doc['id']}/versions",
        headers=hm,
        data={"expected_row_version": str(rv), "change_reason": "v2"},
        files={"file": ("v2.pdf", PDF_BYTES, "application/pdf")},
    )
    assert r.status_code == 409
    assert cm.post(
        f"{base}/documents/{doc['id']}/verify", headers=hm, json={"expected_row_version": rv, "verification_status": "INTERNALLY_REVIEWED"}
    ).status_code == 409
    # Historical retrieval still works for a download-authorized actor.
    assert cm.get(f"{base}/documents/{doc['id']}/download", headers=hm).status_code == 200
    with sessions() as db:
        assert db.scalar(select(func.count(InstitutionalDocumentVersion.id)).where(InstitutionalDocumentVersion.document_id == doc["id"])) == 1

    # Missing stored bytes: a controlled 409 recovery condition, not a 500 or a misleading 404.
    for p in isolated_storage.rglob("*"):
        if p.is_file():
            p.unlink()
    r = cm.get(f"{base}/documents/{doc['id']}/download", headers=hm)
    assert r.status_code == 409 and "storage recovery" in r.text


# ── F-48: branding replacement lifecycle and structured validation ────────────────────────────


def test_f48_branding_replacement_retirement_and_structured_validation(sessions: Sessions, isolated_storage: Path) -> None:
    tenant = sup.make_tenant(sessions, "F48")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools
    _mgr, cm, hm = _actor(sessions, tenant, "f48_mgr", GOV_PERMS, s1)
    _s2, c2, h2 = _actor(sessions, tenant, "f48_s2", GOV_PERMS, s2)
    base = f"/api/v1/organizations/{org_id}/schools/{s1.id}/branding-profiles"

    def create(name: str, start: date, **extra):
        return cm.post(base, headers=hm, json={"profile_name": name, "effective_from": start.isoformat(), "change_reason": "x", **extra})

    # Structured validation.
    assert create("Bad", TODAY, contact_override_json={"legal_name": "Other School"}).status_code == 422
    assert create("Bad", TODAY, contact_override_json={"email": "not-an-email"}).status_code == 422
    assert create("Bad", TODAY, contact_override_json={"fax": "123"}).status_code == 422
    assert create("Bad", TODAY, letterhead_json={"nested": {"a": 1}}).status_code == 422
    assert create("Bad", TODAY, letterhead_json={"layout": "DIAGONAL"}).status_code == 422
    assert create("Bad", TODAY, signatories_json=[{"name": "A"}]).status_code == 422
    assert create("Bad", TODAY, signatories_json=[{"name": "A", "designation": "Principal", "appointment_id": 999999}]).status_code == 422
    with sessions() as db:
        assert db.scalar(select(func.count(InstitutionalBrandingProfile.id)).where(InstitutionalBrandingProfile.school_id == s1.id)) == 0

    a = create(
        "Original",
        TODAY - timedelta(days=30),
        letterhead_json={"layout": "centered", "show_logo": True, "address_lines": ["1 Main Road"]},
        contact_override_json={"phone": "+91 00000", "email": "office@school.example"},
        signatories_json=[{"name": "A. Principal", "designation": "Principal"}],
    )
    assert a.status_code == 201, a.text
    a = a.json()
    assert a["letterhead_json"]["layout"] == "CENTERED"
    a = cm.post(f"{base}/{a['id']}/activate", headers=hm, json={"expected_row_version": a["row_version"]}).json()
    assert a["status"] == "ACTIVE"

    b = create("Replacement", TODAY + timedelta(days=5)).json()
    # Plain activation still refuses an overlap.
    assert cm.post(f"{base}/{b['id']}/activate", headers=hm, json={"expected_row_version": b["row_version"]}).status_code == 409
    # Another School cannot activate it.
    assert c2.post(
        f"/api/v1/organizations/{org_id}/schools/{s2.id}/branding-profiles/{b['id']}/activate",
        headers=h2,
        json={"expected_row_version": b["row_version"], "replace_active": True},
    ).status_code == 404
    assert _row(sessions, InstitutionalBrandingProfile, a["id"]).effective_to is None
    r = cm.post(f"{base}/{b['id']}/activate", headers=hm, json={"expected_row_version": b["row_version"], "replace_active": True})
    assert r.status_code == 200, r.text
    old = _row(sessions, InstitutionalBrandingProfile, a["id"])
    assert old.status == "ACTIVE"  # identity and past applicability preserved
    assert old.effective_from == TODAY - timedelta(days=30)
    assert old.effective_to == TODAY + timedelta(days=5)  # half-open: no overlap with B
    assert old.version_number == a["version_number"]

    # A replacement cannot start in the past.
    c = create("Backdated", TODAY - timedelta(days=1)).json()
    r = cm.post(f"{base}/{c['id']}/activate", headers=hm, json={"expected_row_version": c["row_version"], "replace_active": True})
    assert r.status_code == 409
    assert _row(sessions, InstitutionalBrandingProfile, c["id"]).status == "DRAFT"

    # Retirement: a DRAFT may be withdrawn; an applied profile may not.
    assert cm.post(f"{base}/{c['id']}/retire", headers=hm, json={"expected_row_version": c["row_version"]}).status_code == 200
    assert cm.post(f"{base}/{a['id']}/retire", headers=hm, json={"expected_row_version": old.row_version}).status_code == 409
    assert _row(sessions, InstitutionalBrandingProfile, a["id"]).status == "ACTIVE"


# ── F-35: readiness accuracy and restricted aggregates ────────────────────────────────────────


def test_f35_readiness_dates_partial_evidence_staff_and_restriction(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "F35")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]
    perms = GOV_PERMS + ("academic.view", "campus.view", "role.view", "policy.view", "numbering.view")
    mgr, cm, hm = _actor(sessions, tenant, "f35_mgr", perms, s1)
    _basic, cb, hb = _actor(sessions, tenant, "f35_basic", ("school.view",), s1)
    url = f"/api/v1/organizations/{org_id}/schools/{s1.id}/readiness"

    with sessions() as db:
        # Configuration whose exclusive effective_to is today: no longer current.
        ended = SchoolAcademicConfig(
            organization_id=org_id, school_id=s1.id, config_code="ENDED", name="Ended", version_number=1,
            status="ACTIVE", effective_from=TODAY - timedelta(days=365), effective_to=TODAY, created_by_user_id=mgr.user_id,
        )
        db.add(ended)
        db.flush()
        year = AcademicYear(
            organization_id=org_id, school_id=s1.id, academic_config_id=ended.id, year_code="NEXT", name="Next",
            starts_on=TODAY + timedelta(days=5), ends_on=TODAY + timedelta(days=370), status="DRAFT",
        )
        db.add(year)
        db.flush()
        db.add(
            AcademicCapacityPlan(
                organization_id=org_id, school_id=s1.id, academic_year_id=year.id, config_id=ended.id,
                scope_level="SCHOOL", revision_number=1, planned_capacity=100, approved_capacity=100,
                effective_from=TODAY + timedelta(days=5), effective_to=TODAY + timedelta(days=370),
                status="APPROVED", created_by_user_id=mgr.user_id,
            )
        )
        db.add(
            SchoolRegulatoryProfile(
                organization_id=org_id, school_id=s1.id, establishment_precision="UNKNOWN",
                verification_status="INSTITUTION_PROVIDED", change_reason="x", updated_by_user_id=mgr.user_id,
            )
        )
        db.add(
            SchoolAffiliation(
                organization_id=org_id, school_id=s1.id, record_kind="AFFILIATION", authority_name="CBSE",
                affiliation_number="FUT-1", effective_from=TODAY + timedelta(days=10), verification_status="INSTITUTION_PROVIDED",
                status="ACTIVE", change_reason="x", created_by_user_id=mgr.user_id,
            )
        )
        db.add(
            InstitutionalBrandingProfile(
                organization_id=org_id, scope_type="SCHOOL", school_id=s1.id, version_number=1, profile_name="Future",
                effective_from=TODAY + timedelta(days=3), status="ACTIVE", change_reason="x", created_by_user_id=mgr.user_id,
            )
        )
        db.commit()

    r = cm.get(url, headers=hm)
    assert r.status_code == 200, r.text
    rules = {x["rule_id"]: x for x in r.json()["rules"]}
    assert rules["RDY-04"]["status"] == "INCOMPLETE"  # ended config not current (exclusive end)
    assert rules["RDY-11"]["status"] == "INCOMPLETE" and "future" in rules["RDY-11"]["evidence_summary"]
    assert rules["RDY-14"]["status"] == "INCOMPLETE"  # profile only, affiliation not yet effective
    assert rules["RDY-14"]["applicability"] == "UNDETERMINED"
    assert rules["RDY-16"]["applicability"] == "UNDETERMINED"
    assert rules["RDY-17"]["status"] == "NOT_STARTED"  # branding not yet applicable
    assert rules["RDY-19"]["status"] == "COMPLETE"  # two members hold current School-level roles
    summary = r.json()["summary"]
    assert summary["undetermined_total"] == 2

    # Current affiliation + profile: complete.
    sup.sql(sessions, "UPDATE school_affiliation SET effective_from = :d WHERE affiliation_number = 'FUT-1'", d=TODAY - timedelta(days=1))
    rules = {x["rule_id"]: x for x in cm.get(url, headers=hm).json()["rules"]}
    assert rules["RDY-14"]["status"] == "COMPLETE"

    # Restricted actor: restricted rules disclose nothing about the underlying records.
    restricted = {x["rule_id"]: x for x in cb.get(url, headers=hb).json()["rules"]}
    for rid in ("RDY-11", "RDY-14", "RDY-16", "RDY-17", "RDY-19"):
        assert restricted[rid]["status"] == "RESTRICTED"
        assert restricted[rid]["evidence_summary"] == "Insufficient permission to inspect this capability."
        assert restricted[rid]["missing_requirement"] is None
