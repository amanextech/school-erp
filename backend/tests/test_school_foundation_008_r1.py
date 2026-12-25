"""Focused disposable MariaDB integration tests for SCHOOL-FOUNDATION-008-R1 (AC-01 through AC-06)."""

from __future__ import annotations


import pytest

from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_ac01_medium_historical_pinning_snapshots_and_hierarchy_validation(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Ac01Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    mgr = sup.make_person(sessions, tenant, "ac01_mgr")
    r_mgr = sup.make_role(sessions, tenant, "ac01_mgr_r", ("academic.view", "academic.manage"))
    sup.give(sessions, tenant.context, mgr, r_mgr, s1)
    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "ac01-mgr"))

    boards = {
        b["board_code"]: b
        for b in cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards").json()["items"]
    }
    tv_id = boards["CBSE"]["templates"][0]["latest_version_id"]
    cfg = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/from-template",
        json={"template_version_id": tv_id, "config_code": "AY2026_AC01", "name": "AY 2026", "effective_from": "2026-04-01"},
    ).json()
    cfg_id = cfg["id"]
    detail = cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}").json()
    cls1_id = detail["classes"][0]["id"]
    cls2_id = detail["classes"][1]["id"]
    sec1_id = detail["sections"][0]["id"]

    en = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/teaching-mediums",
        json={"medium_code": "EN", "name": "English", "is_default": True},
    ).json()
    hi = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/teaching-mediums",
        json={"medium_code": "HI", "name": "Hindi", "is_default": False},
    ).json()

    # Before lock, without explicit assignment -> SCHOOL_DEFAULT (EN)
    r0 = cm.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/effective-mediums"
    ).json()
    assert r0["source_level"] == "SCHOOL_DEFAULT"
    assert r0["mediums"][0]["medium_code"] == "EN"

    # Conflicting class_id + section_id (sec1 belongs to cls1, not cls2) -> 422
    r_bad = cm.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/effective-mediums",
        params={"class_id": cls2_id, "section_id": sec1_id},
    )
    assert r_bad.status_code == 422

    # Activate then archive (lock) config without explicit CONFIG medium assignment -> pins EN at CONFIG level
    act = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/activate",
        json={"expected_row_version": cfg["row_version"]},
    )
    assert act.status_code == 200
    arch = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/archive",
        json={"expected_row_version": act.json()["row_version"]},
    )
    assert arch.status_code == 200

    # Change School default to HI (which increments EN's row_version) and rename+retire EN
    assert (
        cm.patch(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/teaching-mediums/{hi['id']}",
            json={"expected_row_version": hi["row_version"], "is_default": True},
        ).status_code
        == 200
    )
    en_latest = [
        m
        for m in cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/teaching-mediums").json()["items"]
        if m["id"] == en["id"]
    ][0]
    en_upd = cm.patch(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/teaching-mediums/{en['id']}",
        json={"expected_row_version": en_latest["row_version"], "name": "English (Renamed)", "status": "RETIRED"},
    )
    assert en_upd.status_code == 200

    # Archived config still resolves pinned CONFIG medium with historical snapshot name "English"
    r_locked = cm.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/effective-mediums",
        params={"class_id": cls1_id},
    ).json()
    assert r_locked["source_level"] == "CONFIG"
    assert r_locked["mediums"][0]["medium_code"] == "EN"
    assert r_locked["mediums"][0]["name"] == "English"


