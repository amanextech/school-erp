"""Focused disposable MariaDB integration tests for SCHOOL-FOUNDATION-007."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.audit.models import AuditEvent
from app.authz.context import AuthContext, ScopeType
from app.documents.models import InstitutionalDocument, InstitutionalDocumentLink
from app.documents.storage import LocalTempStorageBackend, configure_storage_backend
from app.errors import Conflict
from app.numbering.models import NumberingAllocation, NumberingCounter
from app.numbering.service import allocate_reference_number
from app.organizations.models import School
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

PDF_BYTES = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"


@pytest.fixture
def isolated_storage(tmp_path: Path) -> Path:
    backend = LocalTempStorageBackend(tmp_path)
    configure_storage_backend(backend)
    try:
        yield tmp_path
    finally:
        configure_storage_backend(None)


def test_sch029_documents_upload_download_versioning_verify_and_isolation(
    sessions: Sessions, isolated_storage: Path
) -> None:
    tenant = sup.make_tenant(sessions, "DocOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    mgr = sup.make_person(sessions, tenant, "doc_mgr")
    viewer = sup.make_person(sessions, tenant, "doc_view")
    verifier = sup.make_person(sessions, tenant, "doc_ver")
    s2_mgr = sup.make_person(sessions, tenant, "doc_s2")

    r_mgr = sup.make_role(sessions, tenant, "doc_mgr_r", ("document.view", "document.manage", "document.download"))
    r_view = sup.make_role(sessions, tenant, "doc_view_r", ("document.view",))
    r_ver = sup.make_role(sessions, tenant, "doc_ver_r", ("document.view", "document.verify"))
    sup.give(sessions, tenant.context, mgr, r_mgr, s1)
    sup.give(sessions, tenant.context, viewer, r_view, s1)
    sup.give(sessions, tenant.context, verifier, r_ver, s1)
    sup.give(sessions, tenant.context, s2_mgr, r_mgr, s2)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "doc-mgr"))
    cv = _client_for(sessions)
    cv.cookies.set("school_erp_session", _bind_and_issue(sessions, viewer.user_id, "doc-view"))
    cver = _client_for(sessions)
    cver.cookies.set("school_erp_session", _bind_and_issue(sessions, verifier.user_id, "doc-ver"))
    cs2 = _client_for(sessions)
    cs2.cookies.set("school_erp_session", _bind_and_issue(sessions, s2_mgr.user_id, "doc-s2"))

    # Upload compliance PDF
    up = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents",
        data={
            "category": "FIRE_SAFETY",
            "title": "Fire Safety NOC",
            "issuing_authority": "Municipal Fire Dept",
            "reference_number": "FIRE-2026-01",
            "expiry_date": "2027-03-31",
            "renewal_reminder_days": "30",
        },
        files={"file": ("fire_noc.pdf", PDF_BYTES, "application/pdf")},
    )
    assert up.status_code == 201, up.text
    body = up.json()
    doc_id = body["document"]["id"]
    assert body["document"]["current_version_number"] == 1
    assert body["document"]["verification_status"] == "INSTITUTION_PROVIDED"
    assert "storage_key" not in body["document"]
    assert "storage_key" not in body["versions"][0]
    assert body["versions"][0]["scan_status"] == "UNSCANNED"

    # Viewer without document.download can read metadata, but cannot download bytes
    assert cv.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents/{doc_id}").status_code == 200
    assert cv.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents/{doc_id}/download").status_code == 403

    # Authorized download returns exact bytes + security headers
    dl = cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents/{doc_id}/download")
    assert dl.status_code == 200
    assert dl.content == PDF_BYTES
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert "attachment" in dl.headers["content-disposition"]
    assert dl.headers["cache-control"] == "no-store"

    # Cross-School isolation: s2 cannot see or download s1's document
    assert cs2.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}/documents/{doc_id}").status_code == 404
    assert cs2.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}/documents/{doc_id}/download").status_code == 404

    # Verify requires document.verify (manager lacks it)
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents/{doc_id}/verify",
            json={"expected_row_version": body["document"]["row_version"], "verification_status": "EXTERNALLY_VERIFIED"},
        ).status_code
        == 403
    )
    ver_resp = cver.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents/{doc_id}/verify",
        json={
            "expected_row_version": body["document"]["row_version"],
            "verification_status": "EXTERNALLY_VERIFIED",
            "verification_notes": "Original NOC inspected",
        },
    )
    assert ver_resp.status_code == 200
    assert ver_resp.json()["verification_status"] == "EXTERNALLY_VERIFIED"

    # Uploading v2 resets verification_status to INSTITUTION_PROVIDED and preserves v1
    v2_bytes = PDF_BYTES + b"%v2\n"
    up2 = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents/{doc_id}/versions",
        data={"expected_row_version": ver_resp.json()["row_version"], "change_reason": "Renewed NOC"},
        files={"file": ("fire_noc_v2.pdf", v2_bytes, "application/pdf")},
    )
    assert up2.status_code == 201, up2.text
    b2 = up2.json()
    assert b2["document"]["current_version_number"] == 2
    assert b2["document"]["verification_status"] == "INSTITUTION_PROVIDED"
    assert [v["version_number"] for v in b2["versions"]] == [2, 1]

    # Inactive school allows reads/downloads, blocks mutations (403 for school-scoped user)
    with sessions() as db:
        s1_row = db.get(School, s1.id)
        assert s1_row is not None
        s1_row.status = "INACTIVE"
        db.commit()
    assert cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents/{doc_id}/download").status_code == 200
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents",
            data={"category": "FIRE_SAFETY", "title": "Blocked"},
            files={"file": ("x.pdf", PDF_BYTES, "application/pdf")},
        ).status_code
        == 403
    )


def test_sch029_compensating_cleanup_on_db_failure(
    sessions: Sessions, isolated_storage: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = sup.make_tenant(sessions, "CleanupOrg")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]
    mgr = sup.make_person(sessions, tenant, "clean_mgr")
    r_mgr = sup.make_role(sessions, tenant, "clean_r", ("document.view", "document.manage"))
    sup.give(sessions, tenant.context, mgr, r_mgr, s1)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "clean-sess"))

    from app.documents import service as doc_service

    original_add = doc_service.InstitutionalDocumentVersion

    def boom(*args, **kwargs):
        raise IntegrityError("stmt", {}, Exception("simulated db error"))

    monkeypatch.setattr(doc_service, "InstitutionalDocumentVersion", boom)
    try:
        # AUTH-027: database errors are answered by the app, not re-raised to the client.
        failed = cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents",
            data={"category": "FIRE_SAFETY", "title": "Should Cleanup"},
            files={"file": ("noc.pdf", PDF_BYTES, "application/pdf")},
        )
        assert failed.status_code == 500 and failed.json()["code"] == "INTERNAL_ERROR", failed.text
        assert "simulated db error" not in failed.text
    finally:
        monkeypatch.setattr(doc_service, "InstitutionalDocumentVersion", original_add)

    # No orphan files left in isolated_storage
    files = [p for p in isolated_storage.rglob("*") if p.is_file()]
    assert files == []


def test_sch022_sch028_document_links_and_person_isolation(
    sessions: Sessions, isolated_storage: Path
) -> None:
    tenant = sup.make_tenant(sessions, "LinkOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    u1 = sup.make_person(sessions, tenant, "u1")
    u2 = sup.make_person(sessions, tenant, "u2")
    role = sup.make_role(
        sessions,
        tenant,
        "gov_doc_r",
        (
            "school_regulatory.view",
            "school_regulatory.manage",
            "committee.view",
            "committee.manage",
            "document.view",
            "document.manage",
        ),
    )
    sup.give(sessions, tenant.context, u1, role, s1)
    sup.give(sessions, tenant.context, u2, role, s2)

    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, u1.user_id, "u1-sess"))
    c2 = _client_for(sessions)
    c2.cookies.set("school_erp_session", _bind_and_issue(sessions, u2.user_id, "u2-sess"))

    # Upload one doc in s1 and one doc in s2
    d1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents",
        data={"category": "AFFILIATION_EVIDENCE", "title": "CBSE Letter"},
        files={"file": ("cbse.pdf", PDF_BYTES, "application/pdf")},
    ).json()["document"]["id"]
    d2 = c2.post(
        f"/api/v1/organizations/{org_id}/schools/{s2.id}/documents",
        data={"category": "AFFILIATION_EVIDENCE", "title": "S2 Letter"},
        files={"file": ("s2.pdf", PDF_BYTES, "application/pdf")},
    ).json()["document"]["id"]

    # Create affiliation in s1 and attach d1; reject d2 (cross-school)
    aff = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations",
        json={
            "record_kind": "AFFILIATION",
            "authority_name": "CBSE",
            "affiliation_number": "CBSE-001",
            "category": "PROVISIONAL",
            "effective_from": "2025-04-01",
            "change_reason": "Initial affiliation",
        },
    )
    assert aff.status_code == 201, aff.text
    aff_id = aff.json()["id"]
    act_aff = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations/{aff_id}/activate",
        json={"expected_row_version": aff.json()["row_version"]},
    )
    assert act_aff.status_code == 200

    link_ok = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations/{aff_id}/documents",
        json={"document_id": d1, "link_role": "CERTIFICATE"},
    )
    assert link_ok.status_code == 201
    assert link_ok.json()["affiliation_id"] == aff_id

    link_cross = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations/{aff_id}/documents",
        json={"document_id": d2, "link_role": "EVIDENCE"},
    )
    assert link_cross.status_code == 404

    # Renewing affiliation preserves prior affiliation's evidence link
    ren = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations/{aff_id}/renew",
        json={
            "expected_row_version": act_aff.json()["row_version"],
            "effective_from": "2026-04-01",
            "valid_until": "2031-03-31",
            "change_reason": "Renewed",
        },
    )
    assert ren.status_code == 200, ren.text
    assert len(
        c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations/{aff_id}/documents").json()["items"]
    ) == 1

    # SCH-028: Cross-school InstitutionalPerson isolation + appointment document link
    p1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committee-people",
        json={"person_type": "EXTERNAL_PERSON", "full_name": "S1 External Expert"},
    )
    assert p1.status_code == 201, p1.text
    p1_id = p1.json()["id"]

    # s2 must NOT see s1's external person or appoint s1's external person or s1-only staff
    s2_people = c2.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}/committee-people").json()["items"]
    assert all(p["id"] != p1_id for p in s2_people)

    b1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees",
        json={"body_code": "PTA_S1", "body_type": "PTA", "name": "School 1 PTA"},
    ).json()["id"]
    b2 = c2.post(
        f"/api/v1/organizations/{org_id}/schools/{s2.id}/committees",
        json={"body_code": "PTA_S2", "body_type": "PTA", "name": "School 2 PTA"},
    ).json()["id"]

    assert (
        c2.post(
            f"/api/v1/organizations/{org_id}/schools/{s2.id}/committees/{b2}/appointments",
            json={
                "person_id": p1_id,
                "designation": "MEMBER",
                "appointed_on": "2026-04-01",
                "effective_from": "2026-04-01",
            },
        ).status_code
        == 404
    )
    assert (
        c2.post(
            f"/api/v1/organizations/{org_id}/schools/{s2.id}/committee-people",
            json={
                "person_type": "INSTITUTIONAL_MEMBER",
                "membership_id": u1.membership.id,
                "full_name": "S1 Staff Member",
            },
        ).status_code
        in (403, 404)
    )

    appt1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees/{b1}/appointments",
        json={
            "person_id": p1_id,
            "designation": "CHAIRPERSON",
            "is_office_bearer": True,
            "appointed_on": "2026-04-01",
            "effective_from": "2026-04-01",
        },
    ).json()["id"]
    appt_link = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees/{b1}/appointments/{appt1}/documents",
        json={"document_id": d1, "link_role": "APPOINTMENT_LETTER"},
    )
    assert appt_link.status_code == 201
    assert appt_link.json()["appointment_id"] == appt1


def test_sch030_branding_profiles_and_logo_validation(
    sessions: Sessions, isolated_storage: Path
) -> None:
    tenant = sup.make_tenant(sessions, "BrandOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    u1 = sup.make_person(sessions, tenant, "brand_u1")
    role = sup.make_role(
        sessions,
        tenant,
        "brand_r",
        ("branding.view", "branding.manage", "document.view", "document.manage"),
    )
    sup.give(sessions, tenant.context, u1, role, s1)
    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, u1.user_id, "brand-sess"))

    # Upload BRAND_LOGO PNG and COMPLIANCE PDF
    logo_id = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents",
        data={"category": "BRAND_LOGO", "title": "Crest Logo"},
        files={"file": ("crest.png", PNG_BYTES, "image/png")},
    ).json()["document"]["id"]
    pdf_id = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents",
        data={"category": "COMPLIANCE_OTHER", "title": "Not A Logo"},
        files={"file": ("doc.pdf", PDF_BYTES, "application/pdf")},
    ).json()["document"]["id"]

    # Reject non-BRAND_LOGO document
    bad_logo = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/branding-profiles",
        json={
            "profile_name": "Bad",
            "logo_document_id": pdf_id,
            "effective_from": "2026-04-01",
            "change_reason": "Test",
        },
    )
    assert bad_logo.status_code == 422

    # Create and activate valid branding profile
    bp1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/branding-profiles",
        json={
            "profile_name": "AY 2026-27 Official Identity",
            "official_title_override": "Veenakshara Public School",
            "primary_color_hex": "#1A365D",
            "secondary_color_hex": "#D97706",
            "logo_document_id": logo_id,
            "header_text": "Recognized Senior Secondary School",
            "footer_text": "Official Institutional Document",
            "effective_from": "2026-04-01",
            "change_reason": "Initial branding setup",
        },
    )
    assert bp1.status_code == 201
    bp1_id = bp1.json()["id"]

    act1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/branding-profiles/{bp1_id}/activate",
        json={"expected_row_version": 1},
    )
    assert act1.status_code == 200
    assert act1.json()["status"] == "ACTIVE"

    # Overlapping active profile rejected
    bp2_id = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/branding-profiles",
        json={
            "profile_name": "Overlapping Profile",
            "effective_from": "2026-06-01",
            "change_reason": "Overlap test",
        },
    ).json()["id"]
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/branding-profiles/{bp2_id}/activate",
            json={"expected_row_version": 1},
        ).status_code
        == 409
    )


def test_sch031_numbering_schemes_non_consuming_preview_and_allocation(
    sessions: Sessions,
) -> None:
    tenant = sup.make_tenant(sessions, "NumOrg")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    u1 = sup.make_person(sessions, tenant, "num_u1")
    role = sup.make_role(sessions, tenant, "num_r", ("numbering.view", "numbering.manage"))
    sup.give(sessions, tenant.context, u1, role, s1)
    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, u1.user_id, "num-sess"))

    sc = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes",
        json={
            "scheme_code": "ADM_2026",
            "reference_type": "ADMISSION_NO",
            "prefix": "ADM",
            "padding_width": 4,
            "start_number": 1,
            "format_pattern": "{PREFIX}-{SCHOOL_CODE}-{AY}-{SEQ}",
            "reset_policy": "ACADEMIC_YEAR",
            "effective_from": "2026-04-01",
        },
    )
    assert sc.status_code == 201
    sc_id = sc.json()["id"]

    act = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes/{sc_id}/activate",
        json={"expected_row_version": 1},
    )
    assert act.status_code == 200
    assert act.json()["status"] == "ACTIVE"

    from app.academics.models import AcademicYear

    with sessions() as db, db.begin():
        db.add_all(
            [
                AcademicYear(
                    organization_id=org_id,
                    school_id=s1.id,
                    year_code="2026-27",
                    name="AY 2026-27",
                    starts_on=date(2026, 4, 1),
                    ends_on=date(2027, 3, 31),
                    status="ACTIVE",
                    row_version=1,
                ),
                AcademicYear(
                    organization_id=org_id,
                    school_id=s1.id,
                    year_code="2027-28",
                    name="AY 2027-28",
                    starts_on=date(2027, 4, 1),
                    ends_on=date(2028, 3, 31),
                    status="DRAFT",
                    row_version=1,
                ),
            ]
        )

    # Non-consuming preview called twice returns identical value and creates no counter/allocation
    p1 = c1.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes/{sc_id}/preview",
        params={"as_of": "2026-06-15", "academic_year_code": "2026-27"},
    )
    p2 = c1.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes/{sc_id}/preview",
        params={"as_of": "2026-06-15", "academic_year_code": "2026-27"},
    )
    assert p1.status_code == 200 and p2.status_code == 200
    assert p1.json()["preview_value"] == f"ADM-{s1.school_code}-2026-27-0001"
    assert p2.json()["preview_value"] == p1.json()["preview_value"]

    with sessions() as db:
        assert db.scalars(select(NumberingAllocation)).all() == []
        assert db.scalars(select(NumberingCounter)).all() == []

    # Internal allocation engine with idempotency_key deduplication & ACADEMIC_YEAR isolation
    ctx = AuthContext(actor_user_id=u1.user_id, organization_id=org_id, scope=ScopeType.SCHOOL, school_ids=frozenset({s1.id}))
    with sessions() as db:
        a1 = allocate_reference_number(
            db,
            ctx,
            organization_id=org_id,
            school_id=s1.id,
            scheme_id=sc_id,
            idempotency_key="adm-req-1",
            resource_kind="ADMISSION_APPLICATION",
            resource_id=101,
            as_of=date(2026, 6, 15),
            academic_year_code="2026-27",
            authorizing_permission="numbering.manage",
        )
        # Idempotent retry returns exact same allocation
        a1_retry = allocate_reference_number(
            db,
            ctx,
            organization_id=org_id,
            school_id=s1.id,
            scheme_id=sc_id,
            idempotency_key="adm-req-1",
            resource_kind="ADMISSION_APPLICATION",
            resource_id=101,
            as_of=date(2026, 6, 15),
            academic_year_code="2026-27",
            authorizing_permission="numbering.manage",
        )
        a2 = allocate_reference_number(
            db,
            ctx,
            organization_id=org_id,
            school_id=s1.id,
            scheme_id=sc_id,
            idempotency_key="adm-req-2",
            resource_kind="ADMISSION_APPLICATION",
            resource_id=102,
            as_of=date(2026, 6, 16),
            academic_year_code="2026-27",
            authorizing_permission="numbering.manage",
        )
        # Separate academic year resets counter to 0001
        a_next_ay = allocate_reference_number(
            db,
            ctx,
            organization_id=org_id,
            school_id=s1.id,
            scheme_id=sc_id,
            idempotency_key="adm-req-3",
            resource_kind="ADMISSION_APPLICATION",
            resource_id=103,
            as_of=date(2027, 6, 15),
            academic_year_code="2027-28",
            authorizing_permission="numbering.manage",
        )
        db.commit()

    assert a1.id == a1_retry.id
    assert a1.allocated_value == f"ADM-{s1.school_code}-2026-27-0001"
    assert a2.allocated_value == f"ADM-{s1.school_code}-2026-27-0002"
    assert a_next_ay.allocated_value == f"ADM-{s1.school_code}-2027-28-0001"

    with sessions() as db:
        audits = db.scalars(
            select(AuditEvent).where(AuditEvent.subject_kind == "numbering_allocation")
        ).all()
        assert len(audits) == 3
