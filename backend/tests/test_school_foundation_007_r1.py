"""Focused R1 acceptance closure tests for SCHOOL-FOUNDATION-007-R1 (AC-01..AC-04)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pytest

from app.authz.context import AuthContext, ScopeType
from app.db.transaction import run_with_transient_retry
from app.documents.models import InstitutionalDocumentLink, InstitutionalDocumentVersion
from app.documents.storage import DEFAULT_MAX_UPLOAD_BYTES, LocalTempStorageBackend, configure_storage_backend
from app.errors import Conflict, InvalidInput
from app.governance.models import InstitutionalPerson
from app.numbering.service import allocate_reference_number
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

PDF_BYTES = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
PNG_BYTES_V1 = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
PNG_BYTES_V2 = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02\x08\x02\x00\x00\x00\xfd\xd4\x9a\x73"


@pytest.fixture
def isolated_storage(tmp_path: Path) -> Path:
    backend = LocalTempStorageBackend(tmp_path)
    configure_storage_backend(backend)
    try:
        yield tmp_path
    finally:
        configure_storage_backend(None)


def test_ac01_migrated_tenant_person_isolated_from_school_admins(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Ac01Org")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    u1 = sup.make_person(sessions, tenant, "ac01_u1")
    role = sup.make_role(sessions, tenant, "ac01_r", ("committee.view", "committee.manage"))
    sup.give(sessions, tenant.context, u1, role, s1)
    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, u1.user_id, "ac01-u1"))

    # Simulate a legacy/multi-school TENANT-scoped InstitutionalPerson
    with sessions() as db:
        legacy = InstitutionalPerson(
            organization_id=org_id,
            scope_type="TENANT",
            school_id=None,
            person_type="EXTERNAL_PERSON",
            full_name="Legacy Multi-School Trustee",
            status="ACTIVE",
        )
        db.add(legacy)
        db.commit()
        legacy_id = legacy.id

    b1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees",
        json={"body_code": "PTA_A", "body_type": "PTA", "name": "School A PTA"},
    ).json()["id"]

    # School-scoped admin cannot list or appoint TENANT-scoped person
    assert all(p["id"] != legacy_id for p in c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/committee-people").json()["items"])
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees/{b1}/appointments",
            json={
                "person_id": legacy_id,
                "designation": "PATRON",
                "appointed_on": "2026-04-01",
                "effective_from": "2026-04-01",
            },
        ).status_code
        == 404
    )

    # Trust-scoped admin (TENANT) CAN appoint the TENANT-scoped person
    c_trust = _client_for(sessions)
    c_trust.cookies.set(
        "school_erp_session",
        _bind_and_issue(sessions, tenant.context.actor_user_id, "ac01-trust"),
    )
    ok = c_trust.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees/{b1}/appointments",
        json={
            "person_id": legacy_id,
            "designation": "PATRON",
            "appointed_on": "2026-04-01",
            "effective_from": "2026-04-01",
        },
    )
    assert ok.status_code == 201


def test_ac02_immutable_document_version_links_and_branding(
    sessions: Sessions, isolated_storage: Path
) -> None:
    tenant = sup.make_tenant(sessions, "Ac02Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    u1 = sup.make_person(sessions, tenant, "ac02_u1")
    role = sup.make_role(
        sessions,
        tenant,
        "ac02_r",
        (
            "document.view",
            "document.manage",
            "branding.view",
            "branding.manage",
            "committee.view",
            "committee.manage",
        ),
    )
    sup.give(sessions, tenant.context, u1, role, s1)
    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, u1.user_id, "ac02-u1"))

    # Upload logo v1 and pin in branding profile
    up_logo = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents",
        data={"category": "BRAND_LOGO", "title": "School Crest"},
        files={"file": ("crest_v1.png", PNG_BYTES_V1, "image/png")},
    ).json()
    logo_doc_id = up_logo["document"]["id"]
    logo_v1_id = up_logo["versions"][0]["id"]

    bp = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/branding-profiles",
        json={
            "profile_name": "2026 Identity",
            "logo_document_id": logo_doc_id,
            "effective_from": "2026-04-01",
            "change_reason": "Initial",
        },
    ).json()
    assert bp["logo_version_id"] == logo_v1_id

    # Link v1 to an appointment, then upload v2 and end appointment
    p1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committee-people",
        json={"person_type": "EXTERNAL_PERSON", "full_name": "Committee Member"},
    ).json()["id"]
    b1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees",
        json={"body_code": "SMC_1", "body_type": "SMC", "name": "SMC"},
    ).json()["id"]
    appt = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees/{b1}/appointments",
        json={
            "person_id": p1,
            "designation": "MEMBER",
            "appointed_on": "2026-04-01",
            "effective_from": "2026-04-01",
        },
    ).json()
    link = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees/{b1}/appointments/{appt['id']}/documents",
        json={"document_id": logo_doc_id, "link_role": "EVIDENCE"},
    ).json()
    assert link["document_version_id"] == logo_v1_id

    # Upload v2 of logo document
    up_v2 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents/{logo_doc_id}/versions",
        data={"expected_row_version": up_logo["document"]["row_version"], "change_reason": "Updated crest"},
        files={"file": ("crest_v2.png", PNG_BYTES_V2, "image/png")},
    )
    assert up_v2.status_code == 201
    assert up_v2.json()["document"]["current_version_id"] != logo_v1_id

    # End appointment -> evidence link and branding profile STILL point to v1
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees/{b1}/appointments/{appt['id']}/end",
            json={"expected_row_version": appt["row_version"], "effective_to": "2026-12-31", "end_reason": "Done"},
        ).status_code
        == 200
    )
    profiles = c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/branding-profiles").json()["items"]
    assert profiles[0]["logo_version_id"] == logo_v1_id
    links = c1.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees/{b1}/appointments/{appt['id']}/documents"
    ).json()["items"]
    assert len(links) == 1
    assert links[0]["document_version_id"] == logo_v1_id


def test_ac03_upload_size_limit_integrity_mismatch_and_missing_file(
    sessions: Sessions, isolated_storage: Path
) -> None:
    tenant = sup.make_tenant(sessions, "Ac03Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    u1 = sup.make_person(sessions, tenant, "ac03_u1")
    role = sup.make_role(sessions, tenant, "ac03_r", ("document.view", "document.manage", "document.download"))
    sup.give(sessions, tenant.context, u1, role, s1)
    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, u1.user_id, "ac03-u1"))

    # Oversize upload rejected
    big = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents",
        data={"category": "FIRE_SAFETY", "title": "Too Big"},
        files={"file": ("big.pdf", b"%PDF-" + b"x" * DEFAULT_MAX_UPLOAD_BYTES, "application/pdf")},
    )
    assert big.status_code == 422

    # Upload valid doc, then corrupt stored file on disk -> integrity mismatch refused (409)
    ok = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents",
        data={"category": "FIRE_SAFETY", "title": "Tamper Check"},
        files={"file": ("noc.pdf", PDF_BYTES, "application/pdf")},
    ).json()
    doc_id = ok["document"]["id"]
    with sessions() as db:
        ver = db.get(InstitutionalDocumentVersion, ok["versions"][0]["id"])
        assert ver is not None
        storage_file = isolated_storage / ver.storage_key

    storage_file.write_bytes(b"corrupted-bytes")
    assert c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents/{doc_id}/download").status_code == 409

    # Missing file on disk -> controlled 409 integrity conflict
    storage_file.unlink()
    assert c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents/{doc_id}/download").status_code == 409


def test_ac04_numbering_concurrency_idempotency_mismatch_rollback_and_resets(
    sessions: Sessions,
) -> None:
    tenant = sup.make_tenant(sessions, "Ac04Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    u1 = sup.make_person(sessions, tenant, "ac04_u1")
    role = sup.make_role(sessions, tenant, "ac04_r", ("numbering.view", "numbering.manage"))
    sup.give(sessions, tenant.context, u1, role, s1)
    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, u1.user_id, "ac04-u1"))

    # Reject ACADEMIC_YEAR / CALENDAR_YEAR schemes missing year token
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes",
            json={
                "scheme_code": "BAD_AY",
                "reference_type": "ADMISSION_NO",
                "prefix": "ADM",
                "format_pattern": "{PREFIX}-{SEQ}",
                "reset_policy": "ACADEMIC_YEAR",
                "effective_from": "2026-04-01",
            },
        ).status_code
        == 422
    )
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes",
            json={
                "scheme_code": "BAD_CY",
                "reference_type": "FEE_RECEIPT",
                "prefix": "REC",
                "format_pattern": "{PREFIX}-{SEQ}",
                "reset_policy": "CALENDAR_YEAR",
                "effective_from": "2026-01-01",
            },
        ).status_code
        == 422
    )

    # Create & activate CALENDAR_YEAR scheme
    sc_id = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes",
        json={
            "scheme_code": "REC_CY",
            "reference_type": "FEE_RECEIPT",
            "prefix": "REC",
            "padding_width": 4,
            "start_number": 1,
            "format_pattern": "{PREFIX}-{YYYY}-{SEQ}",
            "reset_policy": "CALENDAR_YEAR",
            "effective_from": "2026-01-01",
        },
    ).json()["id"]
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes/{sc_id}/activate",
            json={"expected_row_version": 1},
        ).status_code
        == 200
    )

    ctx = AuthContext(
        actor_user_id=u1.user_id,
        organization_id=org_id,
        scope=ScopeType.SCHOOL,
        school_ids=frozenset({s1.id}),
    )

    # Concurrent counter initialization & allocation using application-level run_with_transient_retry
    def _worker(idx: int) -> str:
        with sessions() as db:
            return run_with_transient_retry(
                db,
                lambda: allocate_reference_number(
                    db,
                    ctx,
                    organization_id=org_id,
                    school_id=s1.id,
                    scheme_id=sc_id,
                    idempotency_key=f"conc-{idx}",
                    resource_kind="FEE_RECEIPT",
                    resource_id=idx,
                    as_of=date(2026, 6, 15),
                    authorizing_permission="numbering.manage",
                ).allocated_value,
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        vals = sorted(list(pool.map(_worker, [1, 2])))
    assert vals == ["REC-2026-0001", "REC-2026-0002"]

    # Idempotency key reused with different resource_id or different reset_scope_key -> Conflict
    with sessions() as db:
        with pytest.raises(Conflict):
            allocate_reference_number(
                db,
                ctx,
                organization_id=org_id,
                school_id=s1.id,
                scheme_id=sc_id,
                idempotency_key="conc-1",
                resource_kind="FEE_RECEIPT",
                resource_id=999,
                as_of=date(2026, 6, 15),
                authorizing_permission="numbering.manage",
            )
        with pytest.raises(Conflict):
            allocate_reference_number(
                db,
                ctx,
                organization_id=org_id,
                school_id=s1.id,
                scheme_id=sc_id,
                idempotency_key="conc-1",
                resource_kind="FEE_RECEIPT",
                resource_id=1,
                as_of=date(2027, 6, 15),
                authorizing_permission="numbering.manage",
            )

    # Transaction rollback leaves no gap
    with sessions() as db:
        rolled = allocate_reference_number(
            db,
            ctx,
            organization_id=org_id,
            school_id=s1.id,
            scheme_id=sc_id,
            idempotency_key="rollback-1",
            resource_kind="FEE_RECEIPT",
            resource_id=3,
            as_of=date(2026, 6, 15),
            authorizing_permission="numbering.manage",
        )
        assert rolled.allocated_value == "REC-2026-0003"
        db.rollback()

    with sessions() as db:
        after_rb = allocate_reference_number(
            db,
            ctx,
            organization_id=org_id,
            school_id=s1.id,
            scheme_id=sc_id,
            idempotency_key="after-rb-1",
            resource_kind="FEE_RECEIPT",
            resource_id=4,
            as_of=date(2026, 6, 15),
            authorizing_permission="numbering.manage",
        )
        db.commit()
    assert after_rb.allocated_value == "REC-2026-0003"