def test_ac02_ac03_curriculum_lifecycle_group_consistency_and_cloning(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Ac02Org")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    mgr = sup.make_person(sessions, tenant, "ac02_mgr")
    s2_mgr = sup.make_person(sessions, tenant, "ac02_s2")
    r_mgr = sup.make_role(sessions, tenant, "ac02_mgr_r", ("academic.view", "academic.manage"))
    sup.give(sessions, tenant.context, mgr, r_mgr, s1)
    sup.give(sessions, tenant.context, s2_mgr, r_mgr, s2)
    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "ac02-mgr"))
    cs2 = _client_for(sessions)
    cs2.cookies.set("school_erp_session", _bind_and_issue(sessions, s2_mgr.user_id, "ac02-s2"))

    boards = {
        b["board_code"]: b
        for b in cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards").json()["items"]
    }
    tv_id = boards["CBSE"]["templates"][0]["latest_version_id"]
    cfg = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/from-template",
        json={"template_version_id": tv_id, "config_code": "AY2026_AC02", "name": "AY 2026", "effective_from": "2026-04-01"},
    ).json()
    cfg_id = cfg["id"]
    detail = cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}").json()
    cls1_id = detail["classes"][0]["id"]

    s_math = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/subjects",
        json={"subject_code": "MATH", "name": "Mathematics", "category": "CORE"},
    ).json()
    s_art = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/subjects",
        json={"subject_code": "ART", "name": "Fine Arts", "category": "ELECTIVE"},
    ).json()
    s_mus = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/subjects",
        json={"subject_code": "MUS", "name": "Music", "category": "ELECTIVE"},
    ).json()

    off_m = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/curriculum-offerings",
        json={"subject_id": s_math["id"], "class_id": cls1_id, "offering_type": "MANDATORY", "display_order": 1},
    ).json()
    off_a = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/curriculum-offerings",
        json={"subject_id": s_art["id"], "class_id": cls1_id, "offering_type": "ELECTIVE", "display_order": 2},
    ).json()
    off_u = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/curriculum-offerings",
        json={"subject_id": s_mus["id"], "class_id": cls1_id, "offering_type": "ELECTIVE", "display_order": 3},
    ).json()

    # PATCH curriculum offering
    off_a = cm.patch(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/curriculum-offerings/{off_a['id']}",
        json={"expected_row_version": off_a["row_version"], "display_order": 5},
    ).json()
    assert off_a["display_order"] == 5

    # MANDATORY_SET blocks changing offering to ELECTIVE
    g_mand = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/subject-groups",
        json={"group_code": "CORE_SET", "name": "Core", "group_kind": "MANDATORY_SET", "class_id": cls1_id, "min_select": 1, "max_select": 1},
    ).json()
    cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/subject-groups/{g_mand['id']}/items",
        json={"offering_id": off_m["id"], "display_order": 1},
    )
    assert (
        cm.patch(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/curriculum-offerings/{off_m['id']}",
            json={"expected_row_version": off_m["row_version"], "offering_type": "ELECTIVE"},
        ).status_code
        == 409
    )

    # Elective group with min_select=2, only 1 item -> blocks config activation
    g_el = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/subject-groups",
        json={"group_code": "EL_GRP", "name": "Electives", "group_kind": "ELECTIVE_GROUP", "class_id": cls1_id, "min_select": 2, "max_select": 2},
    ).json()
    item_a = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/subject-groups/{g_el['id']}/items",
        json={"offering_id": off_a["id"], "display_order": 1},
    ).json()
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/activate",
            json={"expected_row_version": cfg["row_version"]},
        ).status_code
        == 409
    )

    # Add 2nd item, activate config, then verify removing item or retiring offering is blocked when it drops below min_select
    item_u = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/subject-groups/{g_el['id']}/items",
        json={"offering_id": off_u["id"], "display_order": 2},
    ).json()
    act = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/activate",
        json={"expected_row_version": cfg["row_version"]},
    )
    assert act.status_code == 200

    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/subject-groups/{g_el['id']}/items/{item_a['id']}/retire"
        ).status_code
        == 409
    )
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/curriculum-offerings/{off_u['id']}/retire",
            json={"expected_row_version": off_u["row_version"]},
        ).status_code
        == 409
    )

    # Lower min_select to 1 via PATCH subject group, then retire item_u
    g_el = cm.patch(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/subject-groups/{g_el['id']}",
        json={"expected_row_version": g_el["row_version"], "name": "Electives Updated", "min_select": 1, "max_select": 2},
    ).json()
    assert g_el["name"] == "Electives Updated"
    ret_item = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/subject-groups/{g_el['id']}/items/{item_u['id']}/retire"
    )
    assert ret_item.status_code == 200
    assert ret_item.json()["status"] == "RETIRED"

    # Cross-school cloning refused
    assert (
        cs2.post(
            f"/api/v1/organizations/{org_id}/schools/{s2.id}/academic-configs",
            json={"config_code": "X", "name": "X", "effective_from": "2027-04-01", "source_config_id": cfg_id},
        ).status_code
        in (403, 404)
    )

    # Same-school clone is DRAFT & editable; retire obsolete group on clone
    cloned = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs",
        json={"config_code": "AY2027_CLONE", "name": "AY 2027", "effective_from": "2027-04-01", "source_config_id": cfg_id},
    ).json()
    assert cloned["status"] == "DRAFT"
    cloned_groups = cm.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cloned['id']}/subject-groups"
    ).json()["items"]
    el_clone = [g for g in cloned_groups if g["group_code"] == "EL_GRP"][0]
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cloned['id']}/subject-groups/{el_clone['id']}/retire",
            json={"expected_row_version": el_clone["row_version"]},
        ).json()["status"]
        == "RETIRED"
    )


