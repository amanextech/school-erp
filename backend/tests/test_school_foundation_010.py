"""Focused disposable MariaDB integration tests for SCHOOL-FOUNDATION-010 (SCH-032, SCH-034, SCH-033)."""

from __future__ import annotations

import pytest

from app.organizations.models import School
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_sch032_academic_year_rollover_preview_execution_idempotency_and_draft_capacity(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "RollOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    mgr = sup.make_person(sessions, tenant, "roll_mgr")
    appr = sup.make_person(sessions, tenant, "roll_appr")
    s2_mgr = sup.make_person(sessions, tenant, "roll_s2")
    r_mgr = sup.make_role(
        sessions,
        tenant,
        "roll_mgr_r",
        (
            "campus.view",
            "campus.manage",
            "campus_assignment.manage",
            "academic.view",
            "academic.manage",
            "academic_calendar.manage",
            "academic_progression.manage",
        ),
    )
    r_appr = sup.make_role(sessions, tenant, "roll_appr_r", ("academic.view", "academic_capacity.approve"))
    sup.give(sessions, tenant.context, mgr, r_mgr, s1)
    sup.give(sessions, tenant.context, appr, r_appr, s1)
    sup.give(sessions, tenant.context, s2_mgr, r_mgr, s2)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "roll-mgr"))
    ca = _client_for(sessions)
    ca.cookies.set("school_erp_session", _bind_and_issue(sessions, appr.user_id, "roll-appr"))
    cs2 = _client_for(sessions)
    cs2.cookies.set("school_erp_session", _bind_and_issue(sessions, s2_mgr.user_id, "roll-s2"))

    c_short = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"campus_code": "SHRT", "name": "Short Campus", "starts_on": "2026-04-01", "ends_on": "2027-03-31"},
    ).json()
    c_long = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"campus_code": "LONG", "name": "Long Campus", "starts_on": "2026-04-01"},
    ).json()

    boards = {
        b["board_code"]: b
        for b in cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards").json()["items"]
    }
    tv_id = boards["CBSE"]["templates"][0]["latest_version_id"]
    cfg = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/from-template",
        json={"template_version_id": tv_id, "config_code": "AY2026", "name": "AY 2026", "effective_from": "2026-04-01"},
    ).json()
    cfg_id = cfg["id"]
    detail = cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}").json()
    cls1_id = detail["classes"][0]["id"]
    cls2_id = detail["classes"][1]["id"]

    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/campus-associations",
        json={"target_kind": "CONFIG", "campus_id": c_short["id"], "is_primary": True, "effective_from": "2026-04-01", "effective_to": "2027-03-31"},
    )
    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/campus-associations",
        json={"target_kind": "CONFIG", "campus_id": c_long["id"], "is_primary": False, "effective_from": "2026-04-01"},
    )
    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/progression-rules",
        json={
            "config_id": cfg_id,
            "rule_code": "PROM_1_2",
            "name": "Promote 1 to 2",
            "source_class_id": cls1_id,
            "target_class_id": cls2_id,
            "outcome_type": "PROMOTE",
            "is_default": True,
            "effective_from": "2026-04-01",
            "activate": True,
        },
    )
    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/activate",
        json={"expected_row_version": cfg["row_version"]},
    )

    yr = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        json={"year_code": "AY26", "name": "AY 2026-27", "starts_on": "2026-04-01", "ends_on": "2027-03-31", "academic_config_id": cfg_id},
    ).json()
    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr['id']}/terms",
        json={"term_code": "T1", "name": "Term 1", "display_order": 1, "starts_on": "2026-04-01", "ends_on": "2026-09-30"},
    )

    # Approve 120 seats and create draft revision 150 -> rollover must pick APPROVED 120 as DRAFT!
    p1 = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans",
        json={"academic_year_id": yr["id"], "config_id": cfg_id, "scope_level": "CLASS", "class_id": cls1_id, "planned_capacity": 120},
    ).json()
    p1_app = ca.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p1['id']}/approve",
        json={"expected_row_version": p1["row_version"]},
    ).json()
    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p1_app['id']}/revise",
        json={"expected_row_version": p1_app["row_version"], "planned_capacity": 150},
    )

    cats = [
        "CONFIG_HIERARCHY",
        "MEDIUM_ASSIGNMENTS",
        "CURRICULUM_OFFERINGS",
        "SUBJECT_GROUPS",
        "CAMPUS_ASSOCIATIONS",
        "FACILITY_ASSOCIATIONS",
        "ACADEMIC_TERMS",
        "CAPACITY_PLANS",
        "PROGRESSION_RULES",
    ]
    prev = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-rollovers/preview",
        json={
            "source_academic_year_id": yr["id"],
            "destination_year_code": "AY27",
            "destination_year_name": "AY 2027-28",
            "destination_starts_on": "2027-04-01",
            "destination_ends_on": "2028-03-31",
            "destination_config_code": "AY2027",
            "destination_config_name": "AY 2027",
            "selected_categories": cats,
        },
    )
    assert prev.status_code == 200
    pj = prev.json()
    assert pj["can_execute"] is True
    assert len(pj["skipped_associations"]) == 1
    assert pj["capacity_inputs_preview"][0]["proposed_draft_capacity"] == 120

    # Execute rollover (and test idempotency replay)
    exec_body = {
        "idempotency_key": "roll-2027-01",
        "source_academic_year_id": yr["id"],
        "destination_year_code": "AY27",
        "destination_year_name": "AY 2027-28",
        "destination_starts_on": "2027-04-01",
        "destination_ends_on": "2028-03-31",
        "destination_config_code": "AY2027",
        "destination_config_name": "AY 2027",
        "selected_categories": cats,
    }
    r1 = cm.post(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-rollovers", json=exec_body)
    assert r1.status_code == 201
    run = r1.json()
    r2 = cm.post(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-rollovers", json=exec_body)
    assert r2.status_code == 201
    assert r2.json()["id"] == run["id"]

    # Destination year & config are DRAFT; destination capacity plan is DRAFT with 120 planned & None approved
    dst_plans = cm.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans",
        params={"academic_year_id": run["destination_academic_year_id"]},
    ).json()["items"]
    assert len(dst_plans) == 1
    assert dst_plans[0]["status"] == "DRAFT"
    assert dst_plans[0]["planned_capacity"] == 120
    assert dst_plans[0]["approved_capacity"] is None

    # Cross-school refusal
    assert cs2.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-rollovers/{run['id']}").status_code == 403


def test_sch034_bulk_master_data_preview_execute_idempotency_and_formula_safe_export(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "BulkOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    mgr = sup.make_person(sessions, tenant, "bulk_mgr")
    s2_mgr = sup.make_person(sessions, tenant, "bulk_s2")
    r_mgr = sup.make_role(
        sessions,
        tenant,
        "bulk_mgr_r",
        ("campus.view", "campus.manage", "campus_assignment.manage", "academic.view", "academic.manage"),
    )
    sup.give(sessions, tenant.context, mgr, r_mgr, s1)
    sup.give(sessions, tenant.context, s2_mgr, r_mgr, s2)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "bulk-mgr"))
    cs2 = _client_for(sessions)
    cs2.cookies.set("school_erp_session", _bind_and_issue(sessions, s2_mgr.user_id, "bulk-s2"))

    inv = cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/entities").json()
    assert len(inv["supported"]) == 10
    assert cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/templates/TEACHING_MEDIUM").status_code == 200

    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"campus_code": "MAIN", "name": "Main Campus", "starts_on": "2026-04-01"},
    )

    # Protected ownership column rejected
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/import/preview",
            data={"entity_type": "TEACHING_MEDIUM", "template_version": "1.0", "duplicate_mode": "FAIL_ON_DUPLICATE"},
            files={"file": ("med.csv", b"organization_id,medium_code,name\n99,EN,English\n", "text/csv")},
        ).status_code
        == 422
    )

    # Preview with valid + invalid row -> non-mutating, error_count=1
    prev = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/import/preview",
        data={"entity_type": "TEACHING_MEDIUM", "template_version": "1.0", "duplicate_mode": "FAIL_ON_DUPLICATE"},
        files={"file": ("med.csv", b"medium_code,name,is_default\nEN,English,true\n,MissingCode,false\n", "text/csv")},
    ).json()
    assert prev["can_execute"] is False
    assert prev["error_count"] == 1
    assert cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/teaching-mediums").json()["items"] == []

    # Execute department + subject + facility (with formula-like name to test CSV export neutralization!)
    b1 = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/import/execute",
        data={"idempotency_key": "imp-dept-1", "entity_type": "ACADEMIC_DEPARTMENT", "template_version": "1.0", "duplicate_mode": "FAIL_ON_DUPLICATE"},
        files={"file": ("dept.csv", b"department_code,name\nSCI,Science\n", "text/csv")},
    )
    assert b1.status_code == 201
    # Replay same idempotency_key
    b1_rep = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/import/execute",
        data={"idempotency_key": "imp-dept-1", "entity_type": "ACADEMIC_DEPARTMENT", "template_version": "1.0", "duplicate_mode": "FAIL_ON_DUPLICATE"},
        files={"file": ("dept.csv", b"department_code,name\nSCI,Science\n", "text/csv")},
    )
    assert b1_rep.json()["id"] == b1.json()["id"]

    # SKIP_EXISTING skips SCI and creates MAT
    b2 = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/import/execute",
        data={"idempotency_key": "imp-dept-2", "entity_type": "ACADEMIC_DEPARTMENT", "template_version": "1.0", "duplicate_mode": "SKIP_EXISTING"},
        files={"file": ("dept.csv", b"department_code,name\nSCI,Science\nMAT,Math\n", "text/csv")},
    ).json()
    assert b2["created_count"] == 1
    assert b2["skipped_count"] == 1

    # Facility import with formula-like name + export neutralization
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/import/execute",
            data={"idempotency_key": "imp-fac-1", "entity_type": "CAMPUS_FACILITY", "template_version": "1.0", "duplicate_mode": "FAIL_ON_DUPLICATE"},
            files={"file": ("fac.csv", b"campus_code,facility_code,name,facility_type,physical_capacity\nMAIN,LAB1,=CMD|calc,LABORATORY,30\n", "text/csv")},
        ).status_code
        == 201
    )
    exp = cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/export/CAMPUS_FACILITY")
    assert exp.status_code == 200
    assert "'=CMD|calc" in exp.text
    assert cs2.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/export/CAMPUS_FACILITY").status_code == 403


