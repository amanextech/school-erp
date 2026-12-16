"""Focused disposable MariaDB integration tests for SCHOOL-FOUNDATION-009 (SCH-025, SCH-035, SCH-026)."""

from __future__ import annotations

import pytest

from app.organizations.models import School
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_sch025_buildings_floors_facilities_and_shared_campus_authority(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "FacOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    u1 = sup.make_person(sessions, tenant, "fac_u1")
    u2 = sup.make_person(sessions, tenant, "fac_u2")
    t_admin = sup.make_person(sessions, tenant, "fac_trust")

    r_sch = sup.make_role(
        sessions,
        tenant,
        "fac_sch_r",
        ("campus.view", "campus.manage", "campus_assignment.manage", "academic.view", "academic.manage"),
    )
    r_trust = sup.make_role(
        sessions,
        tenant,
        "fac_trust_r",
        ("campus.view", "campus.manage", "campus.manage_shared", "campus_assignment.manage"),
    )
    m1 = sup.give(sessions, tenant.context, u1, r_sch, s1)
    sup.give(sessions, tenant.context, u2, r_sch, s2)
    sup.give(sessions, tenant.context, t_admin, r_trust)

    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, u1.user_id, "fac-u1"))
    c2 = _client_for(sessions)
    c2.cookies.set("school_erp_session", _bind_and_issue(sessions, u2.user_id, "fac-u2"))
    ct = _client_for(sessions)
    ct.cookies.set("school_erp_session", _bind_and_issue(sessions, t_admin.user_id, "fac-t"))

    # Exclusive campus for s1
    camp1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"campus_code": "EXC1", "name": "Exclusive Campus", "starts_on": "2026-04-01"},
    ).json()

    # Shared campus assigned to s1 and s2
    shared = ct.post(
        f"/api/v1/organizations/{org_id}/campuses",
        json={"campus_code": "SHR1", "name": "Shared Campus"},
    ).json()
    assert (
        ct.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/campus-assignments",
            json={"campus_id": shared["id"], "starts_on": "2026-04-01"},
        ).status_code
        == 201
    )
    assert (
        ct.post(
            f"/api/v1/organizations/{org_id}/schools/{s2.id}/campus-assignments",
            json={"campus_id": shared["id"], "starts_on": "2026-04-01"},
        ).status_code
        == 201
    )

    # Exclusive campus: Building + optional basement/ground floors + facilities
    bld = c1.post(
        f"/api/v1/organizations/{org_id}/campuses/{camp1['id']}/buildings",
        json={"building_code": "BLK_A", "name": "Academic Block A"},
    )
    assert bld.status_code == 201
    bld_j = bld.json()
    # Duplicate building_code -> 409
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/campuses/{camp1['id']}/buildings",
            json={"building_code": "BLK_A", "name": "Dup"},
        ).status_code
        == 409
    )

    flr_b1 = c1.post(
        f"/api/v1/organizations/{org_id}/campuses/{camp1['id']}/buildings/{bld_j['id']}/floors",
        json={"floor_code": "B1", "label": "Basement 1", "display_order": -1},
    ).json()
    flr_g = c1.post(
        f"/api/v1/organizations/{org_id}/campuses/{camp1['id']}/buildings/{bld_j['id']}/floors",
        json={"floor_code": "G", "label": "Ground Floor", "display_order": 0},
    ).json()

    # Facility without building/floor (allowed) and facility with building+floor
    fac_hall = c1.post(
        f"/api/v1/organizations/{org_id}/campuses/{camp1['id']}/facilities",
        json={"facility_code": "HALL1", "name": "Main Auditorium", "facility_type": "AUDITORIUM", "physical_capacity": 300},
    ).json()
    fac_lab = c1.post(
        f"/api/v1/organizations/{org_id}/campuses/{camp1['id']}/facilities",
        json={
            "facility_code": "LAB1",
            "name": "Physics Lab",
            "facility_type": "LABORATORY",
            "building_id": bld_j["id"],
            "floor_id": flr_g["id"],
            "physical_capacity": 30,
        },
    ).json()
    # Invalid capacity (0) -> 422
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/campuses/{camp1['id']}/facilities",
            json={"facility_code": "BAD", "name": "Bad", "facility_type": "CLASSROOM", "physical_capacity": 0},
        ).status_code
        == 422
    )

    # Cannot retire building while active floors/facilities exist
    assert (
        c1.patch(
            f"/api/v1/organizations/{org_id}/campuses/{camp1['id']}/buildings/{bld_j['id']}",
            json={"expected_row_version": bld_j["row_version"], "status": "RETIRED"},
        ).status_code
        == 409
    )
    # Cannot retire floor while active facility exists
    assert (
        c1.patch(
            f"/api/v1/organizations/{org_id}/campuses/{camp1['id']}/buildings/{bld_j['id']}/floors/{flr_g['id']}",
            json={"expected_row_version": flr_g["row_version"], "status": "RETIRED"},
        ).status_code
        == 409
    )
    # Can retire empty basement floor B1
    assert (
        c1.patch(
            f"/api/v1/organizations/{org_id}/campuses/{camp1['id']}/buildings/{bld_j['id']}/floors/{flr_b1['id']}",
            json={"expected_row_version": flr_b1["row_version"], "status": "RETIRED"},
        ).json()["status"]
        == "RETIRED"
    )

    # Cross-school refusal on exclusive campus
    assert (
        c2.get(f"/api/v1/organizations/{org_id}/campuses/{camp1['id']}/facilities").status_code == 403
    )

    # Shared Campus authority: u1 without CampusAdministrator cannot create facilities on shared campus
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/campuses/{shared['id']}/facilities",
            json={"facility_code": "SH_LIB", "name": "Shared Library", "facility_type": "LIBRARY"},
        ).status_code
        == 403
    )
    # Grant CampusAdministrator to u1 -> now u1 can manage shared campus facilities, while u2 still cannot
    assert (
        ct.post(
            f"/api/v1/organizations/{org_id}/campuses/{shared['id']}/administrators",
            json={"membership_id": u1.membership.id},
        ).status_code
        == 201
    )
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/campuses/{shared['id']}/facilities",
            json={"facility_code": "SH_LIB", "name": "Shared Library", "facility_type": "LIBRARY"},
        ).status_code
        == 201
    )
    assert (
        c2.post(
            f"/api/v1/organizations/{org_id}/campuses/{shared['id']}/facilities",
            json={"facility_code": "SH_LAB", "name": "Unauthorized", "facility_type": "LABORATORY"},
        ).status_code
        == 403
    )
    # u2 CAN read shared campus facilities
    assert c2.get(f"/api/v1/organizations/{org_id}/campuses/{shared['id']}/facilities").status_code == 200

    # Inactive school blocks mutations
    with sessions() as db:
        s1_row = db.get(School, s1.id)
        assert s1_row is not None
        s1_row.status = "INACTIVE"
        db.commit()
    assert (
        c1.patch(
            f"/api/v1/organizations/{org_id}/campuses/{camp1['id']}/facilities/{fac_hall['id']}",
            json={"expected_row_version": fac_hall["row_version"], "name": "Blocked"},
        ).status_code
        == 409
    )


