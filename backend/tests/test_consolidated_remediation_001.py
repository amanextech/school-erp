"""Consolidated disposable MariaDB verification for SCHOOL-FOUNDATION-CONSOLIDATED-REMEDIATION-001."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select

from app.academics.extended_models import TeachingMedium
from app.academics.models import AcademicYear, SchoolAcademicConfig
from app.academics.planning_models import AcademicCapacityPlan
from app.documents.models import InstitutionalDocument, InstitutionalDocumentVersion
from app.facilities.models import CampusBuilding
from app.organizations.models import Campus, SchoolCampusAssignment
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def _select_school_ws(client, organization_id: int, school_id: int) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": organization_id, "scope_type": "SCHOOL", "school_id": school_id},
    )
    assert r.status_code == 200, r.text
    return {"X-Workspace-Context": r.json()["context_token"]}


def test_f01_cross_scope_school_setting_mutation_blocked(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "F01Org")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    p1 = sup.make_person(sessions, tenant, "f01_s1")
    p2 = sup.make_person(sessions, tenant, "f01_s2")
    role = sup.make_role(sessions, tenant, "f01_pol", ("policy.view", "policy.manage"))
    sup.give(sessions, tenant.context, p1, role, s1)
    sup.give(sessions, tenant.context, p2, role, s2)

    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, p1.user_id, "f01-s1"))
    c2 = _client_for(sessions)
    c2.cookies.set("school_erp_session", _bind_and_issue(sessions, p2.user_id, "f01-s2"))

    # School 2 creates a setting
    r = c2.post(
        f"/api/v1/organizations/{org_id}/school-settings",
        json={
            "scope_type": "SCHOOL",
            "school_id": s2.id,
            "setting_key": "default_section_capacity",
            "value_json": {"value": 35},
            "effective_from": business_today().isoformat(),
            "change_reason": "S2 initial",
        },
    )
    assert r.status_code == 201, r.text
    s2_setting_id = r.json()["id"]
    s2_rv = r.json()["row_version"]

    # School 1 attempts to mutate School 2's setting by passing s2_setting_id under School 1's scope
    r = c1.post(
        f"/api/v1/organizations/{org_id}/school-settings",
        json={
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "setting_key": "default_section_capacity",
            "value_json": {"value": 99},
            "effective_from": business_today().isoformat(),
            "change_reason": "Cross-school hijack attempt",
            "setting_id": s2_setting_id,
            "expected_row_version": s2_rv,
        },
    )
    assert r.status_code == 404


def test_f03_f16_approval_escalation_and_unsupported_policy_refused(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "F03Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    mgr = sup.make_person(sessions, tenant, "f03_mgr")
    role = sup.make_role(sessions, tenant, "f03_pol_mgr", ("approval_policy.manage", "policy.view"))
    sup.give(sessions, tenant.context, mgr, role, s1)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "f03-mgr"))

    # F-03: Cannot configure CAPACITY_PLAN APPROVE rule with weak permission (academic.view)
    r = cm.post(
        f"/api/v1/organizations/{org_id}/approval-policy-rules",
        json={
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "rule_code": "CAP_WEAK",
            "target_kind": "CAPACITY_PLAN",
            "action_code": "APPROVE",
            "create_permission": "academic.manage",
            "approve_permission": "academic.view",
            "required_steps": 1,
            "allow_delegation": False,
            "effective_from": "2026-01-01",
            "change_reason": "Escalation attempt",
        },
    )
    assert r.status_code == 403

    # F-16: multi-step rules and unsupported threshold specs are refused. Delegable rules are
    # supported since migration 0046; their safeguards are covered by test_rbac_impl_003*.py,
    # test_sch014_thresholds.py and test_sch014_approval_precedence.py (mandatory Trust rules);
    # requester self-approval refusal is asserted in test_sch026_capacity_approval_bg1.py.
    for bad_fields in (
        {"required_steps": 2},
        {"threshold_json": {"min_seats": 100}},
    ):
        payload = {
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "rule_code": "UNSUP",
            "target_kind": "CAPACITY_PLAN",
            "action_code": "APPROVE",
            "create_permission": "academic.manage",
            "approve_permission": "academic_capacity.approve",
            "required_steps": 1,
            "allow_delegation": False,
            "effective_from": "2026-01-01",
            "change_reason": "Unsupported config",
            **bad_fields,
        }
        r = cm.post(f"/api/v1/organizations/{org_id}/approval-policy-rules", json=payload)
        assert r.status_code == 422


def test_f04_f35_readiness_with_role_view_and_branding_separation(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "F04Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    # Actor has school.view, role.view, numbering.view — NO branding.view
    viewer = sup.make_person(sessions, tenant, "f04_viewer")
    role = sup.make_role(sessions, tenant, "f04_r", ("school.view", "role.view", "numbering.view"))
    sup.give(sessions, tenant.context, viewer, role, s1)

    cv = _client_for(sessions)
    cv.cookies.set("school_erp_session", _bind_and_issue(sessions, viewer.user_id, "f04-viewer"))

    r = cv.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/readiness")
    assert r.status_code == 200, r.text
    by_id = {x["rule_id"]: x for x in r.json()["rules"]}
    # F-04: RDY-02 evaluates cleanly without AttributeError on RoleAssignment
    assert by_id["RDY-02"]["status"] in ("COMPLETE", "NOT_STARTED")
    # F-35: RDY-17 (branding) is RESTRICTED without branding.view, while RDY-18 (numbering) is visible
    assert by_id["RDY-17"]["status"] == "RESTRICTED"
    assert by_id["RDY-18"]["status"] == "NOT_STARTED"


def test_f05_rollover_date_boundaries_allow_destination_year_activation(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "F05Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    mgr = sup.make_person(sessions, tenant, "f05_mgr")
    role = sup.make_role(
        sessions,
        tenant,
        "f05_r",
        ("academic.view", "academic.manage", "academic_calendar.manage", "academic_progression.manage"),
    )
    sup.give(sessions, tenant.context, mgr, role, s1)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "f05-mgr"))

    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs",
        json={"config_code": "CFG25", "name": "AY25", "effective_from": "2025-04-01", "effective_to": "2026-04-01"},
    )
    assert r.status_code == 201, r.text
    cfg_id = r.json()["id"]
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        json={"year_code": "AY25", "name": "2025-26", "starts_on": "2025-04-01", "ends_on": "2026-03-31", "academic_config_id": cfg_id},
    )
    assert r.status_code == 201, r.text
    yr_id = r.json()["id"]

    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-rollovers",
        json={
            "idempotency_key": "f05-roll-1",
            "source_academic_year_id": yr_id,
            "destination_year_code": "AY26",
            "destination_year_name": "2026-27",
            "destination_starts_on": "2026-04-01",
            "destination_ends_on": "2027-03-31",
            "destination_config_code": "CFG26",
            "destination_config_name": "AY26",
            "selected_categories": ["CONFIG_HIERARCHY"],
        },
    )
    assert r.status_code == 201, r.text
    dst_cfg_id = r.json()["destination_config_id"]
    dst_yr_id = r.json()["destination_academic_year_id"]

    # Activate destination config, then activate destination year (must succeed — F-05!)
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{dst_cfg_id}/activate",
        json={"expected_row_version": 1},
    )
    assert r.status_code == 200, r.text
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{dst_yr_id}/lifecycle",
        json={"action": "ACTIVATE", "expected_row_version": 1},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ACTIVE"


def test_f06_f37_numbering_cross_version_continuity_and_validation(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "F06Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    mgr = sup.make_person(sessions, tenant, "f06_mgr")
    role = sup.make_role(sessions, tenant, "f06_r", ("numbering.view", "numbering.manage"))
    sup.give(sessions, tenant.context, mgr, role, s1)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "f06-mgr"))

    # F-37: Braces in prefix/suffix rejected
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes",
        json={
            "scheme_code": "ADM",
            "reference_type": "ADMISSION_NO",
            "prefix": "{YYYY}-",
            "suffix": "",
            "padding_width": 4,
            "start_number": 1,
            "format_pattern": "{PREFIX}{SEQ}",
            "reset_policy": "NEVER",
            "effective_from": "2026-01-01",
        },
    )
    assert r.status_code == 422

    # Create v1 and allocate #1
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes",
        json={
            "scheme_code": "ADM",
            "reference_type": "ADMISSION_NO",
            "prefix": "ADM-",
            "suffix": "",
            "padding_width": 4,
            "start_number": 1,
            "format_pattern": "{PREFIX}{SEQ}",
            "reset_policy": "NEVER",
            "effective_from": "2026-01-01",
            "effective_to": "2026-06-01",
        },
    )
    assert r.status_code == 201, r.text
    v1_id = r.json()["id"]
    assert cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes/{v1_id}/activate",
        json={"expected_row_version": 1},
    ).status_code == 200

    from app.authz.context import AuthContext, ScopeType
    from app.numbering.service import allocate_reference_number

    ctx = AuthContext(actor_user_id=mgr.user_id, organization_id=org_id, scope=ScopeType.SCHOOL, school_ids=frozenset({s1.id}))
    with sessions() as db, db.begin():
        a1 = allocate_reference_number(
            db, ctx, org_id, s1.id, scheme_id=v1_id, idempotency_key="k1", resource_kind="TEST", as_of=date(2026, 2, 1), authorizing_permission="numbering.manage"
        )
        assert a1.allocated_value == "ADM-0001"

    # Create v2 of same scheme_code (non-overlapping period) -> counter MUST continue at 2 (F-06)!
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes",
        json={
            "scheme_code": "ADM",
            "reference_type": "ADMISSION_NO",
            "prefix": "ADM2-",
            "suffix": "",
            "padding_width": 4,
            "start_number": 1,
            "format_pattern": "{PREFIX}{SEQ}",
            "reset_policy": "NEVER",
            "effective_from": "2026-06-01",
        },
    )
    assert r.status_code == 201, r.text
    v2_id = r.json()["id"]
    assert cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes/{v2_id}/activate",
        json={"expected_row_version": 1},
    ).status_code == 200

    with sessions() as db, db.begin():
        a2 = allocate_reference_number(
            db, ctx, org_id, s1.id, scheme_id=v2_id, idempotency_key="k2", resource_kind="TEST", as_of=date(2026, 7, 1), authorizing_permission="numbering.manage"
        )
        assert a2.sequence_number == 2
        assert a2.allocated_value == "ADM2-0002"

    # F-37: Reusing idempotency key with different as_of date -> 409 Conflict
    with sessions() as db, db.begin():
        from app.errors import Conflict

        with pytest.raises(Conflict):
            allocate_reference_number(
                db, ctx, org_id, s1.id, scheme_id=v2_id, idempotency_key="k2", resource_kind="TEST", as_of=date(2026, 7, 2), authorizing_permission="numbering.manage"
            )


def test_f23_f24_f41_upload_413_rejected_scan_and_malformed_csv(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "F23Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    mgr = sup.make_person(sessions, tenant, "f23_mgr")
    role = sup.make_role(
        sessions,
        tenant,
        "f23_r",
        ("document.view", "document.manage", "document.download", "document.verify", "academic.manage", "academic.view"),
    )
    sup.give(sessions, tenant.context, mgr, role, s1)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "f23-mgr"))

    # F-23: Oversized Content-Length rejected with 413 before multipart parsing
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/import/preview",
        headers={"Content-Length": str(10 * 1024 * 1024), "Content-Type": "multipart/form-data; boundary=x"},
        content=b"--x--\r\n",
    )
    assert r.status_code == 413

    # F-41: Malformed CSV returns 422 (never 500)
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/import/preview",
        data={"entity_type": "ACADEMIC_DEPARTMENT"},
        files={"file": ("bad.csv", b'department_code,name\n"a"b,Dept\n', "text/csv")},
    )
    assert r.status_code == 422

    # F-24: REJECTED document version cannot be downloaded or verified
    from app.documents import storage as doc_storage

    class _RejectScanner:
        def scan(self, data: bytes, media_type: str) -> str:
            return "REJECTED"

    old_scanner = doc_storage.get_malware_scanner()
    doc_storage._MALWARE_SCANNER = _RejectScanner()
    try:
        r = cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents",
            data={"category": "FIRE_SAFETY", "title": "Fire NOC", "change_reason": "Init"},
            files={"file": ("noc.pdf", b"%PDF-1.4\nhello\n", "application/pdf")},
        )
        assert r.status_code == 201, r.text
        doc_id = r.json()["document"]["id"]
        ver_id = r.json()["versions"][0]["id"]
    finally:
        doc_storage._MALWARE_SCANNER = old_scanner

    assert cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents/{doc_id}/download?version_id={ver_id}").status_code == 409
    assert cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents/{doc_id}/verify",
        json={"expected_row_version": 1, "verification_status": "INTERNALLY_REVIEWED"},
    ).status_code == 409
