"""Focused disposable MariaDB integration tests for SCHOOL-FOUNDATION-009-R1 (AC-01 through AC-06)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_ac01_ac02_approved_capacity_continuity_and_approval_integrity(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "R1CapOrg")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    planner = sup.make_person(sessions, tenant, "r1_plan")
    approver = sup.make_person(sessions, tenant, "r1_appr")
    r_plan = sup.make_role(
        sessions,
        tenant,
        "r1_plan_r",
        ("academic.view", "academic.manage", "academic_calendar.manage", "policy.view", "approval_policy.manage"),
    )
    r_appr = sup.make_role(
        sessions,
        tenant,
        "r1_appr_r",
        ("academic.view", "academic_capacity.approve"),
    )
    sup.give(sessions, tenant.context, planner, r_plan, s1)
    sup.give(sessions, tenant.context, approver, r_appr, s1)

    cp = _client_for(sessions)
    cp.cookies.set("school_erp_session", _bind_and_issue(sessions, planner.user_id, "r1-plan"))
    ca = _client_for(sessions)
    ca.cookies.set("school_erp_session", _bind_and_issue(sessions, approver.user_id, "r1-appr"))

    boards = {
        b["board_code"]: b
        for b in cp.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards").json()["items"]
    }
    tv_id = boards["CBSE"]["templates"][0]["latest_version_id"]
    cfg = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/from-template",
        json={"template_version_id": tv_id, "config_code": "AY2026", "name": "AY 2026", "effective_from": "2026-04-01"},
    ).json()
    cfg_id = cfg["id"]
    cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/activate",
        json={"expected_row_version": cfg["row_version"]},
    )
    detail = cp.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}").json()
    cls1_id = detail["classes"][0]["id"]

    yr = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        json={"year_code": "AY26", "name": "AY 2026-27", "starts_on": "2026-04-01", "ends_on": "2027-03-31", "academic_config_id": cfg_id},
    ).json()

    # 1. Approve original plan for 120 seats
    p1 = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans",
        json={"academic_year_id": yr["id"], "config_id": cfg_id, "scope_level": "CLASS", "class_id": cls1_id, "planned_capacity": 120},
    ).json()
    p1_app = ca.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p1['id']}/approve",
        json={"expected_row_version": p1["row_version"]},
    ).json()
    assert p1_app["status"] == "APPROVED"
    assert p1_app["approved_capacity"] == 120

    # Activate approval policy rule for CAPACITY_PLAN -> APPROVE
    rule = cp.post(
        f"/api/v1/organizations/{org_id}/approval-policy-rules",
        json={
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "rule_code": "CAP_R1",
            "target_kind": "CAPACITY_PLAN",
            "action_code": "APPROVE",
            "create_permission": "academic.manage",
            "approve_permission": "academic_capacity.approve",
            "effective_from": "2026-01-01",
            "change_reason": "AC01 test",
        },
    ).json()
    cp.post(
        f"/api/v1/organizations/{org_id}/approval-policy-rules/{rule['id']}/activate",
        json={"expected_row_version": rule["row_version"]},
    )

    # 2. Create draft revision for 150 seats -> authoritative resolution MUST remain 120!
    p2 = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p1_app['id']}/revise",
        json={"expected_row_version": p1_app["row_version"], "planned_capacity": 150},
    ).json()
    assert p2["status"] == "DRAFT"
    assert p2["revision_number"] == 2
    assert p2["supersedes_plan_id"] == p1_app["id"]

    # Duplicate pending revision refused (409)
    assert (
        cp.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p1_app['id']}/revise",
            json={"expected_row_version": p1_app["row_version"], "planned_capacity": 160},
        ).status_code
        == 409
    )

    res_draft = cp.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-resolution",
        params={"academic_year_id": yr["id"], "class_id": cls1_id},
    ).json()
    assert res_draft["resolved_capacity"] == 120
    assert res_draft["is_authoritative"] is True

    # 3. Submit p2 -> PENDING_APPROVAL; resolution STILL remains 120!
    p2_sub = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p2['id']}/submit",
        json={"expected_row_version": p2["row_version"], "reason": "Increase seats"},
    ).json()
    assert p2_sub["status"] == "PENDING_APPROVAL"
    # Cannot mutate submitted plan while pending (409)
    assert (
        cp.patch(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p2_sub['id']}",
            json={"expected_row_version": p2_sub["row_version"], "planned_capacity": 175},
        ).status_code
        == 409
    )

    res_pend = cp.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-resolution",
        params={"academic_year_id": yr["id"], "class_id": cls1_id},
    ).json()
    assert res_pend["resolved_capacity"] == 120
    assert res_pend["is_authoritative"] is True

    # 4. Reject p2 -> p1_app remains APPROVED & authoritative (120)!
    p2_rej = ca.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p2_sub['id']}/reject",
        json={"expected_row_version": p2_sub["row_version"], "remarks": "Not yet"},
    ).json()
    assert p2_rej["status"] == "REJECTED"
    res_rej = cp.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-resolution",
        params={"academic_year_id": yr["id"], "class_id": cls1_id},
    ).json()
    assert res_rej["resolved_capacity"] == 120
    assert res_rej["is_authoritative"] is True

    # 5. Create p3, submit, approve ApprovalRequest, finalize -> p1_app becomes SUPERSEDED, p3 becomes APPROVED (150)!
    p3 = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p1_app['id']}/revise",
        json={"expected_row_version": p1_app["row_version"], "planned_capacity": 150},
    ).json()
    p3_sub = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p3['id']}/submit",
        json={"expected_row_version": p3["row_version"], "reason": "Approved increase"},
    ).json()
    req_id = p3_sub["approval_request_id"]
    assert ca.post(f"/api/v1/organizations/{org_id}/approvals/{req_id}/approve", json={}).status_code == 200
    p3_app = ca.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p3_sub['id']}/approve",
        json={"expected_row_version": p3_sub["row_version"]},
    ).json()
    assert p3_app["status"] == "APPROVED"
    assert p3_app["approved_capacity"] == 150

    res_new = cp.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-resolution",
        params={"academic_year_id": yr["id"], "class_id": cls1_id},
    ).json()
    assert res_new["resolved_capacity"] == 150
    assert res_new["plan_id"] == p3_app["id"]

    # Historical retrieval preserves p1 (SUPERSEDED, approved_capacity=120), p2 (REJECTED), p3 (APPROVED, 150)
    hist = {
        p["id"]: p
        for p in cp.get(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans",
            params={"academic_year_id": yr["id"], "include_history": True},
        ).json()["items"]
    }
    # F-19: the earlier approval keeps its past period and ends the day before the replacement.
    assert hist[p1_app["id"]]["status"] == "APPROVED"
    assert hist[p1_app["id"]]["effective_to"] == (business_today() - timedelta(days=1)).isoformat()
    assert hist[p1_app["id"]]["approved_capacity"] == 120
    assert hist[p2_rej["id"]]["status"] == "REJECTED"
    assert hist[p3_app["id"]]["status"] == "APPROVED"


def test_ac03_ac04_association_dates_campus_end_guard_and_facility_reactivation(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "R1AssocOrg")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    mgr = sup.make_person(sessions, tenant, "r1_assoc")
    r_mgr = sup.make_role(
        sessions,
        tenant,
        "r1_assoc_r",
        ("campus.view", "campus.manage", "campus_assignment.manage", "academic.view", "academic.manage"),
    )
    sup.give(sessions, tenant.context, mgr, r_mgr, s1)
    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "r1-assoc"))

    camp = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"campus_code": "R1C", "name": "R1 Campus", "starts_on": "2026-04-01", "ends_on": "2027-03-31"},
    ).json()
    # Expired campus assignment
    camp_exp = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"campus_code": "EXPC", "name": "Expired Campus", "starts_on": "2020-01-01", "ends_on": "2021-01-01"},
    ).json()
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/campuses/{camp_exp['id']}/buildings",
            json={"building_code": "B_EXP", "name": "Blocked"},
        ).status_code
        == 403
    )

    bld = cm.post(
        f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/buildings",
        json={"building_code": "B1", "name": "Block 1"},
    ).json()
    flr = cm.post(
        f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/buildings/{bld['id']}/floors",
        json={"floor_code": "F1", "label": "Floor 1"},
    ).json()
    fac = cm.post(
        f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/facilities",
        json={"facility_code": "R101", "name": "Room 101", "facility_type": "CLASSROOM", "building_id": bld["id"], "floor_id": flr["id"]},
    ).json()

    # Deactivate fac -> flr -> bld, then verify child cannot reactivate while parent is INACTIVE
    fac_in = cm.patch(
        f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/facilities/{fac['id']}",
        json={"expected_row_version": fac["row_version"], "status": "INACTIVE"},
    ).json()
    flr_in = cm.patch(
        f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/buildings/{bld['id']}/floors/{flr['id']}",
        json={"expected_row_version": flr["row_version"], "status": "INACTIVE"},
    ).json()
    bld_in = cm.patch(
        f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/buildings/{bld['id']}",
        json={"expected_row_version": bld["row_version"], "status": "INACTIVE"},
    ).json()

    assert (
        cm.patch(
            f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/buildings/{bld['id']}/floors/{flr['id']}",
            json={"expected_row_version": flr_in["row_version"], "status": "ACTIVE"},
        ).status_code
        == 409
    )
    assert (
        cm.patch(
            f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/facilities/{fac['id']}",
            json={"expected_row_version": fac_in["row_version"], "status": "ACTIVE"},
        ).status_code
        == 409
    )

    # Reactivate parent-first
    cm.patch(
        f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/buildings/{bld['id']}",
        json={"expected_row_version": bld_in["row_version"], "status": "ACTIVE"},
    )
    cm.patch(
        f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/buildings/{bld['id']}/floors/{flr['id']}",
        json={"expected_row_version": flr_in["row_version"], "status": "ACTIVE"},
    )
    cm.patch(
        f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/facilities/{fac['id']}",
        json={"expected_row_version": fac_in["row_version"], "status": "ACTIVE"},
    )

    # Create config + campus association, then verify clear_effective_to fails (409) when assignment ends 2027-03-31
    boards = {
        b["board_code"]: b
        for b in cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards").json()["items"]
    }
    tv_id = boards["CBSE"]["templates"][0]["latest_version_id"]
    cfg = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/from-template",
        json={"template_version_id": tv_id, "config_code": "AY2026", "name": "AY 2026", "effective_from": "2026-04-01"},
    ).json()
    ca = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg['id']}/campus-associations",
        json={"target_kind": "CONFIG", "campus_id": camp["id"], "effective_from": "2026-04-01", "effective_to": "2027-03-31"},
    ).json()
    assert (
        cm.patch(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg['id']}/campus-associations/{ca['id']}",
            json={"expected_row_version": ca["row_version"], "clear_effective_to": True},
        ).status_code
        == 409
    )

    # Ending/cancelling the SchoolCampusAssignment is blocked (409) while ca is ACTIVE
    assigns = cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/campus-assignments").json()["items"]
    a_row = [a for a in assigns if a["campus_id"] == camp["id"]][0]
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/campus-assignments/{a_row['id']}/end",
            json={"ends_on": "2026-12-31", "expected_row_version": a_row["row_version"]},
        ).status_code
        == 409
    )


def test_ac05_ac06_cloning_diagnostics_and_capacity_hierarchy_resolution(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "R1DiagOrg")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    mgr = sup.make_person(sessions, tenant, "r1_diag")
    r_mgr = sup.make_role(
        sessions,
        tenant,
        "r1_diag_r",
        ("campus.view", "campus.manage", "campus_assignment.manage", "academic.view", "academic.manage", "academic_calendar.manage", "academic_capacity.approve"),
    )
    sup.give(sessions, tenant.context, mgr, r_mgr, s1)
    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "r1-diag"))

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
    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/campus-associations",
        json={"target_kind": "CONFIG", "campus_id": c_short["id"], "is_primary": True, "effective_from": "2026-04-01", "effective_to": "2027-03-31"},
    )
    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/campus-associations",
        json={"target_kind": "CONFIG", "campus_id": c_long["id"], "is_primary": False, "effective_from": "2026-04-01"},
    )

    # AC-05: Cloning to 2027-04-01 returns diagnostics showing c_long copied and c_short skipped
    cloned = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs",
        json={"config_code": "AY2027", "name": "AY 2027", "effective_from": "2027-04-01", "source_config_id": cfg_id},
    ).json()
    diag = cloned["cloning_diagnostics"]["campus_associations"]
    assert len(diag["copied"]) == 1
    assert diag["copied"][0]["campus_id"] == c_long["id"]
    assert len(diag["skipped"]) == 1
    assert diag["skipped"][0]["campus_id"] == c_short["id"]
    assert diag["skipped"][0]["reason"] == "CAMPUS_INACTIVE_OR_UNASSIGNED"

    # AC-06: Capacity resolution hierarchy & broader_approved_constraint
    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/activate",
        json={"expected_row_version": cfg["row_version"]},
    )
    detail = cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}").json()
    cls1_id = detail["classes"][0]["id"]
    sec1_id = detail["sections"][0]["id"]
    yr = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        json={"year_code": "AY26", "name": "AY 2026-27", "starts_on": "2026-04-01", "ends_on": "2027-03-31", "academic_config_id": cfg_id},
    ).json()

    p_cls = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans",
        json={"academic_year_id": yr["id"], "config_id": cfg_id, "scope_level": "CLASS", "class_id": cls1_id, "planned_capacity": 60},
    ).json()
    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p_cls['id']}/approve",
        json={"expected_row_version": p_cls["row_version"]},
    )

    # Section has no plan -> F-19 reports broader CLASS approved=60 as broader_approved_constraint,
    # never as capacity independently available to the narrower scope.
    r_inh = cm.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-resolution",
        params={"academic_year_id": yr["id"], "section_id": sec1_id},
    ).json()
    assert r_inh["resolved_capacity"] is None
    assert r_inh["is_authoritative"] is True
    assert r_inh["broader_approved_constraint"]["scope_level"] == "CLASS"
    assert r_inh["broader_approved_constraint"]["approved_capacity"] == 60

    # Add DRAFT section plan (35) -> still reports CLASS approved (60) as broader_approved_constraint!
    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans",
        json={"academic_year_id": yr["id"], "config_id": cfg_id, "scope_level": "SECTION", "section_id": sec1_id, "planned_capacity": 35},
    )
    r_sec = cm.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-resolution",
        params={"academic_year_id": yr["id"], "section_id": sec1_id},
    ).json()
    assert r_sec["resolved_capacity"] is None
    assert r_sec["is_authoritative"] is True
    assert r_sec["resolved_scope"] == "CLASS"
    assert r_sec["broader_approved_constraint"]["scope_level"] == "CLASS"
    assert r_sec["broader_approved_constraint"]["approved_capacity"] == 60
