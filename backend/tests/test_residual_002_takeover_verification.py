"""Takeover verification for SCHOOL-FOUNDATION-RESIDUAL-REMEDIATION-002.

Covers remaining NR-01, NR-03, NR-04, NR-05, NR-09, NR-10, F-22, F-23, F-44, F-49,
and F-50 runtime and concurrency verification with real actors and barriers.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import threading

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.academics.models import AcademicProgressionRule, SchoolAcademicConfig
from app.academics.planning_models import AcademicCapacityPlan
from app.authz import service as authz_service
from app.db.transaction import run_with_transient_retry
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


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


def test_nr01_nr05_all_category_rollover_progression_and_inclusive_capacity_dates(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Nr01Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    mgr = sup.make_person(sessions, tenant, "nr01_mgr")
    role = sup.make_role(
        sessions,
        tenant,
        "nr01_r",
        (
            "school.view",
            "academic.view",
            "academic.manage",
            "academic_calendar.manage",
            "academic_progression.manage",
            "academic_capacity.approve",
            "campus.view",
            "campus.manage",
        ),
    )
    sup.give(sessions, tenant.context, mgr, role, s1)
    cm = _client(sessions, mgr.user_id, "nr01-mgr")
    hm = _ws(cm, org_id, s1.id)
    base = f"/api/v1/organizations/{org_id}/schools/{s1.id}"

    boards = {b["board_code"]: b for b in cm.get(f"{base}/academic-boards", headers=hm).json()["items"]}
    tv_id = boards["CBSE"]["templates"][0]["latest_version_id"]
    cfg = cm.post(
        f"{base}/academic-configs/from-template",
        headers=hm,
        json={"template_version_id": tv_id, "config_code": "AY26", "name": "AY 26", "effective_from": "2026-04-01"},
    ).json()
    cfg_id = cfg["id"]
    cm.post(f"{base}/academic-configs/{cfg_id}/activate", headers=hm, json={"expected_row_version": cfg["row_version"]})
    detail = cm.get(f"{base}/academic-configs/{cfg_id}", headers=hm).json()
    cls1, cls2 = detail["classes"][0], detail["classes"][1]

    # Progression rule with requires_approval + criteria_json (NR-01)
    pr = cm.post(
        f"{base}/academic-progression-rules",
        headers=hm,
        json={
            "config_id": cfg_id,
            "rule_name": "Promote G1 to G2",
            "source_class_id": cls1["id"],
            "outcome_type": "PROMOTE",
            "target_class_id": cls2["id"],
            "is_default": True,
            "requires_approval": True,
            "criteria_json": {"min_attendance_pct": 75},
            "effective_from": "2026-04-01",
        },
    )
    assert pr.status_code == 201, pr.text
    pr_j = pr.json()
    assert cm.post(
        f"{base}/academic-progression-rules/{pr_j['id']}/activate",
        headers=hm,
        json={"expected_row_version": pr_j["row_version"]},
    ).status_code == 200

    src_yr = cm.post(
        f"{base}/academic-years",
        headers=hm,
        json={"year_code": "AY26", "name": "2026-27", "starts_on": "2026-04-01", "ends_on": "2027-03-31", "academic_config_id": cfg_id},
    ).json()
    assert cm.post(f"{base}/academic-years/{src_yr['id']}/lifecycle", headers=hm, json={"action": "ACTIVATE", "expected_row_version": src_yr["row_version"]}).status_code == 200

    cap = cm.post(
        f"{base}/capacity-plans",
        headers=hm,
        json={
            "academic_year_id": src_yr["id"],
            "config_id": cfg_id,
            "scope_level": "CLASS",
            "class_id": cls1["id"],
            "planned_capacity": 80,
            "effective_from": "2026-04-01",
            "effective_to": "2027-03-31",
        },
    ).json()
    assert cm.post(f"{base}/capacity-plans/{cap['id']}/approve", headers=hm, json={"expected_row_version": cap["row_version"]}).status_code == 200

    # All-category rollover to 2027-28 (NR-01 & NR-05)
    roll = cm.post(
        f"{base}/academic-rollovers",
        headers=hm,
        json={
            "source_academic_year_id": src_yr["id"],
            "destination_year_code": "AY27",
            "destination_year_name": "2027-28",
            "destination_starts_on": "2027-04-01",
            "destination_ends_on": "2028-03-31",
            "destination_config_code": "AY27",
            "destination_config_name": "AY 27",
            "idempotency_key": "nr01-roll-1",
            "selected_categories": [
                "CONFIG_HIERARCHY",
                "PROGRESSION_RULES",
                "CAPACITY_PLANS",
            ],
        },
    )
    assert roll.status_code == 201, roll.text
    rj = roll.json()
    dst_yr_id = rj["destination_academic_year_id"]
    dst_cfg_id = rj["destination_config_id"]

    with sessions() as db:
        dst_cfg = db.get(SchoolAcademicConfig, dst_cfg_id)
        assert dst_cfg is not None
        assert dst_cfg.effective_to == date(2028, 4, 1)  # half-open exclusive end
        dst_rules = list(db.scalars(select(AcademicProgressionRule).where(AcademicProgressionRule.config_id == dst_cfg_id)).all())
        assert len(dst_rules) == 1
        assert dst_rules[0].requires_approval is True
        assert dst_rules[0].criteria_json == {"min_attendance_pct": 75}
        assert dst_rules[0].effective_to == date(2028, 4, 1)
        dst_plans = list(db.scalars(select(AcademicCapacityPlan).where(AcademicCapacityPlan.academic_year_id == dst_yr_id)).all())
        assert len(dst_plans) == 1
        assert dst_plans[0].status == "DRAFT"
        # NR-05: Capacity plan uses INCLUSIVE end date (2028-03-31, NOT 2028-04-01)
        assert dst_plans[0].effective_from == date(2027, 4, 1)
        assert dst_plans[0].effective_to == date(2028, 3, 31)

    # Destination capacity plan can be edited & approved, and destination config/year activated
    dst_plan_id = dst_plans[0].id
    ed = cm.patch(
        f"{base}/capacity-plans/{dst_plan_id}",
        headers=hm,
        json={"expected_row_version": 1, "planned_capacity": 90},
    )
    assert ed.status_code == 200, ed.text
    assert ed.json()["planned_capacity"] == 90
    assert cm.post(f"{base}/academic-configs/{dst_cfg_id}/activate", headers=hm, json={"expected_row_version": 1}).status_code == 200
    assert cm.post(f"{base}/academic-years/{dst_yr_id}/lifecycle", headers=hm, json={"action": "ACTIVATE", "expected_row_version": 1}).status_code == 200

    # Last-day capacity resolution on 2028-03-31
    cm.post(f"{base}/capacity-plans/{dst_plan_id}/approve", headers=hm, json={"expected_row_version": ed.json()["row_version"]})
    res_last = cm.get(
        f"{base}/capacity-resolution",
        headers=hm,
        params={"academic_year_id": dst_yr_id, "class_id": dst_plans[0].scope_ref_id, "as_of_date": "2028-03-31"},
    )
    assert res_last.status_code == 200, res_last.text
    assert res_last.json()["resolved_capacity"] == 90


def test_nr03_approval_case_bypass_and_nr04_nr09_nr10_settings_integrity(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Nr03Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    pol_mgr = sup.make_person(sessions, tenant, "nr03_pol")
    r_pol = sup.make_role(sessions, tenant, "nr03_pol_r", ("school.view", "policy.view", "policy.manage", "approval_policy.manage"))
    sup.give(sessions, tenant.context, pol_mgr, r_pol, s1)
    cp = _client(sessions, pol_mgr.user_id, "nr03-pol")
    hp = _ws(cp, org_id, s1.id)

    # NR-03: lowercase discriminator cannot bypass academic_capacity.approve check
    r_bypass = cp.post(
        f"/api/v1/organizations/{org_id}/approval-policy-rules",
        headers=hp,
        json={
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "rule_code": "CAP_BYPASS",
            "target_kind": "capacity_plan",
            "action_code": "approve",
            "create_permission": "school.view",
            "approve_permission": "school.view",
            "required_steps": 1,
            "allow_delegation": False,
            "effective_from": "2026-04-01",
            "change_reason": "Case bypass test",
        },
    )
    assert r_bypass.status_code == 403, r_bypass.text

    # NR-04: setting_key substitution on update refused
    st = sup.create_setting_as_recorded(
        sessions,
        cp,
        f"/api/v1/organizations/{org_id}/school-settings",
        headers=hp,
        json={
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "setting_key": "default_section_capacity",
            "value_json": {"value": 35},
            "effective_from": "2026-04-01",
            "effective_to": (business_today() + timedelta(days=10)).isoformat(),
            "change_reason": "Init",
        },
    )
    assert st.status_code == 201, st.text
    st_id = st.json()["id"]
    r_sub = cp.post(
        f"/api/v1/organizations/{org_id}/school-settings",
        headers=hp,
        json={
            "setting_id": st_id,
            "expected_row_version": 1,
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "setting_key": "academic_year_lock_grace_days",
            "value_json": {"value": 5},
            "effective_from": business_today().isoformat(),
            "change_reason": "Substituted",
        },
    )
    assert r_sub.status_code == 422, r_sub.text

    # NR-09: cancelled future setting never becomes historical authority
    fut = cp.post(
        f"/api/v1/organizations/{org_id}/school-settings",
        headers=hp,
        json={
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "setting_key": "default_section_capacity",
            "value_json": {"value": 99},
            "effective_from": (business_today() + timedelta(days=10)).isoformat(),
            "change_reason": "Future",
        },
    )
    assert fut.status_code == 201, fut.text
    fut_id = fut.json()["id"]
    ret_fut = cp.post(
        f"/api/v1/organizations/{org_id}/school-settings/{fut_id}/retire",
        headers=hp,
        json={"expected_row_version": 1, "change_reason": "Cancel future"},
    )
    assert ret_fut.status_code == 200, ret_fut.text
    assert ret_fut.json()["status"] == "CANCELLED"
    res_fut = cp.get(
        f"/api/v1/organizations/{org_id}/school-settings/resolve",
        headers=hp,
        params={
            "school_id": s1.id,
            "setting_key": "default_section_capacity",
            "as_of_date": (business_today() + timedelta(days=15)).isoformat(),
        },
    )
    assert res_fut.status_code == 200
    assert res_fut.json()["settings"]["default_section_capacity"]["value"] == 35  # never 99

    # NR-10: overlapping backdated setting refused
    r_ov = cp.post(
        f"/api/v1/organizations/{org_id}/school-settings",
        headers=hp,
        json={
            "scope_type": "SCHOOL",
            "school_id": s1.id,
            "setting_key": "default_section_capacity",
            "value_json": {"value": 42},
            "effective_from": business_today().isoformat(),
            "change_reason": "Overlap",
        },
    )
    assert r_ov.status_code == 409, r_ov.text


def test_f22_concurrent_facility_retirement_vs_association_and_end_under_locked_config(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "F22Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    mgr = sup.make_person(sessions, tenant, "f22_mgr")
    role = sup.make_role(
        sessions,
        tenant,
        "f22_r",
        ("school.view", "campus.view", "campus.manage", "campus_assignment.manage", "academic.view", "academic.manage", "academic_calendar.manage"),
    )
    sup.give(sessions, tenant.context, mgr, role, s1)
    cm = _client(sessions, mgr.user_id, "f22-mgr")
    hm = _ws(cm, org_id, s1.id)
    base = f"/api/v1/organizations/{org_id}/schools/{s1.id}"

    camp = cm.post(f"{base}/campuses", headers=hm, json={"campus_code": "C22", "name": "C22", "starts_on": "2026-04-01"}).json()
    fac = cm.post(
        f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/facilities",
        headers=hm,
        json={"facility_code": "RM22", "name": "Room 22", "facility_type": "CLASSROOM", "physical_capacity": 40},
    ).json()
    boards = {b["board_code"]: b for b in cm.get(f"{base}/academic-boards", headers=hm).json()["items"]}
    tv_id = boards["CBSE"]["templates"][0]["latest_version_id"]
    cfg = cm.post(
        f"{base}/academic-configs/from-template",
        headers=hm,
        json={"template_version_id": tv_id, "config_code": "C22", "name": "C22", "effective_from": "2026-04-01"},
    ).json()
    cfg_id = cfg["id"]
    detail = cm.get(f"{base}/academic-configs/{cfg_id}", headers=hm).json()
    sec1_id = detail["sections"][0]["id"]
    sec2_id = detail["sections"][1]["id"]

    # Concurrent facility retirement vs association creation with barrier
    barrier = threading.Barrier(2)

    def _retire():
        barrier.wait(timeout=5)
        return cm.patch(
            f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/facilities/{fac['id']}",
            headers=hm,
            json={"expected_row_version": fac["row_version"], "status": "RETIRED"},
        ).status_code

    def _associate():
        barrier.wait(timeout=5)
        return cm.post(
            f"{base}/academic-configs/{cfg_id}/facility-associations",
            headers=hm,
            json={"target_kind": "SECTION", "section_id": sec1_id, "campus_id": camp["id"], "facility_id": fac["id"], "is_primary": True, "effective_from": "2026-04-01"},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_ret = pool.submit(_retire)
        f_assoc = pool.submit(_associate)
        ret_code = f_ret.result()
        assoc_code = f_assoc.result()

    # Invariant: either retirement succeeded (and association was refused 409), OR association succeeded (and retirement was refused 409).
    assert sorted([ret_code, assoc_code]) in ([200, 409], [201, 409]), (ret_code, assoc_code)

    # Also verify /end on facility-association & campus-association under a locked ACTIVE config
    fac2 = cm.post(
        f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/facilities",
        headers=hm,
        json={"facility_code": "RM23", "name": "Room 23", "facility_type": "CLASSROOM", "physical_capacity": 40},
    ).json()
    ca = cm.post(
        f"{base}/academic-configs/{cfg_id}/campus-associations",
        headers=hm,
        json={"target_kind": "CONFIG", "campus_id": camp["id"], "is_primary": True, "effective_from": "2026-04-01"},
    ).json()
    fa_r = cm.post(
        f"{base}/academic-configs/{cfg_id}/facility-associations",
        headers=hm,
        json={"target_kind": "SECTION", "section_id": sec2_id, "campus_id": camp["id"], "facility_id": fac2["id"], "is_primary": True, "effective_from": "2026-04-01"},
    )
    assert fa_r.status_code == 201, fa_r.text
    fa = fa_r.json()
    cm.post(f"{base}/academic-configs/{cfg_id}/activate", headers=hm, json={"expected_row_version": cfg["row_version"]})
    yr = cm.post(
        f"{base}/academic-years",
        headers=hm,
        json={"year_code": "AY22", "name": "AY22", "starts_on": "2026-04-01", "ends_on": "2027-03-31", "academic_config_id": cfg_id},
    ).json()
    assert cm.post(f"{base}/academic-years/{yr['id']}/lifecycle", headers=hm, json={"action": "ACTIVATE", "expected_row_version": yr["row_version"]}).status_code == 200

    end_fa = cm.post(
        f"{base}/academic-configs/{cfg_id}/facility-associations/{fa['id']}/end",
        headers=hm,
        json={"expected_row_version": fa["row_version"], "effective_to": "2027-01-31"},
    )
    assert end_fa.status_code == 200, end_fa.text
    assert end_fa.json()["effective_to"] == "2027-01-31"
    end_ca = cm.post(
        f"{base}/academic-configs/{cfg_id}/campus-associations/{ca['id']}/end",
        headers=hm,
        json={"expected_row_version": ca["row_version"], "effective_to": "2027-01-31"},
    )
    assert end_ca.status_code == 200, end_ca.text
    assert end_ca.json()["effective_to"] == "2027-01-31"


def test_f23_early_asgi_body_limit_chunked_and_unauth(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "F23Asgi")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    # 1. Unauthenticated upload rejected 401 by RequestBodyLimitMiddleware before reading body
    anon = _client_for(sessions)
    r_unauth = anon.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/documents",
        content=b"hello",
    )
    assert r_unauth.status_code == 401

    # 2. Streamed/chunked JSON body without Content-Length exceeding DEFAULT_BODY_LIMIT (1 MiB) -> 413
    mgr = sup.make_person(sessions, tenant, "f23_asgi")
    role = sup.make_role(sessions, tenant, "f23_asgi_r", ("school.view", "academic.manage"))
    sup.give(sessions, tenant.context, mgr, role, s1)
    cm = _client(sessions, mgr.user_id, "f23-asgi")
    hm = _ws(cm, org_id, s1.id)

    def _chunked():
        for _ in range(18):
            yield b"x" * (64 * 1024)  # 1,179,648 bytes > 1,048,576

    r_big = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-departments",
        headers={**hm, "Content-Type": "application/json"},
        content=_chunked(),
    )
    assert r_big.status_code == 413, r_big.text


def test_f44_real_mariadb_transient_rollback_and_f49_revocation_race(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "F44Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    mgr = sup.make_person(sessions, tenant, "f44_mgr")
    role = sup.make_role(sessions, tenant, "f44_r", ("school.view", "campus.view", "campus.manage", "campus_assignment.manage"))
    ra = sup.give(sessions, tenant.context, mgr, role, s1)

    # F-44: a SIMULATED 1205 (raised by the test) after a real write proves rollback and retry; the
    # real-contention case is in test_residual_003_remediation.
    attempts = 0
    with sessions() as db:
        def _op() -> int:
            nonlocal attempts
            attempts += 1
            db.execute(
                text(
                    "INSERT INTO campus (organization_id, campus_code, name, status, row_version, created_at, updated_at) "
                    "VALUES (:org, :code, 'Retry Campus', 'ACTIVE', 1, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))"
                ),
                {"org": org_id, "code": f"RTRY_{attempts}"},
            )
            if attempts == 1:
                raise OperationalError("stmt", {}, type("Orig", (), {"args": (1205, "Lock wait timeout exceeded")})())
            return attempts

        res = run_with_transient_retry(db, _op)
        assert res == 2

    with sessions() as db:
        codes = set(db.scalars(text("SELECT campus_code FROM campus WHERE organization_id = :org"), {"org": org_id}).all())
        assert "RTRY_2" in codes and "RTRY_1" not in codes  # RTRY_1 was rolled back completely

    # F-49: Concurrent role revocation vs facility creation serialized cleanly
    cm = _client(sessions, mgr.user_id, "f49-mgr")
    hm = _ws(cm, org_id, s1.id)
    camp_r = cm.post(f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses", headers=hm, json={"campus_code": "C49", "name": "C49", "starts_on": "2026-04-01"})
    assert camp_r.status_code == 201, camp_r.text
    camp = camp_r.json()
    barrier = threading.Barrier(2)

    ca = _client(sessions, tenant.admin.user_id, "f49-admin")
    ha = _ws(ca, org_id)

    def _revoke():
        barrier.wait(timeout=5)
        r = ca.post(
            f"/api/v1/organizations/{org_id}/role-assignments/{ra.id}/revoke",
            headers=ha,
            json={"expected_row_version": ra.row_version},
        )
        assert r.status_code == 200, r.text
        return "revoked"

    def _mutate():
        barrier.wait(timeout=5)
        return cm.post(
            f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/facilities",
            headers=hm,
            json={"facility_code": "F49", "name": "F49", "facility_type": "CLASSROOM"},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_revoke)
        f2 = pool.submit(_mutate)
        assert f1.result() == "revoked"
        code = f2.result()
    assert code in (201, 403)
    # After revocation, subsequent mutation MUST fail 403
    assert (
        cm.post(
            f"/api/v1/organizations/{org_id}/campuses/{camp['id']}/facilities",
            headers=hm,
            json={"facility_code": "F49B", "name": "F49B", "facility_type": "CLASSROOM"},
        ).status_code
        == 403
    )


def test_f50_academic_hierarchy_bulk_import_adapters_and_locked_guard(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "F50Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    mgr = sup.make_person(sessions, tenant, "f50_mgr")
    role = sup.make_role(sessions, tenant, "f50_r", ("school.view", "academic.view", "academic.manage", "academic_calendar.manage"))
    sup.give(sessions, tenant.context, mgr, role, s1)
    cm = _client(sessions, mgr.user_id, "f50-mgr")
    hm = _ws(cm, org_id, s1.id)
    base = f"/api/v1/organizations/{org_id}/schools/{s1.id}"

    cfg = cm.post(
        f"{base}/academic-configs",
        headers=hm,
        json={"config_code": "CFG50", "name": "Config 50", "effective_from": "2026-04-01"},
    ).json()

    def _import(entity: str, csv_bytes: bytes, idem: str) -> dict:
        r = cm.post(
            f"{base}/bulk-master-data/import/execute",
            headers=hm,
            data={"entity_type": entity, "template_version": "1.0", "idempotency_key": idem},
            files={"file": (f"{entity.lower()}.csv", csv_bytes, "text/csv")},
        )
        assert r.status_code == 201, r.text
        return r.json()

    # 1. Levels, Streams, Classes, Sections
    r_lvl = _import("ACADEMIC_LEVEL", b"config_code,level_code,name,display_order\nCFG50,PRI,Primary,1\n", "f50-lvl-1")
    assert r_lvl["created_count"] == 1
    r_str = _import("ACADEMIC_STREAM", b"config_code,stream_code,name,display_order\nCFG50,SCI,Science,1\n", "f50-str-1")
    assert r_str["created_count"] == 1
    r_cls = _import("ACADEMIC_CLASS", b"config_code,class_code,name,level_code,allows_streams,display_order\nCFG50,G1,Grade 1,PRI,true,1\n", "f50-cls-1")
    assert r_cls["created_count"] == 1
    r_sec = _import("ACADEMIC_SECTION", b"config_code,class_code,section_code,name,stream_code,capacity\nCFG50,G1,A,Section A,SCI,40\n", "f50-sec-1")
    assert r_sec["created_count"] == 1

    # 2. Idempotent replay does not duplicate
    r_sec_replay = _import("ACADEMIC_SECTION", b"config_code,class_code,section_code,name,stream_code,capacity\nCFG50,G1,A,Section A,SCI,40\n", "f50-sec-1")
    assert r_sec_replay["id"] == r_sec["id"]

    # 3. Locked active config refuses bulk hierarchy mutation in preview
    assert cm.post(f"{base}/academic-configs/{cfg['id']}/activate", headers=hm, json={"expected_row_version": cfg["row_version"]}).status_code == 200
    yr_r = cm.post(
        f"{base}/academic-years",
        headers=hm,
        json={"year_code": "AY50", "name": "AY 50", "starts_on": "2026-04-01", "ends_on": "2027-03-31", "academic_config_id": cfg["id"]},
    )
    assert yr_r.status_code == 201, yr_r.text
    yr = yr_r.json()
    assert cm.post(f"{base}/academic-years/{yr['id']}/lifecycle", headers=hm, json={"action": "ACTIVATE", "expected_row_version": yr["row_version"]}).status_code == 200

    prev_locked = cm.post(
        f"{base}/bulk-master-data/import/preview",
        headers=hm,
        data={"entity_type": "ACADEMIC_LEVEL", "template_version": "1.0"},
        files={"file": ("lvl.csv", b"config_code,level_code,name\nCFG50,SEC,Secondary\n", "text/csv")},
    )
    assert prev_locked.status_code == 200, prev_locked.text
    assert prev_locked.json()["error_count"] == 1