def test_ac04_ac05_ac06_patterns_shifts_calendar_conflicts_and_campus_dates(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Ac04Org")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    mgr = sup.make_person(sessions, tenant, "ac04_mgr")
    s2_mgr = sup.make_person(sessions, tenant, "ac04_s2")
    r_mgr = sup.make_role(
        sessions,
        tenant,
        "ac04_mgr_r",
        ("academic.view", "academic.manage", "academic_calendar.manage", "campus.view", "campus.manage", "campus_assignment.manage"),
    )
    sup.give(sessions, tenant.context, mgr, r_mgr, s1)
    sup.give(sessions, tenant.context, s2_mgr, r_mgr, s2)
    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "ac04-mgr"))
    cs2 = _client_for(sessions)
    cs2.cookies.set("school_erp_session", _bind_and_issue(sessions, s2_mgr.user_id, "ac04-s2"))

    # Campuses: c_active (2026-04-01..2027-03-31), c_future (2027-06-01..), c_other (s2 only)
    c_active = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"campus_code": "ACT_C", "name": "Active Campus", "starts_on": "2026-04-01", "ends_on": "2027-03-31"},
    ).json()
    c_future = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"campus_code": "FUT_C", "name": "Future Campus", "starts_on": "2027-06-01"},
    ).json()
    c_other = cs2.post(
        f"/api/v1/organizations/{org_id}/schools/{s2.id}/campuses",
        json={"campus_code": "OTH_C", "name": "Other Campus", "starts_on": "2026-04-01"},
    ).json()

    # Academic year 2026-27
    yr = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        json={"year_code": "AY26", "name": "AY 2026-27", "starts_on": "2026-04-01", "ends_on": "2027-03-31"},
    ).json()

    # AC-04: Create DRAFT pattern & shift, PATCH both, activate, then retire and replace
    pat = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-patterns",
        json={
            "pattern_code": "PAT1",
            "name": "Initial",
            "pattern_type": "WEEK_OF_MONTH",
            "weekdays": ["MON", "TUE", "WED", "THU", "FRI"],
            "week_of_month_rules": {"SAT": [1, 3, 5]},
            "campus_id": c_active["id"],
            "effective_from": "2026-04-01",
            "effective_to": "2027-03-31",
        },
    ).json()
    pat = cm.patch(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-patterns/{pat['id']}",
        json={"expected_row_version": pat["row_version"], "name": "Updated Pattern"},
    ).json()
    assert pat["name"] == "Updated Pattern"
    pat = sup.activate_as_recorded(
        sessions, cm, f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-patterns/{pat['id']}/activate",
        "school_working_pattern", pat["id"], json={"expected_row_version": pat["row_version"]},
    ).json()
    assert pat["status"] == "ACTIVE"

    sh = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/shifts",
        json={
            "shift_code": "SH1",
            "name": "Morning",
            "start_time_local": "08:00",
            "end_time_local": "13:00",
            "campus_id": c_active["id"],
            "effective_from": "2026-04-01",
            "effective_to": "2027-03-31",
        },
    ).json()
    sh = cm.patch(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/shifts/{sh['id']}",
        json={"expected_row_version": sh["row_version"], "end_time_local": "13:30"},
    ).json()
    assert sh["end_time_local"] == "13:30"
    sh = sup.activate_as_recorded(
        sessions, cm, f"/api/v1/organizations/{org_id}/schools/{s1.id}/shifts/{sh['id']}/activate",
        "school_shift", sh["id"], json={"expected_row_version": sh["row_version"]},
    ).json()

    # AC-06: Campus date bounds
    assert (
        cm.get(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-day-resolution",
            params={"target_date": "2026-05-02", "campus_id": c_active["id"]},
        ).status_code
        == 200
    )
    assert (
        cm.get(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-day-resolution",
            params={"target_date": "2026-05-02", "campus_id": c_future["id"]},
        ).status_code
        == 409
    )
    assert (
        cm.get(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-day-resolution",
            params={"target_date": "2026-05-02", "campus_id": c_other["id"]},
        ).status_code
        == 404
    )

    # AC-05: target_date outside explicit academic_year_id -> 422
    assert (
        cm.get(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-day-resolution",
            params={"target_date": "2027-06-15", "academic_year_id": yr["id"]},
        ).status_code
        == 422
    )

    # AC-05: Contradictory calendar working-day exceptions refused with 409
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr['id']}/calendar-entries",
            json={
                "entry_code": "EX_WORK",
                "title": "Special Working Sat",
                "entry_type": "WORKING_DAY_EXCEPTION",
                "starts_on": "2026-04-11",
                "ends_on": "2026-04-11",
                "is_working_day": True,
            },
        ).status_code
        == 201
    )
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr['id']}/calendar-entries",
            json={
                "entry_code": "EX_OFF",
                "title": "Conflicting Off",
                "entry_type": "WORKING_DAY_EXCEPTION",
                "starts_on": "2026-04-11",
                "ends_on": "2026-04-11",
                "is_working_day": False,
            },
        ).status_code
        == 409
    )

    # AC-04: Retire pattern & shift and activate replacement pattern
    pat_ret = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-patterns/{pat['id']}/retire",
        json={"expected_row_version": pat["row_version"]},
    ).json()
    assert pat_ret["status"] == "RETIRED"
    sh_ret = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/shifts/{sh['id']}/retire",
        json={"expected_row_version": sh["row_version"]},
    ).json()
    assert sh_ret["status"] == "RETIRED"

    pat2 = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-patterns",
        json={
            "pattern_code": "PAT2",
            "name": "Replacement",
            "pattern_type": "WEEKLY",
            "weekdays": ["MON", "TUE", "WED", "THU", "FRI", "SAT"],
            "campus_id": c_active["id"],
            "effective_from": business_today().isoformat(),
            "effective_to": "2027-03-31",
        },
    ).json()
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-patterns/{pat2['id']}/activate",
            json={"expected_row_version": pat2["row_version"]},
        ).status_code
        == 200
    )
