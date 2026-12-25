"""Focused disposable MariaDB acceptance closure tests for SCHOOL-FOUNDATION-010-R1 (AC-01 through AC-06)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.academics.extended_models import (
    AcademicMediumAssignment,
    CurriculumOffering,
    SchoolWorkingPattern,
    SubjectGroup,
)
from app.academics.models import (
    AcademicClass,
    AcademicProgressionRule,
    AcademicTerm,
    AcademicYear,
    SchoolAcademicConfig,
)
from app.academics.planning_models import (
    AcademicCampusAssociation,
    AcademicCapacityPlan,
    AcademicFacilityAssociation,
)
from app.academics.rollover_models import AcademicRolloverRun
from app.bulk_data.models import BulkImportBatch
from app.documents.models import InstitutionalDocument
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


def _full_mgr_role(sessions: Sessions, tenant, name: str):
    return sup.make_role(
        sessions,
        tenant,
        name,
        (
            "school.view",
            "campus.view",
            "campus.manage",
            "campus_assignment.manage",
            "academic.view",
            "academic.manage",
            "academic_calendar.manage",
            "academic_progression.manage",
            "academic_capacity.approve",
            "document.manage",
            "document.view",
        ),
    )


def test_ac01_ac02_selective_rollover_dependencies_term_collapse_and_working_patterns(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "R1Roll")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    mgr = sup.make_person(sessions, tenant, "r1_mgr")
    role = _full_mgr_role(sessions, tenant, "r1_mgr_r")
    sup.give(sessions, tenant.context, mgr, role, s1)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "r1-mgr"))
    hdr = _select_school_ws(cm, org_id, s1.id)

    # Campus (created & assigned via school-scoped endpoint)
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        headers=hdr,
        json={"campus_code": "R1C", "name": "R1 Campus", "starts_on": "2024-01-01"},
    )
    assert r.status_code == 201, r.text
    campus_id = r.json()["id"]

    # Medium, Department, Subject
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/teaching-mediums",
        headers=hdr,
        json={"medium_code": "EN", "name": "English", "is_default": True},
    )
    assert r.status_code == 201, r.text
    med_id = r.json()["id"]

    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-departments",
        headers=hdr,
        json={"department_code": "SCI", "name": "Science"},
    )
    assert r.status_code == 201, r.text
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/subjects",
        headers=hdr,
        json={"subject_code": "PHY", "name": "Physics", "category": "CORE"},
    )
    assert r.status_code == 201, r.text
    subj_id = r.json()["id"]

    # Academic Config + Class + Medium Assignment + Curriculum Offering + Subject Group + Campus Assoc
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs",
        headers=hdr,
        json={"config_code": "CFG24", "name": "AY24 Config", "effective_from": "2024-04-01", "effective_to": "2025-03-31"},
    )
    assert r.status_code == 201, r.text
    cfg_id = r.json()["id"]

    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/classes",
        headers=hdr,
        json={"class_code": "G1", "name": "Grade 1", "display_order": 1, "allows_streams": False},
    )
    assert r.status_code == 201, r.text
    cls_id = r.json()["id"]

    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/medium-assignments",
        headers=hdr,
        json={"medium_id": med_id, "target_kind": "CONFIG", "is_primary": True},
    )
    assert r.status_code == 201, r.text

    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/curriculum-offerings",
        headers=hdr,
        json={"subject_id": subj_id, "class_id": cls_id, "offering_type": "MANDATORY"},
    )
    assert r.status_code == 201, r.text
    off_id = r.json()["id"]

    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/subject-groups",
        headers=hdr,
        json={"group_code": "GRP1", "name": "Core Group", "group_kind": "MANDATORY_SET", "class_id": cls_id, "min_select": 1, "max_select": 1},
    )
    assert r.status_code == 201, r.text
    grp_id = r.json()["id"]

    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/subject-groups/{grp_id}/items",
        headers=hdr,
        json={"offering_id": off_id},
    )
    assert r.status_code == 201, r.text

    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg_id}/campus-associations",
        headers=hdr,
        json={"target_kind": "CONFIG", "campus_id": campus_id, "is_primary": True, "effective_from": "2024-04-01", "effective_to": "2025-03-31"},
    )
    assert r.status_code == 201, r.text

    # Academic Year + 2 Terms
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        headers=hdr,
        json={"year_code": "AY24", "name": "2024-25", "starts_on": "2024-04-01", "ends_on": "2025-03-31", "academic_config_id": cfg_id},
    )
    assert r.status_code == 201, r.text
    yr_id = r.json()["id"]

    for tcode, tname, s_dt, e_dt, ord_i in (
        ("T1", "Term 1", "2024-04-01", "2024-09-30", 1),
        ("T2", "Term 2", "2024-10-01", "2025-03-31", 2),
    ):
        r = cm.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr_id}/terms",
            headers=hdr,
            json={"term_code": tcode, "name": tname, "starts_on": s_dt, "ends_on": e_dt, "display_order": ord_i},
        )
        assert r.status_code == 201, r.text

    # Working patterns: 1 school-wide (reused), 1 year-specific alternating (copied as DRAFT), 1 retired (ignored)
    with sessions() as db:
        db.add(
            SchoolWorkingPattern(
                organization_id=org_id,
                school_id=s1.id,
                academic_year_id=None,
                pattern_code="SW_MON_FRI",
                name="School Wide Mon-Fri",
                pattern_type="WEEKLY",
                weekdays_json=["MON", "TUE", "WED", "THU", "FRI"],
                effective_from=date(2024, 1, 1),
                status="ACTIVE",
            )
        )
        db.add(
            SchoolWorkingPattern(
                organization_id=org_id,
                school_id=s1.id,
                academic_year_id=yr_id,
                campus_id=campus_id,
                pattern_code="YR_ALT",
                name="Year Alternating",
                pattern_type="ALTERNATING_WEEKS",
                weekdays_json=["MON", "TUE", "WED", "THU", "FRI", "SAT"],
                anchor_date=date(2024, 4, 1),
                alternate_weekdays_json=["MON", "TUE", "WED", "THU", "FRI"],
                effective_from=date(2024, 4, 1),
                effective_to=date(2025, 3, 31),
                status="ACTIVE",
            )
        )
        db.add(
            SchoolWorkingPattern(
                organization_id=org_id,
                school_id=s1.id,
                academic_year_id=yr_id,
                pattern_code="YR_RET",
                name="Retired Pattern",
                pattern_type="WEEKLY",
                weekdays_json=["MON"],
                effective_from=date(2024, 4, 1),
                effective_to=date(2025, 3, 31),
                status="RETIRED",
            )
        )
        db.commit()

    # 1) Dependency validation: MEDIUM_ASSIGNMENTS without CONFIG_HIERARCHY -> 400
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-rollovers/preview",
        headers=hdr,
        json={
            "source_academic_year_id": yr_id,
            "destination_year_code": "AY25_BAD",
            "destination_year_name": "AY25",
            "destination_starts_on": "2025-04-01",
            "destination_ends_on": "2026-03-31",
            "destination_config_code": "CFG25_BAD",
            "destination_config_name": "CFG25",
            "selected_categories": ["MEDIUM_ASSIGNMENTS"],
        },
    )
    assert r.status_code == 422

    # 2) Term collapse detection in compressed destination year
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-rollovers/preview",
        headers=hdr,
        json={
            "source_academic_year_id": yr_id,
            "destination_year_code": "AY25_SHORT",
            "destination_year_name": "AY25 Short",
            "destination_starts_on": "2025-04-01",
            "destination_ends_on": "2025-06-30",
            "destination_config_code": "CFG25_SHORT",
            "destination_config_name": "CFG25 Short",
            "selected_categories": ["CONFIG_HIERARCHY", "ACADEMIC_TERMS"],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["can_execute"] is False
    assert any(c["code"] == "TERM_DATE_COLLAPSE_OR_OVERLAP" for c in r.json()["conflicts"])

    # Execute on collapsed terms must fail & roll back atomically
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-rollovers",
        headers=hdr,
        json={
            "idempotency_key": "roll-collapse-1",
            "source_academic_year_id": yr_id,
            "destination_year_code": "AY25_SHORT",
            "destination_year_name": "AY25 Short",
            "destination_starts_on": "2025-04-01",
            "destination_ends_on": "2025-06-30",
            "destination_config_code": "CFG25_SHORT",
            "destination_config_name": "CFG25 Short",
            "selected_categories": ["CONFIG_HIERARCHY", "ACADEMIC_TERMS"],
        },
    )
    assert r.status_code == 422
    with sessions() as db:
        assert db.scalar(select(AcademicYear.id).where(AcademicYear.school_id == s1.id, AcademicYear.year_code == "AY25_SHORT")) is None
        assert db.scalar(select(SchoolAcademicConfig.id).where(SchoolAcademicConfig.school_id == s1.id, SchoolAcademicConfig.config_code == "CFG25_SHORT")) is None

    # 3) Selective rollover: ONLY CONFIG_HIERARCHY + WORKING_PATTERNS (no mediums, offerings, groups, campus assocs, terms)
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-rollovers",
        headers=hdr,
        json={
            "idempotency_key": "roll-sel-1",
            "source_academic_year_id": yr_id,
            "destination_year_code": "AY25_SEL",
            "destination_year_name": "AY25 Selective",
            "destination_starts_on": "2025-04-01",
            "destination_ends_on": "2026-03-31",
            "destination_config_code": "CFG25_SEL",
            "destination_config_name": "CFG25 Selective",
            "selected_categories": ["CONFIG_HIERARCHY", "WORKING_PATTERNS"],
        },
    )
    assert r.status_code == 201, r.text
    dst_cfg_id = r.json()["destination_config_id"]
    dst_yr_id = r.json()["destination_academic_year_id"]
    assert r.json()["diagnostics_json"]["counts"]["working_patterns_copied"] == 1

    with sessions() as db:
        assert db.scalar(select(func.count(AcademicClass.id)).where(AcademicClass.config_id == dst_cfg_id)) == 1
        # Unselected categories MUST NOT be silently copied!
        assert db.scalar(select(func.count(AcademicMediumAssignment.id)).where(AcademicMediumAssignment.config_id == dst_cfg_id)) == 0
        assert db.scalar(select(func.count(CurriculumOffering.id)).where(CurriculumOffering.config_id == dst_cfg_id)) == 0
        assert db.scalar(select(func.count(SubjectGroup.id)).where(SubjectGroup.config_id == dst_cfg_id)) == 0
        assert db.scalar(select(func.count(AcademicCampusAssociation.id)).where(AcademicCampusAssociation.config_id == dst_cfg_id)) == 0
        assert db.scalar(select(func.count(AcademicTerm.id)).where(AcademicTerm.academic_year_id == dst_yr_id)) == 0
        # Working patterns: school-wide not duplicated; year-specific copied as DRAFT with anchor_date; retired not copied
        yr_wps = list(db.scalars(select(SchoolWorkingPattern).where(SchoolWorkingPattern.academic_year_id == dst_yr_id)).all())
        assert len(yr_wps) == 1
        assert yr_wps[0].status == "DRAFT"
        assert yr_wps[0].anchor_date == date(2024, 4, 1)
        assert db.scalar(select(func.count(SchoolWorkingPattern.id)).where(SchoolWorkingPattern.school_id == s1.id, SchoolWorkingPattern.academic_year_id.is_(None))) == 1

    # 4) Idempotency key reuse with different parameters -> 409 Conflict
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-rollovers",
        headers=hdr,
        json={
            "idempotency_key": "roll-sel-1",
            "source_academic_year_id": yr_id,
            "destination_year_code": "AY25_OTHER",
            "destination_year_name": "AY25 Other",
            "destination_starts_on": "2025-04-01",
            "destination_ends_on": "2026-03-31",
            "destination_config_code": "CFG25_OTHER",
            "destination_config_name": "CFG25 Other",
            "selected_categories": ["CONFIG_HIERARCHY"],
        },
    )
    assert r.status_code == 409


def test_ac03_rollover_concurrent_idempotency_and_ledger_isolation(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "R1Conc")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    mgr = sup.make_person(sessions, tenant, "conc_mgr")
    acad_only = sup.make_person(sessions, tenant, "acad_only")
    role = _full_mgr_role(sessions, tenant, "conc_r")
    acad_role = sup.make_role(sessions, tenant, "acad_only_r", ("academic.view", "school.view"))
    sup.give(sessions, tenant.context, mgr, role, s1)
    sup.give(sessions, tenant.context, mgr, role, s2)
    sup.give(sessions, tenant.context, acad_only, acad_role, s1)

    mgr_cookie = _bind_and_issue(sessions, mgr.user_id, "conc-mgr")
    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", mgr_cookie)
    hdr1 = _select_school_ws(cm, org_id, s1.id)
    hdr2 = _select_school_ws(cm, org_id, s2.id)

    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs",
        headers=hdr1,
        json={"config_code": "CFGC1", "name": "Config 1", "effective_from": "2024-04-01", "effective_to": "2025-03-31"},
    )
    assert r.status_code == 201
    cfg_id = r.json()["id"]
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        headers=hdr1,
        json={"year_code": "AYC1", "name": "2024-25", "starts_on": "2024-04-01", "ends_on": "2025-03-31", "academic_config_id": cfg_id},
    )
    assert r.status_code == 201
    yr_id = r.json()["id"]

    payload = {
        "idempotency_key": "conc-roll-1",
        "source_academic_year_id": yr_id,
        "destination_year_code": "AYC2",
        "destination_year_name": "2025-26",
        "destination_starts_on": "2025-04-01",
        "destination_ends_on": "2026-03-31",
        "destination_config_code": "CFGC2",
        "destination_config_name": "Config 2",
        "selected_categories": ["CONFIG_HIERARCHY"],
    }

    def _worker():
        c = _client_for(sessions)
        c.cookies.set("school_erp_session", mgr_cookie)
        return c.post(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-rollovers", headers=hdr1, json=payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        resps = [f.result() for f in [pool.submit(_worker), pool.submit(_worker)]]
    statuses = sorted(x.status_code for x in resps)
    # One wins (201) and the other either replays idempotently (201) or cleanly hits uniqueness conflict (409)
    assert statuses in ([201, 201], [201, 409]), statuses
    run_id = next(x.json()["id"] for x in resps if x.status_code == 201)

    # Cross-school ledger retrieval refused
    r = cm.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}/academic-rollovers/{run_id}", headers=hdr2)
    assert r.status_code == 404

    # Campus bulk import batch cannot be read by user who only has academic.view (missing campus.view)
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        headers=hdr1,
        json={"campus_code": "R1C1", "name": "R1C1", "starts_on": "2024-01-01"},
    )
    assert r.status_code == 201
    csv_b = b"campus_code,building_code,name\nR1C1,B1,Block 1\n"
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/import/execute",
        headers=hdr1,
        data={"idempotency_key": "imp-b1", "entity_type": "CAMPUS_BUILDING", "duplicate_mode": "FAIL_ON_DUPLICATE"},
        files={"file": ("b.csv", csv_b, "text/csv")},
    )
    assert r.status_code == 201, r.text
    batch_id = r.json()["id"]

    ca = _client_for(sessions)
    ca.cookies.set("school_erp_session", _bind_and_issue(sessions, acad_only.user_id, "acad-only"))
    r = ca.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/imports/{batch_id}", headers=hdr1)
    assert r.status_code == 403


def test_ac04_bulk_security_shared_campus_expired_assignment_and_whitespace_formula(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "R1Bulk")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    mgr = sup.make_person(sessions, tenant, "b_mgr")
    role = _full_mgr_role(sessions, tenant, "b_r")
    sup.give(sessions, tenant.context, mgr, role, s1)
    sup.give(sessions, tenant.context, mgr, role, s2)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "b-mgr"))
    hdr1 = _select_school_ws(cm, org_id, s1.id)
    hdr2 = _select_school_ws(cm, org_id, s2.id)

    # Shared campus assigned to BOTH s1 and s2 (so s1 has view-only without CampusAdministrator / campus.manage_shared)
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses",
        headers=hdr1,
        json={"campus_code": "SHR", "name": "Shared", "starts_on": "2024-01-01"},
    )
    assert r.status_code == 201
    shr_id = r.json()["id"]
    with sessions() as db:
        db.add(
            SchoolCampusAssignment(
                organization_id=org_id,
                school_id=s2.id,
                campus_id=shr_id,
                starts_on=date(2024, 1, 1),
                status="ACTIVE",
            )
        )
        db.commit()

    # Preview on shared campus without delegation MUST fail 403 (not can_execute=True)
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/import/preview",
        headers=hdr1,
        data={"entity_type": "CAMPUS_BUILDING", "duplicate_mode": "FAIL_ON_DUPLICATE"},
        files={"file": ("s.csv", b"campus_code,building_code,name\nSHR,B1,Shared Block\n", "text/csv")},
    )
    assert r.status_code == 403

    # Expired campus assignment rejected
    with sessions() as db:
        exp_camp = Campus(organization_id=org_id, campus_code="EXP", name="Expired", status="ACTIVE")
        db.add(exp_camp)
        db.flush()
        db.add(
            SchoolCampusAssignment(
                organization_id=org_id,
                school_id=s1.id,
                campus_id=exp_camp.id,
                starts_on=date(2020, 1, 1),
                ends_on=date(2021, 1, 1),
                status="ACTIVE",
            )
        )
        db.commit()
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/import/preview",
        headers=hdr1,
        data={"entity_type": "CAMPUS_BUILDING", "duplicate_mode": "FAIL_ON_DUPLICATE"},
        files={"file": ("e.csv", b"campus_code,building_code,name\nEXP,B1,Exp Block\n", "text/csv")},
    )
    assert r.status_code == 200
    assert r.json()["can_execute"] is False
    assert r.json()["error_count"] == 1

    # Idempotency mismatch & whitespace formula-injection export hardening
    dept_csv = b"department_code,name\nMATH, =1+1\n"
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/import/execute",
        headers=hdr1,
        data={"idempotency_key": "imp-dept-1", "entity_type": "ACADEMIC_DEPARTMENT", "duplicate_mode": "FAIL_ON_DUPLICATE"},
        files={"file": ("d.csv", dept_csv, "text/csv")},
    )
    assert r.status_code == 201, r.text

    # Reusing key with different content -> 409
    r = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/import/execute",
        headers=hdr1,
        data={"idempotency_key": "imp-dept-1", "entity_type": "ACADEMIC_DEPARTMENT", "duplicate_mode": "FAIL_ON_DUPLICATE"},
        files={"file": ("d.csv", b"department_code,name\nBIO,Biology\n", "text/csv")},
    )
    assert r.status_code == 409

    # Export neutralizes leading-whitespace formula trigger
    r = cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/bulk-master-data/export/ACADEMIC_DEPARTMENT", headers=hdr1)
    assert r.status_code == 200
    assert "'=1+1" in r.text or "' =1+1" in r.text


def test_ac05_readiness_historical_config_and_expired_compliance_docs(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "R1Rdy")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    mgr = sup.make_person(sessions, tenant, "rdy_mgr")
    role = _full_mgr_role(sessions, tenant, "rdy_r")
    sup.give(sessions, tenant.context, mgr, role, s1)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "rdy-mgr"))
    hdr = _select_school_ws(cm, org_id, s1.id)

    with sessions() as db:
        # Historical ACTIVE config & historical ACTIVE year (ended yesterday) + expired ACTIVE compliance doc
        yesterday = business_today() - timedelta(days=1)
        old_start = yesterday - timedelta(days=365)
        cfg = SchoolAcademicConfig(
            organization_id=org_id,
            school_id=s1.id,
            config_code="HIST_CFG",
            name="Historical Config",
            version_number=1,
            status="ACTIVE",
            effective_from=old_start,
            effective_to=yesterday,
            created_by_user_id=mgr.user_id,
        )
        db.add(cfg)
        db.flush()
        db.add(
            AcademicYear(
                organization_id=org_id,
                school_id=s1.id,
                academic_config_id=cfg.id,
                year_code="HIST_YR",
                name="Historical Year",
                starts_on=old_start,
                ends_on=yesterday,
                status="ACTIVE",
            )
        )
        db.add(
            InstitutionalDocument(
                organization_id=org_id,
                scope_type="SCHOOL",
                school_id=s1.id,
                category="FIRE_SAFETY",
                title="Expired Fire NOC",
                effective_from=old_start,
                expiry_date=yesterday,
                verification_status="INSTITUTION_PROVIDED",
                status="ACTIVE",
                current_version_number=1,
                created_by_user_id=mgr.user_id,
            )
        )
        db.commit()

    r = cm.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/readiness", headers=hdr)
    assert r.status_code == 200, r.text
    by_id = {x["rule_id"]: x for x in r.json()["rules"]}
    assert by_id["RDY-04"]["status"] == "INCOMPLETE"
    assert by_id["RDY-05"]["status"] == "INCOMPLETE"
    assert by_id["RDY-16"]["status"] == "INCOMPLETE"
    assert r.json()["summary"]["overall_mandatory_ready"] is False