def test_sch035_academic_campus_and_facility_associations_locking_and_cloning(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "AssocOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    mgr = sup.make_person(sessions, tenant, "assoc_mgr")
    s2_mgr = sup.make_person(sessions, tenant, "assoc_s2")
    r_mgr = sup.make_role(
        sessions,
        tenant,
        "assoc_r",
        ("campus.view", "campus.manage", "campus_assignment.manage", "academic.view", "academic.manage"),
    )
    sup.give(sessions, tenant.context, mgr, r_mgr, s1)
    sup.give(sessions, tenant.context, s2_mgr, r_mgr, s2)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "assoc-mgr"))
    cs2 = _client_for(sessions)
    cs2.cookies.set("school_erp_session", _bind_and_issue(sessions, s2_mgr.user_id, "assoc-s2"))

    c_main = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"campus_code": "MAIN", "name": "Main Campus", "starts_on": "2026-04-01", "ends_on": "2027-03-31"},
    ).json()
    c_annex = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"campus_code": "ANNEX", "name": "Annex Campus", "starts_on": "2026-04-01"},
    ).json()
    c_other = cs2.post(
        f"/api/v1/organizations/{org_id}/schools/{s2.id}/campuses",
        json={"campus_code": "S2C", "name": "S2 Campus", "starts_on": "2026-04-01"},
    ).json()

    fac_room = cm.post(
        f"/api/v1/organizations/{org_id}/campuses/{c_annex['id']}/facilities",
        json={"facility_code": "RM101", "name": "Room 101", "facility_type": "CLASSROOM", "physical_capacity": 40},
    ).json()
    fac_lab = cm.post(
        f"/api/v1/organizations/{org_id}/campuses/{c_annex['id']}/facilities",
        json={"facility_code": "CHEM", "name": "Chem Lab", "facility_type": "LABORATORY", "physical_capacity": 25},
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
    sec1_id = detail["sections"][0]["id"]
    sec2_id = detail["sections"][1]["id"]

    # Primary Campus association on CONFIG for c_main (ends 2027-03-31)
    ca1 = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/campus-associations",
        json={
            "target_kind": "CONFIG",
            "campus_id": c_main["id"],
            "is_primary": True,
            "effective_from": "2026-04-01",
            "effective_to": "2027-03-31",
        },
    )
    assert ca1.status_code == 201
    # Overlapping primary Campus association on CONFIG -> 409
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/campus-associations",
            json={
                "target_kind": "CONFIG",
                "campus_id": c_annex["id"],
                "is_primary": True,
                "effective_from": "2026-05-01",
            },
        ).status_code
        == 409
    )
    # Non-primary additional Campus association -> 201
    ca_add = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/campus-associations",
        json={
            "target_kind": "CONFIG",
            "campus_id": c_annex["id"],
            "is_primary": False,
            "effective_from": "2026-04-01",
        },
    )
    assert ca_add.status_code == 201

    # Unassigned/cross-school campus -> 404
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/campus-associations",
            json={"target_kind": "CLASS", "class_id": cls1_id, "campus_id": c_other["id"], "effective_from": "2026-04-01"},
        ).status_code
        == 404
    )

    # Facility vs Campus mismatch -> 404
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/facility-associations",
            json={
                "target_kind": "SECTION",
                "section_id": sec1_id,
                "campus_id": c_main["id"],
                "facility_id": fac_room["id"],
                "effective_from": "2026-04-01",
                "effective_to": "2027-03-31",
            },
        ).status_code
        == 404
    )

    # Both sec1 and sec2 can share fac_lab (non-exclusive static facility association)
    fa1 = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/facility-associations",
        json={
            "target_kind": "SECTION",
            "section_id": sec1_id,
            "campus_id": c_annex["id"],
            "facility_id": fac_room["id"],
            "is_primary": True,
            "effective_from": "2026-04-01",
        },
    ).json()
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/facility-associations",
            json={
                "target_kind": "SECTION",
                "section_id": sec2_id,
                "campus_id": c_annex["id"],
                "facility_id": fac_lab["id"],
                "is_primary": False,
                "effective_from": "2026-04-01",
            },
        ).status_code
        == 201
    )

    # Cannot retire fac_room while active association exists
    assert (
        cm.patch(
            f"/api/v1/organizations/{org_id}/campuses/{c_annex['id']}/facilities/{fac_room['id']}",
            json={"expected_row_version": fac_room["row_version"], "status": "RETIRED"},
        ).status_code
        == 409
    )

    # Rename fac_room, then clone config to AY 2027 (effective_from 2027-04-01):
    # c_main ended 2027-03-31 so ca1 is skipped deterministically, while c_annex & fac_room are cloned!
    cm.patch(
        f"/api/v1/organizations/{org_id}/campuses/{c_annex['id']}/facilities/{fac_room['id']}",
        json={"expected_row_version": fac_room["row_version"], "name": "Room 101 Renovated"},
    )
    cloned = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs",
        json={"config_code": "AY2027", "name": "AY 2027", "effective_from": "2027-04-01", "source_config_id": cfg_id},
    ).json()
    cloned_ca = cm.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cloned['id']}/campus-associations"
    ).json()["items"]
    assert [a["campus_id"] for a in cloned_ca] == [c_annex["id"]]
    cloned_fa = cm.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cloned['id']}/facility-associations"
    ).json()["items"]
    assert len(cloned_fa) == 2
    assert any(a["facility_name_snapshot"] == "Room 101 Renovated" for a in cloned_fa)

    # Lock source config: snapshot stays "Room 101", and mutations are blocked
    act = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/activate",
        json={"expected_row_version": cfg["row_version"]},
    ).json()
    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/archive",
        json={"expected_row_version": act["row_version"]},
    )
    src_fa = cm.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/facility-associations"
    ).json()["items"]
    assert [a for a in src_fa if a["id"] == fa1["id"]][0]["facility_name_snapshot"] == "Room 101"
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/facility-associations/{fa1['id']}/retire",
            json={"expected_row_version": fa1["row_version"]},
        ).status_code
        == 409
    )