def test_sch033_school_setup_readiness_derived_and_permission_aware(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "ReadyOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    admin = sup.make_person(sessions, tenant, "rdy_admin")
    basic = sup.make_person(sessions, tenant, "rdy_basic")
    r_admin = sup.make_role(
        sessions,
        tenant,
        "rdy_admin_r",
        ("school.view", "campus.view", "campus.manage", "campus_assignment.manage", "academic.view", "academic.manage", "academic_calendar.manage"),
    )
    r_basic = sup.make_role(sessions, tenant, "rdy_basic_r", ("school.view",))
    sup.give(sessions, tenant.context, admin, r_admin, s1)
    sup.give(sessions, tenant.context, basic, r_basic, s1)

    ca = _client_for(sessions)
    ca.cookies.set("school_erp_session", _bind_and_issue(sessions, admin.user_id, "rdy-admin"))
    cb = _client_for(sessions)
    cb.cookies.set("school_erp_session", _bind_and_issue(sessions, basic.user_id, "rdy-basic"))

    # Basic viewer sees RESTRICTED for rules requiring academic.view/campus.view/etc.
    r_basic_res = cb.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/readiness").json()
    assert r_basic_res["summary"]["restricted_count"] > 0
    assert any(r["status"] == "RESTRICTED" for r in r_basic_res["rules"])

    # Empty school -> mandatory not ready
    r0 = ca.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/readiness").json()
    assert r0["summary"]["overall_mandatory_ready"] is False

    # Complete mandatory items: campus, active config, active year + term
    ca.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"campus_code": "MAIN", "name": "Main", "starts_on": "2026-04-01"},
    )
    boards = {
        b["board_code"]: b
        for b in ca.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards").json()["items"]
    }
    tv_id = boards["CBSE"]["templates"][0]["latest_version_id"]
    cfg = ca.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/from-template",
        json={"template_version_id": tv_id, "config_code": "AY2026", "name": "AY 2026", "effective_from": "2026-04-01"},
    ).json()
    ca.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg['id']}/activate",
        json={"expected_row_version": cfg["row_version"]},
    )
    yr = ca.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        json={"year_code": "AY26", "name": "AY 2026-27", "starts_on": "2026-04-01", "ends_on": "2027-03-31", "academic_config_id": cfg["id"]},
    ).json()
    ca.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr['id']}/terms",
        json={"term_code": "T1", "name": "Term 1", "display_order": 1, "starts_on": "2026-04-01", "ends_on": "2026-09-30"},
    )
    ca.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr['id']}/lifecycle",
        json={"action": "ACTIVATE", "expected_row_version": yr["row_version"]},
    )

    r1 = ca.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/readiness").json()
    assert r1["summary"]["overall_mandatory_ready"] is True
    assert r1["future_modules"]["ADMISSIONS"]["status"] == "NOT_APPLICABLE"

    # Cross-school refusal
    assert cb.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}/readiness").status_code == 403
