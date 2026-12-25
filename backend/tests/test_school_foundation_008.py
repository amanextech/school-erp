"""Focused disposable MariaDB integration tests for SCHOOL-FOUNDATION-008."""

from __future__ import annotations


import pytest

from app.organizations.models import School
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_sch023_sch024_mediums_subjects_curriculum_locking_and_cloning(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "AcadExtOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    mgr = sup.make_person(sessions, tenant, "acad_mgr")
    viewer = sup.make_person(sessions, tenant, "acad_view")
    s2_mgr = sup.make_person(sessions, tenant, "acad_s2")

    r_mgr = sup.make_role(sessions, tenant, "acad_mgr_r", ("academic.view", "academic.manage"))
    r_view = sup.make_role(sessions, tenant, "acad_view_r", ("academic.view",))
    sup.give(sessions, tenant.context, mgr, r_mgr, s1)
    sup.give(sessions, tenant.context, viewer, r_view, s1)
    sup.give(sessions, tenant.context, s2_mgr, r_mgr, s2)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "acad-mgr"))
    cv = _client_for(sessions)
    cv.cookies.set("school_erp_session", _bind_and_issue(sessions, viewer.user_id, "acad-view"))
    cs2 = _client_for(sessions)
    cs2.cookies.set("school_erp_session", _bind_and_issue(sessions, s2_mgr.user_id, "acad-s2"))

    # Create config from CBSE starter template
    boards = {b["board_code"]: b for b in cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards").json()["items"]}
    tv_id = boards["CBSE"]["templates"][0]["latest_version_id"]
    cfg = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/from-template",
        json={"template_version_id": tv_id, "config_code": "AY2026", "name": "AY 2026-27", "effective_from": "2026-04-01"},
    ).json()
    cfg_id = cfg["id"]
    detail = cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}").json()
    cls1_id = detail["classes"][0]["id"]
    sec1_id = detail["sections"][0]["id"]

    # SCH-023: Teaching mediums (multiple mediums, deterministic resolution)
    en = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/teaching-mediums",
        json={"medium_code": "EN", "name": "English", "is_default": True},
    ).json()
    gu = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/teaching-mediums",
        json={"medium_code": "GU", "name": "Gujarati", "is_default": False},
    ).json()

    # Viewer cannot create mediums
    assert (
        cv.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/teaching-mediums",
            json={"medium_code": "HI", "name": "Hindi"},
        ).status_code
        == 403
    )

    # Without explicit assignment -> falls back to SCHOOL_DEFAULT (EN)
    res_def = cm.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/effective-mediums",
        params={"section_id": sec1_id},
    ).json()
    assert res_def["source_level"] == "SCHOOL_DEFAULT"
    assert [m["medium_code"] for m in res_def["mediums"]] == ["EN"]

    # Assign EN at CONFIG and GU at SECTION -> SECTION wins over CONFIG
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/medium-assignments",
            json={"medium_id": en["id"], "target_kind": "CONFIG"},
        ).status_code
        == 201
    )
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/medium-assignments",
            json={"medium_id": gu["id"], "target_kind": "SECTION", "section_id": sec1_id},
        ).status_code
        == 201
    )
    # Duplicate assignment rejected
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/medium-assignments",
            json={"medium_id": gu["id"], "target_kind": "SECTION", "section_id": sec1_id},
        ).status_code
        == 409
    )

    res_sec = cm.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/effective-mediums",
        params={"section_id": sec1_id},
    ).json()
    assert res_sec["source_level"] == "SECTION"
    assert [m["medium_code"] for m in res_sec["mediums"]] == ["GU"]

    # Cross-School isolation on mediums
    assert cs2.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}/teaching-mediums").json()["items"] == []

    # SCH-024: Subject Master, Offerings & Elective Groups
    dept_resp = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-departments",
        json={"department_code": "SCI_008", "name": "Science"},
    )
    assert dept_resp.status_code == 201, dept_resp.text
    dept = dept_resp.json()
    math = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/subjects",
        json={"subject_code": "MATH", "name": "Mathematics", "category": "CORE", "department_id": dept["id"]},
    ).json()
    art = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/subjects",
        json={"subject_code": "ART", "name": "Fine Arts", "category": "ELECTIVE"},
    ).json()
    # Duplicate subject_code rejected
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/subjects",
            json={"subject_code": "MATH", "name": "Dup Math"},
        ).status_code
        == 409
    )

    off_math = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/curriculum-offerings",
        json={"subject_id": math["id"], "class_id": cls1_id, "offering_type": "MANDATORY"},
    ).json()
    off_art = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/curriculum-offerings",
        json={"subject_id": art["id"], "class_id": cls1_id, "offering_type": "ELECTIVE"},
    ).json()
    # Duplicate offering rejected
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/curriculum-offerings",
            json={"subject_id": math["id"], "class_id": cls1_id, "offering_type": "MANDATORY"},
        ).status_code
        == 409
    )

    grp = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/subject-groups",
        json={"group_code": "ELEC_1", "name": "Elective Pool", "group_kind": "ELECTIVE_GROUP", "class_id": cls1_id, "min_select": 1, "max_select": 1},
    ).json()
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/subject-groups/{grp['id']}/items",
            json={"offering_id": off_art["id"]},
        ).status_code
        == 201
    )

    # Rename MATH -> snapshot on existing offering stays "Mathematics"
    assert (
        cm.patch(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/subjects/{math['id']}",
            json={"expected_row_version": math["row_version"], "name": "Mathematics (Revised)"},
        ).status_code
        == 200
    )
    offs = cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/curriculum-offerings").json()["items"]
    assert next(o for o in offs if o["id"] == off_math["id"])["subject_name_snapshot"] == "Mathematics"

    # Activate config, then lock for history via AcademicYear activation -> structural mutations locked (409)
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/activate",
            json={"expected_row_version": cfg["row_version"]},
        ).status_code
        == 200
    )
    from app.academics.models import SchoolAcademicConfig

    with sessions() as db:
        cfg_row = db.get(SchoolAcademicConfig, cfg_id)
        assert cfg_row is not None
        cfg_row.is_locked_for_history = True
        db.commit()
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/medium-assignments",
            json={"medium_id": gu["id"], "target_kind": "CLASS", "class_id": cls1_id},
        ).status_code
        == 409
    )
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/curriculum-offerings",
            json={"subject_id": art["id"], "class_id": cls1_id, "offering_type": "MANDATORY"},
        ).status_code
        == 409
    )

    # Clone config -> preserves mediums, offerings, subject groups & remaps IDs
    cloned = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs",
        json={
            "config_code": "AY2027",
            "name": "AY 2027-28",
            "effective_from": "2027-04-01",
            "source_config_id": cfg_id,
        },
    )
    assert cloned.status_code == 201, cloned.text
    c2_id = cloned.json()["id"]
    c2_detail = cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{c2_id}").json()
    c2_sec1_id = c2_detail["sections"][0]["id"]
    assert c2_sec1_id != sec1_id

    c2_med = cm.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{c2_id}/effective-mediums",
        params={"section_id": c2_sec1_id},
    ).json()
    assert c2_med["source_level"] == "SECTION"
    assert [m["medium_code"] for m in c2_med["mediums"]] == ["GU"]
    assert len(cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{c2_id}/curriculum-offerings").json()["items"]) == 2
    assert len(cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{c2_id}/subject-groups").json()["items"]) == 1


def test_sch027_working_patterns_shifts_calendar_exceptions_and_resolution(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "WorkPatOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    u1 = sup.make_person(sessions, tenant, "wp_u1")
    role = sup.make_role(
        sessions,
        tenant,
        "wp_r",
        ("academic.view", "academic.manage", "academic_calendar.manage", "campus.view", "campus.manage", "campus_assignment.manage"),
    )
    sup.give(sessions, tenant.context, u1, role, s1)
    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, u1.user_id, "wp-sess"))

    # Create Campus & assign to s1 via School-scoped endpoint
    camp_resp = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        json={"campus_code": "MAIN", "name": "Main Campus", "starts_on": "2026-01-01"},
    )
    assert camp_resp.status_code == 201, camp_resp.text
    camp = camp_resp.json()

    # Academic Year + Calendar Exceptions
    yr = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        json={"year_code": "AY2026", "name": "2026-27", "starts_on": "2026-04-01", "ends_on": "2027-03-31"},
    ).json()
    # Holiday on 2026-04-14
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr['id']}/calendar-entries",
            json={"title": "Ambedkar Jayanti", "entry_type": "HOLIDAY", "starts_on": "2026-04-14", "ends_on": "2026-04-14"},
        ).status_code
        == 201
    )
    # Academic event on Sunday 2026-04-12 (is_working_day=None -> must NOT make Sunday a working day)
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr['id']}/calendar-entries",
            json={"title": "Annual Day", "entry_type": "ACADEMIC_EVENT", "starts_on": "2026-04-12", "ends_on": "2026-04-12"},
        ).status_code
        == 201
    )
    # Explicit working-day exception on 2nd Saturday 2026-04-11
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr['id']}/calendar-entries",
            json={
                "title": "Extra Working Saturday",
                "entry_type": "WORKING_DAY_EXCEPTION",
                "starts_on": "2026-04-11",
                "ends_on": "2026-04-11",
                "is_working_day": True,
            },
        ).status_code
        == 201
    )

    # Working Pattern: 1st & 3rd Saturdays (MON-FRI + SAT [1, 3])
    wp = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-patterns",
        json={
            "pattern_code": "STD_1_3_SAT",
            "name": "Mon-Fri + 1st/3rd Sat",
            "pattern_type": "WEEK_OF_MONTH",
            "weekdays": ["MON", "TUE", "WED", "THU", "FRI"],
            "week_of_month_rules": {"SAT": [1, 3]},
            "effective_from": "2026-04-01",
            "effective_to": "2027-04-01",
        },
    ).json()
    assert (
        sup.activate_as_recorded(
            sessions, c1, f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-patterns/{wp['id']}/activate",
            "school_working_pattern", wp["id"], json={"expected_row_version": 1},
        ).status_code
        == 200
    )

    # Overlapping pattern at same School scope rejected (409)
    wp_ov = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-patterns",
        json={
            "pattern_code": "DUP_PAT",
            "name": "Overlap",
            "pattern_type": "WEEKLY",
            "weekdays": ["MON", "TUE", "WED", "THU", "FRI"],
            "effective_from": business_today().isoformat(),
        },
    ).json()
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-patterns/{wp_ov['id']}/activate",
            json={"expected_row_version": 1},
        ).status_code
        == 409
    )

    # Shifts: Morning & Afternoon (coexisting); overnight rejected (422)
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/shifts",
            json={
                "shift_code": "NIGHT",
                "name": "Overnight",
                "start_time_local": "22:00",
                "end_time_local": "06:00",
                "effective_from": "2026-04-01",
            },
        ).status_code
        == 422
    )
    sh1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/shifts",
        json={
            "shift_code": "MORNING",
            "name": "Morning Shift",
            "start_time_local": "07:30",
            "end_time_local": "13:00",
            "campus_id": camp["id"],
            "effective_from": "2026-04-01",
        },
    ).json()
    sh2 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/shifts",
        json={
            "shift_code": "AFTERNOON",
            "name": "Afternoon Shift",
            "start_time_local": "13:15",
            "end_time_local": "18:00",
            "effective_from": "2026-04-01",
        },
    ).json()
    for sh_id in (sh1["id"], sh2["id"]):
        assert (
            sup.activate_as_recorded(
                sessions, c1, f"/api/v1/organizations/{org_id}/schools/{s1.id}/shifts/{sh_id}/activate",
                "school_shift", sh_id, json={"expected_row_version": 1},
            ).status_code
            == 200
        )

    # A year's calendar entries decide days only once the year has taken effect (SCH-027); a draft
    # year is previewed, not applied. This year has no configuration to activate through the
    # lifecycle, so it is arranged as already in effect.
    sup.sql(sessions, "UPDATE academic_year SET status = 'ACTIVE', activated_at = UTC_TIMESTAMP(6) WHERE id = :i", i=yr["id"])

    # Resolution checks:
    # 1) 2026-04-04 (1st Sat) -> WORKING_PATTERN True, 2 shifts on camp
    r_sat1 = c1.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-day-resolution",
        params={"target_date": "2026-04-04", "campus_id": camp["id"]},
    ).json()
    assert r_sat1["is_working_day"] is True
    assert r_sat1["resolution_source"] == "WORKING_PATTERN"
    assert len(r_sat1["operating_windows"]) == 2

    # 2) 2026-04-11 (2nd Sat, overridden by WORKING_DAY_EXCEPTION) -> CALENDAR_EXCEPTION True
    r_sat2 = c1.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-day-resolution",
        params={"target_date": "2026-04-11", "campus_id": camp["id"]},
    ).json()
    assert r_sat2["is_working_day"] is True
    assert r_sat2["resolution_source"] == "CALENDAR_EXCEPTION"

    # 3) 2026-04-12 (Sunday with ACADEMIC_EVENT) -> WORKING_PATTERN False
    r_sun = c1.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-day-resolution",
        params={"target_date": "2026-04-12"},
    ).json()
    assert r_sun["is_working_day"] is False
    assert r_sun["operating_windows"] == []

    # 4) 2026-04-14 (Tuesday HOLIDAY) -> CALENDAR_HOLIDAY False
    r_hol = c1.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-day-resolution",
        params={"target_date": "2026-04-14"},
    ).json()
    assert r_hol["is_working_day"] is False
    assert r_hol["resolution_source"] == "CALENDAR_HOLIDAY"

    # 5) 2027-06-15 (outside pattern effective range) -> SCHOOL_SETTING_DEFAULT
    r_def = c1.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-day-resolution",
        params={"target_date": "2027-06-15"},
    ).json()
    assert r_def["resolution_source"] == "SCHOOL_SETTING_DEFAULT"

    # Inactive school allows reads, blocks mutations
    with sessions() as db:
        s1_row = db.get(School, s1.id)
        assert s1_row is not None
        s1_row.status = "INACTIVE"
        db.commit()
    assert c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/working-patterns").status_code == 200
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/shifts",
            json={"shift_code": "BLK", "name": "Blocked", "start_time_local": "09:00", "end_time_local": "12:00", "effective_from": "2026-04-01"},
        ).status_code
        == 403
    )