def test_sch026_capacity_plans_lifecycle_approval_policy_and_resolution(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "CapOrg")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    planner = sup.make_person(sessions, tenant, "cap_plan")
    approver = sup.make_person(sessions, tenant, "cap_appr")
    r_plan = sup.make_role(
        sessions,
        tenant,
        "cap_plan_r",
        (
            "campus.view",
            "campus.manage",
            "campus_assignment.manage",
            "academic.view",
            "academic.manage",
            "academic_calendar.manage",
            "policy.view",
            "policy.manage",
            "approval_policy.manage",
        ),
    )
    r_appr = sup.make_role(
        sessions,
        tenant,
        "cap_appr_r",
        ("academic.view", "academic_capacity.approve"),
    )
    sup.give(sessions, tenant.context, planner, r_plan, s1)
    sup.give(sessions, tenant.context, approver, r_appr, s1)

    cp = _client_for(sessions)
    cp.cookies.set("school_erp_session", _bind_and_issue(sessions, planner.user_id, "cap-plan"))
    ca = _client_for(sessions)
    ca.cookies.set("school_erp_session", _bind_and_issue(sessions, approver.user_id, "cap-appr"))

    camp = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"campus_code": "CAP_C", "name": "Cap Campus", "starts_on": "2026-04-01"},
    ).json()
    room = cp.post(
        f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/facilities",
        json={"facility_code": "R1", "name": "Room 1", "facility_type": "CLASSROOM", "physical_capacity": 35},
    ).json()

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
    act = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/activate",
        json={"expected_row_version": cfg["row_version"]},
    ).json()
    detail = cp.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}").json()
    cls1_id = detail["classes"][0]["id"]
    sec1_id = detail["sections"][0]["id"]

    # Link room (cap 35) to sec1
    cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/facility-associations",
        json={
            "target_kind": "SECTION",
            "section_id": sec1_id,
            "campus_id": camp["id"],
            "facility_id": room["id"],
            "effective_from": "2026-04-01",
        },
    )

    yr = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        json={
            "year_code": "AY26",
            "name": "AY 2026-27",
            "starts_on": "2026-04-01",
            "ends_on": "2027-03-31",
            "academic_config_id": cfg_id,
        },
    ).json()

    # Before any plan -> resolves structural section capacity or unconfigured (not authoritative)
    res0 = cp.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-resolution",
        params={"academic_year_id": yr["id"], "section_id": sec1_id},
    ).json()
    assert res0["is_authoritative"] is False
    assert res0["physical_advisory"]["min_physical_capacity"] == 35

    # Create CLASS plan (planned=30) & SECTION plan (planned=40 > room 35 -> physical advisory flagged!)
    p_cls = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans",
        json={"academic_year_id": yr["id"], "config_id": cfg_id, "scope_level": "CLASS", "class_id": cls1_id, "planned_capacity": 30},
    ).json()
    p_sec = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans",
        json={"academic_year_id": yr["id"], "config_id": cfg_id, "scope_level": "SECTION", "section_id": sec1_id, "planned_capacity": 40},
    ).json()
    assert p_sec["status"] == "DRAFT"
    assert p_sec["approved_capacity"] is None

    # Duplicate live plan -> 409
    assert (
        cp.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans",
            json={"academic_year_id": yr["id"], "config_id": cfg_id, "scope_level": "SECTION", "section_id": sec1_id, "planned_capacity": 20},
        ).status_code
        == 409
    )

    # Planner cannot approve without academic_capacity.approve -> 403
    assert (
        cp.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p_cls['id']}/approve",
            json={"expected_row_version": p_cls["row_version"]},
        ).status_code
        == 403
    )

    # Direct approval (no active ApprovalPolicyRule) by approver -> APPROVED
    p_cls_app = ca.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p_cls['id']}/approve",
        json={"expected_row_version": p_cls["row_version"]},
    ).json()
    assert p_cls_app["status"] == "APPROVED"
    assert p_cls_app["approved_capacity"] == 30

    p_sec_app = ca.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p_sec['id']}/approve",
        json={"expected_row_version": p_sec["row_version"]},
    ).json()
    res_sec = cp.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-resolution",
        params={"academic_year_id": yr["id"], "section_id": sec1_id},
    ).json()
    assert res_sec["is_authoritative"] is True
    assert res_sec["resolved_capacity"] == 40
    assert res_sec["aggregate_advisory"]["over_allocated"] is True
    assert res_sec["physical_advisory"]["exceeds_min_physical_capacity"] is True

    # Revise approved section plan -> old becomes SUPERSEDED (approved_capacity=40 preserved), new is rev 2 DRAFT (0 = explicit closure)
    p_rev = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p_sec_app['id']}/revise",
        json={"expected_row_version": p_sec_app["row_version"], "planned_capacity": 0, "remarks": "Temporary closure"},
    ).json()
    assert p_rev["revision_number"] == 2
    assert p_rev["supersedes_plan_id"] == p_sec_app["id"]
    assert p_rev["planned_capacity"] == 0

    # Configure an active ApprovalPolicyRule for CAPACITY_PLAN -> APPROVE
    rule = cp.post(
        f"/api/v1/organizations/{org_id}/approval-policy-rules",
        json={
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "rule_code": "CAP_RULE_01",
            "target_kind": "CAPACITY_PLAN",
            "action_code": "APPROVE",
            "create_permission": "academic.manage",
            "approve_permission": "academic_capacity.approve",
            "effective_from": "2026-01-01",
            "change_reason": "Require separate approval for capacity changes",
        },
    ).json()
    cp.post(
        f"/api/v1/organizations/{org_id}/approval-policy-rules/{rule['id']}/activate",
        json={"expected_row_version": rule["row_version"]},
    )

    # With active ApprovalPolicyRule, direct approve without submit fails (409)
    assert (
        ca.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p_rev['id']}/approve",
            json={"expected_row_version": p_rev["row_version"]},
        ).status_code
        == 409
    )

    # Submit creates ApprovalRequest
    p_sub = cp.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p_rev['id']}/submit",
        json={"expected_row_version": p_rev["row_version"], "reason": "Close admissions for section"},
    ).json()
    assert p_sub["status"] == "PENDING_APPROVAL"
    req_id = p_sub["approval_request_id"]
    assert req_id is not None

    # Planner cannot self-decide ApprovalRequest (403)
    assert (
        cp.post(
            f"/api/v1/organizations/{org_id}/approvals/{req_id}/approve",
            json={},
        ).status_code
        == 403
    )

    # Approver decides ApprovalRequest & finalizes capacity plan approval -> approved_capacity=0
    assert (
        ca.post(
            f"/api/v1/organizations/{org_id}/approvals/{req_id}/approve",
            json={},
        ).status_code
        == 200
    )
    p_fin = ca.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/capacity-plans/{p_sub['id']}/approve",
        json={"expected_row_version": p_sub["row_version"]},
    ).json()
    assert p_fin["status"] == "APPROVED"
    assert p_fin["approved_capacity"] == 0
